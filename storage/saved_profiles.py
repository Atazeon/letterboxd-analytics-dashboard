import csv
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from threading import Lock
from typing import NamedTuple
from hashlib import sha256
import io
import re
from datetime import date, datetime
from zipfile import BadZipFile, ZipFile

from cachetools import TTLCache
import psycopg
from psycopg_pool import ConnectionPool
from psycopg.types.json import Jsonb

from core.movie_metadata import MATCHER_VERSION, apply_matches, film_key, flush_movies, MetadataError
from core.prediction_tracking import MODEL, snapshot
from core.diary_data import MAX_BYTES, export_files


def username_key(username):
    if not re.fullmatch(r"[A-Za-z0-9_]{1,30}", username.strip()):
        raise ValueError("Enter a Letterboxd username.")
    return username.strip().lower()


def profile_row(content):
    if len(content) > MAX_BYTES:
        raise ValueError("Choose an export smaller than 20 MB.")
    try:
        with ZipFile(io.BytesIO(content)) as archive:
            members = export_files(archive).get("profile.csv", [])
            if not members:
                raise ValueError("Your diary loaded, but saving requires profile.csv in the same folder as diary.csv. Try the original ZIP from Letterboxd.")
            if len(members) > 1:
                raise ValueError("Multiple profile.csv files were found beside diary.csv. Upload one Letterboxd export.")
            if members[0].file_size > 65536:
                raise ValueError("The profile.csv file exceeds the 64 KB limit.")
            with archive.open(members[0]) as stream:
                rows = list(csv.DictReader(io.StringIO(stream.read(65537).decode("utf-8-sig"))))
    except (BadZipFile, UnicodeError, RuntimeError, OSError, NotImplementedError, csv.Error) as error:
        raise ValueError("The export profile could not be read.") from error
    if len(rows) != 1:
        raise ValueError("The export must have one account in profile.csv.")
    return rows[0]


class ExportIdentity(NamedTuple):
    username: str = ""
    location: str = ""
    error: str = ""


def export_identity(content):
    try:
        row = profile_row(content)
        return ExportIdentity(
            username_key(row.get("Username") or ""),
            (row.get("Location") or "").strip(),
        )
    except ValueError as error:
        return ExportIdentity(error=str(error))


def export_account(content):
    identity = export_identity(content)
    if identity.error:
        raise ValueError(identity.error)
    return identity.username, identity.location


def export_username(content):
    return export_account(content)[0]


def export_timestamp(filename):
    match = re.search(r"-(\d{4}-\d{2}-\d{2}-\d{2}-\d{2})-utc(?: \(\d+\))?\.zip$", filename, re.I)
    if match:
        try:
            return datetime.strptime(match[1], "%Y-%m-%d-%H-%M").isoformat(timespec="minutes")
        except ValueError:
            return None
    return None


def older_export_warning(timestamp, diary, saved):
    previous = saved.get("exported_at")
    if timestamp and previous:
        if timestamp < previous:
            return f"This export is from {timestamp.replace('T', ' ')} UTC. The saved export is newer ({previous.replace('T', ' ')} UTC)."
        return None
    last_saved = max((entry.get("Watched Date") or "" for entry in saved.get("diary", [])), default="")
    latest = max(diary["Watched Date"].dropna().dt.strftime("%Y-%m-%d"), default="")
    if last_saved > latest:
        return f"The saved diary has an entry from {last_saved} that’s newer than this diary. This ZIP may be older."
    return None


class PrivateProfile(ValueError):
    def __init__(self, version):
        self.version = version
        super().__init__("This profile is private. Movie Night requires public profiles.")


def watchlist_date(value):
    try:
        return date.fromisoformat(value).isoformat()
    except (TypeError, ValueError):
        return ""


