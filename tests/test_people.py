from io import BytesIO
from unittest import TestCase
from unittest.mock import patch

import pandas as pd
from PIL import Image
from streamlit.testing.v1 import AppTest

from core.recommendations import rating_history
from test_recommendations import film, movie
from ui.people import collaborations, next_films, ranked_people
from ui.presentation import DEFAULT_PALETTE
from ui.world_cinema import rankings


def demo():
    import pandas as pd
    from ui.people import render_people
    import streamlit as st
    role = st.selectbox("Role", ["Directors", "Actors"])
    films = pd.DataFrame({"Name": ["One", "Two", "Three", "Four"], "Rating": [5, 4, 3, 4],
                          "Directors": ['{"1":"Sam"}'] * 3 + ['{"2":"Ada"}'],
                          "Actors": ['{"3":"Lee","4":"Pat"}'] * 3 + ['{"5":"Vic"}'],
                          "Year": [2000] * 4, "Poster_URL": [None] * 4})
    watched = [{"title": title, "year": 2000} for title in films.Name]
    render_people(films, {"watched": watched, "rated": watched, "watchlist": []}, "key", role, "abc", "test")


class PeopleTests(TestCase):
    def test_rankings_pairs_and_story(self):
        films = pd.DataFrame({"Rating": [5, 4, 3, None], "Directors": ['{"1":"Sam"}'] * 4,
                              "Actors": ['{"2":"A","3":"B","4":"C"}'] * 2 + ['{"2":"A","3":"B"}', '{}']})
        stats = rankings(films, "Actors")
        self.assertEqual(ranked_people(stats, "Average").index.tolist(), ["2", "3"])
        self.assertEqual(ranked_people(stats, "Favorites").Favorites.tolist(), [2, 2, 2])
        found = collaborations(films.iloc[:3], "2", "Actors")
        self.assertEqual([(role, row.Index) for role, row in found], [("Directors", "1"), ("Actors", "3")])
        from ui.wrapped_story import Tile, post_png
        with patch("ui.wrapped_story.poster", return_value=Image.new("RGB", (262, 393), "orange")):
            png = post_png("Actors", "Most watched", [Tile("Film", "poster", note="A", photo="photo")],
                           "@test", DEFAULT_PALETTE, 1920, numbered=True)
        image = Image.open(BytesIO(png))
        self.assertEqual(image.size, (1080, 1920))
        for x in (200, 800):
            self.assertEqual(image.getpixel((x, 1450)), (255, 165, 0))

    def test_predictions_use_genres_and_watchlist_breaks_ties(self):
        history = rating_history([(movie(1, "Loved", genre=1, director=8), 5),
                                  (movie(2, "Disliked", genre=2, director=7), 1)])
        titles = [dict(movie(i, title), genre_ids=[2 if i == 3 else 1])
                  for i, title in enumerate(("Low", "Other", "Saved"), 3)]
        result = next_films(titles, "1", "Sam", "Directors", history, [film("Saved"), film("Low")])
        self.assertEqual([m["title"] for m, *_ in result], ["Saved", "Other", "Low"])
        self.assertTrue(all(score for *_, score in result))
        self.assertFalse(next_films(titles, "1", "Sam", "Actors", {}, [])[0][3])

    def test_gallery_discovery_full_credits_and_actor_story(self):
        movies = [movie(i, title) for i, title in enumerate(("One", "Two", "Three", "New"), 1)]
        def get(path, key, **params):
            if path.startswith("movie/"):
                return movies[int(path.split("/")[1]) - 1]
            return {"crew": [dict(m, job="Director") for m in movies], "cast": movies}
        picks = {"movies": [{"title": "New", "features": {"directors": [(7, "New director")], "cast": [(8, "New actor")]}}]}
        with patch("ui.people.tmdb_get", side_effect=get), patch("ui.people.prediction_history", return_value={}), \
                patch("ui.people.recommend", return_value=picks):
            app = AppTest.from_function(demo, default_timeout=15).run()
            self.assertFalse(app.exception)
            app.selectbox(key="taste_sort").select("Highest rated").run()
            self.assertEqual(app.selectbox(key="taste_director").value, "1")
            app.toggle[0].set_value(True).run()
            self.assertEqual(len(app.dataframe[0].value), 4)
            next(b for b in app.button if b.label == "Find directors to explore").click().run()
            self.assertIn("1 film left", app.button(key="suggest_1").label)
            app.button(key="suggest_7").click().run()
            self.assertFalse(app.exception)
            self.assertEqual(app.selectbox(key="taste_director").value, "7")
            app.selectbox[0].select("Actors").run()
            app.button(key="person_4").click().run()
            self.assertEqual(app.selectbox(key="taste_actor").value, "4")
            self.assertEqual(len(app.expander), 2)
            next(b for b in app.button if b.label == "Share People Story").click().run()
            app.checkbox(key="People_username_test").check().run()
            self.assertFalse(app.exception)
            self.assertTrue(app.get("download_button"))
