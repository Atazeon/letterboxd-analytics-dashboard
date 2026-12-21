import unittest
from unittest.mock import patch

from diary_insights import favorite_details, hidden_gems, taste_summary
from pairing import recommend_pair
from recommendations import matches_mood, recommend
from test_recommendations import film, movie


class TasteTests(unittest.TestCase):
    def test_favorites_and_vote_boundaries(self):
        rated = [film(str(i), year=1990 + i, rating=4) for i in range(4)] + [film("Low", rating=3.5)]
        votes = [0, 1, 4999, 5000]

        def details(title, year, get):
            info = movie(int(title), title, year)
            return {**info, "vote_count": votes[int(title)]}

        with patch("diary_insights.rated_movie", side_effect=details):
            favorites = favorite_details(rated, "test")
        groups = taste_summary(favorites)
        self.assertEqual(groups["Decades"], {"1990s": 4})
        self.assertEqual(groups["Genres"], {"Drama": 4})
        self.assertEqual(sum(groups["Directors"].values()), 4)
        self.assertEqual([f["title"] for f in hidden_gems(favorites)], ["1", "2"])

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
