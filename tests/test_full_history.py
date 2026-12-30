import unittest
from unittest.mock import Mock, patch

from core.movie_metadata import fetch_movie_metadata, tmdb_get
from core.pairing import recommend_pair
from core.recommendations import rank_movies, recommend
from test_recommendations import film, movie


class FullHistoryTests(unittest.TestCase):
    def setUp(self):
        self.ratings = [film(f"Movie {i}", rating=value)
                        for i, value in enumerate([5] * 12 + [3] * 6 + [1] * 7)]
        self.watchlist = [film(f"Movie {i}") for i in range(25, 100)]
        self.profile = {"rated": self.ratings, "watched": self.ratings, "watchlist": self.watchlist}
        self.catalog = {i: movie(i, f"Movie {i}") for i in range(101)}
        self.catalog[11]["recommendations"] = {"results": [self.catalog[100]]}
        self.catalog[99].update(vote_average=10, vote_count=100000)

    def get(self, path, **params):
        if path == "search/movie":
            return {"results": [self.catalog[int(params["query"].split()[-1])]]}
        if path == "discover/movie":
            return {"results": []}
        return self.catalog[int(path.split("/")[1])]

    def test_all_ratings_and_watchlist_in_both_modes(self):
        result = recommend(self.profile, self.get, candidate_pool=True)
        self.assertIn("25 of 25", result["notes"][0])
        self.assertTrue({99, 100} <= {item["id"] for item in result["movies"]})
        only = recommend(self.profile, self.get, watchlist_only=True)
        self.assertIn(99, [item["id"] for item in only["movies"]])
        with patch("core.pairing.rank_movies", wraps=rank_movies) as rank:
            recommend_pair(("one", "two"), [self.profile, self.profile], self.get)
            self.assertEqual(rank.call_count, 2)
            for call in rank.call_args_list:
                self.assertEqual({film["id"] for film, _ in call.args[1]}, set(range(25)))
                self.assertEqual(call.args[4], set(range(25, 100)))

    def test_reuse_across_diary_recommendations_and_movie_night(self):
        def request(url, params, **kwargs):
            args = dict(params)
            args.pop("api_key")
            data = self.get(url.split("/3/")[1], **args)
            return Mock(status_code=200, json=Mock(return_value=data))

        def get(path, **params):
            return tmdb_get(path, "history-cache-test", **params)

        with patch("core.movie_metadata.requests.Session.get", side_effect=request) as requests:
            for entry in self.ratings:
                fetch_movie_metadata(entry["title"], entry["year"], "history-cache-test")
            self.assertEqual(requests.call_count, 50)
            recommend(self.profile, get, candidate_pool=True)
            first = requests.call_count
            self.assertEqual(sum("/search/movie" in call.args[0] for call in requests.call_args_list), 100)
            recommend(self.profile, get, candidate_pool=True)
            self.assertEqual(requests.call_count, first)
            recommend_pair(("one", "two"), [self.profile, self.profile], get)
            pair = requests.call_count
            recommend_pair(("one", "two"), [self.profile, self.profile], get)
            self.assertEqual(requests.call_count, pair)
