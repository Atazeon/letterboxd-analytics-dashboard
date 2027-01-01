from datetime import date
from unittest import TestCase

import pandas as pd
from streamlit.testing.v1 import AppTest

from core.recommendations import EXCLUSIONS, excluded_content
from ui.recommendation_ui import movie_card
from ui.watchlist_tools import forecast


def filters():
    from ui.recommendation_ui import render_recommendations
    render_recommendations({"watchlist": [1]}, "demo", "", "demo", [])


def notes():
    from ui.watchlist_tools import watchlist_tools
    watchlist_tools([{"key": ("a", 2000), "Film": "A", "Predicted rating": 4, "runtime": 90}],
                    {"watchlist": [{"title": "A", "year": 2000, "date": "2020-01-01"}]}, None, "demo")


class DiscoveryTools(TestCase):
    def test_exclusions_are_independent(self):
        movies = [{"keywords": {"keywords": [{"name": tag}]}} for tag in ["concert film", "stand-up comedy"]]
        movies.extend([{"genres": [{"id": 99}]}, {"runtime": 39}])
        for movie, option in zip(movies, EXCLUSIONS):
            self.assertEqual([v for v in EXCLUSIONS if excluded_content(movie, [v])], [option])
        self.assertFalse(excluded_content({"runtime": 40}, EXCLUSIONS))

    def test_blind_card(self):
        card = movie_card({"title": "A", "id": 1, "reasons": ["Evidence"], "vote_count": 1,
                           "vote_average": 8, "overview": "Plot"}, None, "", display="Hide ratings and synopsis")
        reveal = card.split("<details>")[1].split("</details>")[0]
        for value in ("TMDB 8.0", "Evidence", "Plot"):
            self.assertIn(value, reveal)
            self.assertNotIn(value, card.replace(reveal, ""))

    def test_first_watches_only(self):
        diary = pd.DataFrame({"Name": list("ABCA"), "Year": [2000]*4,
                              "Watched Date": pd.date_range("2026-12-01", periods=4)})
        self.assertEqual(forecast(diary, 6, date(2026, 12, 20)), date(2027, 2, 18))
        self.assertIsNone(forecast(diary, 6, date(2028, 1, 1)))

    def test_upcoming_without_watchlist(self):
        from unittest.mock import patch

        def render():
            from ui.recommendation_ui import render_watchlist
            render_watchlist({"watchlist": [], "watched": []}, "demo", "key", set())

        with patch("ui.recommendation_ui.prediction_history", return_value={}), \
                patch("ui.recommendation_ui.upcoming_releases", return_value=[]) as releases:
            app = AppTest.from_function(render).run()
            self.assertNotIn("Random pick", [b.label for b in app.button])
            app.multiselect(key="filter_exclude_demo").select("Short films").run()
            next(b for b in app.button if b.label == "Upcoming releases").click().run()
            self.assertFalse(app.exception)
            self.assertEqual(releases.call_args.args[-1], ["Short films"])

    def test_hidden_films_in_filters(self):
        def render():
            from ui.recommendation_ui import render_recommendations
            render_recommendations({"watchlist": []}, "demo", "", "demo", {1: {"title": "Film"}})

        app = AppTest.from_function(render).run()
        self.assertNotIn("Upcoming releases", [b.label for b in app.button])
        next(b for b in app.button if b.label == "Hidden films (1)").click().run()
        self.assertFalse(app.exception)
        self.assertEqual(app.button(key="restore_1").label, "Restore")

    def test_comparison_clear_only_when_needed(self):
        def render():
            from ui.movie_search import comparison_controls
            comparison_controls((1, "Film"), {}, "demo", "", lambda seed: None)

        app = AppTest.from_function(render).run()
        app.button[0].click().run()
        self.assertIn("Remove from comparison", [b.label for b in app.button])
        self.assertNotIn("Clear", [b.label for b in app.button])
        app.session_state["compare_films"] = {2: "Other"}
        app.run()
        self.assertIn("Clear", [b.label for b in app.button])

    def test_preset(self):
        app = AppTest.from_function(filters).run()
        app.multiselect(key="filter_exclude_demo").select("Short films")
        app.selectbox(key="filter_display_demo").select("Hide ratings")
        app.text_input[0].input("Family").run()
        next(b for b in app.button if b.label == "Save preset").click().run()
        app.multiselect(key="filter_exclude_demo").unselect("Short films")
        app.selectbox(key="filter_display_demo").select("Show ratings")
        next(b for b in app.button if b.label == "Apply").click().run()
        self.assertFalse(app.exception)
        self.assertEqual(app.multiselect(key="filter_exclude_demo").value, ["Short films"])
        self.assertEqual(app.selectbox(key="filter_display_demo").value, "Hide ratings")

    def test_watchlist_notes(self):
        app = AppTest.from_function(notes).run()
        self.assertEqual(app.metric[0].value, "1.5")
        app.text_area[0].input("From Alex").run()
        app.button[0].click().run()
        self.assertEqual(app.text_area[0].value, "From Alex")
        app.button[1].click().run()
        self.assertEqual(app.text_area[0].value, "")

    def test_streaming_checks_are_on_demand(self):
        from unittest.mock import patch

        def ranking():
            import streamlit as st
            from ui.recommendation_ui import render_watchlist_ranking
            profile = {"watchlist": [{"title": "A", "year": 2000}], "rated": [], "watched": []}
            free = st.checkbox("Free")
            render_watchlist_ranking(profile, "demo", "key", ("US", [], free))

        row = {"Film": "A", "key": ("a", 2000), "id": 1, "Predicted rating": None, "Estimated range": ""}
        with patch("ui.recommendation_ui.rank_watchlist", return_value=[row]), \
                patch("ui.recommendation_ui.tmdb_get", return_value={"results": {"US": {"ads": [1]}}}) as get:
            app = AppTest.from_function(ranking).run()
            self.assertEqual(app.dataframe[0].value["Film"].tolist(), ["A"])
            get.assert_not_called()
            app.toggle[0].set_value(True).run()
            get.assert_called_once()
            app.toggle[0].set_value(False).run()
            app.checkbox[0].check().run()
            self.assertFalse(app.exception)
            self.assertTrue(any("1 of 1 unwatched" in c.value for c in app.caption))
