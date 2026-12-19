import io
import unittest
from unittest.mock import MagicMock, patch
from zipfile import ZipFile

from saved_profiles import ProfileStore, export_username, key_digest


class SavedProfileTests(unittest.TestCase):
    def test_username_comes_from_profile_file(self):
        buffer = io.BytesIO()
        with ZipFile(buffer, "w") as archive:
            archive.writestr("profile.csv", "Username,Email\nExample_User,private@example.com\n")
        self.assertEqual(export_username(buffer.getvalue()), "example_user")
        with self.assertRaises(ValueError):
            export_username(b"not a zip")

    def test_save_stores_digest_and_omits_private_watchlist_and_dates(self):
        store = ProfileStore("unused")
        connection = MagicMock()
        db = connection.__enter__.return_value
        db.execute.return_value.fetchone.return_value = ("example",)
        film = {"title": "Arrival", "year": 2016, "rating": 5, "date": "2026-01-01"}
        with patch.object(store, "connect", return_value=connection):
            key = store.save("example", {"rated": [film], "watched": [film], "watchlist": [film]}, False)
        username, digest, films = db.execute.call_args.args[1]
        self.assertEqual(username, "example")
        self.assertEqual(digest, key_digest(key))
        self.assertNotEqual(digest, key)
        self.assertEqual(films.obj["watchlist"], [])
        self.assertEqual(films.obj["watched"][0]["date"], "")
        self.assertEqual(films.obj["rated"][0]["rating"], 5)

    def test_duplicate_and_wrong_key_leave_existing_profile_intact(self):
        store = ProfileStore("unused")
        connection = MagicMock()
        db = connection.__enter__.return_value
        db.execute.return_value.fetchone.return_value = None
        with patch.object(store, "connect", return_value=connection):
            with self.assertRaisesRegex(ValueError, "already has"):
                store.save("example", {}, False)
            with self.assertRaisesRegex(ValueError, "does not match"):
                store.save("example", {}, False, "wrong-key")
            self.assertFalse(store.delete("example", "wrong-key"))
