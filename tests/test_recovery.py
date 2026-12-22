import os
import unittest
from uuid import uuid4

from saved_profiles import ProfileStore


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "Needs a test Postgres database")
class ProfileUpdateTests(unittest.TestCase):
    def setUp(self):
        self.store = ProfileStore(os.environ["TEST_DATABASE_URL"])
        self.store.initialize()
        self.name = uuid4().hex[:24]

    def tearDown(self):
        with self.store.connect() as db:
            db.execute("DELETE FROM letterboxd_profiles WHERE username = %s", (self.name,))

    def test_update_and_undo_are_versioned(self):
        first = self.store.save(self.name, {"watched": []}, True)
        original, _ = self.store.load(self.name)
        changed = {"watched": [{"title": "Arrival", "year": 2016}]}
        updated = self.store.save(self.name.upper(), changed, True, expected_update=first)
        self.assertNotEqual(self.store.load(self.name)[0], original)
        with self.assertRaises(ValueError):
            self.store.save(self.name, {}, True, expected_update=first)
        self.assertFalse(self.store.undo_save(self.name, first, True))
        self.assertTrue(self.store.undo_save(self.name, updated, False))
        self.assertEqual(self.store.load(self.name)[0], original)
        self.assertFalse(self.store.undo_save(self.name, updated, False))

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
        updated = self.store.save(self.name, {}, True, expected_update=version)
        self.assertTrue(self.store.undo_save(self.name, updated, False))
        self.assertEqual(self.store.load(self.name)[0], old)

    def test_undo_creation(self):
        created = self.store.save(self.name, {}, True)
        with self.assertRaises(ValueError):
            self.store.save(self.name, {}, True)
        self.assertTrue(self.store.undo_save(self.name, created, True))
        self.assertIsNone(self.store.load(self.name))
