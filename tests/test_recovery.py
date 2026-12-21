import os
import unittest
from uuid import uuid4

from saved_profiles import ProfileStore


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "Needs a test Postgres database")
class RecoveryTests(unittest.TestCase):
    def test_regenerate_key_preserves_profile_and_backup(self):
        store = ProfileStore(os.environ["TEST_DATABASE_URL"])
        store.initialize()
        name = uuid4().hex[:24]
        original_key = store.save(name, {"watched": []}, True, recovery_code="backup")
        self.addCleanup(store.delete, name, original_key)
        original, first_update = store.load(name)
        store.save(name, {"watched": [{"title": "Arrival", "year": 2016}]}, True, management_key=original_key)
        current, updated = store.load(name)
        self.assertIsNone(store.regenerate_key(name, first_update, "backup"))
        with self.assertRaises(ValueError):
            store.save(name, {}, True)
        self.assertIsNone(store.regenerate_key(name, updated, "wrong"))
        replacement, recovery = store.regenerate_key(name.upper(), updated, "backup")
        self.assertIsNone(store.regenerate_key(name, updated, "backup"))
        self.assertIsNone(store.regenerate_key(name, updated, original_key))
        self.assertFalse(store.delete(name, recovery))
        self.assertTrue(replacement)
        self.addCleanup(store.delete, name, replacement)
        self.assertEqual(store.load(name), (current, updated))
        self.assertFalse(store.delete(name, original_key))
        self.assertFalse(store.restore(name, original_key, updated))
        self.assertTrue(store.restore(name, replacement, updated))
        self.assertEqual(store.load(name)[0], original)
        self.assertTrue(store.delete(name, replacement))

    def test_restore_previous_version_once(self):
        store = ProfileStore(os.environ["TEST_DATABASE_URL"])
        store.initialize()
        name = uuid4().hex[:24]
        key = store.save(name, {"watched": []}, True, diary=[])
        self.addCleanup(store.delete, name, key)
        original, first_update = store.load(name)
        for _ in range(2):
            store.save(name, {"watched": [{"title": "Arrival", "year": 2016}]}, True, management_key=key)
        current, updated = store.load(name)
        self.assertNotEqual(original, current)
        self.assertFalse(store.restore(name, "wrong key", updated))
        self.assertFalse(store.restore(name, key, first_update))
        self.assertTrue(store.restore(name, key, updated))
        restored, updated = store.load(name)
        self.assertEqual(original, restored)
        self.assertFalse(store.restore(name, key, updated))
