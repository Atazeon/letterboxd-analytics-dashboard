from datetime import date

import pandas as pd
from dashboard_case import DashboardCase

from core.diary_data import normalize_diary
from ui.film_wrapped import wrapped_summary


class WrappedTests(DashboardCase):
    def test_boundaries_rewatches_and_latest_rating(self):
        diary = normalize_diary(pd.DataFrame([
            ["A Film", 2000, 5, "2024-12-31", 120],
            ["A Film", 2000, 5, "2025-01-01", 120],
            ["A-Film", 2000, 3, "2025-12-31", 120],
            ["B Film", 2010, 4.5, "2025-06-01", None],
            ["Undated", 2020, 5, None, 90],
        ], columns=["Name", "Year", "Rating", "Watched Date", "Runtime"]))
        result = wrapped_summary(diary, date(2025, 1, 1), date(2025, 12, 31))
        self.assertEqual((result["unique"], result["viewings"], result["minutes"], result["known_runtimes"]),
                         (2, 3, 240, 2))
        films = result["films"].set_index("Name")
        self.assertEqual(films.loc["A-Film", "Rating"], 3)
        self.assertEqual(films.loc["A-Film", "Views"], 2)
        self.assertEqual(films.loc["B Film", "Rating"], 4.5)
        empty = wrapped_summary(diary, date(2023, 1, 1), date(2023, 12, 31))
        self.assertEqual(empty["viewings"], 0)
        self.assertTrue(pd.isna(empty["minutes"]))

    def test_wrapped_opens_in_overview(self):
        from unittest.mock import patch

        from streamlit.testing.v1 import AppTest
        self.enterContext(patch.dict("os.environ", {"TMDB_API_KEY": "test"}))
        app = AppTest.from_file("../dashboard.py").run()
        next(button for button in app.button if button.label == "Try Atazeon’s example").click().run()
        self.assertEqual([h.value.split(" (")[0] for h in app.subheader if not h.value.startswith("On this day")], [
            "Watching habits", "Film Wrapped", "Five-star favorites", "Most watched",
            "Hidden gems",
        ])
        blocks = [block.value for block in app.get("html")]
        positions = [next(i for i, block in enumerate(blocks) if key in block)
                     for key in ("top-weekday", "viewing-calendar", "poster-grid")]
        self.assertEqual(positions, sorted(positions))
        app.button(key="nav_emoji_events").click().run()
        for expected in ("movie-records", "New production countries", "Directors discovered", "annual-goals", "to go"):
            self.assertTrue(any(expected in block.value for block in app.get("html")))
        app.button(key="nav_dashboard").click().run()
        for mode in ("Full year", "Custom dates", "Year to date"):
            next(c for c in app.get("button_group") if c.key.startswith("wrapped_period_")).set_value(mode).run()
            self.assertFalse(app.exception)
            if mode != "Year to date":
                self.assertTrue(any("wrapped-banner" in item.value and "Unique films" in item.value for item in app.get("html")))
