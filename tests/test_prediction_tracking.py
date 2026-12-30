from datetime import datetime, timezone
from unittest import TestCase
from unittest.mock import patch

from scripts.prediction_audit import compare, report, splits
from core.prediction_tracking import MODEL, snapshot
from test_recommendations import film, movie


def catalog(path, **params):
    if path == "search/movie":
        return {"results": [movie(int(params["query"]), params["query"])]}
    key = int(path.split("/")[1])
    return movie(key, str(key))


def library():
    return {"rated": [film("1")], "watchlist": [film("1"), film("2"), film("3")], "watched": [film("1"), film("3")]}


class PredictionTests(TestCase):
    def test_original_prediction_and_first_later_rating_are_frozen(self):
        profile = library()
        now = datetime(2025, 1, 1, tzinfo=timezone.utc)
        first = snapshot(profile, {}, catalog, now)
        self.assertEqual(first, {"2": {"stars": 5, "at": now.isoformat(), "model": MODEL}})
        profile["rated"][0]["rating"] = 1
        self.assertEqual(snapshot(profile, first, catalog, now), first)
        profile["rated"].append(film("2", rating=4, date="2025-01-01"))
        self.assertEqual(snapshot(profile, first, catalog, now), first)
        profile["rated"][-1]["date"] = "2025-01-02"
        second = snapshot(profile, first, catalog, datetime(2025, 1, 3, tzinfo=timezone.utc))
        self.assertEqual(second["2"], {**first["2"], "actual": 4})
        profile["rated"][-1]["rating"] = 3
        self.assertEqual(snapshot(profile, second, catalog), second)

    def test_holdout_and_same_day_ratings_never_enter_training(self):
        matched = {i: (film(str(i), date=f"2025-01-{min(i, 4):02}"), movie(i, str(i))) for i in range(1, 6)}
        earlier, newer = splits(matched)
        self.assertEqual(set(newer), {4, 5})
        from core.recommendations import predict_rating

        def check(target, history):
            self.assertNotIn(target["id"], history)
            self.assertTrue(set(history).issubset({1, 2, 3}))
            return predict_rating(target, history)

        with patch("scripts.prediction_audit.predict_rating", side_effect=check):
            for targets in (earlier, newer):
                results = compare(earlier, targets)
                self.assertTrue(all(len(values) == len(targets) for values in results.values()))

    def test_report_denominator(self):
        self.assertIn("3 films · MAE 0.500 ★ · within 0.5 ★ 66.7%", report("Current", [0, 0.5, 1]))
        self.assertIn("0 films", report("Future", []))

    def test_retired_predictions_keep_scored_and_active_films(self):
        old = {"stars": 4, "model": "old", "at": "2025-01-01"}
        saved = {"2": old, "6": dict(old, actual=5), "7": old, "8": dict(old, model=MODEL)}
        result = snapshot(library(), saved, catalog)
        self.assertEqual(set(result), {"2", "6", "8"})
