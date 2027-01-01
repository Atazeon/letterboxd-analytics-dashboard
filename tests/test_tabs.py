from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import pandas as pd
from streamlit.testing.v1 import AppTest

from test_recommendations import movie


class NavigationTests(TestCase):
    def test_sidebar_routes_and_switching_from_example(self):
        from test_library import library_export

        self.enterContext(patch.dict("os.environ", {"TMDB_API_KEY": "", "PROFILE_DATABASE_URL": ""}))
        app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "dashboard.py"), default_timeout=15).run()
        next(b for b in app.button if b.label == "Try Atazeon’s example").click().run()
        self.enterContext(patch("ui.wrapped_story.poster", return_value=None))
        routes = {b.key: b.label for b in app.sidebar.button if (b.key or "").startswith("nav_")}
        self.assertEqual(len(routes), 16)
        for key, page in routes.items():
            with self.subTest(page=page):
                app.button(key=key).click().run()
                self.assertFalse(app.exception)
                self.assertEqual(app.session_state["page"], page)
        app.file_uploader[0].upload("export.zip", library_export().getvalue(), "application/zip")
        next(b for b in app.sidebar.button if b.label == "Open diary").click().run()
        self.assertFalse(app.exception)
        self.assertEqual(app.session_state["page"], "Dashboard")
        self.assertEqual(app.session_state["diary_source"][0], "upload")
        self.assertEqual(app.metric[0].value, "3")

    def test_watchlist_ranks_on_open_and_reuses_results(self):
        self.enterContext(patch.dict("os.environ", {"TMDB_API_KEY": "test"}))
        self.enterContext(patch("ui.recommendation_ui.tmdb_get", return_value={}))
        self.enterContext(patch("ui.recommendation_ui.match_history", return_value={}))
        rows = [{"Film": f"Film {i}", "Predicted rating": 4, "Estimated range": None} for i in range(7)]
        rank = self.enterContext(patch("ui.recommendation_ui.rank_watchlist", return_value=rows))
        app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "dashboard.py")).run()
        next(b for b in app.button if b.label == "Try Atazeon’s example").click().run()
        app.button(key="nav_auto_awesome").click().run()
        rank.assert_not_called()
        self.assertFalse(any("Random pick" in b.label for b in app.button))
        next(c for c in app.selectbox if c.label == "Mood").select("Comforting").run()
        for view in ("Watchlist", "Search", "Watchlist"):
            app.button(key="nav_bookmark" if view == "Watchlist" else "nav_search").click().run()
            self.assertFalse(app.exception)
            if view == "Watchlist":
                self.assertEqual(app.dataframe[0].value["Film"].tolist(), ["Film 5", "Film 6"])
                strip = next(h.value for h in app.get("html") if "poster-grid" in h.value)
                self.assertEqual(strip.count("rewatch-title"), 5)
                self.assertNotIn("Film 5", strip)
                self.assertTrue(any("Random pick" in b.label for b in app.button))
                self.assertEqual(next(c for c in app.selectbox if c.label == "Mood").value, "Comforting")
        with patch("ui.recommendation_ui.poster_limit", return_value=2):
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
        self.enterContext(patch("ui.recommendation_ui.tmdb_get", return_value={}))
        engine = self.enterContext(patch("ui.recommendation_ui.recommend", return_value=results))
        self.enterContext(patch("ui.diary_insights.tmdb_get", return_value={"results": []}))
        details = self.enterContext(patch("ui.diary_insights.favorite_details", return_value=favorites))
        app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "dashboard.py")).run()
        next(b for b in app.button if b.label == "Try Atazeon’s example").click().run()
        self.assertFalse(app.exception)
        self.assertFalse(app.tabs)
        self.assertIn("Hidden gems", [h.value for h in app.main.subheader])
        self.assertEqual(app.button(key="nav_checklist").label, "List progress")
        self.assertTrue(any('aria-label="Rating history"' in block.value and "→" in block.value
                            for block in app.main.get("html")))
        self.assertFalse(app.main.expander)
        details.assert_not_called()
        app.button(key="nav_auto_awesome").click().run()
        next(b for b in app.main.button if b.label == "Find recommendations").click().run()
        self.assertEqual(sum(b.label == "Seen it" for b in app.button), 4)
        next(b for b in app.button if b.label == "More recommendations").click().run()
        self.assertFalse(app.exception)
        self.assertEqual(sum(b.label == "Seen it" for b in app.button), 8)
        self.assertFalse(any(b.label == "More recommendations" for b in app.button))
        self.enterContext(patch("core.movie_metadata.fetch_movie_metadata", return_value={"Actors": '{"1":"Alex"}', "Keywords": "[]"}))
        self.enterContext(patch("ui.people.tmdb_get", return_value={}))
        self.enterContext(patch("ui.world_cinema.tmdb_get", return_value={"results": []}))
        app.button(key="nav_fingerprint").click().run()
        def control(key):
            return app.selectbox(key=key)

        self.assertEqual(app.main.title[0].value, "Your cinema personality")
        self.assertEqual([h.value for h in app.main.subheader][:2], ["Your viewing traits", "Your signature films"])
        self.assertFalse(app.exception)
        self.assertTrue(any('class="taste-scales"' in h.value for h in app.get("html")))
        self.assertIn("Biggest rating differences with TMDB", [h.value for h in app.main.subheader])
        self.assertFalse(app.main.expander)
        self.assertFalse(app.dataframe)
        next(b for b in app.sidebar.button if b.label == "Preferences").click().run()
        self.assertFalse(app.main.get("button_group"))
        self.assertFalse(app.exception)
        charts = next(h.value for h in app.get("html") if 'class="preferences"' in h.value)
        for kind in ("Genre", "Decade", "Runtime", "Language"):
            self.assertIn(f'prefs-{kind}', charts)
        self.assertIn("pref-picks", charts)
        self.assertIn("pref-more", charts)
        self.assertFalse(app.main.selectbox)
        next(b for b in app.sidebar.button if b.label == "World Cinema").click().run()
        self.assertFalse(app.exception)
        next(b for b in app.sidebar.button if b.label == "People").click().run()
        def role_switch():
            return next(c for c in app.get("button_group") if c.key == "taste_role")

        self.assertEqual(role_switch().value, "Directors")
        role_switch().set_value("Actors").run()
        self.assertFalse(app.exception)
        self.assertTrue(app.button(key="person_1"))
        app.checkbox(key="taste_favorites").check().run()
        self.assertTrue(any('person-score' in h.value for h in app.get("html")))
        details.assert_not_called()
        next(b for b in app.sidebar.button if b.label == "Evolution").click().run()
        headings = [h.value for h in app.main.subheader]
        self.assertEqual(headings[:2], ["Then vs. now", "Rating timeline"])
        self.assertNotIn("Hidden gems", headings)
        self.assertNotIn("Biggest rating differences with TMDB", headings)
        def grouping():
            return next(g for g in app.get("button_group") if g.key == "taste_period")

        self.assertEqual(grouping().value, "Quarter")
        dates = pd.to_datetime(pd.read_csv(Path(__file__).resolve().parents[1] / "data" / "diary.csv")["Watched Date"])
        for period, frequency in [("Month", "M"), ("Year", "Y"), ("Quarter", "Q")]:
            expected = dates.dt.to_period(frequency).nunique()
            grouping().set_value(period).run()
            self.assertFalse(app.exception)
            self.assertTrue(app.get("vega_lite_chart"))
            if expected > 2:
                self.assertEqual(len(app.select_slider[0].options), expected)
        with patch("ui.wrapped_story.poster", return_value=None):
            next(b for b in app.button if b.label == "Share your evolution").click().run()
            self.assertFalse(app.exception)
            self.assertTrue(app.get("download_button"))
        next(b for b in app.sidebar.button if b.label == "People").click().run()
        self.assertTrue(app.checkbox(key="taste_favorites").value)
        self.assertEqual(role_switch().value, "Actors")
        role_switch().set_value("Directors").run()
        self.assertFalse(app.exception)
        self.assertIn("Director spotlight", [h.value for h in app.main.subheader])
        app.button(key="nav_group").click().run()
        self.assertTrue(any(b.label == "Load profiles" for b in app.main.button))
        app.button(key="nav_search").click().run()
        self.assertTrue(any(t.label == "Film title" for t in app.text_input))
        next(b for b in app.button if b.label == "Back").click().run()
        self.assertTrue(any(b.label == "Load profiles" for b in app.main.button))
        app.button(key="nav_auto_awesome").click().run()
        self.assertFalse(app.exception)
        self.assertTrue(any("First pick" in b.value for b in app.main.get("html")))
        engine.assert_called_once()
        details.assert_not_called()
        with patch("ui.overview._gem_marker") as marker:
            marker.return_value.visible = True
            app.button(key="nav_dashboard").click().run()
            self.assertFalse(app.exception)
            details.assert_called_once()
            app.run()
            details.assert_called_once()
            year = next(box for box in app.selectbox if box.label == "Overview period")
            year.select(year.options[1]).run()
            self.assertFalse(app.exception)
            self.assertEqual(details.call_count, 2)
