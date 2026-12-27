from unittest import TestCase
from unittest.mock import patch

import pandas as pd

from recommendations import recommend
from test_recommendations import film, movie
from world_cinema import leaderboard, rankings


class WorldTests(TestCase):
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
            with patch("world_cinema.st.dataframe") as table:
                leaderboard(stats, "Name", True)
                self.assertEqual(list(table.call_args.args[0].index), [key])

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
