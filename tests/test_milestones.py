from unittest import TestCase

import pandas as pd

from diary_data import film_library
from viewing_milestones import viewing_milestones


class MilestoneTests(TestCase):
    def totals(self, diary, checkpoints=(50, 100, 500, 1000, 5000, 10000)):
        films = film_library(diary, {"rated": [], "watched": []})
        return viewing_milestones(diary, films, diary["Runtime"].sum(min_count=1), checkpoints)

    def test_rewatches_count_toward_hours_but_not_distinct_films(self):
        diary = pd.DataFrame({
            "Name": ["Second", "A Film", "A-Film", "Undated"],
            "Year": [2001, 2000, 2000, 2000],
            "Runtime": [None, 60, 60, 6000],
            "Watched Date": pd.to_datetime(["2025-01-03", "2025-01-01", "2025-01-02", None]),
        })
        diary["Rating"] = 4
        films, views, hours = self.totals(diary, (2, 3))
        self.assertEqual(films[1:4], (3, None, 3))
        self.assertIsNone(films[4])
        self.assertEqual(views[1:4], (4, None, 3))
        self.assertEqual(hours[1], 102)
        self.assertIsNone(hours[4])

    def test_independent_checkpoints_and_final_goal(self):
        diary = pd.DataFrame({
            "Name": [f"Film {i % 50}" for i in range(10000)],
            "Year": 2000, "Runtime": 30, "Watched Date": pd.Timestamp("2025-01-01"),
        })
        diary["Rating"] = 4
        for count, target in [(49, 50), (50, 100), (100, 500), (500, 1000),
                              (1000, 5000), (5000, 10000), (10000, None)]:
            films, views, hours = self.totals(diary.iloc[:count])
            self.assertEqual(views[2], target)
        self.assertEqual(films[1:4], (50, 100, 50))
        self.assertEqual(hours[1:4], (5000, 10000, 5000))
