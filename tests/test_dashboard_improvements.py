import unittest
from types import SimpleNamespace

import pandas as pd
from streamlit.testing.v1 import AppTest

from ui.diary_insights import movie_records
from ui.evolution import rating_domain, consistent_genres, films_by_genre, genre_ratings
from ui.recommendation_ui import closest_agreement


class DashboardImprovements(unittest.TestCase):
    def test_rating_timeline_zooms_without_clipping_outliers_or_flat_series(self):
        self.assertEqual(rating_domain(pd.Series([5, 3.47, 3.84, 3.78])), [3.25, 5])
        self.assertEqual(rating_domain(pd.Series([3.74, 3.76])), [3.5, 4])
        self.assertEqual(rating_domain(pd.Series([5])), [4.5, 5])
        self.assertEqual(rating_domain(pd.Series([.5, 5])), [.25, 5])

    def test_record_changes_ignore_ties_and_undated_films(self):
        diary = pd.DataFrame({
            "Watched Date": pd.to_datetime(["2025-01-02", "2025-01-01", "2025-01-02", None]),
            "Year": [1999, 2000, 2000, 1880], "Runtime": [90, 90, 80, 150], "Name": list("ABCD"),
        })
        records = movie_records(diary.iloc[:3], diary)
        self.assertEqual([row[3] for row in records], [
            "First logged Jan 01, 2025", "First logged Jan 02, 2025 · 1 year older than the previous record (2000)",
            "Previous best · 1 viewing", "",
        ])
        self.assertEqual(movie_records(diary, diary)[0][3], "")

    def test_streak_compares_completed_runs(self):
        diary = pd.DataFrame({
            "Watched Date": pd.to_datetime(["2025-01-01", "2025-01-02", "2025-01-05", "2025-01-06",
                                            "2025-01-07", "2025-01-08"]),
            "Name": list("ABCDEF"), "Runtime": [90, 95, 110, 90, 95, 110], "Year": 2000,
        })
        records = movie_records(diary, diary)
        self.assertIn("15 min longer", records[0][3])
        self.assertEqual(records[-1][3], "2 days longer than your previous best of 2")

    def test_consistency_counts_distinct_films(self):
        diary = pd.DataFrame({
            "Watched Date": pd.date_range("2025-01-01", periods=6), "Name": list("ABCDEA"),
            "Year": 2000, "Rating": [1, 4, 4, 4, 5, 4], "Genres": "Drama",
        })
        self.assertEqual(consistent_genres(diary).loc["Drama", "close"], .8)
        diary["Genres"] = float("nan")
        self.assertTrue(consistent_genres(diary).empty)
        self.assertTrue(genre_ratings(films_by_genre(diary)).empty)

    def test_agreement_requires_all_predictions_and_prefers_higher_ties(self):
        def pick(title, scores):
            return {"title": title, "predictions": {i: SimpleNamespace(stars=s) for i, s in enumerate(scores)}}

        picks = [pick("Missing", [5]), pick("Low", [3, 3]), pick("High", [4, 4]), pick("Split", [4, 5])]
        self.assertEqual(closest_agreement(picks, [0, 1]), (0, -4, "High"))

    def test_reset_preserves_streaming(self):
        def filters():
            from ui.pick_filters import pick_filters
            pick_filters("test", has_watchlist=True)

        app = AppTest.from_function(filters)
        app.session_state["preferred_streaming"] = {"country": "US"}
        app.run(timeout=15)
        app.selectbox[0].select("Adventurous")
        app.checkbox[0].check().run()
        next(b for b in app.button if b.label == "Reset filters").click().run()
        self.assertFalse(app.exception)
        self.assertEqual(app.selectbox[0].value, "Balanced")
        self.assertFalse(app.checkbox[0].value)
        self.assertEqual(app.session_state["preferred_streaming"], {"country": "US"})

    def test_shortlist_removal(self):
        def picks():
            import streamlit as st
            from ui.recommendation_ui import shortlist_controls
            shortlist_controls(st.session_state.setdefault("picks", {1: {"id": 1, "title": "Film"}}), "Show ratings")

        app = AppTest.from_function(picks).run(timeout=15)
        app.button(key="remove_short_1").click().run()
        self.assertFalse(app.exception)
        self.assertEqual(app.session_state["picks"], {})

    def test_restore_one_hidden_film(self):
        def hidden():
            import streamlit as st
            from ui.recommendation_ui import hidden_films
            choices = {
                mid: {"title": str(mid), "reason": "Seen it"} for mid in [1, 2]
            }
            if "pending_feedback_demo" not in st.session_state:
                hidden_films("demo", None, choices)

        app = AppTest.from_function(hidden).run(timeout=15)
        app.button(key="restore_2").click().run()
        self.assertFalse(app.exception)
        self.assertEqual(app.session_state["pending_feedback_demo"], {"id": 2, "reason": None})

    def test_custom_ranges_include_endpoints(self):
        def compare():
            import pandas as pd
            import streamlit as st
            from ui.evolution import custom_periods
            diary = pd.DataFrame({"Watched Date": pd.date_range("2025-01-01", periods=4)})
            _, frames = custom_periods(diary)
            st.session_state["sizes"] = list(map(len, frames))

        app = AppTest.from_function(compare).run(timeout=15)
        self.assertFalse(app.exception)
        self.assertEqual(app.session_state["sizes"], [2, 2])
