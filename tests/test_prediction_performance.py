from threading import Event
from unittest import TestCase
from unittest.mock import Mock, patch

from test_recommendations import film, movie

from core.movie_metadata import MetadataError, parallel_lookup
from core.recommendations import predict_rating, rating_history, watched_movie, watchlist_index
from scripts.prediction_audit import adjust
from ui.people import show_credits
from ui.recommendation_ui import match_history, watchlist_availability


class PredictionPerformanceTests(TestCase):
    def test_index_skips_unrelated_ratings_and_preserves_scores(self):
        films = [movie(i, str(i), genre=i % 20, director=i) for i in range(1000)]
        films[7]["keywords"] = {"keywords": [{"id": 33}]}
        history = rating_history((m, 1 + m["id"] % 5) for m in films)
        index = watchlist_index(history)
        target = dict(movie(2000, "New", director=900), keywords=films[7]["keywords"], release_date=None)
        expected = predict_rating(target, history)
        with patch.object(history, "items", side_effect=AssertionError("Repeated full history scan")):
            self.assertEqual(predict_rating(target, history, index), expected)
        self.assertEqual(predict_rating(films[7], history, index), predict_rating(films[7], history))
        self.assertEqual(adjust(3.7, [4.5]), 3.9)

    def test_one_shared_genre_cannot_give_high_confidence(self):
        history = rating_history((movie(i, str(i), director=i), 4) for i in range(20))
        target = movie(50, "New", director=90)
        self.assertEqual(predict_rating(target, history).confidence, "Moderate")
        history.update(rating_history((movie(i, str(i), director=90), 4) for i in range(5)))
        self.assertEqual(predict_rating(target, history).confidence, "High")

    def test_year_collision_and_confirmed_id(self):
        candidate = movie(1, "Same", 2001)
        self.assertFalse(watched_movie(candidate, [film("Same", 2000)]))
        self.assertTrue(watched_movie(candidate, [film("Same", 2000, tmdb_id=1)]))

    def test_partial_history_and_provider_failures_are_retryable(self):
        ratings = [film(str(i), tmdb_id=i) for i in (1, 2)]
        def lookup(path, **kwargs):
            if path == "movie/1":
                raise MetadataError("Temporary")
            return movie(2, "Two")
        history = match_history(ratings, lookup)
        self.assertTrue(history.incomplete)
        self.assertEqual(list(history), [2])
        cache = {}
        get = Mock(side_effect=[MetadataError("Temporary"), {"results": {}}, {"results": {}}])
        for region, errors in [("US", 1), ("US", 0), ("US", 0), ("GB", 0)]:
            result = watchlist_availability([{"id": 1}], [], region, [], False, get, cache)
            self.assertEqual(result[2], errors)
        self.assertEqual(get.call_count, 3)

    def test_workers_refill_before_slow_item_and_preserve_order(self):
        started = Event()
        def lookup(i):
            if i == 1:
                self.assertTrue(started.wait(5))
            if i == 16:
                started.set()
            return next(parallel_lookup(str, [i]))
        self.assertEqual(list(parallel_lookup(lookup, range(30))), list(map(str, range(30))))

    def test_people_use_full_credits_for_displayed_score(self):
        target = movie(9, "New", director=7, genre=3)
        history = rating_history([(movie(1, "One", director=7), 5)])
        summary = {"id": 9, "title": "New", "genre_ids": [3]}
        with patch("ui.people.st") as st, patch("ui.people.poster_limit", return_value=5), \
                patch("ui.people.tmdb_get", return_value=target) as fetch, \
                patch("ui.people.prediction_history", return_value=history):
            st.toggle.return_value = False
            show_credits([(summary, False)], {"rated": [film("One")]}, "42", "Actor", "Actors", "context", "key", set())
            self.assertIn(predict_rating(target, history).label, st.html.call_args.args[0])
            fetch.assert_called_once()
