import csv
import hashlib
import io
import re
import secrets
from datetime import datetime
from zipfile import BadZipFile, ZipFile

import psycopg
from psycopg.types.json import Jsonb

from diary_data import MAX_BYTES


def username_key(username):
    if not re.fullmatch(r"[A-Za-z0-9_]{1,30}", username.strip()):
        raise ValueError("Enter a Letterboxd username.")
    return username.strip().lower()


def export_account(content):
    if len(content) > MAX_BYTES:
        raise ValueError("Choose an export smaller than 20 MB.")
    try:
        with ZipFile(io.BytesIO(content)) as archive:
            members = [item for item in archive.infolist() if item.filename == "profile.csv"]
            if len(members) != 1 or members[0].file_size > 65536:
                raise ValueError("Upload the complete Letterboxd export ZIP, including profile.csv.")
            with archive.open(members[0]) as stream:
                rows = list(csv.DictReader(io.StringIO(stream.read(65537).decode("utf-8-sig"))))
    except (BadZipFile, UnicodeError, RuntimeError, OSError, NotImplementedError) as error:
        raise ValueError("The export profile could not be read.") from error
    if len(rows) != 1:
        raise ValueError("The export must have one account in profile.csv.")
    row = rows[0]
    return username_key(row.get("Username") or ""), (row.get("Location") or "").strip()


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


def key_digest(key):
    return hashlib.sha256(key.strip().encode()).hexdigest()


class ProfileStore:
    def __init__(self, url):
        self.url = url

    def connect(self):
        return psycopg.connect(self.url, connect_timeout=5, options="-c statement_timeout=5000")

    def initialize(self):
        with self.connect() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS letterboxd_profiles (
                    username TEXT PRIMARY KEY,
                    management_digest TEXT NOT NULL,
                    films JSONB NOT NULL,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
                )
            """)

            db.execute("ALTER TABLE letterboxd_profiles ADD COLUMN IF NOT EXISTS previous_films JSONB")

            db.execute("ALTER TABLE letterboxd_profiles ADD COLUMN IF NOT EXISTS recovery_digest TEXT")

    def load(self, username):
        with self.connect() as db:
            return db.execute(
                "SELECT films, updated_at FROM letterboxd_profiles WHERE username = %s",
                (username_key(username),),
            ).fetchone()

    def save(self, username, profile, share_watchlist, diary=None, exported_at=None, management_key="", recovery_code=None):
        films = {
            group: [
                {"title": film["title"], "year": film["year"],
                 "rating": float(film["rating"]) if group == "rated" else None,
                 "date": ""}
                for film in sorted(entries, key=lambda item: item.get("date", ""), reverse=True)
            ] if group != "watchlist" or share_watchlist else []
            for group, entries in profile.items()
        }
        if diary is not None:
            films["diary"] = diary
        if exported_at:
            films["exported_at"] = exported_at
        key = secrets.token_urlsafe(32)
        digest = key_digest(key)
        with self.connect() as db:
            created = db.execute("""
                INSERT INTO letterboxd_profiles (username, management_digest, films, recovery_digest)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (username) DO UPDATE
                SET previous_films = CASE
                        WHEN (letterboxd_profiles.films - 'exported_at') IS DISTINCT FROM (EXCLUDED.films - 'exported_at')
                        THEN letterboxd_profiles.films
                        ELSE letterboxd_profiles.previous_films
                    END,
                    films = EXCLUDED.films, updated_at = now()
                WHERE letterboxd_profiles.management_digest = %s
                RETURNING management_digest = %s
            """, (username_key(username), digest, Jsonb(films),
                  key_digest(recovery_code) if recovery_code else None, key_digest(management_key), digest)).fetchone()
        if not created:
            raise ValueError("Enter the current management key to update this profile.")
        return key if created[0] else None

    def regenerate_key(self, username, updated, credential):
        key = secrets.token_urlsafe(32)
        recovery = secrets.token_urlsafe(32)
        with self.connect() as db:
            changed = db.execute("""
                UPDATE letterboxd_profiles SET management_digest = %s, recovery_digest = %s
                WHERE username = %s AND updated_at = %s AND %s IN (management_digest, recovery_digest)
                RETURNING username
            """, (key_digest(key), key_digest(recovery), username_key(username), updated, key_digest(credential))).fetchone()
        return (key, recovery) if changed else None

    def restore(self, username, key, updated):
        with self.connect() as db:
            return db.execute("""
                UPDATE letterboxd_profiles
                SET films = previous_films, previous_films = NULL, updated_at = now()
                WHERE username = %s AND management_digest = %s
                  AND updated_at = %s AND previous_films IS NOT NULL
                RETURNING username
            """, (username_key(username), key_digest(key), updated)).fetchone() is not None

    def delete(self, username, key):
        with self.connect() as db:
            return db.execute("""
                DELETE FROM letterboxd_profiles WHERE username = %s AND management_digest = %s
                RETURNING username
            """, (username_key(username), key_digest(key))).fetchone() is not None
