from unittest import TestCase

import pandas as pd

from viewing_milestones import viewing_milestones


class MilestoneTests(TestCase):
    def test_rewatches_count_toward_hours_but_not_distinct_films(self):
        diary = pd.DataFrame({
            "Name": ["Second", "A Film", "A-Film", "Undated"],
            "Year": [2001, 2000, 2000, 2000],
            "Runtime": [None, 60, 60, 6000],
            "Watched Date": pd.to_datetime(["2025-01-03", "2025-01-01", "2025-01-02", None]),
        })
        films, remaining, hours = viewing_milestones(diary, (2, 3), (2,))
        self.assertEqual(films[3]["Name"], "Second")
        self.assertEqual(remaining[1:3], (2, 3))
        self.assertIsNone(remaining[3])
        self.assertEqual(hours[3]["Watched Date"], pd.Timestamp("2025-01-02"))
