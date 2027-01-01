from io import BytesIO
from unittest import TestCase
from unittest.mock import patch

import pandas as pd
from PIL import Image

from ui.evolution import comparison, comparison_rows, rewatch_changes, shifts_html, viewing_eras
from ui.presentation import DEFAULT_PALETTE


class EvolutionTests(TestCase):
    def setUp(self):
        self.entries = pd.DataFrame({
            "Name": [f"Film {i}" for i in range(15)], "Year": 2020,
            "Watched Date": pd.to_datetime(["2025-01-01"] * 5 + ["2025-04-01"] * 5 + ["2026-01-01"] * 5),
            "Rating": [3] * 5 + [4] * 5 + [5] * 5, "TMDB_Rating": 8,
            "Genres": ["Drama, Horror"] * 10 + ["Drama"] * 5,
            "Runtime": 120, "Countries": "US,CA", "Poster_URL": "mock",
        })

    def test_comparisons_and_story(self):
        frames = [self.entries.head(5), self.entries.tail(5)]
        (before, old, first), (after, new, second) = map(comparison, frames)
        rows = comparison_rows(before, after)
        self.assertIn(("Average rating", "3.00 ★", "5.00 ★", "+2.00 ★"), rows)
        self.assertIn(("Five stars", "0.0%", "100.0%", "+100.0 pp"), rows)
        self.assertEqual(before["Countries explored"][0], 2)
        self.assertEqual(before["Mean gap from TMDB"][0], 1)
        shifts = (new - old).dropna()
        self.assertEqual(shifts.to_dict(), {"Drama": 2})
        html = shifts_html(shifts, (first, second), ["2025", "2026"])
        self.assertIn("Film 0 (2020)", html)
        self.assertIn("Film 10 (2020)", html)
        from ui.wrapped_story import Tile, post_png
        with patch("ui.wrapped_story.poster", return_value=Image.new("RGB", (262, 393), "red")):
            png = post_png("Then vs. Now", "", [Tile("Film", "mock")] * 6, "@test", DEFAULT_PALETTE,
                           1920, periods=["2025", "2026"])
        image = Image.open(BytesIO(png))
        self.assertEqual(image.size, (1080, 1920))
        for x in (250, 550):
            self.assertEqual(image.getpixel((x, 1400)), (255, 0, 0))

    def test_eras_merge_consecutive_quarters_and_skip_weak_patterns(self):
        eras = viewing_eras(self.entries)
        self.assertEqual(len(eras), 1)
        genre, start, end, films = eras[0]
        self.assertEqual((genre, str(start), str(end), len(films)), ("Horror", "2025Q1", "2025Q2", 10))
        self.assertFalse(viewing_eras(self.entries.assign(Genres="Drama")))
        self.assertFalse(viewing_eras(self.entries.head(4)))

    def test_rewatch_changes_use_first_and_last_dated_ratings(self):
        films = self.entries.iloc[[12, 5, 0, 2]].copy()
        films["Name"] = ["A film", "A Film", "A-Film", "Another film"]
        changes = rewatch_changes(films)
        self.assertEqual([change[0] for change in changes], [2])
        films.loc[12, "Watched Date"] = pd.NaT
        self.assertEqual(rewatch_changes(films)[0][0], 1)
        self.assertFalse(rewatch_changes(films.assign(Rating=None)))
        self.assertNotIn("Average rating", comparison(films.head(2))[0])
