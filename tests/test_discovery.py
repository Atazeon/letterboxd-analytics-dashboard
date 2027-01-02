from collections import Counter
from unittest import TestCase
from unittest.mock import patch

import pandas as pd
from streamlit.testing.v1 import AppTest
from test_recommendations import film, movie

from core.movie_metadata import MetadataError
from ui.blind_spots import ESSENTIALS, blind_spots
from ui.people import credit_progress
from ui.recommendation_ui import watchlist_availability
from ui.viewing_milestones import challenges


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
        goals = challenges(diary, 2025)
        self.assertEqual([g[2] for g in goals], [1, 1, 1, 0, 0, 1])
        self.assertEqual(goals[1][1], "Films outside Drama")

    def test_medal_unlocks_follow_first_watches_and_stop_at_platinum(self):
        diary = pd.DataFrame({
            "Name": [str(i) for i in range(201)], "Year": range(1800, 2001),
            "Watched Date": pd.date_range("2025-01-01", periods=201),
            "Countries": ["A,B,C,D,E"] + [str(i) for i in range(200)],
            "Genres": [str(i) for i in range(201)], "Language": [str(i) for i in range(201)],
            "Directors": [f'["{i}"]' for i in range(201)],
        })
        first = challenges(diary.head(1), 2025)
        self.assertEqual(first[0][4], 2)
        self.assertEqual(first[0][5].Name, "0")
        self.assertEqual(first[1][1], "Different genres")
        goals = challenges(diary.iloc[::-1], 2025)
        self.assertEqual(sum(g[4] for g in goals), 24)
        self.assertEqual([g[5].Name for g in goals], ["15", "14", "110", "59", "14", "199"])

    def test_director_credits(self):
        credits = {"crew": [dict(movie(i, str(i), year), job="Director") for i, year in [(1, 2000), (1, 2000), (2, 2002), (3, 2028)]],
                   "cast": [movie(4, "Another")]}
        actors = credit_progress(credits, [], "2026-01-01", "Actor")
        self.assertEqual([film["id"] for film, _ in actors], [4])
        rows = credit_progress(credits, [film("1")], "2026-01-01", "Director")
        self.assertEqual([(m["id"], seen) for m, seen in rows], [(2, False), (1, True)])

    def test_blind_spots_exclude_seen_hidden_and_repeated_films(self):
        movies = {i: movie(i, str(i), year=1980, director=1) for i in range(1, 41)}
        movies[3]["belongs_to_collection"] = {"id": 1}
        movies[4]["keywords"] = {"keywords": [{"name": "based on tv series"}]}

        def get(path, **kw):
            if path == "discover/movie":
                return {"results": list(movies.values())}
            return movies[int(path.split("/")[1])]

        rows = blind_spots(get, {1, 2}, Counter(Drama=1), Counter(), 0)
        self.assertEqual(len(rows), 4)
        self.assertTrue(all(len(picks) == 1 for _, _, picks in rows))
        ids = [m["id"] for _, _, picks in rows for m in picks]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertFalse(set(ids) & {1, 2, 3, 4})
        refreshed = blind_spots(get, {1, 2}, Counter(Drama=1), Counter(), 1)
        self.assertNotEqual(rows[1][0], refreshed[1][0])
        self.assertNotEqual(rows[0][0], refreshed[0][0])

    def test_refresh_advances_popular_films_even_with_many_watched(self):
        def get(path, **kw):
            if path == "discover/movie":
                if kw["sort_by"] != "vote_count.desc":
                    return {}
                mid = kw["page"] + 100
                return {"results": [movie(mid, str(mid))], "total_pages": 20}
            mid = int(path.split("/")[1])
            return movie(mid, str(mid), director=mid)

        def popular(turn):
            rows = blind_spots(get, {101, 102, 103}, Counter(), Counter(), turn)
            return [m["id"] for m in rows[0][2]]

        self.assertEqual(popular(0), [104, 105, 106, 107, 108])
        self.assertEqual(popular(1), [109, 110, 111, 112, 113])

    def test_essential_progress_survives_lookup_failure_and_refresh(self):
        def render():
            import pandas as pd

            from ui.blind_spots import ESSENTIALS, show_blind_spots
            films = pd.DataFrame([dict(TMDB_ID=ESSENTIALS[0]["id"], Year=1921, Rating=None,
                                       Genres=None, Countries=None)])
            show_blind_spots(films, {"watched": []}, "key", "test")

        self.assertEqual(len({m["id"] for m in ESSENTIALS}), 100)
        with patch("ui.blind_spots.tmdb_get", side_effect=MetadataError("offline")), patch(
            "ui.blind_spots.read_feedback", return_value={ESSENTIALS[1]["id"]}
        ):
            app = AppTest.from_function(render).run(timeout=10)
            self.assertFalse(app.exception)
            self.assertTrue(app.warning)
            self.assertFalse(app.info)
            app.button[0].click().run(timeout=10)
            app.toggle[0].set_value(True).run(timeout=10)
            self.assertFalse(app.exception)
            html = "".join(h.value for h in app.get("html"))
            self.assertIn("1 / 100", html)
            self.assertEqual(html.count("letterboxd.com/tmdb/"), 98)

    def test_blind_spot_cache_follows_profile_and_refresh(self):
        def render():
            import pandas as pd
            import streamlit as st

            from ui.blind_spots import show_blind_spots
            films = pd.DataFrame([dict(TMDB_ID=5, Year=2000, Genres="Drama", Countries="US")])
            show_blind_spots(films, {"watched": []}, "key", st.radio("Profile", ["a", "b"]))

        with patch("ui.blind_spots.blind_spots", return_value=[]) as find:
            app = AppTest.from_function(render).run(timeout=10)
            self.assertTrue(app.info)
            app.toggle[0].set_value(True).run()
            self.assertEqual(find.call_count, 1)
            app.button[0].click().run()
            self.assertEqual(find.call_count, 2)
            app.radio[0].set_value("b").run()
            self.assertFalse(app.exception)
            self.assertEqual(find.call_count, 3)

    def test_streaming_outage_keeps_selection_until_retry(self):
        def render():
            import streamlit as st

            from ui.recommendation_ui import streaming_blocked, streaming_filters
            st.session_state.setdefault("preferred_streaming", {"region": "US", "services": ["Netflix"]})
            region, ids, free = streaming_filters("test", "region")
            if not streaming_blocked(ids):
                st.write(str(ids))

        with patch("ui.recommendation_ui.tmdb_get", side_effect=MetadataError("offline")) as lookup, patch(
            "ui.recommendation_ui.provider_plans", return_value={}
        ):
            app = AppTest.from_function(render).run(timeout=10)
            self.assertTrue(app.warning)
            self.assertEqual(app.multiselect[0].value, ["Netflix"])
            lookup.side_effect = [
                {"results": [{"iso_3166_1": "US", "english_name": "United States"}]},
                {"results": [{"provider_name": "Netflix", "provider_id": 8}]},
            ]
            app.button[0].click().run()
            self.assertFalse(app.exception)
            self.assertFalse(app.warning)
            self.assertEqual(app.markdown[-1].value, "[8]")

    def test_more_picks_only_renders_new_cards(self):
        def render():
            import streamlit as st

            from ui.recommendation_ui import render_movie_batches
            movies = [{"id": i, "title": str(i)} for i in range(8)]
            saved = st.session_state.setdefault("saved", {"result": {"movies": movies}})
            render_movie_batches(saved, [], "test", "example", display=st.radio("Style", ["Show ratings", "Hide ratings"]))

        with patch("ui.recommendation_ui.movie_card", return_value="<article>Film</article>") as card:
            app = AppTest.from_function(render).run(timeout=10)
            self.assertEqual(card.call_count, 4)
            app.button[0].click().run()
            self.assertFalse(app.exception)
            self.assertEqual(card.call_count, 8)
            app.radio[0].set_value("Hide ratings").run()
            self.assertEqual(card.call_count, 16)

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

            from ui.blind_spots import show_blind_spots
            from ui.overview import render_achievements
            from ui.people import render_people
            from ui.personality import render_cinema_personality
            films = pd.DataFrame([{"Name": f"Film {i}", "Year": 2000, "Views": 1, "Rating": 4, "Runtime": 120,
                                   "Directors": '{"2":"Sam"}', "Genres": "Drama", "Countries": "US", "TMDB_ID": i,
                                   "Watched Date": pd.Timestamp("2025-05-01"), "Votes": 3000, "Collection": None,
                                   "Poster_URL": None, "Keywords": "[]", "TMDB_Rating": 8, "Language": ["en", "es", "tr"][i % 3]}
                                  for i in range(10)])
            render_achievements(films, films, 1200, "All time", films, [2025])
            render_cinema_personality(films, "sam")
            show_blind_spots(films, {"watched": []}, "test", "demo")
            render_people(films, {"watched": [{"title": "Film 1", "year": 2000}]}, "test", "Directors")

        def get(path, key, **params):
            if path.startswith("person/"):
                return {"crew": [dict(movie(i, f"Film {i}"), job="Director") for i in (1, 2)]}
            if path == "discover/movie":
                return {"results": [movie(20, "Classic")]}
            return movie(20, "Classic")

        with patch("ui.blind_spots.tmdb_get", side_effect=get), patch("ui.people.tmdb_get", side_effect=get):
            app = AppTest.from_function(render, default_timeout=10).run()
            self.assertFalse(app.exception)
            app.button(key="person_2").click().run()
            self.assertEqual(app.selectbox(key="taste_director").value, "2")
            self.assertFalse(app.exception)
            self.assertTrue(any("Film 2" in h.value for h in app.get("html")))
            for label in ("Share achievements", "Share cinema personality", "Share People Story"):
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
