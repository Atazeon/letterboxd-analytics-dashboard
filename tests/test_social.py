from io import BytesIO
from unittest import TestCase
from unittest.mock import patch

from PIL import Image
from streamlit.testing.v1 import AppTest

from franchise_tracker import franchise_progress
from wrapped_story import story_png


class SocialTests(TestCase):
    def test_story_dimensions_and_fallback(self):
        for titles in [[], [("Long title " * 100, "")], [("Film", "")] * 3]:
            result = story_png("2026", "@viewer", {"Unique films": "1"}, titles)
            with Image.open(BytesIO(result)) as image:
                self.assertEqual(image.size, (1080, 1920))
                self.assertEqual(image.format, "PNG")
                image.verify()

    def test_username_keeps_story_branding(self):
        def render(handle):
            return Image.open(BytesIO(story_png("2026", handle, {"Viewings": "12"}, [])))

        anonymous, named = render(""), render("@viewer")
        header = (0, 0, 1080, 500)
        self.assertEqual(named.crop(header).tobytes(), anonymous.crop(header).tobytes())
        self.assertNotEqual(named.tobytes(), anonymous.tobytes())

    def test_series_uses_every_watched_film_and_excludes_future_parts(self):
        def get(path, **params):
            if path.startswith("movie/"):
                return {"id": int(path.split("/")[1]), "belongs_to_collection": {"id": 10}}
            return {"id": 10, "name": "Example Collection", "parts": [
                {"id": i, "title": str(i), "release_date": f"202{i}-01-01"} for i in range(1, 4)
            ]}
        watched = [{"title": str(i), "year": 2020+i, "tmdb_id": i} for i in (1, 2)]
        self.assertEqual(franchise_progress(watched, get, "2022-12-01"), ([(10, "Example", 2, [])], 0))
        self.assertEqual(franchise_progress(watched, get, "2023-02-01")[0][0][3], [3])

    def test_story_dialog_and_series_controls(self):
        self.enterContext(patch("wrapped_story.poster", return_value=None))
        self.enterContext(patch("diary_insights.favorite_details", return_value=[]))
        self.enterContext(patch.dict("os.environ", {"TMDB_API_KEY": "test"}))
        self.enterContext(patch("franchise_tracker.franchise_progress", return_value=(
            [(1, "First", 2, [22]), (2, "Complete", 2, [])], 0)))
        app = AppTest.from_file("../dashboard.py", default_timeout=10).run()
        def click(label):
            next(b for b in app.button if b.label == label).click().run()
            self.assertFalse(app.exception)
        click("Try Atazeon’s example")
        click("Create a Story")
        self.assertTrue(app.get("download_button"))
        self.assertFalse(app.checkbox(key="story_username_Atazeon").value)
        self.enterContext(patch("movie_metadata.fetch_movie_metadata", return_value={"Actors": '{"1":"Alex"}', "Keywords": "[]"}))
        app.session_state["dashboard_tabs"] = "Your taste"
        app.run()
        click("Find my franchises")
        click("Abandon")
        app.get("button_group")[-1].set_value("Abandoned").run()
        click("Resume")

        self.enterContext(patch("recommendation_ui.tmdb_get", return_value={}))
        card = self.enterContext(patch("franchise_tracker.predicted_card", return_value=("<p>Next film</p>", 4)))
        app.session_state["dashboard_tabs"] = "Discover"
        app.run()
        self.assertFalse(app.exception)
        card.assert_called_once()
        self.assertEqual(card.call_args.args[0], 22)
        self.assertEqual(card.call_args.kwargs["series"], "First")

    def test_continue_watching_skips_hidden_and_abandoned_series(self):
        def render():
            from franchise_tracker import render_continue_watching
            render_continue_watching({"watched": [1]}, "example", "test", "example", {21})

        rows = [(1, "Abandoned", 2, [11]), (2, "Hidden", 3, [21, 22]), (3, "Active", 3, [31, 32])]
        self.enterContext(patch("franchise_tracker.load_franchises", return_value=rows))
        self.enterContext(patch("franchise_tracker.read_feedback", return_value={1}))
        card = self.enterContext(patch("franchise_tracker.predicted_card", return_value=("<p>Film</p>", 4)))
        app = AppTest.from_function(render).run()
        self.assertFalse(app.exception)
        card.assert_called_once()
        self.assertEqual(card.call_args.args[0], 31)
