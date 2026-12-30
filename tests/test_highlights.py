from datetime import date
from unittest import TestCase
from unittest.mock import patch

import pandas as pd
from streamlit.testing.v1 import AppTest

from ui.diary_insights import anniversaries, rating_bias
from core.pairing import group_highlights
from core.recommendations import Prediction, upcoming_releases
from test_recommendations import film, movie


class HighlightTests(TestCase):
    def test_anniversaries(self):
        diary = pd.DataFrame({"Watched Date": pd.to_datetime(["2024-02-29", None, "2028-02-29", "2023-02-28"])})
        self.assertEqual(anniversaries(diary, date(2028, 2, 29)).index.tolist(), [0])

    def test_rating_bias_needs_consistent_differences(self):
        rated = pd.DataFrame({"Gap": [1] * 5 + [0] * 10, "Genres": ["Drama"] * 5 + [None] * 10,
                              "Year": [2000] * 15, "Directors": [None] * 15})
        self.assertEqual(rating_bias(rated), [("Genre", "Drama", 1, 5)])
        rated["Gap"] = 1
        self.assertFalse(rating_bias(rated))

    def test_group_card(self):
        profiles = [{"watched": [film("A")], "rated": [film("A"), film("B", rating=i)]} for i in (1, 2, 3)]
        rows = dict(group_highlights(profiles, 2))
        self.assertEqual(rows["Watched by everyone"], "1")
        self.assertEqual(rows["Biggest disagreement"], "B · 2 stars apart")
        profiles[0]["rated"] = []
        self.assertIn("Average across all ratings", dict(group_highlights(profiles, 0)))

    def test_upcoming(self):
        movies = {i: movie(i, str(i), 2030, collection=10 if i == 3 else None) for i in range(1, 7)}
        movies[6]["release_date"] = "2029-12-01"

        def get(path, **params):
            if path == "discover/movie":
                return {"results": list(movies.values())}
            if path == "collection/10":
                return {"parts": [movie(99, "Opener")]}
            return movies[int(path.split("/")[1])]

        with patch("core.recommendations.predict_rating", side_effect=lambda m, h: Prediction(m["id"], [], 1)):
            rows = upcoming_releases(get, {}, [film("4", tmdb_id=4)], {5}, date(2029, 12, 1))
        self.assertEqual([m["id"] for m, _ in rows], [2, 1])

    def test_custom_dashboard(self):
        app = AppTest.from_file("../dashboard.py", default_timeout=15).run()
        next(b for b in app.button if b.label == "Try Atazeon’s example").click().run()
        next(m for m in app.multiselect if m.label == "Statistics").set_value(["Unique films"])
        next(m for m in app.multiselect if m.label == "Sections").set_value(["Most watched"])
        next(b for b in app.button if b.label == "Save layout").click().run()
        self.assertFalse(app.exception)
        self.assertEqual([m.label for m in app.main.metric], ["Unique films"])
        self.assertEqual([s.value for s in app.main.subheader], ["Most watched"])
        next(b for b in app.button if b.label == "Restore defaults").click().run()
        self.assertEqual(len(app.main.metric), 5)
