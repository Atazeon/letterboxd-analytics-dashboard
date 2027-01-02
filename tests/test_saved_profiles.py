import io
import unittest
from unittest.mock import MagicMock, patch
from zipfile import ZipFile

from dashboard_case import DashboardCase

from storage.saved_profiles import ProfileStore, export_identity


class SavedProfileTests(DashboardCase):
    def test_username_comes_from_profile_file(self):
        buffer = io.BytesIO()
        with ZipFile(buffer, "w") as archive:
            archive.writestr("diary.csv", "Name,Year,Rating,Watched Date\n")
            archive.writestr("profile.csv", "Username,Email\nExample_User,private@example.com\n")
        self.assertEqual(export_identity(buffer.getvalue()).username, "example_user")
        self.assertIn("could not be read", export_identity(b"not a zip").error)

    def test_nested_export_uses_only_the_diary_folder(self):
        from core.diary_data import read_export
        from core.export_profile import read_profile

        for folder in ("export/", "folder/export/", "export\\"):
            buffer = io.BytesIO()
            with ZipFile(buffer, "w") as archive:
                archive.writestr(folder + "Diary.CSV", "Name,Year,Rating,Watched Date\nArrival,2016,5,2026-01-01\n")
                archive.writestr(folder + "Profile.CSV", "Username,Location\nExample,Canada\n")
                archive.writestr(folder + "watchlist.csv", "Name,Year\nDune,1984\n")
                archive.writestr("profile.csv", "Username\nWrong\n")
                archive.writestr("__MACOSX/export/diary.csv", "ignored")
            content = buffer.getvalue()
            identity = export_identity(content)
            self.assertEqual((identity.username, identity.location), ("example", "Canada"))
            diary = read_export(content, "export.zip")
            profile = read_profile(content, "export.zip", diary)
            self.assertEqual(profile["watchlist"][0]["title"], "Dune")

    def test_profile_errors_are_specific(self):
        for files, error in [({}, "same folder"), ({"profile.csv": "a", "PROFILE.CSV": "b"}, "Multiple"),
                             ({"profile.csv": "x" * 65537}, "64 KB")]:
            buffer = io.BytesIO()
            with ZipFile(buffer, "w") as archive:
                archive.writestr("export/diary.csv", "Name,Year,Rating,Watched Date\n")
                archive.writestr("deleted/profile.csv", "Username\nWrong\n")
                for name, body in files.items():
                    archive.writestr("export/" + name, body)
            self.assertIn(error, export_identity(buffer.getvalue()).error)

    def test_save_preserves_only_watchlist_dates(self):
        store = ProfileStore("unused")
        connection = MagicMock()
        db = connection.__enter__.return_value
        db.execute.return_value.fetchone.return_value = (True,)
        film = {"title": "Arrival", "year": 2016, "rating": 5, "date": "2026-01-01"}
        with patch.object(store, "connect", return_value=connection):
            store.save("example", {"rated": [film], "watched": [film], "watchlist": [film]}, verified_email="me@example.org")
        username, films, email = db.execute.call_args.args[1]
        self.assertEqual(username, "example")
        self.assertEqual(films.obj["watchlist"][0]["title"], "Arrival")
        self.assertEqual(films.obj["watchlist"][0]["date"], "2026-01-01")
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
            store.save("example", {"rated": rated}, verified_email="me@example.org")
        films = db.execute.call_args.args[1][1].obj["rated"]
        self.assertEqual([film["title"] for film in films], ["Newer", "Older"])
        self.assertTrue(all(film["date"] == "" for film in films))

    def test_update_uses_verified_address_and_allows_undo(self):
        from datetime import datetime, timezone
        from pathlib import Path

        from streamlit.testing.v1 import AppTest
        from test_upload import HEADER

        upload = io.BytesIO()
        upload.name = "letterboxd.zip"
        with ZipFile(upload, "w") as archive:
            archive.writestr("export/diary.csv", HEADER + "Arrival,2016,5,2026-01-01\n")
            archive.writestr("export/profile.csv", "Username,Email Address\nExample,other@example.org\n")
        store = MagicMock()
        old = datetime(2025, 1, 1, tzinfo=timezone.utc)
        new = datetime(2026, 1, 1, tzinfo=timezone.utc)
        profile = {"watched": [], "rated": [], "watchlist": []}
        store.load.return_value = profile, old
        store.owner.return_value = "original@example.org"
        store.trusted.return_value = False
        auth = self.enterContext(patch("storage.email_verification.request_auth", side_effect=[
            {"success": True}, {"token": "test", "user": {"email": "original@example.org", "emailVerified": True}},
        ]))

        def save(*args, **kwargs):
            store.load.return_value = args[1], new
            return new

        store.save.side_effect = save
        self.enterContext(patch("streamlit.file_uploader", return_value=upload))
        self.enterContext(patch("ui.saved_profile_ui.profile_store", return_value=store))
        self.enterContext(patch.dict("os.environ", {"TMDB_API_KEY": ""}))
        app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "dashboard.py")).run()
        next(b for b in app.button if b.label == "Open diary").click().run()
        self.assertFalse(app.exception)
        self.assertFalse(any(t.type == "password" or "key" in t.label.lower() for t in app.text_input))
        self.assertNotIn("Email address", [t.label for t in app.text_input])
        next(b for b in app.button if b.label == "Save profile").click().run()
        self.assertFalse(app.exception)
        store.save.assert_not_called()
        self.assertEqual(auth.call_args.kwargs["email"], "original@example.org")
        next(t for t in app.text_input if t.label == "Verification code").set_value("123456")
        next(b for b in app.button if b.label == "Verify and save").click().run()
        self.assertFalse(app.exception)
        self.assertEqual(store.save.call_args.kwargs["verified_email"], "original@example.org")
        self.assertEqual(store.save.call_args.kwargs["expected_update"], old)
        self.assertTrue(any(s.value == "Saved example." for s in app.success))
        next(b for b in app.button if b.label == "Undo last update").click().run()
        store.undo_save.assert_called_once_with("example", new)
        self.assertFalse(app.exception)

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
        with patch("ui.saved_profile_ui.profile_store", return_value=store), patch.dict("os.environ", {"TMDB_API_KEY": ""}):
            app = AppTest.from_file(script).run()
            app.text_input[0].set_value("example")
            app.button[0].click().run()
            self.assertFalse(app.exception)
            metrics = {metric.label: metric.value for metric in app.metric}
            self.assertEqual(metrics["Total viewings"], "1")
            self.assertNotIn("Watched films", metrics)
            self.assertTrue(any("0 on watchlist" in c.value for c in app.caption))
            self.assertFalse(any("0 rated" in c.value for c in app.caption))
            self.assertTrue(any("0 films · 0 rated" in h.value for h in app.sidebar.get("html")))
            self.assertTrue(any(caption.value.startswith("Last updated ") for caption in app.caption))
            store.load.assert_called_once_with("example", get=unittest.mock.ANY)
            store.owner.assert_not_called()
            app.button(key="nav_auto_awesome").click().run()
            self.assertTrue(any(button.label == "Find recommendations" for button in app.button))

    def test_returning_viewer_can_forget_without_owner_access(self):
        from datetime import datetime, timezone

        from streamlit.testing.v1 import AppTest

        store = MagicMock()
        store.load.return_value = ({"rated": [], "watched": [], "watchlist": []}, datetime.now(timezone.utc))
        with patch("ui.saved_profile_ui.profile_store", return_value=store), patch(
            "ui.saved_profile_ui.profile_memory", return_value={"username": "Alex"}
        ) as memory:
            app = AppTest.from_file("../dashboard.py").run()
            self.assertFalse(app.exception)
            self.assertEqual(app.session_state["diary_source"], ("saved", "alex"))
            self.assertNotIn("browser_alex", app.session_state)
            app.session_state["browser_sam"] = "old credential"
            next(b for b in app.button if b.label == "Forget this device").click().run()
            self.assertFalse(app.exception)
            self.assertNotIn("diary_source", app.session_state)
            self.assertNotIn("browser_sam", app.session_state)
            self.assertEqual(memory.call_args.kwargs["data"]["action"], "forget")
            app.run()
            self.assertNotIn("diary_source", app.session_state)
            store.load.assert_called_once()

    def test_unavailable_remembered_profile_returns_to_opening_screen(self):
        import psycopg
        from streamlit.testing.v1 import AppTest

        store = MagicMock()
        store.load.side_effect = [None, psycopg.Error("private details")]
        with patch("ui.saved_profile_ui.profile_store", return_value=store), patch(
            "ui.saved_profile_ui.profile_memory", return_value={"username": "alex"}
        ) as memory:
            for _ in range(2):
                app = AppTest.from_file("../dashboard.py").run()
                self.assertFalse(app.exception)
                self.assertNotIn("diary_source", app.session_state)
                self.assertTrue(any(h.value == "Open your diary" for h in app.subheader))
                self.assertEqual(memory.call_args.kwargs["data"]["action"], "clear")
