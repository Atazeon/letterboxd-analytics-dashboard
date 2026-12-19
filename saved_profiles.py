import csv
import hashlib
import io
import re
import secrets
from zipfile import BadZipFile, ZipFile

import psycopg
from psycopg.types.json import Jsonb

from diary_data import MAX_BYTES


def username_key(username):
    if not re.fullmatch(r"[A-Za-z0-9_]{1,30}", username.strip()):
        raise ValueError("Enter a Letterboxd username.")
    return username.strip().lower()


def export_username(content):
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
    return username_key(rows[0].get("Username") or "")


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

    def load(self, username):
        with self.connect() as db:
            return db.execute(
                "SELECT films, updated_at FROM letterboxd_profiles WHERE username = %s",
                (username_key(username),),
            ).fetchone()

    def save(self, username, profile, share_watchlist, management_key=""):
        films = {
            group: [
                {"title": film["title"], "year": film["year"],
                 "rating": float(film["rating"]) if group == "rated" else None,
                 "date": ""}
                for film in entries
            ] if group != "watchlist" or share_watchlist else []
            for group, entries in profile.items()
        }
        with self.connect() as db:
            if management_key.strip():
                result = db.execute("""
                    UPDATE letterboxd_profiles SET films = %s, updated_at = now()
                    WHERE username = %s AND management_digest = %s
                    RETURNING username
                """, (Jsonb(films), username, key_digest(management_key))).fetchone()
                if result is None:
                    raise ValueError("That key does not match a saved profile for this username.")
                return None
            key = secrets.token_urlsafe(32)
            result = db.execute("""
                INSERT INTO letterboxd_profiles (username, management_digest, films)
                VALUES (%s, %s, %s) ON CONFLICT (username) DO NOTHING
                RETURNING username
            """, (username, key_digest(key), Jsonb(films))).fetchone()
            if result is None:
                raise ValueError("That username already has a saved profile. Enter its management key to update it.")
            return key

    def delete(self, username, key):
        with self.connect() as db:
            return db.execute("""
                DELETE FROM letterboxd_profiles WHERE username = %s AND management_digest = %s
                RETURNING username
            """, (username_key(username), key_digest(key))).fetchone() is not None
