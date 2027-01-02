from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

from dashboard_case import DashboardCase
from streamlit.testing.v1 import AppTest
from test_recommendations import film, movie

from core.pairing import recommend_pair, shared_unwatched
from ui.recommendation_ui import movie_card


class PairingTests(DashboardCase):
    def test_card_controls_identify_the_film(self):
        item = {**movie(72, 'A "Film" & B'), "reasons": [], "streaming": {}}
        card = movie_card(item, None, "test", region="US")
        self.assertEqual(card.count('href="https://letterboxd.com/tmdb/72"'), 1)
        self.assertIn('class="poster-link"', card)
        self.assertNotIn("themoviedb.org/movie/", card)
        for label in ("Synopsis for", "Where to watch"):
            self.assertIn(f'aria-label="{label} A &quot;Film&quot; &amp; B (2000)', card)

    def setUp(self):
        self.enterContext(patch("ui.recommendation_ui.tmdb_get", return_value={"results": []}))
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
        self.assertEqual(card.count("Predicted ratings"), 1)
        self.assertIn("<strong>alex</strong>", card)
        self.assertIn("<strong>sam</strong>", card)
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

    def test_group_requires_every_viewer_to_start_a_series_and_respects_seen(self):
        names = ("alex", "sam", "lee")
        third = {"rated": [film("First favorite")], "watched": [], "watchlist": [film("Shared watchlist", 2005)]}
        self.profiles.append(third)
        self.profiles[1]["watched"].append(film("Series opener", 2003))
        result = recommend_pair(names, self.profiles, self.get)
        self.assertEqual([m["id"] for m in result["movies"]], [5, 8])
        self.assertIn("On everyone’s watchlist.", result["movies"][0]["reasons"])
        card = movie_card(result["movies"][0], None, None, histories=result["histories"])
        for name in names:
            self.assertIn(f"<strong>{name}</strong>", card)
        third["watched"].extend([film("Shared watchlist", 2005), film("Series opener", 2003)])
        self.assertEqual(shared_unwatched(self.profiles), [])
        picks = recommend_pair(names, self.profiles, self.get)["movies"]
        self.assertEqual({m["id"] for m in picks}, {4, 8})
        picks = recommend_pair(names, self.profiles, self.get, allow_rewatch=True)["movies"]
        self.assertEqual({m["id"] for m in picks}, {4, 5, 6, 8})

    def test_group_ranks_balanced_predictions_and_prioritizes_unanimous_saves(self):
        names = ("alex", "sam", "lee")
        self.profiles.append(self.profiles[0])
        for i in (9, 10):
            self.catalog[i] = movie(i, f"Option {i}")
            self.catalog[1]["recommendations"]["results"].append(self.catalog[i])
        def predict(candidate, history):
            scores = {5: 2, 8: 1, 9: 4, 10: 3 if 2 in history else 5}
            return MagicMock(stars=scores[candidate["id"]])
        with patch("core.pairing.predict_rating", side_effect=predict):
            picks = recommend_pair(names, self.profiles, self.get)["movies"]
        self.assertEqual([m["id"] for m in picks], [5, 9, 10, 8])

    def test_private_profile_blocks_movie_night(self):
        from storage.saved_profiles import PrivateProfile
        with patch("ui.pairing_ui.profile_store") as store:
            store.return_value.load.side_effect = PrivateProfile(datetime.now(timezone.utc))
            app = AppTest.from_file("../dashboard.py", default_timeout=15).run()
            app.text_input(key="pair_input_1").set_value("Alex")
            app.text_input(key="pair_input_2").set_value("Sam")
            next(b for b in app.button if b.label == "Load profiles").click().run()
            self.assertFalse(app.exception)
            self.assertIn("private", app.error[0].value)
            self.assertNotIn("movie_pair", app.session_state)
            self.assertFalse(app.get("download_button"))

    def test_group_switch_to_compatibility_explains_limit(self):
        def render():
            import streamlit as st

            from ui.pairing_ui import render_pairing
            st.session_state.update(page="Compatibility", diary_source=("example",),
                                    movie_pair={"names": ("a", "b", "c"), "records": [({}, 1)] * 3})
            render_pairing("test")

        with patch("ui.pairing_ui.pair_current", return_value=True):
            app = AppTest.from_function(render).run(timeout=10)
            self.assertFalse(app.exception)
            self.assertIn("two people", app.info[0].value)

    def test_group_input_rejects_duplicates_and_skips_pair_comparison(self):
        self.enterContext(patch.dict("os.environ", {"TMDB_API_KEY": "test-key"}))
        self.enterContext(patch("ui.pairing_ui.rated_movie", return_value={}))
        store = MagicMock()
        store.load.return_value = self.profiles[0], datetime.now(timezone.utc)
        with patch("ui.pairing_ui.profile_store", return_value=store), patch("ui.pairing_ui.compare_ratings") as compare:
            app = AppTest.from_file("../dashboard.py", default_timeout=15).run()
            app.text_input(key="pair_input_1").set_value("Alex")
            app.text_input(key="pair_input_2").set_value("Sam, ALEX")
            next(b for b in app.button if b.label == "Load profiles").click().run()
            self.assertIn("only once", app.error[0].value)
            store.load.assert_not_called()
            app.text_input(key="pair_input_2").set_value("Sam, Lee")
            next(b for b in app.button if b.label == "Load profiles").click().run()
            self.assertFalse(app.exception)
            self.assertEqual(app.session_state["movie_pair"]["names"], ("alex", "sam", "lee"))
            self.assertTrue(any(b.label == "Find movie-night picks" for b in app.button))
            self.assertFalse(any(b.label == "Create compatibility card" for b in app.button))
            result = self.results()
            result["histories"]["lee"] = result["histories"]["sam"]
            result["movies"] = [dict(result["movies"][0], id=i, title=f"Choice {i}") for i in range(10, 14)]
            with patch("ui.pairing_ui.recommend_pair", return_value=result) as engine:
                next(b for b in app.button if b.label == "Find movie-night picks").click().run()
            self.assertFalse(app.exception)
            engine.assert_called_once()
            for name in ("alex", "sam", "lee"):
                self.assertEqual(sum(block.value.count(f"<strong>{name}</strong>") for block in app.get("html")), 4)
            compare.assert_not_called()

    def test_pair_ui_loads_profiles_before_generating(self):
        self.enterContext(patch("ui.pairing_ui.rated_movie", return_value={}))
        self.enterContext(patch("ui.recommendation_ui.tmdb_get", return_value={}))
        store = MagicMock()
        updated = datetime(2026, 12, 20, tzinfo=timezone.utc)
        store.load.side_effect = [(p, updated) for p in self.profiles]
        result = self.results()
        result["movies"].extend(dict(result["movies"][0], id=i, title=f"Extra {i}") for i in range(10, 14))
        app_path = Path(__file__).resolve().parents[1] / "dashboard.py"
        with patch("ui.pairing_ui.profile_store", return_value=store), patch("ui.pairing_ui.recommend_pair", return_value=result) as engine, patch.dict("os.environ", {"TMDB_API_KEY": "test-key"}):
            app = AppTest.from_file(str(app_path), default_timeout=15).run()
            app.text_input[1].set_value("Alex")
            app.text_input[2].set_value("Sam")
            next(b for b in app.button if b.label == "Load profiles").click().run()
            self.assertFalse(app.exception)
            self.assertEqual(sum(c.value.startswith("Last updated") for c in app.caption), 2)
            engine.assert_not_called()
            self.assertFalse(any(b.label == "Find movie-night picks" for b in app.button))
            next(c for c in app.get("button_group") if c.key == "night_view").set_value("Find a film").run()
            next(b for b in app.button if b.label == "Find movie-night picks").click().run()
            self.assertFalse(app.exception)
            engine.assert_called_once()
            self.assertTrue(any("movie-card" in block.value and "Shared watchlist" in block.value for block in app.get("html")))
            for view in ("Compatibility", "Find a film"):
                next(c for c in app.get("button_group") if c.key == "night_view").set_value(view).run()
            engine.assert_called_once()
            self.assertTrue(any("movie-card" in block.value and "Shared watchlist" in block.value for block in app.get("html")))
            next(box for box in app.checkbox if box.label == "Allow a rewatch for one person").check().run()
            self.assertFalse(app.exception)
            self.assertFalse(any("movie-card" in block.value and "Shared watchlist" in block.value for block in app.get("html")))
            next(b for b in app.button if b.label == "Try Atazeon’s example").click().run()
            self.assertFalse(app.exception)
            self.assertNotIn("movie_pair", app.session_state)


    def test_loaded_diary_only_requires_the_friends_username(self):
        store = MagicMock()
        updated = datetime(2026, 12, 20, tzinfo=timezone.utc)
        store.load.side_effect = lambda name, **kwargs: (self.profiles[name.lower() == "sam"], updated)
        app_path = Path(__file__).resolve().parents[1] / "dashboard.py"
        with patch("ui.saved_profile_ui.profile_store", return_value=store), patch("ui.pairing_ui.profile_store", return_value=store):
            app = AppTest.from_file(str(app_path), default_timeout=15).run()
            app.text_input[0].set_value("Alex")
            next(b for b in app.button if b.label == "Open diary").click().run()
            app.button(key="nav_group").click().run()
            self.assertFalse(app.exception)
            self.assertTrue(next(c for c in app.checkbox if c.label == "Use my loaded profile").value)
            self.assertTrue(all(field.label != "First saved username" for field in app.text_input))
            self.assertFalse(any("commas" in c.value for c in app.caption))
            friend = app.text_input(key="pair_input_friend")
            self.assertEqual(friend.label, "Friend’s saved username")
            friend.set_value("Sam, Pat")
            next(b for b in app.button if b.label == "Load profiles").click().run()
            self.assertIn("Find a film", app.error[0].value)
            app.text_input(key="pair_input_friend").set_value("Sam")
            next(b for b in app.button if b.label == "Load profiles").click().run()
            self.assertFalse(app.exception)
            self.assertEqual(app.session_state["movie_pair"]["names"], ("alex", "sam"))

            self.assertIn("Genre preferences", [h.value for h in app.subheader])
            with patch("ui.recommendation_ui.tmdb_get", return_value={}):
                app.button(key="nav_theaters").click().run()
                self.assertFalse(app.exception)
                self.assertEqual(app.text_input(key="pair_input_0").value, "")
                self.assertIn("Find movie-night picks", [b.label for b in app.button])
                self.assertFalse(any(c.key == "night_view" for c in app.get("button_group")))
                app.button(key="nav_group").click().run()
                self.assertFalse(app.exception)
                self.assertIn("Genre preferences", [h.value for h in app.subheader])
                self.assertNotIn("Find movie-night picks", [b.label for b in app.button])

    def test_group_shares_lookups_and_reuses_predictions_across_age_changes(self):
        from ui.recommendation_ui import progress_reporter
        names = ("alex", "sam", "lee")
        profiles = [*self.profiles, self.profiles[0]]
        cache = {}
        get = MagicMock(side_effect=self.get)
        slot = MagicMock()
        result = recommend_pair(names, profiles, get, cache=cache, progress=progress_reporter(slot, group=True))
        fractions = [call.args[0] for call in slot.progress.call_args_list]
        self.assertEqual(fractions, sorted(fractions))
        self.assertEqual(fractions[-1], 1)
        for path in ("collection/11", "movie/5", "movie/1"):
            self.assertEqual(sum(c.args[0] == path for c in get.call_args_list), 1)
        get.reset_mock()
        with patch("core.pairing.predict_rating") as predict, patch("ui.recommendation_ui.predict_rating") as card_predict:
            restricted = recommend_pair(names, profiles, get, cache=cache, max_age_rating="PG-13")
            self.assertFalse(restricted["movies"])
            restored = recommend_pair(names, profiles, get, cache=cache)
            self.assertEqual(restored["movies"], result["movies"])
            movie_card(restored["movies"][0], None, None, histories=restored["histories"])
            predict.assert_not_called()
            card_predict.assert_not_called()
            get.assert_not_called()

    def test_new_groups_reuse_only_unchanged_ratings(self):
        from core import recommendations
        shared = {}
        with patch("core.recommendations.build_taste", wraps=recommendations.build_taste) as build:
            self.results(cache={"shared": shared})
            self.assertEqual(build.call_count, 2)
            self.profiles[1]["rated"][0]["rating"] = 4
            self.results(cache={"shared": shared})
            self.assertEqual(build.call_count, 3)

    def test_filter_region_and_profile_changes_invalidate_cached_work(self):
        self.catalog[5]["watch/providers"] = {"results": {"US": {"link": "us"}, "CA": {"link": "ca"}}}
        cache = {}
        for region in ("US", "CA"):
            result = self.results(cache=cache, streaming_region=region)
            self.assertEqual(result["movies"][0]["streaming"]["link"], region.lower())
        self.profiles[0]["rated"][0]["rating"] = 4
        self.assertEqual(self.results(cache=cache)["histories"]["alex"][1][1], 4)
        self.profiles[0]["rated"][0]["tmdb_id"] = 2
        self.assertEqual(set(self.results(cache=cache)["histories"]["alex"]), {2})
        self.profiles[0]["watched"].append(film("Shared watchlist", 2005))
        self.assertNotIn(5, {m["id"] for m in self.results(cache=cache)["movies"]})

    def test_equal_floor_picks_balance_viewers_over_two_batches(self):
        from core.recommendations import recommendation_batch
        candidates = [dict(movie(i, str(i)), group_floor=4, favored=(name,))
                      for i, name in enumerate("aaaaaaaabbbbcccc")]
        first = recommendation_batch(candidates, [])
        both = first + recommendation_batch(candidates, first)
        for name in "abc":
            self.assertIn(sum(name in m["favored"] for m in both), (2, 3))

    def test_retry_resumes_failed_movie_lookups(self):
        from collections import Counter

        from core.movie_metadata import MetadataError
        calls = Counter()
        def get(path, **kwargs):
            calls[path] += 1
            if path == "movie/5" and calls[path] == 1:
                raise MetadataError("Temporary outage")
            return self.get(path, **kwargs)
        cache = {}
        with self.assertRaises(MetadataError):
            recommend_pair(("a", "b"), self.profiles, get, cache=cache)
        result = recommend_pair(("a", "b"), self.profiles, get, cache=cache)
        self.assertEqual(result["movies"][0]["id"], 5)
        self.assertEqual(calls["movie/5"], 2)
        self.assertEqual(calls["movie/4"], 1)
        self.assertEqual(calls["movie/1"], 1)
        self.assertNotIn("responses", cache)

    def test_shared_posters_leave_remaining_titles_in_table(self):
        def render():
            import streamlit as st

            from ui.pairing_ui import render_pairing
            films = [dict(title=f"Film {i}", year=2020) for i in range(7)]
            profile = {"watched": [], "watchlist": films}
            st.session_state["movie_pair"] = {"names": ("a", "b", "c"), "records": [(profile, None)] * 3}
            render_pairing("test")

        self.enterContext(patch("ui.pairing_ui.profile_store"))
        self.enterContext(patch("ui.pairing_ui.poster_limit", return_value=3))
        with patch("ui.pairing_ui.rated_movie", return_value={"poster_path": "/film.jpg"}) as lookup:
            app = AppTest.from_function(render, default_timeout=15).run()
            self.assertFalse(app.exception)
            self.assertEqual(lookup.call_count, 3)
            self.assertEqual(app.dataframe[0].value["Film"].tolist(), ["Film 3", "Film 4", "Film 5", "Film 6"])
            strip = next(h.value for h in app.get("html") if "poster-grid" in h.value)
            self.assertEqual(strip.count('src="https://image.tmdb.org/t/p/w342/film.jpg"'), 3)
            self.assertEqual(strip.count('loading="lazy"'), 3)
            self.assertEqual(strip.count('w154/film.jpg 154w'), 3)
            self.assertNotIn("Film 5", strip)
