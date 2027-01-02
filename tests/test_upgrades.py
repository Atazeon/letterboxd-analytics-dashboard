from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import pandas as pd
from dashboard_case import DashboardCase
from PIL import Image
from streamlit.testing.v1 import AppTest
from test_recommendations import film, movie

from core.recommendations import confidence, random_watchlist_pick, rank_movies
from ui.compatibility_card import compatibility_card
from ui.evolution import period_label, taste_periods


class UpgradeTests(DashboardCase):
    def test_compatibility_preview_and_download_share_username_choice(self):
        def render():
            import streamlit as st

            from ui.pairing_ui import preview_compatibility
            st.session_state["movie_pair"] = {"names": ("alex", "sam"), "records": [({}, 1), ({}, 2)]}
            preview_compatibility(("alex", "sam"), 80, 10, [])

        with (
            patch("ui.pairing_ui.profile_store") as store,
            patch("ui.pairing_ui.compatibility_card", side_effect=[b"anonymous", b"named"]) as draw,
            patch("streamlit.download_button") as download,
            patch("streamlit.delta_generator.DeltaGenerator.image") as preview,
        ):
            app = AppTest.from_function(render).run()
            for names, png in [((), b"anonymous"), (("alex", "sam"), b"named")]:
                if names:
                    app.checkbox[0].check().run()
                self.assertFalse(app.exception)
                self.assertEqual(draw.call_args.args[0], names)
                self.assertEqual(download.call_args.args[1], png)
                self.assertEqual(preview.call_args.args[0], png)
            store.return_value.versions_current.return_value = False
            app.run()
            self.assertFalse(app.exception)
            self.assertEqual(draw.call_count, 2)
            self.assertEqual(download.call_count, 2)
            self.assertNotIn("movie_pair", app.session_state)

    def test_card_handles_long_names_and_no_favorites(self):
        for favorites in ([], [("Long film " * 80, 5, 5)]):
            image = Image.open(BytesIO(compatibility_card(["w" * 30, "test"], 100, 1, favorites)))
            self.assertEqual(image.size, (1080, 1080))
            image.verify()

    def test_compatibility_story_keeps_brand_and_optional_names(self):
        def render(names):
            return Image.open(BytesIO(compatibility_card(names, 78, 30, [], story=True)))
        anonymous, named = render(()), render(("alex", "sam"))
        self.assertEqual(anonymous.size, (1080, 1920))
        self.assertEqual(anonymous.crop((0, 0, 1080, 410)).tobytes(), named.crop((0, 0, 1080, 410)).tobytes())
        self.assertNotEqual(anonymous.tobytes(), named.tobytes())

    def test_portrait_compatibility_with_split(self):
        png = compatibility_card(("sam", "alex"), 70, 12, [("Film", 5, 4)], portrait=True, split=("Other", 2, 5))
        with Image.open(BytesIO(png)) as image:
            self.assertEqual(image.size, (1080, 1350))
            image.verify()

    def test_unwatched_picker(self):
        films = [movie(i, title) for i, title in enumerate(["Watched", "Hidden", "Sequel", "Previous", "New", "Filtered"])]
        films[2]["belongs_to_collection"] = {"id": 1}
        profile = {"rated": [], "watched": [film("Watched")], "watchlist": [film(m["title"]) for m in films]}

        def get(path, **params):
            if path == "search/movie":
                return {"results": films}
            if path == "collection/1":
                return {"parts": [movie(7, "First", 1999), films[2]]}
            return films[int(path.split("/")[1])]

        pick = random_watchlist_pick(profile, get, lambda m: m["id"] != 5, {1}, previous=3)
        self.assertEqual(pick["title"], "New")
        self.assertIsNone(random_watchlist_pick(profile, get, lambda m: False, set()))

    def test_random_pick_uses_corrected_id_directly(self):
        profile = {"watched": [], "rated": [], "watchlist": [film("Corrected", tmdb_id=8)]}
        calls = []

        def get(path, **params):
            calls.append(path)
            return movie(8, "Corrected")

        pick = random_watchlist_pick(profile, get, lambda m: True, set())
        self.assertEqual(pick["id"], 8)
        self.assertEqual(calls, ["movie/8"])

    def test_confidence_counts_distinct_films(self):
        seed = movie(1, "Favorite")
        picks = rank_movies([movie(2, "New")], [(seed, 5)], 5, {}, set(), set())
        self.assertEqual(picks[0]["support_count"], 1)
        self.assertEqual([confidence(n) for n in (4, 5, 20)], ["Limited", "Moderate", "High"])

    def test_taste_by_viewing_year(self):
        frame = pd.DataFrame({"Watched Date": pd.to_datetime(["2025-01-01", "2025-01-02", "2026-01-01", None]),
                              "Rating": [4, 5, 1, 2], "Genres": ["Drama, Crime", "Drama", None, "Drama"]})
        stats = taste_periods(frame, "Y")
        self.assertEqual(list(stats.index.map(period_label)), ["2025", "2026"])
        self.assertEqual(stats.values.tolist(), [[2, 2, 4.5], [1, 1, 1]])

    def test_taste_quarters_show_rating_counts_and_missing_data(self):
        frame = pd.DataFrame({"Watched Date": pd.to_datetime(["2026-01-01", "2026-03-31", "2026-04-01"]),
                              "Rating": [4, None, None], "Genres": ["Drama"] * 3})
        stats = taste_periods(frame, "Q")
        self.assertEqual(list(stats.index.map(period_label)), ["2026 Q1", "2026 Q2"])
        self.assertEqual(stats.iloc[0].tolist(), [2, 1, 4])
        self.assertEqual(stats.iloc[1].Rated, 0)
        self.assertTrue(pd.isna(stats.iloc[1].Average))
        self.assertEqual(len(taste_periods(frame, "M")), 3)

    def test_year_and_filters_survive_tab_changes(self):
        self.enterContext(patch("ui.recommendation_ui.tmdb_get", return_value={}))
        app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "dashboard.py")).run()
        next(b for b in app.button if b.label == "Try Atazeon’s example").click().run()
        total = int(app.metric[0].value)
        period = next(box for box in app.selectbox if box.label == "Overview period")
        period.select(period.options[1]).run()
        filtered = int(app.metric[0].value)
        self.assertLess(filtered, total)
        self.assertFalse(any(b.label == "Find recommendations" for b in app.button))
        app.button(key="nav_auto_awesome").click().run()
        next(c for c in app.checkbox if c.label == "Allow rewatches").check().run()
        app.button(key="nav_dashboard").click().run()
        self.assertEqual(int(app.metric[0].value), filtered)
        app.button(key="nav_auto_awesome").click().run()
        self.assertTrue(next(c for c in app.checkbox if c.label == "Allow rewatches").value)
        self.assertFalse(app.exception)
