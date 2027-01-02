from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from dashboard_case import DashboardCase
from streamlit.testing.v1 import AppTest
from test_upload import HEADER, Upload

from core.diary_data import film_library, read_export
from core.export_profile import read_profile


def library_export(diary=""):
    upload = Upload((HEADER + diary).encode())
    with ZipFile(upload, "a") as archive:
        archive.writestr("watched.csv", "Name,Year\nSample A,2000\nSample B,2001\n")
        archive.writestr("ratings.csv", "Name,Year,Rating\nSample A,2000,3\nSample C,2002,5\n")
        archive.writestr("watchlist.csv", "Name,Year\nSample D,2003\n")
    return upload


class LibraryTests(DashboardCase):
    def test_diary_refreshes_only_when_film_details_change(self):
        from ui.library import load_details

        diary = read_export(library_export("Sample A,2000,4,2025-01-01\n").getvalue(), "export.zip")
        state = {"films": diary, "diary": diary, "movies": {}, "error": "", "ready": set()}
        load_details(state, {}, "key", ["Year"])
        entries = state["entries"]
        load_details(state, {}, "key", ["Name"])
        self.assertIs(state["entries"], entries)
        with patch("core.movie_metadata.fetch_movie_metadata", return_value={"Runtime": 90}):
            load_details(state, {}, "key", ["Runtime"])
        self.assertEqual(state["entries"].Runtime.tolist(), [90])

    def test_current_rating_replaces_history_without_losing_rewatches(self):
        content = library_export("Sample A,2000,5,2020-02-01\nSample A,2000,4,2021-02-01\n").getvalue()
        diary = read_export(content, "sample.zip")
        profile = read_profile(content, "sample.zip", diary)
        films = film_library(diary, profile).set_index("Name")
        self.assertEqual(films["Views"].to_dict(), {"Sample A": 2, "Sample B": 1, "Sample C": 1})
        self.assertEqual(films["Rating"].dropna().to_dict(), {"Sample A": 3, "Sample C": 5})
        self.assertEqual(diary["Rating"].tolist(), [4, 5])

    def test_empty_diary_uses_full_profile_without_inventing_dates(self):
        details = {"Directors": '{"11":"Alice","22":"Bob"}' , "Runtime": 100, "Genres": "Drama", "TMDB_Rating": 7.5}
        with patch("streamlit.file_uploader", return_value=library_export()), \
                patch("core.movie_metadata.fetch_movie_metadata", return_value=details) as fetch, \
                patch("ui.recommendation_ui.tmdb_get", return_value={}), \
                patch.dict("os.environ", {"TMDB_API_KEY": "test-key"}):
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "dashboard.py")).run()
            app.button[0].click().run()
            self.assertFalse(app.exception)
            self.assertEqual(fetch.call_count, 3)
            self.assertEqual([metric.value for metric in app.metric], ["3", "4.00 / 5", "1", "5.0", "3"])
            labels = {e.value for e in app.subheader}
            self.assertIn("**Most watched genres**", [e.value for e in app.markdown])
            self.assertNotIn("Viewing calendar", labels)
            self.assertNotIn("All diary entries", labels)
            self.assertTrue(any("Sample C (2002)" in block.value for block in app.get("html")))
            app.button(key="nav_emoji_events").click().run()
            self.assertTrue(any("Directors discovered" in block.value and "2 of 25" in block.value for block in app.get("html")))
            self.assertTrue(any("5.0 of 50" in block.value and "10%" in block.value for block in app.get("html")))
