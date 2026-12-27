from datetime import datetime, timezone
from threading import Lock

import psycopg


class MovieCache:
    """Keep public TMDB responses across restarts. Never store searches or profile data."""

    def __init__(self, connect):
        self.connect = connect
        self.lock = Lock()
        self.pending = {}
        with connect() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS tmdb_movies (
                    id bigint PRIMARY KEY, payload bytea NOT NULL,
                    fetched timestamptz NOT NULL DEFAULT now()
                )
            """)
            db.execute("DELETE FROM tmdb_movies WHERE fetched <= now() - interval '7 days'")
            rows = db.execute("""
                SELECT id, payload, fetched + interval '7 days' FROM tmdb_movies
                WHERE fetched > now() - interval '7 days'
                ORDER BY fetched DESC LIMIT 2048
            """)
            self.warm = {key: (payload, expiry) for key, payload, expiry in rows}

    def take(self, movie_id):
        with self.lock:
            item = self.warm.get(movie_id)
            if item and item[1] > datetime.now(timezone.utc):
                return item[0]

    def queue(self, movie_id, payload):
        if len(payload) <= 16384:
            with self.lock:
                self.pending[movie_id] = payload
                full = len(self.pending) >= 128
            if full:
                self.flush()

    def flush(self):
        with self.lock:
            if not self.pending:
                return
            items, self.pending = self.pending, {}
        try:
            with self.connect() as db:
                db.execute("SELECT pg_advisory_xact_lock(4832026)")
                with db.cursor() as cursor:
                    cursor.executemany("""
                        INSERT INTO tmdb_movies (id, payload) VALUES (%s, %s)
                        ON CONFLICT (id) DO UPDATE SET payload = excluded.payload, fetched = now()
                    """, items.items())
                db.execute("""
                    DELETE FROM tmdb_movies WHERE fetched <= now() - interval '7 days'
                    OR id IN (SELECT id FROM tmdb_movies ORDER BY fetched DESC, id OFFSET 2048)
                """)
        except psycopg.Error:
            pass
