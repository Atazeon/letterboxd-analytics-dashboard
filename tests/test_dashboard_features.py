import unittest

import pandas as pd

from core.pairing import compare_ratings
from ui.recommendation_ui import watch_options
from core.recommendations import rank_movies
from storage.saved_profiles import export_timestamp, older_export_warning
from test_recommendations import film, movie


class DashboardFeatureTests(unittest.TestCase):
    def test_export_age_and_legacy_fallback(self):
        diary = pd.DataFrame({"Watched Date": pd.to_datetime(["2026-01-01"])})
        saved = {"exported_at": "2026-01-02T18:10", "diary": [{"Watched Date": "2026-01-02"}]}
        timestamp = export_timestamp("letterboxd-demo-2026-01-02-18-09-utc (1).zip")
        self.assertEqual(timestamp, "2026-01-02T18:09")
        self.assertTrue(older_export_warning(timestamp, diary, saved))
        self.assertIsNone(older_export_warning("2026-01-03T10:00", diary, saved))
        self.assertTrue(older_export_warning(None, diary, saved))
        self.assertIsNone(older_export_warning(None, diary, {}))

    def test_shared_favorites_never_repeat_in_differences(self):
        left = {"rated": [film("Se7en", rating=4), film("12 Angry Men", rating=5)]}
        right = {"rated": [film("Se7en", rating=5), film("12 Angry Men", rating=4)]}
        score, favorites, differences = compare_ratings([left, right])
        self.assertEqual(score, (78, 2))
        self.assertEqual(len(favorites), 2)
        self.assertEqual(differences, [])
        for i in range(5):
            left["rated"].append(film(str(i), rating=3))
            right["rated"].append(film(str(i), rating=3.5))
        _, favorites, differences = compare_ratings([left, right])
        self.assertEqual(len(differences), 5)
        self.assertTrue(set(favorites).isdisjoint(differences))

    def test_compatibility(self):
        left = {"rated": [film("A"), film("B"), film("C")]}
        right = {"rated": [film("A"), film("B", rating=0.5), film("C", year=2001)]}
        score, favorites, differences = compare_ratings([left, right])
        self.assertEqual(score, (50, 2))
        self.assertEqual(favorites, [("A (2000)", 5, 5)])
        self.assertEqual(differences, [("B (2000)", 5, 0.5)])
        self.assertEqual(compare_ratings([left, {"rated": []}]), (None, [], []))

    def test_personalized_director_reason(self):
        rated = [(movie(1, "A"), 5), (movie(2, "B"), 4.5)]
        picks = rank_movies([movie(3, "C")], rated, 3, {}, set(), set())
        self.assertIn("2 films directed by Director 1 at least 4.5 stars", picks[0]["reasons"][0])

    def test_logo_and_text_fallback(self):
        provider = {"provider_name": "Service", "logo_path": "/logo.jpg", "provider_id": 1}
        options = watch_options(1, "US", "", {"flatrate": [provider], "rent": [provider, {"provider_name": "Other"}]})
        self.assertEqual(options.count("/logo.jpg"), 1)
        self.assertIn('alt="Service"', options)
        self.assertIn("Other", options)
