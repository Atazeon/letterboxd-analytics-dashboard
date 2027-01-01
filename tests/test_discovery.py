from unittest import TestCase
from unittest.mock import patch

import pandas as pd
from streamlit.testing.v1 import AppTest

from core.movie_metadata import MetadataError
from ui.recommendation_ui import watchlist_availability
from test_recommendations import movie, film
from ui.viewing_milestones import challenges
from ui.world_cinema import blind_spots
from ui.people import credit_progress


class DiscoveryTests(TestCase):
    def test_provider_counts_and_filters(self):
        def get(path):
            mid = int(path.split("/")[1])
            if mid == 4:
                raise MetadataError("Temporary failure")
            plans = [{"provider_id": n, "provider_name": "Netflix"} for n in [1, 2]]
            return {"results": {"US": {"flatrate": plans} if mid < 3 else {"ads": plans}}}

        rows = [{"id": i, "key": (str(i), 2000)} for i in [1, 1, 2, 3, 4]]
        for selected, free, ids in [([1], False, [1, 1, 2]), ([], True, [3]), ([], False, [1, 1, 2, 3, 4])]:
            visible, counts, errors = watchlist_availability(rows, [film("2")], "US", selected, free, get)
            self.assertEqual([r["id"] for r in visible], ids)
            self.assertEqual(counts, {"Netflix": 1})
            self.assertEqual(errors, 1)

    def test_challenges_deduplicate_rewatches_and_use_prior_years(self):
        diary = pd.DataFrame({"Name": ["A", "B", "B", "C"], "Year": [2010, 1998, 1998, 2020],
                              "Watched Date": pd.to_datetime(["2024-01-01", "2025-02-01", "2025-03-01", "2026-01-01"]),
                              "Countries": ["US", "US,JP", "US,JP", "GB"], "Genres": ["Drama", "Comedy", "Comedy", "Comedy"]})
        self.assertEqual(challenges(diary, 2025), [("Explore new countries", 1, 5), ("Watch outside Drama", 1, 10),
                                                   ("Watch across decades", 1, 5)])

    def test_director_credits(self):
        credits = {"crew": [dict(movie(i, str(i), year), job="Director") for i, year in [(1, 2000), (1, 2000), (2, 2002), (3, 2028)]],
                   "cast": [movie(4, "Another")]}
        actors = credit_progress(credits, [], "2026-01-01", "Actor")
        self.assertEqual([film["id"] for film, _ in actors], [4])
        rows = credit_progress(credits, [film("1")], "2026-01-01", "Director")
        self.assertEqual([(m["id"], seen) for m, seen in rows], [(2, False), (1, True)])

    def test_blind_spots_exclude_seen_hidden_and_known_directors(self):
        films = {i: movie(i, str(i), director=min(i, 4)) for i in range(1, 6)}
        def get(path, **kw):
            if path == "discover/movie":
                return {"results": list(films.values())}
            return films[int(path.split("/")[1])]
        picks = blind_spots(get, [film("1")], {"2"}, {3})
        self.assertEqual([m["id"] for m, _ in picks], [4])

    def test_compare_remakes(self):
        def render():
            import streamlit as st
            from ui.movie_search import comparison_controls
            mid = st.radio("Film", [1, 2])
            comparison_controls((mid, f"Film {mid}"), {"watched": [], "rated": [], "watchlist": []}, "demo", "test", lambda seed: None)

        def lookup(path, key, **kw):
            mid = int(path.split("/")[1])
            return movie(mid, "Dune", 1984 if mid == 1 else 2021)

        with patch("ui.movie_search.tmdb_get", side_effect=lookup):
            app = AppTest.from_function(render).run()
            for mid in (1, 2):
                app.radio[0].set_value(mid).run()
                app.button[0].click().run()
            next(b for b in app.button if b.label == "Compare films").click().run()
            self.assertFalse(app.exception)
            html = "".join(h.value for h in app.get("html"))
            self.assertIn("Dune (1984)", html)
            self.assertIn("Dune (2021)", html)
            app.button(key="remove_compare_1").click().run()
            self.assertEqual(list(app.session_state["compare_films"]), [2])

    def test_personal_cards_and_director_views(self):
        def render():
            import pandas as pd
            from ui.diary_insights import render_cinema_personality
            from ui.viewing_milestones import render_viewing_milestones
            from ui.people import render_people
            from ui.world_cinema import show_blind_spots
            films = pd.DataFrame([{"Name": f"Film {i}", "Year": 2000, "Views": 1, "Rating": 4, "Runtime": 120,
                                   "Directors": '{"2":"Sam"}', "Genres": "Drama", "Countries": "US",
                                   "Watched Date": pd.Timestamp("2025-05-01"), "Votes": 3000, "Collection": None,
                                   "Poster_URL": None, "Keywords": "[]", "TMDB_Rating": 8, "Language": "en"}
                                  for i in range(10)])
            render_viewing_milestones(films, films, 1200)
            render_cinema_personality(films, "sam")
            show_blind_spots(films, {"watched": []}, "test", "demo")
            render_people(films, {"watched": [{"title": "Film 1", "year": 2000}]}, "test", "Directors")

        def get(path, key, **params):
            if path.startswith("person/"):
                return {"crew": [dict(movie(i, f"Film {i}"), job="Director") for i in (1, 2)]}
            if path == "discover/movie":
                return {"results": [movie(20, "Classic")]}
            return movie(20, "Classic")

        with patch("ui.world_cinema.tmdb_get", side_effect=get), patch("ui.people.tmdb_get", side_effect=get):
            app = AppTest.from_function(render, default_timeout=10).run()
            self.assertFalse(app.exception)
            app.button(key="person_2").click().run()
            self.assertEqual(app.selectbox(key="taste_director").value, "2")
            self.assertFalse(app.exception)
            self.assertTrue(any("Film 2" in h.value for h in app.get("html")))
            for label in ("Share milestones", "Share cinema personality", "Share People Story"):
                next(b for b in app.button if b.label == label).click().run()
                self.assertFalse(app.exception)
                self.assertTrue(app.get("download_button"))
            self.assertFalse(any(b.label == "Find cinema blind spots" for b in app.button))
            self.assertFalse(app.exception)
            self.assertTrue(any("Classic" in h.value for h in app.get("html")))

    def test_watchlist_streaming_works_without_ratings(self):
        def render():
            from ui.recommendation_ui import render_watchlist_ranking
            watchlist = [{"title": f"Film {i}", "tmdb_id": i, "year": 2000} for i in (1, 2)]
            profile = {"watched": [], "rated": [], "watchlist": watchlist}
            render_watchlist_ranking(profile, "test", "test", ("US", [7], False))

        def get(path, key, **params):
            mid = int(path.split("/")[1])
            if path.endswith("providers"):
                name = "Hulu" if mid == 1 else "Max Amazon Channel"
                return {"results": {"US": {"flatrate": [{"provider_name": name, "provider_id": 6 + mid}]}}}
            return movie(mid, f"Film {mid}")

        with patch("ui.recommendation_ui.tmdb_get", side_effect=get):
            app = AppTest.from_function(render).run()
            self.assertFalse(app.exception)
            self.assertEqual(app.dataframe[-1].value["Streaming"].tolist(), ["Hulu"])
            app.toggle[0].set_value(True).run()
            self.assertEqual(app.dataframe[1].value["Add-on channel"].tolist(), ["Max Amazon Channel"])
            app.checkbox[0].check().run()
            self.assertEqual(len(app.dataframe[-1].value), 2)
