from datetime import date, datetime
from unittest import TestCase
from unittest.mock import Mock, patch

import pandas as pd
from streamlit.testing.v1 import AppTest
from test_recommendations import film, movie

from core.diary_data import (
    add_known_metadata,
    diary_films,
    film_library,
    normalize_diary,
)
from core.export_profile import make_profile
from core.movie_metadata import MetadataError, matching_movies
from core.recommendations import recommend
from ui.film_wrapped import wrapped_summary
from ui.franchise_tracker import franchise_progress
from ui.personality import compare_ratings
from ui.viewing_milestones import viewing_milestones


class ReliabilityTests(TestCase):
    def test_localized_title_in_release_year_beats_adjacent_remake(self):
        original = movie(1, "Original", 2000)
        remake = movie(2, "Translated", 2001)
        others = [movie(i, f"Other {i}") for i in range(3, 7)]
        def get(path):
            return {"titles": [{"title": "Translated"}]} if path == "movie/1/alternative_titles" else {}
        ranked = matching_movies("Translated", 2000, [remake, *others, original], get)
        self.assertEqual(ranked, [original, remake])

    def test_franchise_lookup_skips_known_unrated_films_and_honors_override(self):
        profile = {"watched": [film("A"), film("B", tmdb_id=3)], "rated": []}
        get = Mock(return_value=movie(3, "B"))
        known = {"a:2000": (1, None), "b:2000": (2, None)}
        self.assertEqual(franchise_progress(profile, get, "2026-01-01", {}, known), ([], 0))
        self.assertEqual([call.args[0] for call in get.call_args_list], ["movie/3"])

    def test_partial_results_are_not_cached_as_complete(self):
        seed = movie(1, "A")
        picks = [movie(i, str(i)) for i in range(2, 11)]
        seed["recommendations"] = {"results": picks}
        profile = {"rated": [film("A")], "watched": [film("A")], "watchlist": []}
        cache = {}
        def get(path, **params):
            if path == "search/movie":
                return {"results": [seed]}
            if path == "movie/1":
                return seed
            if path == "movie/2" and failing:
                raise MetadataError("Unavailable")
            return picks[int(path.split("/")[1]) - 2]
        failing = True
        self.assertTrue(recommend(profile, get, cache=cache)["movies"])
        self.assertNotIn("pools", cache)
        failing = False
        recommend(profile, get, cache=cache)
        self.assertIn(2, cache["pools"][0]["candidates"])

    def test_group_rejects_stale_profiles(self):
        def render():
            from ui.pairing_ui import render_pairing
            render_pairing("key")
        app = AppTest.from_function(render)
        app.session_state["movie_pair"] = {"names": ("a", "b"), "records": [({}, datetime(2026, 1, 1))] * 2, "revision": 0}
        with patch("ui.pairing_ui.profile_store") as store:
            store.return_value.revision = 1
            store.return_value.versions_current.return_value = False
            app.run()
        self.assertFalse(app.exception)
        self.assertNotIn("movie_pair", app.session_state)
        self.assertIn("profile changed", app.info[0].value)

    def test_consistent_rewatches_and_period_totals(self):
        diary = normalize_diary(pd.DataFrame({
            "Name": ["Amélie", "Amelie", "Other"], "Year": [2001, 2001, 2010],
            "Watched Date": ["2025-01-01", "2025-02-01", "2025-03-01"], "Rating": [3, 5, 4]}))
        films = film_library(diary, make_profile(diary))
        films["Runtime"] = [90, 120]
        films["TMDB_Rating"] = [8, 8]
        entries = add_known_metadata(diary, films)
        period = diary_films(entries)
        minutes = (period.Runtime * period.Views).sum()
        record = viewing_milestones(entries, period, minutes)
        wrapped = wrapped_summary(entries, date(2025, 1, 1), date(2025, 12, 31))
        self.assertEqual(wrapped["minutes"], 330)
        self.assertEqual(record[2][1], wrapped["minutes"] / 60)
        self.assertEqual(record[0][1], wrapped["unique"])
        self.assertEqual(wrapped["viewings"], 3)
        self.assertEqual(compare_ratings(films).Rating.mean(), period.Rating.mean())
