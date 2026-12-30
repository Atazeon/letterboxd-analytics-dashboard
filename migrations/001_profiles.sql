CREATE TABLE IF NOT EXISTS letterboxd_profiles (
    username TEXT PRIMARY KEY,
    films JSONB NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE letterboxd_profiles ADD COLUMN IF NOT EXISTS previous_films JSONB;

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

ALTER TABLE letterboxd_profiles ADD COLUMN IF NOT EXISTS owner_email TEXT;

ALTER TABLE letterboxd_profiles ADD COLUMN IF NOT EXISTS results JSONB;

CREATE TABLE IF NOT EXISTS profile_devices (
    username TEXT REFERENCES letterboxd_profiles(username) ON DELETE CASCADE,
    digest TEXT NOT NULL, expires TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (username, digest)
);

CREATE TABLE IF NOT EXISTS profile_mail_limits (
    recipient TEXT NOT NULL, sent_at TIMESTAMPTZ NOT NULL
);

ALTER TABLE profile_mail_limits DROP CONSTRAINT IF EXISTS profile_mail_limits_pkey;

CREATE TABLE IF NOT EXISTS tmdb_movies (
    id bigint PRIMARY KEY, payload bytea NOT NULL,
    fetched timestamptz NOT NULL DEFAULT now()
);
