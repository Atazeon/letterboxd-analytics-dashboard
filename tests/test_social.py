from io import BytesIO
from unittest.mock import patch

from dashboard_case import DashboardCase
from PIL import Image, ImageColor
from streamlit.testing.v1 import AppTest

from ui.compatibility_card import compatibility_card
from ui.franchise_tracker import (
    build_series,
    franchise_progress,
    series_card,
    sort_series,
)
from ui.presentation import PALETTES
from ui.wrapped_story import FORMATS, Tile, post_png


class SocialTests(DashboardCase):
    def test_post_gallery(self):
        self.enterContext(patch("ui.wrapped_story.poster", return_value=None))
        self.enterContext(patch("ui.people.portrait", return_value=None))
        self.enterContext(patch.dict("os.environ", {"TMDB_API_KEY": "", "PROFILE_DATABASE_URL": ""}))
        app = AppTest.from_file("../dashboard.py", default_timeout=15).run()
        next(b for b in app.button if b.label.startswith("Try Atazeon")).click().run()
        app.button(key="nav_add_photo_alternate").click().run()
        templates = [b.key for b in app.button if (b.key or "").startswith("template_")]
        self.assertEqual(len(templates), 13)
        for key in templates:
            with self.subTest(template=app.button(key=key).label):
                app.button(key=key).click().run()
                self.assertFalse(app.exception)
                if app.session_state["page"] == "Compatibility":
                    self.assertFalse(app.get("download_button"))
                else:
                    self.assertTrue(app.get("download_button"))

    def test_story_dimensions_and_fallback(self):
        for height in FORMATS.values():
            for count in (1, 3, 6, 10, 20):
                result = post_png("Top films", "2026", [Tile("Long title " * 100)] * count, "@viewer",
                                  next(iter(PALETTES.values())), height, numbered=True)
                with Image.open(BytesIO(result)) as image:
                    self.assertEqual(image.size, (1080, height))
                    self.assertEqual(image.format, "PNG")
                    image.verify()

    def test_share_images_use_selected_colors(self):
        for name, palette in PALETTES.items():
            with self.subTest(theme=name):
                images = [
                    post_png("2026", "12 viewings", [Tile("Film")], "", palette, 1920),
                    compatibility_card((), 75, 10, [], story=True, palette=palette),
                    compatibility_card((), 75, 10, [], palette=palette),
                ]
                for png in images:
                    with Image.open(BytesIO(png)) as image:
                        self.assertEqual(image.getpixel((0, 0)), ImageColor.getrgb(palette.background))
                        colors = {color for _, color in image.getcolors(65536)}
                        for color in (palette.panel, palette.line, palette.accent):
                            self.assertIn(ImageColor.getrgb(color), colors)

    def test_personality_card_preserves_branding_and_posters(self):
        palette = PALETTES["Lavender"]
        def render(handle):
            png = post_png("The Explorer", "Modern", [Tile("Example", "example")], handle, palette, 1080)
            return Image.open(BytesIO(png))
        with patch("ui.wrapped_story.poster", return_value=Image.new("RGB", (262, 393), "red")):
            anonymous, named = render(""), render("@viewer")
        self.assertEqual(named.size, (1080, 1080))
        self.assertEqual(named.getpixel((0, 0)), ImageColor.getrgb(palette.background))
        self.assertEqual(named.getpixel((540, 600)), (255, 0, 0))
        self.assertEqual(named.crop((0, 0, 500, 120)).tobytes(), anonymous.crop((0, 0, 500, 120)).tobytes())
        self.assertNotEqual(named.tobytes(), anonymous.tobytes())

    def test_username_keeps_story_branding(self):
        def render(handle):
            return Image.open(BytesIO(post_png("2026", "12 viewings", [], handle, next(iter(PALETTES.values())), 1920)))

        anonymous, named = render(""), render("@viewer")
        header = (0, 0, 540, 500)
        self.assertEqual(named.crop(header).tobytes(), anonymous.crop(header).tobytes())
        self.assertNotEqual(named.tobytes(), anonymous.tobytes())

    def collection(self, identifier=10):
        return {"id": identifier, "name": "Example Collection", "parts": [
            {"id": i, "title": f"Part {i}", "release_date": f"202{i}-01-01",
             "poster_path": f"/{i}.jpg"} for i in (3, 1, 2)
        ]}

    def test_series_tracks_all_watched_but_only_uses_real_diary_dates(self):
        def get(path, **params):
            if path.startswith("movie/"):
                mid = int(path.split("/")[1])
                return {"id": mid, "title": f"Part {mid}", "belongs_to_collection": {"id": 10},
                        "genres": [{"id": 1, "name": "Adventure"}]}
            return self.collection()
        watched = [{"title": str(i), "year": 2020+i, "tmdb_id": i} for i in (1, 2)]
        profile = {"watched": watched, "rated": [dict(watched[0], rating=4)]}
        rows, missing = franchise_progress(profile, get, "2022-12-01", {"1:2021": "2022-01-01"})
        self.assertEqual(missing, 0)
        series = rows[0]
        self.assertEqual((series.total, series.remaining, series.average), (2, 0, 4))
        self.assertEqual(series.recent, "2022-01-01")
        self.assertIsNone(series.upcoming)
        rows, _ = franchise_progress(profile, get, "2023-02-01", {})
        self.assertEqual(rows[0].upcoming["id"], 3)
        self.assertIsNotNone(rows[0].prediction)
        self.assertEqual(rows[0].recent, "")

    def test_matched_original_is_not_suggested_again(self):
        films = [{"title": f"Part {i}", "year": 2020+i} for i in (1, 2)]
        def resolve(title, year, *args):
            return {"id": year - 2020, "belongs_to_collection": {"id": 10},
                    "review_reason": "Multiple candidates" if year == 2021 else ""}

        with patch("ui.franchise_tracker.rated_movie", side_effect=resolve):
            rows, missing = franchise_progress({"watched": films, "rated": []},
                                               lambda path: self.collection(), "2022-12-01", {})
        self.assertEqual((missing, rows[0].remaining), (0, 0))

    def test_gaps_optional_and_duplicate_parts(self):
        data = self.collection()
        data["parts"].extend([data["parts"][0], {"id": 384018, "title": "Hobbs & Shaw", "release_date": "2019-08-02"},
                              {"id": 5, "title": "Future", "release_date": ""}])
        series = build_series(data, {2: (4, "")}, "2025-01-01")
        self.assertEqual((series.total, series.remaining, len(series.parts)), (3, 2, 5))
        self.assertTrue(series.gap)
        self.assertEqual(series.upcoming["id"], 1)
        self.assertIn("Earlier film missed", series_card(series, True, None, None))
        self.assertNotIn("Part 1", series_card(series, False, None, None))
        self.assertIsNone(build_series(data, {99: (5, "")}, "2025-01-01"))

    def test_series_ordering(self):
        first = build_series(self.collection(), {1: (3, "2024-01-01")}, "2025-01-01")
        second = build_series(self.collection(20), {1: (4, ""), 2: (5, "")}, "2025-01-01")
        first.prediction, second.prediction = 5, 2
        second.name = "Another"
        for order, expected in [("Recommended", first), ("Recently watched", first), ("Almost finished", second),
                                ("Highest rated", second), ("Alphabetical", second)]:
            self.assertIs(sort_series([first, second], order)[0], expected)

    def test_story_dialog_and_series_controls(self):
        self.enterContext(patch("ui.wrapped_story.poster", return_value=None))
        self.enterContext(patch("ui.diary_insights.favorite_details", return_value=[]))
        self.enterContext(patch.dict("os.environ", {"TMDB_API_KEY": "test"}))
        first = build_series(self.collection(), {1: (4, "")}, "2022-12-01")
        complete = build_series(self.collection(20), {1: (4, ""), 2: (5, "")}, "2022-12-01")
        complete.name = "Complete"
        track = self.enterContext(patch("ui.franchise_tracker.franchise_progress", return_value=([first, complete], 0)))
        app = AppTest.from_file("../dashboard.py", default_timeout=10).run()

        def click(label):
            next(b for b in app.button if b.label == label).click().run()
            self.assertFalse(app.exception)

        def cards():
            return "".join(h.value for h in app.get("html") if "movie-card series-card" in h.value)

        click("Try Atazeon’s example")
        posters = "".join(h.value for h in app.get("html") if "poster-grid" in h.value)
        self.assertGreater(posters.count("<img "), 0)
        self.assertEqual(posters.count("<img "), posters.count('href="https://boxd.it/'))
        click("Share Film Wrapped")
        self.assertTrue(app.get("download_button"))
        self.assertFalse(app.checkbox(key="Film Wrapped_username_Atazeon").value)
        self.enterContext(patch("ui.recommendation_ui.tmdb_get", return_value={}))
        app.button(key="nav_auto_awesome").click().run()
        track.assert_not_called()
        app.button(key="nav_collections").click().run()
        self.assertIn("Up next", cards())
        self.assertIn('class="poster-link" href="https://letterboxd.com/tmdb/2"', cards())
        self.assertEqual(cards().count('href="https://letterboxd.com/tmdb/2"'), 1)
        click("View all films")
        grid = next(h.value for h in app.get("html") if "Upcoming" in h.value)
        for mid in (1, 2, 3):
            self.assertEqual(grid.count(f'href="https://letterboxd.com/tmdb/{mid}"'), 1)
        self.assertTrue(any("Upcoming" in h.value and "4 ★" in h.value for h in app.get("html")))
        click("Hide franchise")
        app.get("button_group")[-1].set_value("Hidden").run()
        self.assertIn("Example", cards())
        self.assertNotIn("Up next", cards())
        self.assertIn('href="https://letterboxd.com/tmdb/1"', cards())
        self.assertNotIn('href="https://letterboxd.com/tmdb/2"', cards())
        click("Unhide")
        app.get("button_group")[-1].set_value("Completed").run()
        self.assertIn("Complete", cards())
        self.assertNotIn("Up next", cards())
        track.assert_called_once()
