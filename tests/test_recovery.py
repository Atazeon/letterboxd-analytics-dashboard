import os
import unittest
from uuid import uuid4

from saved_profiles import ProfileStore


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "Needs a test Postgres database")
class ProfileUpdateTests(unittest.TestCase):
    def setUp(self):
        self.store = ProfileStore(os.environ["TEST_DATABASE_URL"])
        self.store.initialize()
        self.email = uuid4().hex + "@example.org"
        self.name = uuid4().hex[:24]

    def tearDown(self):
        with self.store.connect() as db:
            db.execute("DELETE FROM letterboxd_profiles WHERE username = %s", (self.name,))

    def test_update_and_undo_are_versioned(self):
        first = self.store.save(self.name, {"watched": []}, True, verified_email=self.email)
        original, _ = self.store.load(self.name)
        changed = {"watched": [{"title": "Arrival", "year": 2016}]}
        updated = self.store.save(self.name.upper(), changed, True, verified_email=self.email, expected_update=first)
        self.assertNotEqual(self.store.load(self.name)[0], original)
        with self.assertRaises(ValueError):
            self.store.save(self.name, {}, True, verified_email=self.email, expected_update=first)
        self.assertFalse(self.store.undo_save(self.name, first))
        self.assertTrue(self.store.undo_save(self.name, updated))
        self.assertEqual(self.store.load(self.name)[0], original)
        self.assertFalse(self.store.undo_save(self.name, updated))

    def test_legacy_schema_and_undo_creation(self):
        with self.store.connect() as db:
            db.execute("ALTER TABLE letterboxd_profiles ADD COLUMN IF NOT EXISTS management_digest TEXT NOT NULL DEFAULT 'legacy'")
            db.execute("ALTER TABLE letterboxd_profiles ALTER COLUMN management_digest DROP DEFAULT")
            db.execute("""
                INSERT INTO letterboxd_profiles (username, management_digest, films)
                VALUES (%s, 'legacy', '{"watched": []}')
            """, (self.name,))
        self.store.initialize()
        old, version = self.store.load(self.name)
        self.assertEqual(old, {"watched": []})
        updated = self.store.save(self.name, {}, True, verified_email=self.email, expected_update=version)
        self.assertTrue(self.store.undo_save(self.name, updated))
        self.assertEqual(self.store.load(self.name)[0], old)

    def test_verified_address_and_device(self):
        created = self.store.save(self.name, {}, True, verified_email=self.email, remember_token="token")
        self.assertEqual(self.store.owner(self.name), self.email)
        self.assertNotIn(self.email, str(self.store.load(self.name)))
        self.assertTrue(self.store.trusted(self.name, "token"))
        self.assertFalse(self.store.trusted(self.name, "other"))
        with self.assertRaises(ValueError):
            self.store.save(self.name, {}, True, verified_email="other@example.org", expected_update=created)
        with self.assertRaises(ValueError):
            self.store.manage(self.name, created, "other@example.org")
        self.store.manage(self.name, created, self.email, "new@example.org")
        self.assertFalse(self.store.trusted(self.name, "token"))
        self.assertEqual(self.store.owner(self.name), "new@example.org")
        self.store.manage(self.name, self.store.load(self.name)[1], "new@example.org")
        self.assertIsNone(self.store.load(self.name))

    def test_cooldown(self):
        self.store.reserve_email(self.email)
        with self.assertRaises(ValueError):
            self.store.reserve_email(self.email)

    def test_verified_matches_are_scoped_and_versioned(self):
        profile = {"watched": [{"title": "Arrival", "year": 2016}]}
        version = self.store.save(self.name, profile, True, verified_email=self.email)
        matches = {"arrival:2016": 329865}
        with self.assertRaises(ValueError):
            self.store.save_matches(self.name, version, "other@example.org", matches)
        self.store.save_matches(self.name, version, self.email, matches)
        loaded, updated = self.store.load(self.name)
        self.assertEqual(loaded["watched"][0]["tmdb_id"], 329865)
        with self.assertRaises(ValueError):
            self.store.save_matches(self.name, version, self.email, {})
        self.store.save_matches(self.name, updated, self.email, {})
        self.assertNotIn("tmdb_id", self.store.load(self.name)[0]["watched"][0])

    def test_cache_survives_restart_and_expires(self):
        from metadata_cache import MovieCache
        cache = MovieCache(self.store.connect)
        cache.queue(1, b"film")
        cache.queue(2, b"x" * 16385)
        cache.flush()
        restarted = MovieCache(self.store.connect)
        self.assertEqual(restarted.take(1), b"film")
        self.assertIsNone(restarted.take(2))
        with self.store.connect() as db:
            db.execute("UPDATE tmdb_movies SET fetched = now() - interval '8 days' WHERE id = 1")
        self.assertIsNone(MovieCache(self.store.connect).take(1))
