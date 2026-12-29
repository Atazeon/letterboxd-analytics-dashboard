import unittest
from unittest.mock import patch

import pandas as pd

from diary_insights import calendar_html, movie_records, rating_gaps, render_gaps, render_gems, render_top_weekday, taste_dna, viewing_chart
from pairing_ui import genre_averages, render_genres
from saved_profile_ui import profile_changes
from test_recommendations import film


class InsightTests(unittest.TestCase):
    @patch("diary_insights.st.html")
    def test_poster_stats_preserve_ratings_and_escape_titles(self, html):
        render_gaps(pd.DataFrame([dict(Name="A & B", Year=2001, Rating=3, Average=4.25, Gap=-1.25)]))
        card = html.call_args.args[0]
        for value in ("A &amp; B (2001)", "3 ★", "TMDB 4.25 / 5", "-1.25 ★", "No poster available"):
            self.assertIn(value, card)
        film = dict(title="<Film>", year=2001, id=2, popularity=1, rating=4.5,
                    release_date="2001-10-01", votes=1, poster="/movie.jpg")
        with patch("diary_insights.tmdb_get", return_value={"results": []}):
            render_gems([film], "test")
        card = html.call_args.args[0]
        for value in ("&lt;Film&gt; (2001)", "4.5 ★", "1 TMDB vote", "w342/movie.jpg"):
            self.assertIn(value, card)

    @patch("diary_insights.st.html")
    def test_ranked_grids_keep_the_six_best_candidates_for_mobile(self, html):
        render_gaps(pd.DataFrame([dict(Name=f"Gap {i}", Year=2000, Rating=4, Average=4-i/2, Gap=i/2)
                                  for i in range(1, 9)]))
        gems = [dict(title=f"Gem {i}", year=2000, id=i, popularity=1, rating=5,
                     release_date="2000-01-01", votes=i) for i in range(8, 0, -1)]
        with patch("diary_insights.tmdb_get", return_value={"results": []}):
            render_gems(gems, "test")
        for call, sixth, seventh in zip(html.call_args_list, ("Gap 3", "Gem 6"), ("Gap 2", "Gem 7")):
            grid = call.args[0]
            self.assertIn('class="poster-grid ranked"', grid)
            self.assertEqual(grid.count('class="rewatch-title"'), 6)
            self.assertIn(sixth, grid)
            self.assertNotIn(seventh, grid)

    @patch("diary_insights.st.html")
    def test_weekday_card_highlights_top_days_and_ignores_missing_dates(self, html):
        diary = pd.DataFrame({"Watched Date": pd.to_datetime(["2026-01-05", "2026-01-06", None, "2026-01-12"])})
        render_top_weekday(diary)
        self.assertIn("<b>Mondays</b></strong><b>66.7%</b> of your viewings · 2 of 3", html.call_args.args[0])
        render_top_weekday(diary.iloc[:3])
        self.assertIn("Mondays and Tuesdays", html.call_args.args[0])
        self.assertIn("<b>50.0%</b> of your viewings on each day · 1 of 2", html.call_args.args[0])

    def test_movie_records_keep_ties_and_use_only_dated_entries_for_streaks(self):
        films = pd.DataFrame({"Name": ["A", "B", "C"], "Year": [1960, 1960, 2024], "Runtime": [120, None, 120]})
        diary = pd.DataFrame({"Watched Date": pd.to_datetime([
            "2024-02-28", "2024-02-29", "2024-02-29", None, "2024-03-02", "2024-03-02", "2024-03-03"])})
        records = movie_records(films, diary)
        self.assertEqual([values for _, values, _ in records], ["120 min", "1960", "2 viewings", "2 days"])
        self.assertTrue(all(len(ties) == 2 for _, _, ties in records))
        self.assertEqual(movie_records(films, diary.iloc[:0]), records[:2])

    def test_dna_counts_each_film_once_and_ignores_missing_keywords(self):
        films = pd.DataFrame({"Name": list("ABCDEFGHIJK"), "Rating": [5] * 3 + [4] + [2] * 6 + [None],
                              "Keywords": ['["space","space","city"]'] * 3 + ['["city"]'] * 7 + [None]})
        self.assertEqual(taste_dna(films), [("space", 3, 3, ["A", "B"])])
        self.assertEqual(taste_dna(films.iloc[:5]), [])

    def test_dna_skips_overlapping_themes_and_repeated_examples(self):
        films = pd.DataFrame({
            "Name": ["Spider-Man: A", "Spider-Man: B", "Other", "Third", "Fourth", "Fifth"] + list("abcdef"),
            "Rating": [5] * 6 + [2] * 6,
            "Keywords": ['["hero","mask","city"]', '["hero","mask"]', '["hero","mask"]',
                         '["hero"]', '["city"]', '["city"]'] + ['["drama"]'] * 6,
        })
        self.assertEqual(taste_dna(films), [
            ("hero", 4, 4, ["Spider-Man: A", "Other"]),
            ("city", 3, 3, ["Fourth", "Fifth"]),
        ])

    def test_rating_gaps_use_latest_rated_viewing_and_skip_missing_scores(self):
        frame = pd.DataFrame({
            "Name": ["A", "A", "A", "B", "C", "D"], "Year": [2000] * 6,
            "Watched Date": pd.date_range("2024-01-01", periods=6),
            "Rating": [1, 5, None, 2, 4, 5], "TMDB_Rating": [8, 8, 8, 9, 0, None],
        })
        from diary_insights import compare_ratings
        from diary_data import diary_films
        gaps = rating_gaps(compare_ratings(diary_films(frame)))
        self.assertEqual(gaps["Name"].tolist(), ["B", "A"])
        self.assertEqual(gaps["Gap"].tolist(), [-2.5, 1])

    def test_calendar_counts_rewatches_and_escapes_titles(self):
        frame = pd.DataFrame({
            "Name": ["<A>", "<A>", "B", "C"],
            "Watched Date": pd.to_datetime(["2024-02-29", "2024-02-29", "2023-01-01", None]),
        })
        html = calendar_html(frame, 2024)
        self.assertEqual(html.count("data-count="), 366)
        self.assertIn('data-count="2" title="February 29 · &lt;A&gt;, &lt;A&gt;"', html)
        self.assertIn('<summary aria-label="February 29 · &lt;A&gt;, &lt;A&gt;">29</summary>', html)
        self.assertIn("2 entries over 1 day", html)

    @patch("diary_insights.st.vega_lite_chart")
    def test_chart_keeps_dense_months_without_crowding_labels(self, chart):
        for months, layers in [(1, 2), (36, 1)]:
            viewing_chart(pd.Series(range(1, months + 1)), "Month")
            spec = chart.call_args.kwargs["spec"]
            self.assertEqual(len(spec["data"]["values"]), months)
            self.assertEqual(len(spec["layer"]), layers)

    def test_genres_average_matched_films_only(self):
        genres = {"A": ["Drama", "Comedy"], "B": ["Drama"]}
        data, matched = genre_averages([film("A"), film("B", rating=2), film("C")],
                                       lambda title, year: genres.get(title))
        self.assertEqual(matched, 2)
        self.assertEqual(data, {"Drama": (3.5, 2), "Comedy": (5, 1)})

    @patch("pairing_ui.st")
    @patch("pairing_ui.tmdb_get", return_value={"genres": [{"id": 1, "name": "Drama"}]})
    @patch("pairing_ui.find_movie", return_value={"genre_ids": [1]})
    def test_genres_include_every_rating_and_reuse_shared_lookups(self, find, get, ui):
        profiles = [{"rated": [film(str(i)) for i in range(45)]}, {"rated": [film("44")]}]
        known = {(str(i), 2000): ["Drama"] for i in range(44)}
        for _ in range(2):
            render_genres(profiles, ("a", "b"), "key", known)
        find.assert_called_once()
        ui.caption.assert_not_called()
        self.assertIn("(45)", ui.html.call_args.args[0])

    def test_preview_detects_equal_count_swaps_and_rating_edits(self):
        old = {"watched": [film("A")], "rated": [film("A")], "watchlist": [film("B")]}
        new = dict(old, rated=[film("A", rating=3)], watchlist=[film("C")])
        self.assertEqual(profile_changes(new, old), ["Ratings · 1 changed", "Watchlist · 1 added, 1 removed"])
        self.assertEqual(profile_changes(old, old), [])


