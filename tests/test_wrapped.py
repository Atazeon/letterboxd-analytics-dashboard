from datetime import date
from unittest import TestCase

import pandas as pd

from diary_data import normalize_diary
from film_wrapped import wrapped_summary


class WrappedTests(TestCase):
    def test_boundaries_rewatches_and_latest_rating(self):
        diary = normalize_diary(pd.DataFrame([
            ["A Film", 2000, 5, "2024-12-31", 120],
            ["A Film", 2000, 5, "2025-01-01", 120],
            ["A-Film", 2000, 3, "2025-12-31", 120],
            ["B Film", 2010, 4.5, "2025-06-01", None],
            ["Undated", 2020, 5, None, 90],
        ], columns=["Name", "Year", "Rating", "Watched Date", "Runtime"]))
        result = wrapped_summary(diary, date(2025, 1, 1), date(2025, 12, 31))
        self.assertEqual((result["unique"], result["viewings"], result["minutes"], result["known_runtimes"]),
                         (2, 3, 240, 2))
        self.assertEqual(result["favorites"]["Name"].tolist(), ["B Film"])
        self.assertEqual(result["rewatches"]["Viewings"].tolist(), [2])
        empty = wrapped_summary(diary, date(2023, 1, 1), date(2023, 12, 31))
        self.assertEqual(empty["viewings"], 0)
        self.assertTrue(pd.isna(empty["minutes"]))

    def test_wrapped_opens_in_overview(self):
        from streamlit.testing.v1 import AppTest

        app = AppTest.from_file("../dashboard.py").run()
        next(button for button in app.button if button.label == "Try Atazeon’s example").click().run()
        panel = next(item for item in app.expander if item.label == "Film Wrapped")
        app.session_state[panel.proto.id.split("-", 2)[-1]] = True
        app.run()
        period = next(box for box in app.selectbox if box.label == "Wrapped period")
        period.select(period.options[1]).run()
        self.assertFalse(app.exception)
        self.assertGreater(int(next(metric.value for metric in app.metric if metric.label == "Viewings")), 0)
