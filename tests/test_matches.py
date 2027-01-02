from unittest.mock import Mock, patch

from dashboard_case import DashboardCase
from streamlit.testing.v1 import AppTest
from test_recommendations import film, movie
from test_upload import HEADER, Upload

from core import movie_metadata as tmdb
from core.pairing import compare_ratings
from core.recommendations import watched_index, watched_movie
from ui.recommendation_ui import match_history


class MatchTests(DashboardCase):
    def test_uncertain_matches_and_override(self):
        short = movie(1, "Obsession", 2025, runtime=14)
        feature = movie(2, "Obsession", 2026)
        get = Mock(return_value={"results": [short, feature]})
        self.assertEqual(tmdb.find_movie("Obsession", 2025, get)["review_reason"], "Multiple candidates")
        get.return_value = {"results": [feature]}
        self.assertEqual(tmdb.find_movie("Obsession", 2025, get)["review_reason"], "Release year differs")
        profile = {"rated": [film("Obsession", 2025)], "watched": [film("Obsession", 2025)]}
        tmdb.apply_matches(profile, {"obsession:2025": 2})
        get.return_value = feature
        self.assertEqual(list(match_history(profile["rated"], get)), [2])
        seen = watched_index(profile["watched"])
        self.assertTrue(watched_movie(feature, seen))
        self.assertFalse(watched_movie(short, seen))
        other = {"rated": [film("Obsession", 2025, tmdb_id=1)]}
        self.assertIsNone(compare_ratings([profile, other])[0])

    def test_cast_keeps_supporting_actors_and_deduplicates_roles(self):
        cast = [{"id": i, "name": f"Actor {i}"} for i in range(1, 8)]
        details = {"credits": {"cast": cast + [cast[-1]]}, "keywords": {"keywords": [{"name": "space"}]}}
        with patch("requests.Session.get", return_value=Mock(status_code=200, json=lambda: details)):
            metadata = tmdb.fetch_movie_metadata("Film", 2020, "cast-test", 123)
        self.assertEqual(metadata["Actors"].count("Actor "), 7)
        self.assertIn("Actor 7", metadata["Actors"])
        self.assertEqual(metadata["Keywords"], '["space"]')

    def test_long_retry_after_blocks_new_requests_but_keeps_cached_data(self):
        busy = Mock(status_code=429, headers={"Retry-After": "60"})
        with patch.object(tmdb, "_retry_at", 0), patch("requests.Session.get", side_effect=[
            Mock(status_code=200, json=lambda: {"id": 1}), busy
        ]) as request:
            tmdb.tmdb_get("movie/1", "retry-test")
            for i in [2, 3]:
                with self.assertRaises(tmdb.MetadataError):
                    tmdb.tmdb_get(f"movie/{i}", "retry-test")
            self.assertEqual(tmdb.tmdb_get("movie/1", "retry-test"), {"id": 1})
            self.assertEqual(request.call_count, 2)

    def test_review_and_rewatch_counts(self):
        upload = Upload((HEADER + "A film,2000,4,2025-01-01\nA film,2000,5,2025-01-02\nOther,2001,4,2024-01-01\n").encode())
        self.enterContext(patch("streamlit.file_uploader", return_value=upload))
        self.enterContext(patch("ui.saved_profile_ui.profile_store", return_value=None))
        self.enterContext(patch.dict("os.environ", {"TMDB_API_KEY": "test"}))
        def details(name, year, key, movie_id=None):
            if name == "Other":
                raise tmdb.MetadataError("Unavailable")
            return {"Runtime": 60 if not movie_id else 120, "Review": "" if movie_id else "Multiple candidates"}
        self.enterContext(patch("core.movie_metadata.fetch_movie_metadata", side_effect=details))
        choice = movie(55, "A film")
        self.enterContext(patch("ui.match_review.tmdb_get", side_effect=lambda path, *args, **kw:
                                {"results": [choice]} if path == "search/movie" else choice))
        app = AppTest.from_file("../dashboard.py", default_timeout=10).run()
        def click(label):
            next(b for b in app.button if b.label == label).click().run()
            self.assertFalse(app.exception)
        click("Open diary")
        self.assertEqual([app.metric[i].value for i in (3, 4, 0)], ["2.0", "2", "3"])
        self.assertTrue(app.warning)
        self.assertFalse(any(b.label == "Film in your export" for b in app.selectbox))
        click("Edit film match")
        next(b for b in app.selectbox if b.label == "Film in your export").select(("A film", 2000)).run()
        click("Search TMDB")
        click("Use this match")
        self.assertEqual(app.metric[3].value, "4.0")
        click("Done")
        self.assertFalse(any(b.label == "Film in your export" for b in app.selectbox))
        next(b for b in app.selectbox if b.label == "Overview period").select("2025").run()
        self.assertEqual([app.metric[i].value for i in (3, 4, 0)], ["4.0", "1", "2"])
        blocks = [item.value for item in app.get("html")]
        self.assertTrue(any("Wednesdays and Thursdays" in block and "1 of 2" in block for block in blocks))
        app.button(key="nav_emoji_events").click().run()
        blocks = [item.value for item in app.get("html")]
        self.assertTrue(any("4.0 of 50" in block and "1 of 50" in block for block in blocks))
        self.assertTrue(any("Longest streak" in h.value and "2 consecutive days" in h.value for h in app.get("html")))
        app.button(key="nav_dashboard").click().run()
        click("View diary entries")
        table = next(block.value for block in app.get("html") if 'class="diary-table"' in block.value)
        self.assertEqual(table.split("<tbody>")[1].count("<tr>"), 2)

    def test_persistent_cache_separates_movie_variants_and_collections(self):
        saved = {}
        cache = Mock(take=saved.get, queue=saved.__setitem__)
        lookups = [("movie/7", {"append_to_response": tmdb.RATED_FIELDS}),
                   ("movie/7", {"append_to_response": tmdb.CANDIDATE_FIELDS}), ("collection/7", {})]
        with patch.object(tmdb, "_persistent", cache), patch("requests.Session.get") as request:
            request.side_effect = [Mock(status_code=200, json=Mock(return_value={"version": i})) for i in range(3)]
            for key in ("before-restart", "after-restart"):
                for i, (path, params) in enumerate(lookups):
                    self.assertEqual(tmdb.tmdb_get(path, key, **params), {"version": i})
            self.assertEqual(request.call_count, 3)

    def test_exact_feature_beats_adjacent_remake_and_ignores_tv(self):
        feature = dict(movie(1, "Echo", 2022), vote_count=10)
        remake = dict(movie(2, "Echo", 2023), vote_count=100000, popularity=9000)
        series = dict(remake, id=3, media_type="tv", release_date="2022-01-01")
        self.assertEqual(tmdb.matching_movies("Echo", 2022, [remake, series, feature], Mock()), [feature, remake])
        long = movie(4, "Echo", 2022, runtime=360)
        get = Mock(side_effect=[{"results": [long]}, long])
        self.assertIn("series", tmdb.rated_movie("Echo", 2022, get)["review_reason"])

    def test_streaming_lookups_refresh_without_expiring_film_metadata(self):
        with patch("core.movie_metadata.time.time", return_value=3600) as clock, patch(
            "requests.Session.get", return_value=Mock(status_code=200, json=lambda: {"results": []})
        ) as request:
            for hour in (1, 1, 2):
                clock.return_value = hour * 3600
                tmdb.tmdb_get("watch/providers/movie", "refresh", watch_region="CA")
                tmdb.tmdb_get("movie/17", "refresh")
            self.assertEqual(request.call_count, 3)
