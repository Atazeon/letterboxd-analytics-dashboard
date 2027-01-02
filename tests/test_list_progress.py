from io import BytesIO
from unittest.mock import patch
from zipfile import ZipFile

from dashboard_case import DashboardCase
from streamlit.testing.v1 import AppTest

from core.list_progress import list_progress, read_list

LIST = b"""\xef\xbb\xbfLetterboxd list export v7
Date,Name,Tags,URL,Description
2026-01-01,"Best, ever",,https://boxd.it/abc12,"Long
description"

Position,Name,Year,URL,Description
1,Dune,1984,,
2,Dune,2021,,
3,Arrival,2016,,
4,Arrival,2016,,
"""
PROFILE = {"watched": [{"title": "Arrival", "year": 2016}],
           "rated": [{"title": "Dune", "year": 1984, "rating": 4.5}], "watchlist": []}


def render():
    from test_list_progress import PROFILE

    from ui.list_progress import render_list_progress
    render_list_progress(PROFILE, "user", "key")


class ListProgressTests(DashboardCase):
    def test_remakes_duplicates_and_full_history(self):
        name, url, films = read_list(LIST)
        self.assertEqual((name, url), ("Best, ever", "https://boxd.it/abc12"))
        remaining, rows = list_progress(films, PROFILE)
        self.assertEqual([f["year"] for f in remaining], [2021])
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["Rating"], "4.5 ★")
        self.assertEqual(rows[2]["Status"], "Watched")

    def test_empty_invalid_and_untrusted_links(self):
        for data in (b"", b"Name,Year\n", b"Name,Year\nInvalid,?\n", b"\xff"):
            with self.assertRaises(ValueError):
                read_list(data)
        self.assertFalse(read_list(LIST.replace(b"boxd.it", b"boxd.it.example.org"))[1])

    def test_list_from_current_export_clears_when_switching_profiles(self):
        from test_library import library_export
        data = library_export()
        with ZipFile(data, "a") as archive:
            archive.writestr("lists/test.csv", LIST)
        with patch.dict("os.environ", {"TMDB_API_KEY": "", "PROFILE_DATABASE_URL": ""}):
            app = AppTest.from_file("../dashboard.py", default_timeout=15).run()
            app.file_uploader[0].upload("export.zip", data.getvalue(), "application/zip")
            next(b for b in app.button if b.label == "Open diary").click().run()
            app.button(key="nav_checklist").click().run()
            self.assertFalse(app.exception)
            self.assertEqual(len(app.dataframe[0].value), 3)
            app.file_uploader(key="list_upload").upload("other.csv", b"Name,Year\nSample A,2000\n", "text/csv").run()
            self.assertTrue(app.success)
            next(b for b in app.button if b.label.startswith("Try Atazeon")).click().run()
            app.button(key="nav_checklist").click().run()
            self.assertFalse(app.exception)
            self.assertFalse(app.dataframe)
            self.assertNotIn("list_source", app.session_state)

    def test_multiple_lists_and_completed_list(self):
        data = BytesIO()
        with ZipFile(data, "w") as archive:
            archive.writestr("export/lists/b.csv", LIST)
            archive.writestr("export/lists/a.csv", "Name,Year\nArrival,2016\n")
            archive.writestr("export/deleted/lists/c.csv", LIST)
        with patch("ui.list_progress.rank_watchlist", return_value=[]) as rank:
            app = AppTest.from_function(render).run()
            app.file_uploader[0].upload("export.zip", data.getvalue(), "application/zip").run()
            self.assertFalse(app.exception)
            self.assertEqual(app.selectbox[0].options, ["a", "b"])
            self.assertTrue(app.success)
            rank.assert_not_called()

    def test_uploaded_list_ranking_uses_only_remaining_films(self):
        row = {"Film": "Dune (2021)", "Predicted rating": 4, "Estimated range": "", "id": 1, "poster": "/dune.jpg"}
        with patch("ui.list_progress.rank_watchlist", return_value=[row]) as rank, \
                patch("ui.list_progress.prediction_history", return_value={1: "test"}):
            app = AppTest.from_function(render).run()
            app.file_uploader[0].upload("list.csv", LIST, "text/csv").run()
            self.assertFalse(app.exception)
            self.assertEqual(app.get("progress")[0].value, 66)
            self.assertEqual(app.get("link_button")[0].url, "https://boxd.it/abc12")
            app.toggle[0].set_value(True).run()
            self.assertFalse(app.exception)
            self.assertEqual([f["year"] for f in rank.call_args.args[0]], [2021])
            self.assertEqual(app.dataframe[0].value.iloc[0]["Rating"], "Predicted 4.0 ★")
            app.selectbox[0].select("Watched").run()
            self.assertEqual(len(app.dataframe[0].value), 2)
            self.assertEqual(rank.call_count, 2)

    def test_compare_csv_with_remakes_and_duplicates(self):
        self.enterContext(patch("ui.list_progress.rank_watchlist", return_value=[]))
        app = AppTest.from_function(render).run()
        app.file_uploader[0].upload("first.csv", LIST, "text/csv").run()
        app.file_uploader[1].upload("other.csv", b"Name,Year\nDune,2021\nDune,2021\nOther,1999\n", "text/csv").run()
        self.assertFalse(app.exception)
        self.assertEqual(app.get("progress")[0].value, 66)
        self.assertEqual(app.dataframe[0].value["Lists"].tolist(), [2, 1, 1, 1])
        app.selectbox[0].select("On every list").run()
        self.assertEqual(app.dataframe[0].value["Film"].tolist(), ["Dune (2021)"])
