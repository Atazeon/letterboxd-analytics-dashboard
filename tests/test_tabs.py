from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import pandas as pd
from streamlit.testing.v1 import AppTest

from test_recommendations import movie


class NavigationTests(TestCase):
    def test_watchlist_ranks_on_open_and_reuses_results(self):
        self.enterContext(patch.dict("os.environ", {"TMDB_API_KEY": "test"}))
        self.enterContext(patch("recommendation_ui.tmdb_get", return_value={}))
        self.enterContext(patch("recommendation_ui.match_history", return_value={}))
        rows = [{"Film": f"Film {i}", "Predicted rating": 4, "Estimated range": None} for i in range(7)]
        rank = self.enterContext(patch("recommendation_ui.rank_watchlist", return_value=rows))
        app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "dashboard.py")).run()
        next(b for b in app.button if b.label == "Try Atazeon’s example").click().run()
        app.session_state["dashboard_tabs"] = "Discover"
        app.run()
        rank.assert_not_called()
        self.assertFalse(any("Random unwatched" in b.label for b in app.button))
        next(c for c in app.selectbox if c.label == "Mood").select("Comforting").run()
        for view in ("Watchlist", "Search", "Watchlist"):
            next(c for c in app.get("button_group") if c.key == "discover_view").set_value(view).run()
            self.assertFalse(app.exception)
            if view == "Watchlist":
                self.assertEqual(app.dataframe[0].value["Film"].tolist(), ["Film 5", "Film 6"])
                strip = next(h.value for h in app.get("html") if "poster-grid" in h.value)
                self.assertEqual(strip.count("rewatch-title"), 5)
                self.assertNotIn("Film 5", strip)
                self.assertTrue(any("Random unwatched" in b.label for b in app.button))
                self.assertEqual(next(c for c in app.selectbox if c.label == "Mood").value, "Comforting")
        with patch("recommendation_ui.poster_limit", return_value=2):
            app.run()
            self.assertEqual(app.dataframe[0].value["Film"].tolist(), [f"Film {i}" for i in range(2, 7)])
            strip = next(h.value for h in app.get("html") if "poster-grid" in h.value and "Film 0" in h.value)
            self.assertEqual(strip.count("rewatch-title"), 2)
        rank.assert_called_once()

    def test_tabs_show_history_and_keep_discover_results(self):
        favorites = [{"title": "Example", "year": 2001, "genres": ["Drama"],
                      "directors": ["Director"], "rating": 5, "votes": 100}]
        results = {"movies": [{**movie(i, title), "reasons": ["Shared genre"]}
                              for i, title in enumerate(["First pick"] + [f"Pick {n}" for n in range(2, 12)], 1)], "notes": []}
        self.enterContext(patch.dict("os.environ", {"TMDB_API_KEY": "test"}))
        self.enterContext(patch("recommendation_ui.tmdb_get", return_value={}))
        engine = self.enterContext(patch("recommendation_ui.recommend", return_value=results))
        self.enterContext(patch("diary_insights.tmdb_get", return_value={"results": []}))
        details = self.enterContext(patch("diary_insights.favorite_details", return_value=favorites))
        app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "dashboard.py")).run()
        next(b for b in app.button if b.label == "Try Atazeon’s example").click().run()
        self.assertFalse(app.exception)
        self.assertEqual([t.label for t in app.tabs], ["Overview", "Your taste", "Discover", "Movie Night"])
        self.assertTrue(any('aria-label="Rating history"' in block.value and "→" in block.value
                            for block in app.tabs[0].get("html")))
        self.assertFalse(app.tabs[0].expander)
        details.assert_not_called()
        app.session_state["dashboard_tabs"] = "Discover"
        app.run()
        next(b for b in app.tabs[2].button if b.label == "Find recommendations").click().run()
        self.assertEqual(sum(b.label == "Seen it" for b in app.button), 4)
        next(b for b in app.button if b.label == "More recommendations").click().run()
        self.assertFalse(app.exception)
        self.assertEqual(sum(b.label == "Seen it" for b in app.button), 8)
        self.assertFalse(any(b.label == "More recommendations" for b in app.button))
        self.enterContext(patch("movie_metadata.fetch_movie_metadata", return_value={"Actors": '{"1":"Alex"}', "Keywords": "[]"}))
        self.enterContext(patch("world_cinema.tmdb_get", return_value={"results": []}))
        app.session_state["dashboard_tabs"] = "Your taste"
        app.run()
        def control(key):
            return app.selectbox(key=key)

        self.assertEqual([h.value for h in app.tabs[1].subheader][:3], ["Your cinema personality", "What you love", "Your signature films"])
        self.assertFalse(app.exception)
        self.assertTrue(any('class="taste-scales"' in h.value for h in app.get("html")))
        self.assertFalse(app.tabs[1].expander)
        self.assertFalse(app.dataframe)
        control("taste_view").set_value("Preferences").run()
        self.assertFalse(app.tabs[1].get("button_group"))
        self.assertTrue(any("preference-bars" in h.value for h in app.get("html")))
        control("taste_metric").set_value("Highest rated").run()
        control("taste_view").set_value("World Cinema").run()
        self.assertFalse(app.exception)
        control("taste_view").set_value("People").run()
        control("taste_role").set_value("Actors").run()
        self.assertFalse(app.exception)
        self.assertTrue(app.button(key="person_1"))
        app.checkbox(key="taste_favorites").check().run()
        self.assertTrue(any('person-score' in h.value for h in app.get("html")))
        details.assert_not_called()
        control("taste_view").set_value("Evolution").run()
        self.assertEqual([h.value for h in app.tabs[1].subheader][-3:], ["Taste over time", "Biggest rating differences with TMDB", "Hidden gems"])
        self.assertEqual(control("taste_period").value, "Quarter")
        dates = pd.to_datetime(pd.read_csv(Path(__file__).resolve().parents[1] / "diary.csv")["Watched Date"])
        for period, frequency in [("Month", "M"), ("Year", "Y"), ("Quarter", "Q")]:
            expected = dates.dt.to_period(frequency).nunique()
            control("taste_period").set_value(period).run()
            timeline = next(block.value for block in app.get("html") if 'class="taste-timeline"' in block.value)
            self.assertEqual(timeline.count('class="taste-period"'), expected)
        control("taste_view").set_value("People").run()
        self.assertTrue(app.checkbox(key="taste_favorites").value)
        self.assertEqual(control("taste_role").value, "Actors")
        app.session_state["dashboard_tabs"] = "Movie Night"
        app.run()
        self.assertTrue(any(b.label == "Load profiles" for b in app.tabs[3].button))
        app.button(key="search_shortcut").click().run()
        self.assertTrue(any(t.label == "Movie title" for t in app.text_input))
        app.button(key="search_shortcut").click().run()
        self.assertTrue(any(b.label == "Load profiles" for b in app.tabs[3].button))
        app.session_state["dashboard_tabs"] = "Discover"
        app.run()
        self.assertFalse(app.exception)
        self.assertTrue(any("First pick" in b.value for b in app.tabs[2].get("html")))
        engine.assert_called_once()
        details.assert_called_once()
