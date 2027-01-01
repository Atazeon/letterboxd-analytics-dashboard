from unittest import TestCase
from unittest.mock import Mock, patch

from streamlit.testing.v1 import AppTest

from core import movie_metadata as tmdb
from core.pairing import recommend_pair
from core.recommendations import recommend
from test_recommendations import film, movie


class LoadingTests(TestCase):
    def test_bundled_listings_refresh_without_fetching_details_again(self):
        fields = tmdb.CANDIDATE_FIELDS + ",watch/providers"
        with patch("core.movie_metadata.time.time", return_value=3600) as clock, patch(
            "requests.Session.get"
        ) as request, patch.object(tmdb, "_persistent", None):
            request.side_effect = [
                Mock(status_code=200, json=lambda: {"id": 61, "watch/providers": {"results": {"US": 1}}}),
                Mock(status_code=200, json=lambda: {"results": {"US": 2}}),
            ]
            def get(path="movie/61", **params):
                return tmdb.tmdb_get(path, "bundle", **params)

            self.assertEqual(get(append_to_response=fields)["watch/providers"]["results"]["US"], 1)
            self.assertEqual(get(append_to_response=tmdb.CANDIDATE_FIELDS), {"id": 61})
            self.assertEqual(get("movie/61/watch/providers")["results"]["US"], 1)
            request.assert_called_once()
            clock.return_value = 7200
            self.assertEqual(get(append_to_response=fields)["watch/providers"]["results"]["US"], 2)
            self.assertEqual(request.call_count, 2)
            self.assertTrue(request.call_args.args[0].endswith("/movie/61/watch/providers"))

    def test_solo_and_group_reuse_watchlist_matches(self):
        profile = {"rated": [film("Favorite", tmdb_id=1)], "watched": [], "watchlist": [film("Saved")]}
        friend = {"rated": [film("Other", tmdb_id=2)], "watched": [], "watchlist": []}
        catalog = {1: movie(1, "Favorite"), 2: movie(2, "Other"), 3: movie(3, "Saved")}
        def get(path, **params):
            if path == "discover/movie":
                return {"results": []}
            return catalog[int(path.split("/")[1])]

        shared = {}
        with patch("core.recommendations.resolve_movie", return_value=catalog[3]) as resolve:
            recommend(profile, get, cache={"shared": shared})
            recommend_pair(["a", "b"], [profile, friend], get, cache={"shared": shared})
            resolve.assert_called_once()
            profile["watchlist"][0]["tmdb_id"] = 3
            recommend(profile, get, cache={"shared": shared})
            self.assertEqual(resolve.call_count, 2)

    def test_next_cards_are_reused_and_blind_mode_discards_visible_cards(self):
        def render():
            import streamlit as st
            from ui.recommendation_ui import render_movie_batches
            movies = [{"id": i, "title": str(i)} for i in range(8)]
            saved = st.session_state.setdefault("saved", {"result": {"movies": movies}})
            display = st.radio("Display", ["Show ratings", "Hide ratings"])
            render_movie_batches(saved, [], "test", "test", display=display, shortlist={})

        with patch("ui.recommendation_ui.movie_card", side_effect=lambda *a, **kw: kw["display"]) as card:
            app = AppTest.from_function(render, default_timeout=15).run()
            self.assertFalse(app.exception)
            for _, task in app.session_state["saved"]["pending_cards"].values():
                task.result(timeout=5)
            self.assertEqual(card.call_count, 8)
            self.assertEqual(len(app.get("html")), 4)
            app.button(key="more_test").click().run()
            self.assertFalse(app.exception)
            self.assertEqual(len(app.get("html")), 8)
            self.assertEqual(card.call_count, 8)
            app.radio[0].set_value("Hide ratings").run()
            self.assertEqual([e.value for e in app.get("html")], ["Hide ratings"] * 8)
