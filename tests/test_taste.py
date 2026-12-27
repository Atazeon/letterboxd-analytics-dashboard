import unittest
from datetime import date
from unittest.mock import patch

from diary_insights import favorite_details, hidden_gems, taste_summary
from pairing import recommend_pair
from recommendations import matches_mood, recommend
from test_recommendations import film, movie


class TasteTests(unittest.TestCase):
    def test_favorites_and_vote_boundaries(self):
        rated = [film(str(i), year=1990 + i, rating=4) for i in range(4)] + [film("Low", rating=3.5)]
        votes = [0, 1, 999, 1000]

        def details(title, year, get, movie_id=None):
            info = movie(int(title), title, year)
            return {**info, "vote_count": votes[int(title)], "popularity": 2}

        with patch("diary_insights.rated_movie", side_effect=details):
            favorites = favorite_details(rated, "test")
        self.assertEqual([f["title"] for f in hidden_gems(favorites)], ["1", "2"])

    def test_preferences_count_favorite_films_once_without_duplicate_directors(self):
        import pandas as pd
        films = pd.DataFrame({"Rating": [5, 4, 3, None], "Year": [1990, 1999, 2001, 2002],
                              "Genres": ["Drama, Comedy", "Drama", "Horror", "Comedy"], "Views": [3, 1, 1, 2]})
        self.assertEqual(taste_summary(films), {"Genres": {"Drama": 2, "Comedy": 1}, "Decades": {"1990s": 2}})

    def test_recency_popularity_and_trending(self):
        base = dict(id=1, rating=4, votes=123, popularity=9, release_date="2024-02-29", title="Quiet")
        entries = [base, dict(base, id=2), dict(base, popularity=10), dict(base, release_date="2024-03-01"),
                   dict(base, release_date=None), dict(base, popularity=None), dict(base, rating=3.5)]
        self.assertEqual(hidden_gems(entries, {2}, date(2024, 8, 31)), [base])

    def test_comforting_is_quieter_than_feel_good(self):
        comedy = movie(1, "Comedy", genre=35)
        self.assertFalse(matches_mood(comedy, "Comforting"))
        comedy["keywords"] = {"keywords": [{"name": "slice of life"}]}
        self.assertTrue(matches_mood(comedy, "Comforting"))
        comedy["genres"].append({"id": 28})
        self.assertFalse(matches_mood(comedy, "Comforting"))

    def test_similar_picks_use_only_unseen_related_titles_in_prediction_order(self):
        films = {i: movie(i, str(i), genre=i % 2 + 1, director=i % 2 + 1) for i in range(1, 11)}
        profile = {"rated": [film("1", rating=5), film("2", rating=1)],
                   "watched": [film("4")], "watchlist": []}

        def get(path, **params):
            if path == "movie/3":
                return {"similar": {"results": list(films.values())[:8]},
                        "recommendations": {"results": [films[8], films[9]]}}
            return films[int(path.split("/")[1])]

        with patch("recommendations.rated_movie", side_effect=lambda title, *_: films[int(title)]):
            result = recommend(profile, get, similar=(3, "Seed"), candidate_pool=True,
                               dismissed_ids={5}, allow_rewatches=True)
        ids = [m["id"] for m in result["movies"]]
        self.assertEqual(set(ids), {6, 7, 8, 9})
        self.assertEqual(set(ids[:2]), {7, 9})

    def test_mood_uses_genres_exclusions_and_keywords(self):
        self.assertTrue(matches_mood(movie(1, "A", genre=35), "Feel-good"))
        self.assertTrue(matches_mood(movie(1, "A", genre=53), "Suspenseful"))
        self.assertTrue(matches_mood(movie(1, "A", genre=18), "Emotional"))
        self.assertFalse(matches_mood(movie(3, "Animation", genre=16), "Feel-good"))
        hero = movie(4, "Superhero", genre=35)
        hero["keywords"] = {"keywords": [{"name": "superhero"}]}
        self.assertFalse(matches_mood(hero, "Feel-good"))
        dark = movie(2, "B", genre=35)
        dark["genres"].append({"id": 27})
        self.assertFalse(matches_mood(dark, "Feel-good"))
        self.assertTrue(matches_mood(dark, None))
        dark["keywords"] = {"keywords": [{"name": "time loop"}]}
        self.assertTrue(matches_mood(dark, "Mind-bending"))

    def test_mood_applies_after_franchise_substitution_and_in_pairing(self):
        seed = movie(1, "Favorite")
        opener = movie(2, "Opener", genre=27, collection=1)
        sequel = movie(3, "Sequel", genre=35, collection=1)
        comedy = movie(4, "Comedy", genre=35)
        seed["recommendations"] = {"results": [sequel, comedy]}
        catalog = {m["id"]: m for m in (seed, opener, sequel, comedy)}
        profile = {"rated": [film("Favorite")], "watched": [film("Favorite")], "watchlist": []}

        def get(path, **params):
            if path == "search/movie":
                return {"results": [seed]}
            if path == "collection/1":
                return {"parts": [opener, sequel]}
            if path == "discover/movie":
                return {"results": []}
            return catalog[int(path.split("/")[1])]

        for result in (recommend(profile, get, mood="Feel-good"),
                       recommend_pair(("a", "b"), [profile, profile], get, mood="Feel-good")):
            self.assertEqual([m["id"] for m in result["movies"]], [4])

    def test_cinema_personality_requires_enough_ratings_and_cites_examples(self):
        import pandas as pd
        from diary_insights import cinema_personality

        films = pd.DataFrame({
            "Name": [f"Film {i}" for i in range(10)],
            "Rating": [5] * 5 + [3] * 5,
            "Genres": ["Horror, Thriller"] * 5 + ["Comedy"] * 5,
            "Views": [2] * 3 + [1] * 7,
        })
        self.assertEqual(cinema_personality(films.iloc[:9]), [])
        observations = dict(cinema_personality(films))
        self.assertIn("Film 0 (5 ★)", observations["You rate horror higher"])
        self.assertIn("5.00 stars across 5 horror films", observations["You rate horror higher"])
        self.assertNotIn("Films you return to", observations)
        distinct = dict(cinema_personality(films, {"Film 0", "Film 1"}))
        self.assertNotIn("Film 0", distinct["You rate horror higher"])
        self.assertIn("Film 2", distinct["You rate horror higher"])

    def test_rating_personality_uses_only_films_with_both_ratings(self):
        import pandas as pd
        from diary_insights import rating_personality, compare_ratings

        for rating, gap, label in [(4, 0.25, "Generous"), (3.5, -0.25, "Harsh"), (3.75, 0, "Close to average")]:
            films = pd.DataFrame({"Rating": [rating] * 10 + [5, None, 1],
                                  "TMDB_Rating": [7.5] * 10 + [0, 10, "missing"]})
            self.assertEqual(rating_personality(compare_ratings(films)), (10, 12, gap, label))
            self.assertEqual(rating_personality(compare_ratings(films.iloc[1:])), (9, 11, None, None))
