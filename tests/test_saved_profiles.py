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
        db.execute.return_value.fetchone.return_value = (True,)
        film = {"title": "Arrival", "year": 2016, "rating": 5, "date": "2026-01-01"}
        with patch.object(store, "connect", return_value=connection):
            key = store.save("example", {"rated": [film], "watched": [film], "watchlist": [film]}, False)
        username, digest, films, _, _, comparison = db.execute.call_args.args[1]
        self.assertEqual(username, "example")
        self.assertEqual(digest, key_digest(key))
        self.assertNotEqual(digest, key)
        self.assertEqual(comparison, digest)
        self.assertEqual(films.obj["watchlist"], [])
        self.assertEqual(films.obj["watched"][0]["date"], "")
        self.assertEqual(films.obj["rated"][0]["rating"], 5)

    def test_rating_order_survives_removing_dates(self):
        store = ProfileStore("unused")
        connection = MagicMock()
        db = connection.__enter__.return_value
        db.execute.return_value.fetchone.return_value = (True,)
        rated = [
            {"title": "Older", "year": 2000, "rating": 5, "date": "2020-01-01"},
            {"title": "Newer", "year": 2001, "rating": 5, "date": "2026-01-01"},
        ]
        with patch.object(store, "connect", return_value=connection):
            store.save("example", {"rated": rated}, False)
        films = db.execute.call_args.args[1][2].obj["rated"]
        self.assertEqual([film["title"] for film in films], ["Newer", "Older"])
        self.assertTrue(all(film["date"] == "" for film in films))

    def test_replacing_profile_does_not_issue_a_new_deletion_key(self):
        store = ProfileStore("unused")
        connection = MagicMock()
        db = connection.__enter__.return_value
        db.execute.return_value.fetchone.return_value = (False,)
        with patch.object(store, "connect", return_value=connection):
            self.assertIsNone(store.save("EXAMPLE", {}, False))
            statement, params = db.execute.call_args.args
            self.assertEqual(params[0], "example")
            self.assertIn("ON CONFLICT (username) DO UPDATE", statement)
            self.assertNotIn("management_digest =", statement.split("WHERE")[0])
            db.execute.return_value.fetchone.return_value = None
            self.assertFalse(store.delete("example", "wrong-key"))


    def test_saved_diary_and_recommendations_share_the_page(self):
        from datetime import datetime, timezone
        from pathlib import Path
        from streamlit.testing.v1 import AppTest

        store = MagicMock()
        store.load.return_value = ({
            "rated": [], "watched": [], "watchlist": [],
            "diary": [{"Name": "Arrival", "Year": 2016, "Rating": 5, "Watched Date": "2026-01-01"}],
        }, datetime.now(timezone.utc))
        script = str(Path(__file__).resolve().parents[1] / "dashboard.py")
        with patch("saved_profile_ui.profile_store", return_value=store), patch.dict("os.environ", {"TMDB_API_KEY": ""}), patch("dotenv.load_dotenv"):
            app = AppTest.from_file(script).run()
            app.text_input[0].set_value("example")
            app.button[0].click().run()
            self.assertFalse(app.exception)
            metrics = {metric.label: metric.value for metric in app.metric}
            self.assertEqual(metrics["Diary entries"], "1")
            self.assertEqual(metrics["Watched films"], "0")
            self.assertEqual(metrics["Rated films"], "0")
            self.assertEqual(metrics["Watchlist films"], "0")
            self.assertTrue(any(caption.value.startswith("Last updated ") for caption in app.caption))
            store.load.assert_called_once_with("example")
            app.session_state["dashboard_tabs"] = "Discover"
            app.run()
            self.assertTrue(any(button.label == "Find recommendations" for button in app.button))