class PersonalityTests(unittest.TestCase):
    def setUp(self):
        self.films = pd.DataFrame({
            "Name": [f"Film {i}" for i in range(20)], "Rating": [3.5, 4] * 10,
            "Year": [2000, 2020] * 10, "Runtime": 110, "Genres": ["Drama", "Comedy"] * 10,
            "Votes": 5000, "Collection": None, "TMDB_Rating": 7.5, "Directors": "{}",
            "Countries": "US", "Keywords": '["city"]', "Poster_URL": None,
        })

    def test_balanced_profile_and_sparse_metadata(self):
        from diary_insights import cinema_personality, compare_ratings, personality_profile
        for films in (self.films, self.films.assign(Genres=None, Directors=None, Countries=None,
                                                  Votes=None, TMDB_Rating=None, Runtime=None, Year=None)):
            identity, axes = personality_profile(films, compare_ratings(films))
            self.assertEqual(identity[0], "The All-Rounder")
            self.assertTrue(all(0 <= value <= 1 for _, _, value, _ in axes))
            self.assertGreaterEqual(len(cinema_personality(films)), 3)

    def test_unrated_views_count_for_director_and_era(self):
        from diary_insights import compare_ratings, personality_profile
        self.films.loc[:5, ["Rating", "Directors"]] = [None, '{"1":"Director A"}']
        identity, axes = personality_profile(self.films, compare_ratings(self.films))
        self.assertEqual(identity[0], "The Auteur Fan")
        self.assertIn("6 films", identity[1])
        self.assertEqual(len(axes), 5)

    def test_grouped_themes_and_distinct_posters(self):
        from diary_insights import compare_ratings, defining_films
        self.films.loc[[1, 3, 5], "Keywords"] = ['["time travel"]', '["time loop"]', '["memory loss"]']
        self.films.loc[[1, 3], "Collection"] = 100
        self.films.loc[[7, 9], "Collection"] = 200
        self.assertEqual(taste_dna(self.films), [("time and memory", 3, 3, ["Film 1", "Film 5"])])
        picks = defining_films(compare_ratings(self.films), {"time and memory"}, {100, "film5"})
        self.assertEqual(len(picks), 5)
        self.assertFalse(any(r.Collection == 100 or r.Name == "Film 5" for r in picks))
        self.assertLessEqual(sum(r.Collection == 200 for r in picks), 1)

    def test_genre_insight_skips_series_already_on_posters(self):
        from diary_insights import cinema_personality
        self.films.loc[[1, 3], "Name"] = ["Spider-Man: A", "Spider-Man: B"]
        insights = dict(cinema_personality(self.films, {"Spider-Man: C"}))
        self.assertNotIn("Spider-Man", insights["You rate comedy higher"])
