import os
import unittest
from uuid import uuid4

from saved_profiles import ProfileStore


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "Needs a test Postgres database")
class RecoveryTests(unittest.TestCase):
    def test_restore_previous_version_once(self):
        store = ProfileStore(os.environ["TEST_DATABASE_URL"])
        store.initialize()
        name = uuid4().hex[:24]
        key = store.save(name, {"watched": []}, True, diary=[])
        self.addCleanup(store.delete, name, key)
        original, first_update = store.load(name)
        for _ in range(2):
            store.save(name, {"watched": [{"title": "Arrival", "year": 2016}]}, True)
        current, updated = store.load(name)
        self.assertNotEqual(original, current)
        self.assertFalse(store.restore(name, "wrong key", updated))
        self.assertFalse(store.restore(name, key, first_update))
        self.assertTrue(store.restore(name, key, updated))
        restored, updated = store.load(name)
        self.assertEqual(original, restored)
        self.assertFalse(store.restore(name, key, updated))
