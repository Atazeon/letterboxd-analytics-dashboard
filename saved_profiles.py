import csv
import io
import re
from datetime import datetime
from zipfile import BadZipFile, ZipFile

import psycopg
from psycopg.types.json import Jsonb

from diary_data import MAX_BYTES, export_files


def username_key(username):
    if not re.fullmatch(r"[A-Za-z0-9_]{1,30}", username.strip()):
        raise ValueError("Enter a Letterboxd username.")
    return username.strip().lower()


def export_account(content):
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
                    films JSONB NOT NULL,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
                )
            """)

            db.execute("ALTER TABLE letterboxd_profiles ADD COLUMN IF NOT EXISTS previous_films JSONB")

            db.execute("""
                DO $$
                BEGIN
                    IF EXISTS (
                        SELECT 1 FROM pg_attribute
                        WHERE attrelid = 'letterboxd_profiles'::regclass
                        AND attname = 'management_digest' AND attnotnull
                    ) THEN
                        ALTER TABLE letterboxd_profiles ALTER COLUMN management_digest DROP NOT NULL;
                    END IF;
                END $$;
            """)

    def load(self, username):
        with self.connect() as db:
            return db.execute(
                "SELECT films, updated_at FROM letterboxd_profiles WHERE username = %s",
                (username_key(username),),
            ).fetchone()

    def save(self, username, profile, share_watchlist, diary=None, exported_at=None, expected_update=None):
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
        name = username_key(username)
        with self.connect() as db:
            if expected_update is None:
                result = db.execute("""
                    INSERT INTO letterboxd_profiles (username, films)
                    VALUES (%s, %s) ON CONFLICT DO NOTHING
                    RETURNING updated_at
                """, (name, Jsonb(films))).fetchone()
            else:
                result = db.execute("""
                    UPDATE letterboxd_profiles
                    SET previous_films = films, films = %s, updated_at = now()
                    WHERE username = %s AND updated_at = %s
                    RETURNING updated_at
                """, (Jsonb(films), name, expected_update)).fetchone()
        if not result:
            raise ValueError("The saved profile changed. Review the latest preview and try again.")
        return result[0]

    def undo_save(self, username, updated, created):
        with self.connect() as db:
            if created:
                return db.execute("""
                    DELETE FROM letterboxd_profiles
                    WHERE username = %s AND updated_at = %s AND previous_films IS NULL
                """, (username_key(username), updated)).rowcount == 1
            return db.execute("""
                UPDATE letterboxd_profiles
                SET films = previous_films, previous_films = NULL, updated_at = now()
                WHERE username = %s AND updated_at = %s AND previous_films IS NOT NULL
            """, (username_key(username), updated)).rowcount == 1
