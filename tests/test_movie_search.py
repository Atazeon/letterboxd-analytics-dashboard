from pathlib import Path
from unittest.mock import Mock, patch

from dashboard_case import DashboardCase
from streamlit.testing.v1 import AppTest
from test_recommendations import movie

from core.movie_metadata import MetadataError, find_movie, rated_movie
from core.recommendations import predict_rating, rank_watchlist, traits
from ui.movie_search import filmography, search_movies


class MovieSearchTests(DashboardCase):
    def test_year_filter_and_numbered_titles(self):
        get = Mock(return_value={"results": []})
        search_movies("Dune (1984)", get)
        get.assert_called_with("search/movie", query="Dune", primary_release_year="1984")
        search_movies("Blade Runner 2049", get)
        get.assert_called_with("search/movie", query="Blade Runner 2049")

    def test_feature_beats_exact_year_short_across_search_and_history(self):
        short = dict(movie(1, "Obsession", 2025, runtime=18), vote_count=1, popularity=1.1)
        feature = dict(movie(2, "Obsession", 2026, runtime=109), vote_count=7077, popularity=54)
        old = dict(movie(3, "Obsession", 1976), vote_count=90000)
        catalog = {m["id"]: m for m in [short, feature, old]}

        def get(path, **params):
            if path == "search/movie":
                return {"results": [{k: v for k, v in m.items() if k != "runtime"} for m in catalog.values()]}
            return catalog[int(path.split("/")[1])]

        self.assertEqual(find_movie("Obsession", 2025, get)["id"], 2)
        self.assertEqual(rated_movie("Obsession", 2025, get)["runtime"], 109)
        self.assertEqual([m["id"] for m in search_movies("Obsession (2025)", get)], [2, 1])
        self.assertEqual(find_movie("Obsession", 1976, get)["id"], 3)
        short.update(vote_count=3500, popularity=40)
        self.assertEqual(find_movie("Obsession", 2025, get)["id"], 1)

    def test_own_rating_is_visible_but_cannot_change_prediction(self):
        target = movie(1, "Target")
        history = {2: ("Similar", 2, traits(movie(2, "Similar")), None)}
        score = predict_rating(target, history).stars
        self.assertEqual(score, 2)
        history[1] = ("Target", 5, traits(target), None)
        repeated = predict_rating(target, history)
        self.assertEqual(score, repeated.stars)
        self.assertIn("5 ★", repeated.reasons[0])

    def test_director_outweighs_genre_and_unrelated_films_do_not_count(self):
        target = movie(1, "Target", director=10)
        history = {2: ("Unrelated", 5, traits(movie(2, "Unrelated", genre=4, director=2)), None)}
        self.assertIsNone(predict_rating(target, history)[0])
        history[3] = ("Same director", 5, traits(movie(3, "Same director", director=10, genre=3)), None)
        history[4] = ("Same genre", 1, traits(movie(4, "Same genre", director=20)), None)
        prediction = predict_rating(target, history)
        self.assertEqual(prediction.stars, 3.9)
        self.assertIn("Same director", prediction.reasons[0])
        self.assertIn("2 related films", prediction.reasons[1])

    def test_prediction_uses_full_rating_scale_and_excludes_self(self):
        target = movie(1, "Target")
        history = {1: ("Target", 5, traits(target), None)}
        self.assertIsNone(predict_rating(target, history)[0])
        for rating in (0.5, 2, 3.5, 4, 4.5, 5):
            history[2] = ("Similar", rating, traits(target), None)
            self.assertEqual(predict_rating(target, history)[0], rating)

    def test_weak_genre_match_is_pulled_toward_personal_average(self):
        target = movie(1, "Target")
        history = {2: ("Similar", 5, traits(movie(2, "Similar", director=2)), None),
                   3: ("Other", 1, traits(movie(3, "Other", genre=2, director=3)), None)}
        self.assertEqual(predict_rating(target, history)[0], 3.7)

    def test_adjusted_community_prediction_and_fallbacks(self):
        target = dict(movie(1, "Target"), vote_count=50, vote_average=6)
        similar = traits(target)
        history = {i: ("Similar", 4, similar, 4.5) for i in range(2, 7)}
        self.assertEqual(predict_rating(target, history)[0], 2.8)
        history[1] = ("Target", 5, similar, 3)
        self.assertEqual(predict_rating(target, history)[0], 2.8)
        for fields in ({"vote_count": 49}, {"vote_average": 0}, {"vote_average": None}):
            self.assertEqual(predict_rating(dict(target, **fields), history)[0], 4)
        history[2] = ("Similar", 4, similar, None)
        self.assertEqual(predict_rating(target, history)[0], 4)

    def test_theme_adjustment_uses_personal_gaps_and_excludes_target(self):
        target = dict(movie(1, "Target"), vote_average=6)
        ordinary = traits(target)
        target["keywords"] = {"keywords": [{"id": 7, "name": "time loop"}]}
        themed = traits(target)
        history = {i: ("Other", 3, ordinary, 3) for i in range(2, 6)}
        history[6] = ("Related", 3, themed, 1)
        self.assertEqual(predict_rating(target, history)[0], 4.3)
        history[1] = ("Target", 1, themed, 5)
        self.assertEqual(predict_rating(target, history)[0], 4.3)
        history[6] = ("Related", 3, themed, 5)
        self.assertEqual(predict_rating(target, history)[0], 1.7)
        history[6] = ("Related", 3, themed, None)
        self.assertEqual(predict_rating(target, history)[0], 3)
        history[6] = ("Other", 3, ordinary, 5)
        self.assertEqual(predict_rating(target, history)[0], 2.7)

    def test_filmography_combines_roles_and_excludes_unrelated_credits(self):
        cast = [movie(1, "First"), movie(1, "First"), movie(2, "Second", 2020)]
        crew = [dict(cast[0], job="Director"), dict(movie(3, "Third"), job="Editor"),
                dict(movie(4, "Fourth"), job="Director")]
        films = filmography({"cast": cast, "crew": crew})
        self.assertEqual([film["id"] for film in films], [2, 1, 4])
        self.assertEqual(films[1]["roles"], {"Actor", "Director"})
        self.assertEqual(films[2]["roles"], {"Director"})

    def test_people_search_opens_movie_and_keeps_selection(self):
        def get(path, api_key, **params):
            return {
                "search/person": {"results": [{"name": "Sam", "id": 5}, {"name": "Sam", "id": 6}]},
                "person/5/movie_credits": {"cast": []},
                "person/6/movie_credits": {"crew": [dict(movie(7, "Choice"), job="Director")]},
                "movie/7": movie(7, "Choice"),
            }[path]

        with patch("ui.movie_search.tmdb_get", side_effect=get), patch("ui.recommendation_ui.match_history", return_value={}), \
                patch("ui.recommendation_ui.tmdb_get", return_value={}), patch.dict("os.environ", {"TMDB_API_KEY": "test"}):
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "dashboard.py")).run()
            next(b for b in app.button if b.label == "Try Atazeon’s example").click().run()
            app.button(key="nav_search").click().run()
            next(c for c in app.get("button_group") if c.key == "search_kind").set_value("Actors and directors").run()
            next(t for t in app.text_input if t.label == "Name").set_value("Sam")
            next(b for b in app.button if b.label == "Search").click().run()
            self.assertTrue(any("No acting" in i.value for i in app.info))
            next(c for c in app.selectbox if c.label == "People").select(6).run()
            next(c for c in app.selectbox if c.label.startswith("Filmography")).select(7).run()
            self.assertFalse(app.exception)
            self.assertTrue(any("Choice (2000)" in h.value for h in app.get("html")))
            next(b for b in app.button if b.label == "Back").click().run()
            self.assertEqual(app.session_state["page"], "Dashboard")
            app.button(key="nav_search").click().run()
            self.assertTrue(any("Choice (2000)" in h.value for h in app.get("html")))

    def test_search_with_remakes_and_no_results(self):
        films = [movie(1, "Dune", 2021), movie(2, "Dune", 1984)]

        def get(path, key, **params):
            if path == "search/movie":
                return {"results": films if params["query"] == "Dune" else []}
            return films[int(path.split("/")[1]) - 1]

        history = {3: ("Another film", 5, traits(movie(3, "Another film")), None)}
        with patch("ui.movie_search.tmdb_get", side_effect=get), patch("ui.recommendation_ui.match_history", return_value=history) as load, \
                patch("ui.recommendation_ui.tmdb_get", return_value={}), patch.dict("os.environ", {"TMDB_API_KEY": "test"}):
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "dashboard.py")).run()
            next(b for b in app.button if b.label == "Try Atazeon’s example").click().run()
            app.button(key="nav_search").click().run()
            self.assertEqual(app.session_state["page"], "Film search")
            self.assertFalse(any(b.label == "Find recommendations" for b in app.button))
            def search(value):
                next(box for box in app.text_input if box.label == "Film title").set_value(value)
                next(b for b in app.button if b.label == "Search").click().run()
                self.assertFalse(app.exception)

            search("Dune")
            self.assertTrue(any("Predicted rating" in h.value and "5.0 / 5 ★" in h.value and "Dune (2021)" in h.value for h in app.get("html")))
            self.assertTrue(any("Estimated range · 4.5–5 ★" in h.value for h in app.get("html")))
            next(box for box in app.selectbox if box.label == "Search results").select(2).run()
            self.assertFalse(app.exception)
            self.assertTrue(any("Dune (1984)" in h.value for h in app.get("html")))
            next(b for b in app.button if b.label == "Find similar films").click().run()
            self.assertTrue(any(h.value == "Films like Dune (1984)" for h in app.subheader))
            self.assertFalse(any(c.label == "Allow rewatches" for c in app.checkbox))
            with patch("ui.recommendation_ui.recommend", return_value={"movies": [], "notes": []}) as picks:
                next(b for b in app.button if b.label == "Show similar films").click().run()
                self.assertEqual(picks.call_args.kwargs["similar"], (2, "Dune (1984)"))
            load.assert_called_once()
            app.button(key="nav_search").click().run()
            self.assertTrue(any("Dune (1984)" in h.value for h in app.get("html")))
            search("Missing")
            self.assertTrue(any("No films found" in m.value for m in app.info))
            self.assertFalse(any("Predicted rating" in h.value for h in app.get("html")))

    def test_limited_ranges_respect_scale_and_exclude_self(self):
        target = movie(1, "Target")
        for rating, expected in [(0.5, "0.5–1 ★"), (3, "2.5–3.5 ★"), (5, "4.5–5 ★")]:
            history = {i: ("Similar", rating, traits(target), None) for i in range(1, 6)}
            self.assertEqual(predict_rating(target, history).estimated_range, expected)
            history[6] = history[2]
            self.assertFalse(predict_rating(target, history).estimated_range)
        self.assertFalse(predict_rating(target, {}).estimated_range)

    def test_full_watchlist_keeps_missing_and_unrelated_films(self):
        films = [{"title": str(i), "year": 2000, "tmdb_id": i} for i in range(1, 31)]
        history = {100: ("Liked", 5, traits(movie(100, "Liked")), None),
                   101: ("Disliked", 1, traits(movie(101, "Disliked", director=2, genre=2)), None)}

        def get(path, **params):
            i = int(path.split("/")[1])
            if i == 1:
                raise MetadataError("Unavailable")
            group = 3 if i == 2 else 2 if i == 3 else 1
            return movie(i, str(i), director=group, genre=group)

        rows = rank_watchlist(films, history, get)
        self.assertEqual(len(rows), 30)
        self.assertEqual([row["Film"] for row in rows[-3:]], ["3 (2000)", "1 (2000)", "2 (2000)"])
        self.assertGreater(rows[0]["Predicted rating"], rows[-3]["Predicted rating"])
        self.assertIsNone(rows[-1]["Predicted rating"])
        self.assertTrue(rows[0]["Estimated range"])
        self.assertEqual(len(rank_watchlist(films, {}, get)), 30)
        retry = Mock(return_value=movie(1, "1"))
        recovered = rank_watchlist([row["retry"] for row in rows if row["retry"]], history, retry, rows)
        retry.assert_called_once()
        self.assertEqual(len(recovered), 30)
        self.assertFalse(any(row["retry"] for row in recovered))

    def test_watchlist_table_opens_directly_and_reuses_results(self):
        def render():
            from ui.recommendation_ui import render_watchlist_ranking
            profile = {"rated": [], "watchlist": [{"title": "Dune", "year": 2021, "tmdb_id": 1}]}
            render_watchlist_ranking(profile, "viewer", "test")

        history = {3: ("Similar", 5, traits(movie(3, "Similar")), None)}
        with patch("ui.recommendation_ui.match_history", return_value=history), patch(
            "ui.recommendation_ui.tmdb_get", return_value=movie(1, "Dune", 2021)
        ) as get:
            app = AppTest.from_function(render).run()
            self.assertFalse(app.toggle)
            self.assertFalse(app.exception)
            self.assertFalse(app.dataframe)
            card = app.get("html")[0].value
            self.assertIn("Dune (2021)", card)
            self.assertIn("4.5–5 ★", card)
            self.assertIn("No poster available", card)
            app.run()
            get.assert_called_once()
