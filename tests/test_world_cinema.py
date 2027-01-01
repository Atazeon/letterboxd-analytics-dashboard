from unittest import TestCase
from unittest.mock import patch

import pandas as pd

from core.recommendations import recommend
from test_recommendations import film, movie
from ui.world_cinema import rankings
from ui.people import ranked_people


class WorldTests(TestCase):
    def test_country_coverage_and_discovery(self):
        from ui.world_cinema import CONTINENTS, COUNTRIES, discovery_options

        codes = " ".join(CONTINENTS.values()).split()
        self.assertCountEqual(codes, list(COUNTRIES))
        films = pd.DataFrame({"Countries": ["JP", "JP,CA", "FR", "US"],
                              "Genres": ["Animation, Family", "Animation", "Comedy", "Comedy"],
                              "Rating": [5, 4, 4.5, 2]})
        options = discovery_options(films, rankings(films, "Countries"), "US")
        self.assertEqual(len(options), 3)
        self.assertIn("2 animation", options["JP"])
        self.assertIn("Revisit", options["FR"])
        self.assertNotIn("US", options)
        self.assertTrue(any("New to you" in reason for reason in options.values()))

    def test_world_story_and_country_navigation(self):
        from io import BytesIO
        from PIL import Image
        from streamlit.testing.v1 import AppTest
        from ui.presentation import DEFAULT_PALETTE
        from ui.wrapped_story import Tile, post_png

        def render():
            import pandas as pd
            from ui.world_cinema import render_world_cinema
            films = pd.DataFrame({"Countries": ["JP", "US", "US"], "Genres": ["Drama"] * 3,
                                  "Rating": [5, 4, 4], "Year": [2000] * 3, "Poster_URL": [None] * 3,
                                  "Directors": ['{"1":"Sam"}'] * 3, "Name": ["One", "Two", "Three"]})
            render_world_cinema(films, {"watched": []}, "test", "key", "test", "tester")

        app = AppTest.from_function(render, default_timeout=15).run()
        self.assertFalse(app.exception)
        for mode in ("Highest rated", "Unexplored", "Most watched"):
            app.selectbox[0].select(mode).run()
            self.assertFalse(app.exception)
        app.button(key="rank_JP").click().run()
        self.assertEqual(app.selectbox(key="world_country_test").value, "JP")
        self.assertTrue(any("One (2000)" in h.value for h in app.get("html")))
        with patch("ui.world_cinema.recommend", return_value={"movies": [], "notes": []}) as search:
            app.button(key="explore_KR").click().run()
            self.assertFalse(app.exception)
            self.assertEqual(search.call_args.kwargs["country"], "KR")
        next(b for b in app.button if b.label == "Share World Cinema").click().run()
        app.checkbox(key="World Cinema_username_tester").check().run()
        self.assertFalse(app.exception)
        self.assertTrue(app.get("download_button"))
        films = pd.DataFrame({"Name": ["One"], "Poster_URL": ["mock"], "Countries": ["JP"], "Rating": [5]})
        with patch("ui.wrapped_story.poster", return_value=Image.new("RGB", (262, 393), "red")):
            png = post_png("World Cinema", "", [Tile("One", "mock")], "@test", DEFAULT_PALETTE, 1920,
                           countries=rankings(films, "Countries"))
        image = Image.open(BytesIO(png))
        self.assertEqual(image.size, (1080, 1920))
        self.assertEqual(image.getpixel((540, 1450)), (255, 0, 0))

    def test_coproductions_directors_and_rating_threshold(self):
        films = pd.DataFrame({
            "Countries": ["CA,US,CA", "CA", "CA", "US", None],
            "Actors": ['{"3":"Alex"}', '{"3":"Alex"}', '{"3":"Alex","4":"Sam"}', '{"3":"Alex"}', None],
            "Directors": ['{"1":"Sam","2":"Sam"}', '{"1":"Sam"}', '{"1":"Sam"}', '{}', None],
            "Rating": [5, 3, 4, None, 4], "Views": [8, 1, 2, 1, 1],
        })
        countries = rankings(films, "Countries")
        directors = rankings(films, "Directors")
        self.assertEqual(countries.loc["CA", "Films"], 3)
        self.assertEqual(countries.loc["US", "Rated"], 1)
        self.assertEqual(countries.loc["US", "Films"], 2)
        self.assertEqual(directors.loc["1", "Average"], 4)
        self.assertEqual(directors.loc["2", "Films"], 1)
        actors = rankings(films, "Actors")
        self.assertEqual(actors.loc["3", "Films"], 4)
        self.assertEqual(actors.loc["3", "Average"], 4)
        for stats, key in [(countries, "CA"), (directors, "1"), (actors, "3")]:
            self.assertEqual(list(ranked_people(stats, "Average").index), [key])

    def test_country_picks_exclude_seen_and_unrelated_productions(self):
        rated = film("Favorite")
        profile = {"rated": [rated], "watched": [rated, film("Seen")], "watchlist": []}
        movies = [movie(i, title) for i, title in enumerate(["Favorite", "Seen", "Choice", "Other", "Second"], 1)]
        for item in movies:
            item["production_countries"] = [{"iso_3166_1": "FR" if item["id"] == 4 else "JP"}]

        def get(path, **params):
            if path == "search/movie":
                return {"results": movies[:1]}
            if path == "discover/movie":
                self.assertEqual(params["with_origin_country"], "JP")
                return {"results": movies}
            return movies[int(path.split("/")[1]) - 1]

        picks = recommend(profile, get, candidate_pool=True, country="JP")
        self.assertEqual({m["id"] for m in picks["movies"]}, {3, 5})

    def test_country_search_can_show_a_single_unfamiliar_film_without_ratings(self):
        from core.recommendations import recommendation_batch
        item = dict(movie(9, "Independent film"), origin_country=["SN"], vote_count=2)

        def get(path, **params):
            if path == "discover/movie":
                return {"results": [item] if params["vote_count.gte"] == 1 else []}
            self.assertEqual(path, "movie/9")
            return item

        profile = {"watched": [], "rated": [], "watchlist": []}
        picks = recommend(profile, get, country="SN", candidate_pool=True)["movies"]
        self.assertEqual([m["id"] for m in picks], [9])
        self.assertEqual(recommendation_batch(picks, []), [])
        self.assertEqual(recommendation_batch(picks, [], allow_partial=True), picks)
        self.assertFalse(recommendation_batch(picks, picks, allow_partial=True))

    def test_country_picker_supports_revisits_and_new_countries(self):
        from streamlit.testing.v1 import AppTest

        def render():
            import pandas as pd
            from ui.world_cinema import country_picker
            country_picker(pd.DataFrame(index=["JP"]), {"watched": [], "rated": []}, "test", "key", "test")

        with patch("ui.world_cinema.recommend", return_value={"movies": [], "notes": ["No matches"]}) as search:
            app = AppTest.from_function(render).run()
            self.assertFalse(app.exception)
            self.assertIn("Japan", app.selectbox[0].options)
            app.selectbox[0].select("JP").run()
            app.button[0].click().run()
            self.assertEqual(search.call_args.kwargs["country"], "JP")
            app.button[1].click().run()
            self.assertFalse(app.exception)
            self.assertNotEqual(search.call_args.kwargs["country"], "JP")
            self.assertEqual(search.call_count, 2)

    def test_popular_films_fill_gaps_after_personal_matches(self):
        from core.recommendations import recommendation_batch
        from ui.recommendation_ui import movie_card
        rated = film("Favorite")
        profile = {"watched": [rated], "rated": [rated], "watchlist": []}
        items = [movie(1, "Favorite"), movie(2, "Match")]
        for mid, votes, average in [(3, 2, 10), (4, 9000, 8), (5, 800, 7), (6, 500, 7), (7, 50000, 10)]:
            items.append(dict(movie(mid, f"Other {mid}", director=2, genre=2), vote_count=votes, vote_average=average))
        for item in items:
            item["origin_country"] = ["JP"]

        def get(path, **params):
            if path == "search/movie":
                return {"results": items[:1]}
            if path == "discover/movie":
                return {"results": items}
            return items[int(path.split("/")[1]) - 1]

        result = recommend(profile, get, country="JP", candidate_pool=True, dismissed_ids={7})
        batch = recommendation_batch(result["movies"], [], allow_partial=True)
        self.assertEqual([m["id"] for m in batch[:2]], [2, 4])
        self.assertEqual(len(batch), 4)
        self.assertFalse({1, 7}.intersection(m["id"] for m in result["movies"]))
        html = movie_card(batch[1], None, None, histories=result["histories"])
        self.assertIn("9,000 ratings", html)
        self.assertNotIn("Not enough data", html)