class ProfileStore:
    def __init__(self, url):
        self.pool = ConnectionPool(
            url, min_size=0, max_size=5, max_idle=60, timeout=8, open=False,
            check=ConnectionPool.check_connection,
            kwargs={"connect_timeout": 5, "options": "-c statement_timeout=5000"},
        )
        self.worker = ThreadPoolExecutor(max_workers=1)
        self.pending = set()
        self.lock = Lock()
        self.recent = TTLCache(maxsize=64, ttl=30)
        self.revision = 0

    def connect(self):
        self.pool.open()
        return self.pool.connection()

    def cleanup(self):
        with self.connect() as db:
            db.execute("DELETE FROM profile_devices WHERE expires <= now()")
            db.execute("DELETE FROM profile_mail_limits WHERE sent_at <= now() - interval '24 hours'")

    def owner(self, username):
        with self.connect() as db:
            row = db.execute("SELECT owner_email FROM letterboxd_profiles WHERE username = %s",
                             (username_key(username),)).fetchone()
        return row[0] if row else None

    def reserve_email(self, email):
        recipient = sha256(email.strip().lower().encode()).hexdigest()
        with self.connect() as db:
            db.execute("LOCK TABLE profile_mail_limits IN SHARE ROW EXCLUSIVE MODE")
            db.execute("DELETE FROM profile_mail_limits WHERE sent_at <= statement_timestamp() - interval '24 hours'")
            recent, hourly, daily, total_hourly, total_daily = db.execute("""
                SELECT count(*) FILTER (WHERE same_address AND age < interval '1 minute'),
                       count(*) FILTER (WHERE same_address AND age < interval '1 hour'),
                       count(*) FILTER (WHERE same_address),
                       count(*) FILTER (WHERE age < interval '1 hour'),
                       count(*)
                FROM (
                    SELECT recipient = %s AS same_address, statement_timestamp() - sent_at AS age
                    FROM profile_mail_limits
                ) AS attempts
            """, (recipient,)).fetchone()
            if recent:
                raise ValueError("Please wait a minute before requesting another code.")
            if hourly >= 5 or daily >= 10 or total_hourly >= 50 or total_daily >= 200:
                raise ValueError("Too many verification requests. Please try again later.")
            db.execute("INSERT INTO profile_mail_limits VALUES (%s, statement_timestamp())", (recipient,))

    def trusted(self, username, token):
        if not token:
            return False
        with self.connect() as db:
            return db.execute("""
                SELECT 1 FROM profile_devices
                WHERE username = %s AND digest = %s AND expires > now()
            """, (username_key(username), sha256(token.encode()).hexdigest())).fetchone() is not None

    def manage(self, username, updated, verified_email, new_email=None):
        name = username_key(username)
        with self.connect() as db:
            if new_email:
                result = db.execute("""
                    UPDATE letterboxd_profiles SET owner_email = %s, updated_at = now()
                    WHERE username = %s AND updated_at = %s AND owner_email = %s
                """, (new_email, name, updated, verified_email))
            else:
                result = db.execute("""
                    DELETE FROM letterboxd_profiles
                    WHERE username = %s AND updated_at = %s AND owner_email = %s
                """, (name, updated, verified_email))
            if not result.rowcount:
                raise ValueError("Profile changed. Reload it and verify again.")
            db.execute("DELETE FROM profile_devices WHERE username = %s", (name,))

        self.invalidate(name)

    def set_private(self, username, version, email, private):
        name = username_key(username)
        with self.connect() as db:
            row = db.execute("""
                UPDATE letterboxd_profiles
                SET films = jsonb_set(films, '{_private}', to_jsonb(%s::boolean)),
                    updated_at = now(), results = NULL
                WHERE username = %s AND updated_at = %s AND owner_email = %s
                RETURNING updated_at
            """, (private, name, version, email)).fetchone()
            if not row:
                raise ValueError("Profile changed. Reload it and verify again.")
        self.invalidate(name)
        return row[0]

    def invalidate(self, name):
        with self.lock:
            self.revision += 1
            for public in (False, True):
                self.recent.pop((name, public), None)

    def result(self, name, version, section, stamp, value=None):
        try:
            with self.connect() as db:
                if value is None:
                    row = db.execute("""
                        SELECT results -> %s::text FROM letterboxd_profiles
                        WHERE username = %s AND updated_at = %s
                    """, (section, name, version)).fetchone()
                    if row and row[0] and row[0]["stamp"] == stamp:
                        return row[0]["data"]
                else:
                    db.execute("""
                        UPDATE letterboxd_profiles SET results = COALESCE(results, '{}'::jsonb) || %s
                        WHERE username = %s AND updated_at = %s
                    """, (Jsonb({section: {"stamp": stamp, "data": value}}), name, version))
            if section == "matched_ids" and value is not None:
                self.invalidate(name)
        except psycopg.Error:
            return None

    def versions_current(self, versions, *, public=True):
        with self.connect() as db:
            current = dict(db.execute(
                """SELECT username, updated_at FROM letterboxd_profiles WHERE username = ANY(%s)
                   AND (NOT %s OR NOT films @> '{"_private": true}')""",
                (list(versions), public),
            ).fetchall())
        return current == versions

    def previous_export(self, username, version):
        with self.connect() as db:
            row = db.execute("""
                SELECT previous_films - '_predictions' - '_model' - 'diary'
                FROM letterboxd_profiles WHERE username = %s AND updated_at = %s
            """, (username_key(username), version)).fetchone()
        return row[0] if row else None

    def load(self, username, get=None, *, unlocked=None):
        name = username_key(username)
        key = (name, get is not None)
        with self.lock:
            revision = self.revision
            hit = self.recent.get(key)
        if hit and self.versions_current({name: hit[1]}):
            return deepcopy(hit)

        with self.connect() as db:
            row = db.execute(
                """SELECT CASE WHEN films @> '{"_private": true}' AND updated_at IS DISTINCT FROM %s
                               THEN NULL ELSE films || jsonb_build_object('_matched_ids', results->'matched_ids') END, updated_at
                   FROM letterboxd_profiles WHERE username = %s""",
                (unlocked, name),
            ).fetchone()

        if not row:
            return None
        profile, version = row
        if profile is None:
            raise PrivateProfile(version)
        records = profile.pop("_predictions", {})
        processed = profile.pop("_model", None)
        if profile.get("matches"):
            apply_matches(profile, profile["matches"])
        cached = profile.pop("_matched_ids", None)
        if cached and cached["stamp"] == str(MATCHER_VERSION):
            ids = profile["_matched_ids"] = cached["data"]
            for film in profile.get("rated", []):
                if mid := ids.get(film_key(film["title"], film["year"])):
                    film.setdefault("tmdb_id", mid)
        if get and processed != MODEL:
            self.queue_predictions(name, version, profile, records, get)
        if profile.get("_private"):
            return row
        snapshot_row = deepcopy(row)
        with self.lock:
            if self.revision == revision:
                self.recent[key] = snapshot_row
        return row

    def queue_predictions(self, name, version, profile, records, get):
        if not profile.get("rated") or not (profile.get("watchlist") or records):
            return
        job = (name, version)
        with self.lock:
            if job in self.pending:
                return
            self.pending.add(job)
        library = deepcopy({key: profile.get(key, []) for key in ("rated", "watched", "watchlist")})
        apply_matches(library, profile.get("matches", {}))

        def run():
            try:
                updated = snapshot(library, records, get)
                with self.connect() as db:
                    db.execute("""
                        UPDATE letterboxd_profiles SET films = films || %s
                        WHERE username = %s AND updated_at = %s AND films->>'_model' IS DISTINCT FROM %s
                    """, (Jsonb({"_predictions": updated, "_model": MODEL}), name, version, MODEL))
                flush_movies()
            except (MetadataError, psycopg.Error):
                return
            finally:
                with self.lock:
                    self.pending.discard(job)

        self.worker.submit(run)

    def save_matches(self, username, version, email, matches):
        with self.connect() as db:
            changed = db.execute("""
                UPDATE letterboxd_profiles
                SET results = NULL, films = jsonb_set(films - '_model', '{matches}', %s), updated_at = now()
                WHERE username = %s AND updated_at = %s AND owner_email = %s
            """, (Jsonb(matches), username_key(username), version, email))
            if changed.rowcount != 1:
                raise ValueError("This profile changed. Reload it before saving matches.")

        self.invalidate(username_key(username))

    def save(self, username, profile, *, diary=None, exported_at=None, expected_update=None, verified_email, remember_token=None, get=None, private=False):
        if not verified_email:
            raise ValueError("Verify your email before saving.")
        films = {
            group: [
                {"title": film["title"], "year": film["year"],
                 "rating": float(film["rating"]) if group == "rated" else None,
                 "date": watchlist_date(film.get("date")) if group == "watchlist" else ""}
                for film in sorted(entries, key=lambda item: item.get("date", ""), reverse=True)
            ]
            for group, entries in profile.items() if group in ("rated", "watched", "watchlist")
        }
        if private and expected_update is None:
            films["_private"] = True
        if profile.get("matches"):
            films["matches"] = profile["matches"]
        if diary is not None:
            films["diary"] = diary
        if exported_at:
            films["exported_at"] = exported_at
        name = username_key(username)
        with self.connect() as db:
            if expected_update is None:
                result = db.execute("""
                    INSERT INTO letterboxd_profiles (username, films, owner_email)
                    VALUES (%s, %s, %s) ON CONFLICT DO NOTHING
                    RETURNING updated_at, films->'_predictions'
                """, (name, Jsonb(films), verified_email)).fetchone()
            else:
                result = db.execute("""
                    UPDATE letterboxd_profiles
                    SET results = NULL, previous_films = films,
                        films = jsonb_strip_nulls(jsonb_build_object('_predictions', films->'_predictions', '_private', films->'_private')) || %s,
                        updated_at = now(), owner_email = %s
                    WHERE username = %s AND updated_at = %s AND (owner_email IS NULL OR owner_email = %s)
                    RETURNING updated_at, films->'_predictions'
                """, (Jsonb(films), verified_email, name, expected_update, verified_email)).fetchone()
            if result and remember_token:
                db.execute("DELETE FROM profile_devices WHERE expires <= now()")
                db.execute("""
                    INSERT INTO profile_devices VALUES (%s, %s, now() + interval '30 days')
                    ON CONFLICT (username, digest) DO UPDATE SET expires = EXCLUDED.expires
                """, (name, sha256(remember_token.encode()).hexdigest()))
        if not result:
            raise ValueError("The saved profile changed. Review the latest preview and try again.")
        self.invalidate(name)
        if get:
            self.queue_predictions(name, result[0], profile, result[1] or {}, get)
        return result[0]

    def undo_save(self, username, updated):
        with self.connect() as db:
            changed = db.execute("""
                UPDATE letterboxd_profiles
                SET results = NULL, films = (previous_films - '_private') ||
                    jsonb_strip_nulls(jsonb_build_object('_private', films->'_private')),
                    previous_films = NULL, updated_at = now()
                WHERE username = %s AND updated_at = %s AND previous_films IS NOT NULL
            """, (username_key(username), updated)).rowcount == 1
        if changed:
            self.invalidate(username_key(username))
        return changed
