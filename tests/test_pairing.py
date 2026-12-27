import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

from streamlit.testing.v1 import AppTest

from pairing import recommend_pair
from recommendation_ui import movie_card
from test_recommendations import film, movie


class PairingTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("recommendation_ui.tmdb_get", return_value={"results": []}))
        first = movie(1, "First favorite", director=1)
        second = movie(2, "Second favorite", director=2)
        opener = movie(3, "Series opener", 2003, collection=11)
        sequel = movie(4, "Series sequel", 2004, collection=11)
        overlap = movie(5, "Shared watchlist", 2005)
        seen = movie(6, "Seen by one", 2006)
        seen_by_both = movie(7, "Seen by both", 2007)
        second_genre = movie(8, "A different genre", 2008, genre=2, director=8)
        picks = [sequel, overlap, seen, seen_by_both, second_genre]
        first["recommendations"] = {"results": picks}
        second["recommendations"] = {"results": picks}
        self.series = [opener, sequel]
        self.catalog = {m["id"]: m for m in [first, second, opener, *picks]}
        self.profiles = [
            {"rated": [film("First favorite")], "watched": [film("First favorite"), film("Series opener", 2003), film("Seen by one", 2006), film("Seen by both", 2007)], "watchlist": [film("Shared watchlist", 2005)]},
            {"rated": [film("Second favorite")], "watched": [film("Second favorite"), film("Seen by both", 2007)], "watchlist": [film("Shared watchlist", 2005)]},
        ]

    def get(self, path, **params):
        if path == "search/movie":
            return {"results": [m for m in self.catalog.values() if m["title"] == params["query"]]}
        if path == "discover/movie":
            return {"results": []}
        if path == "collection/11":
            return {"parts": self.series}
        return self.catalog[int(path.split("/")[1])]

    def results(self, **kwargs):
        return recommend_pair(("alex", "sam"), self.profiles, self.get, **kwargs)

    def test_shared_watchlist_and_both_recommendation_reasons(self):
        result = self.results()
        pick = result["movies"][0]
        card = movie_card(pick, None, None, histories=result["histories"])
        self.assertIn("alex · Predicted rating", card)
        self.assertIn("sam · Predicted rating", card)
        self.assertEqual(card.count("/ 5 ★"), 2)
        self.assertIn("confidence", card)
        self.assertEqual(pick["title"], "Shared watchlist")
        self.assertEqual(pick["reasons"][0], "On both watchlists.")
        self.assertTrue(pick["reasons"][1].startswith("alex · "))
        self.assertTrue(pick["reasons"][2].startswith("sam · "))
        self.assertFalse({3, 4, 6, 7} & {m["id"] for m in result["movies"]})

    def test_rewatch_never_allows_both_seen_and_sequel_needs_both_to_start(self):
        ids = {m["id"] for m in self.results(allow_rewatch=True)["movies"]}
        self.assertIn(6, ids)
        self.assertFalse({4, 7} & ids)
        self.profiles[1]["watched"].append(film("Series opener", 2003))
        self.assertIn(4, {m["id"] for m in self.results()["movies"]})

    def test_age_filter_checks_both_candidates_and_unknown_ratings(self):
        self.catalog[5]["release_dates"] = {"results": [
            {"iso_3166_1": "US", "release_dates": [{"certification": "PG"}]}
        ]}
        self.catalog[8]["release_dates"] = {"results": [
            {"iso_3166_1": "US", "release_dates": [{"certification": "R"}]}
        ]}
        self.assertEqual([m["id"] for m in self.results(max_age_rating="PG-13")["movies"]], [5])

    def test_missing_ratings_names_the_profile(self):
        self.profiles[1]["rated"] = []
        result = self.results()
        self.assertFalse(result["movies"])
        self.assertTrue(result["notes"][0].startswith("sam:"))

    def test_pair_ui_loads_profiles_before_generating(self):
        store = MagicMock()
        updated = datetime(2026, 12, 20, tzinfo=timezone.utc)
        store.load.side_effect = [(p, updated) for p in self.profiles]
        result = self.results()
        result["movies"].extend(dict(result["movies"][0], id=i, title=f"Extra {i}") for i in range(10, 14))
        app_path = Path(__file__).resolve().parents[1] / "dashboard.py"
        with patch("pairing_ui.profile_store", return_value=store), patch("pairing_ui.recommend_pair", return_value=result) as engine, patch.dict("os.environ", {"TMDB_API_KEY": "test-key"}):
            app = AppTest.from_file(str(app_path)).run()
            app.text_input[1].set_value("Alex")
            app.text_input[2].set_value("Sam")
            next(b for b in app.button if b.label == "Load both profiles").click().run()
            self.assertFalse(app.exception)
            self.assertEqual(sum(c.value.startswith("Last updated") for c in app.caption), 2)
            engine.assert_not_called()
            self.assertFalse(any(b.label == "Find movie-night picks" for b in app.button))
            next(c for c in app.get("button_group") if c.key == "night_view").set_value("Find a movie").run()
            next(b for b in app.button if b.label == "Find movie-night picks").click().run()
            self.assertFalse(app.exception)
            engine.assert_called_once()
            self.assertTrue(any("Shared watchlist" in block.value for block in app.get("html")))
            next(box for box in app.checkbox if box.label == "Allow a rewatch for one person").check().run()
            self.assertFalse(app.exception)
            self.assertFalse(any("Shared watchlist" in block.value for block in app.get("html")))
            next(b for b in app.button if b.label == "Try Atazeon’s example").click().run()
            self.assertFalse(app.exception)
            self.assertNotIn("movie_pair", app.session_state)


    def test_loaded_diary_only_requires_the_friends_username(self):
        store = MagicMock()
        updated = datetime(2026, 12, 20, tzinfo=timezone.utc)
        store.load.side_effect = lambda name, **kwargs: (self.profiles[name.lower() == "sam"], updated)
        app_path = Path(__file__).resolve().parents[1] / "dashboard.py"
        with patch("saved_profile_ui.profile_store", return_value=store), patch("pairing_ui.profile_store", return_value=store):
            app = AppTest.from_file(str(app_path)).run()
            app.text_input[0].set_value("Alex")
            next(b for b in app.button if b.label == "Open diary").click().run()
            app.session_state["dashboard_tabs"] = "Movie Night"
            app.run()
            self.assertFalse(app.exception)
            self.assertTrue(next(c for c in app.checkbox if c.label == "Use my loaded profile").value)
            self.assertTrue(all(field.label != "First saved username" for field in app.text_input))
            next(field for field in app.text_input if field.label == "Friend’s saved username").set_value("Sam")
            next(b for b in app.button if b.label == "Load both profiles").click().run()
            self.assertFalse(app.exception)
            self.assertEqual(app.session_state["movie_pair"]["names"], ("alex", "sam"))
