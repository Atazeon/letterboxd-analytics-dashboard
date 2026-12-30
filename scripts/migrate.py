import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv


def migrate(db):
    with db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(4832027)")
        db.execute("CREATE TABLE IF NOT EXISTS analytics_migrations (version text PRIMARY KEY)")
        applied = {row[0] for row in db.execute("SELECT version FROM analytics_migrations")}
        for path in sorted((Path(__file__).resolve().parents[1] / "migrations").glob("*.sql")):
            if path.name not in applied:
                db.execute(path.read_text(encoding="utf-8"))
                db.execute("INSERT INTO analytics_migrations VALUES (%s)", (path.name,))


if __name__ == "__main__":
    load_dotenv()
    with psycopg.connect(os.environ["PROFILE_DATABASE_URL"]) as connection:
        migrate(connection)
