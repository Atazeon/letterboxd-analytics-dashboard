import unittest
from unittest.mock import patch

import pandas as pd

from ui.diary_insights import calendar_html, movie_records, rating_gaps, render_gaps, render_gems, render_top_weekday, favorite_themes, viewing_chart
from ui.pairing_ui import genre_averages, render_genres
from ui.presentation import poster_grid
from ui.saved_profile_ui import profile_changes
from test_recommendations import film


class InsightTests(unittest.TestCase):
    def test_adaptive_poster_rows(self):
        for count, columns in [(5, 5), (6, 6), (7, 7), (8, 5), (11, 6), (12, 6), (14, 7), (15, 5), (20, 7)]:
            grid = poster_grid(["<article/>"] * count, adaptive=True)
            self.assertIn(f"columns-{columns}", grid)
            self.assertEqual(grid.count("<article/>"), count)
            self.assertEqual("compact" in grid, count > 10)

    @patch("ui.diary_insights.st.html")
    def test_poster_stats_preserve_ratings_and_escape_titles(self, html):
        render_gaps(pd.DataFrame([dict(Name="A & B", Year=2001, Rating=3, Average=4.25, Gap=-1.25)]))
        card = html.call_args.args[0]
        for value in ("A &amp; B (2001)", "3 ★", "TMDB 4.25 / 5", "-1.25 ★", "No poster available"):
            self.assertIn(value, card)
        film = dict(title="<Film>", year=2001, id=2, popularity=1, rating=4.5,
                    release_date="2001-10-01", votes=980.0, poster="/movie.jpg")
        with patch("ui.diary_insights.tmdb_get", return_value={"results": []}):
            render_gems([film], "test")
        card = html.call_args.args[0]
        for value in ("&lt;Film&gt; (2001)", "4.5 ★", "980 TMDB votes", "w342/movie.jpg"):
            self.assertIn(value, card)

    @patch("ui.diary_insights.st.html")
    def test_ranked_grids_keep_the_six_best_candidates_for_mobile(self, html):
        render_gaps(pd.DataFrame([dict(Name=f"Gap {i}", Year=2000, Rating=4, Average=4-i/2, Gap=i/2)
                                  for i in range(1, 9)]))
        gems = [dict(title=f"Gem {i}", year=2000, id=i, popularity=1, rating=5,
                     release_date="2000-01-01", votes=i+24) for i in range(8, 0, -1)]
        with patch("ui.diary_insights.tmdb_get", return_value={"results": []}):
            render_gems(gems, "test")
        gaps, gems_grid = [call.args[0] for call in html.call_args_list]
        self.assertIn('class="poster-grid ranked"', gaps)
        self.assertEqual(gaps.count('class="rewatch-title"'), 6)
        self.assertIn("Gap 3", gaps)
        self.assertNotIn("Gap 2", gaps)
        self.assertIn("columns-5 mobile-six", gems_grid)
        self.assertEqual(gems_grid.count('class="rewatch-title"'), 8)
        self.assertLess(gems_grid.index("Gem 6"), gems_grid.index("Gem 7"))

    @patch("ui.diary_insights.st.html")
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
        diary = diary.assign(Name="A", Runtime=None, Year=None)
        records = movie_records(films, diary)
        self.assertEqual([values for _, values, _, _ in records], ["120 min", "1960", "2 viewings", "2 days"])
        self.assertTrue(all(len(ties) == 2 for _, _, ties, _ in records))
        self.assertEqual(movie_records(films, diary.iloc[:0]), records[:2])

    def test_themes_ignore_incidental_keywords_and_count_each_film_once(self):
        films = pd.DataFrame({"Name": list("ABCDE"), "Rating": [5, 4, 4.5, 2, None],
                              "Keywords": ['["time travel","time loop","city"]'] * 3 + ['["city"]', '["time travel"]']})
        themes = favorite_themes(films)
        self.assertEqual([t[:3] for t in themes], [("Time travel", 4.5, 4)])
        self.assertEqual([r.Name for r in themes[0][3]], ["A", "C"])
        self.assertEqual(favorite_themes(films.assign(Keywords='["city","hero","new york city"]')), [])

    def test_themes_skip_overlap_and_repeated_franchises(self):
        films = pd.DataFrame({
            "Name": ["Spider-Man: A", "Spider-Man: B", "Other", "Third", "Fourth", "Fifth"],
            "Rating": [5] * 6, "Collection": [123, 321, None, None, None, None],
            "Keywords": ['["superhero","friendship","revenge"]'] + ['["superhero","friendship"]'] * 3 +
                        ['["revenge"]'] * 2,
        })
        themes = favorite_themes(films)
        self.assertEqual(len(themes), 2)
        self.assertEqual([r.Name for t in themes for r in t[3]], ["Spider-Man: A", "Other", "Fourth", "Fifth"])

    def test_rating_gaps_use_latest_rated_viewing_and_skip_missing_scores(self):
        frame = pd.DataFrame({
            "Name": ["A", "A", "A", "B", "C", "D"], "Year": [2000] * 6,
            "Watched Date": pd.date_range("2024-01-01", periods=6),
            "Rating": [1, 5, None, 2, 4, 5], "TMDB_Rating": [8, 8, 8, 9, 0, None],
        })
        from ui.diary_insights import compare_ratings
        from core.diary_data import diary_films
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

    @patch("ui.diary_insights.st.vega_lite_chart")
    def test_chart_keeps_dense_months_without_crowding_labels(self, chart):
        for months, layers in [(1, 2), (36, 1)]:
            viewing_chart(pd.Series(range(1, months + 1)), "Month")
            spec = chart.call_args.kwargs["spec"]
            self.assertEqual(len(spec["data"]["values"]), months)
            self.assertEqual(len(spec["layer"]), layers)

    def test_genres_average_matched_films_only(self):
        genres = {"A": ["Drama", "Comedy"], "B": ["Drama"]}
        data = genre_averages([film("A"), film("B", rating=2), film("C")],
                                       lambda title, year: genres.get(title))
        self.assertEqual(data, {"Drama": (3.5, 2), "Comedy": (5, 1)})

    @patch("ui.pairing_ui.st")
    @patch("ui.pairing_ui.tmdb_get", return_value={"genres": [{"id": 1, "name": "Drama"}]})
    @patch("ui.pairing_ui.find_movie", return_value={"genre_ids": [1]})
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
        from ui.diary_insights import favorites_by_category, compare_ratings, personality_profile
        for films in (self.films, self.films.assign(Genres=None, Directors=None, Countries=None,
                                                  Votes=None, TMDB_Rating=None, Runtime=None, Year=None)):
            identity, axes = personality_profile(films, compare_ratings(films))
            self.assertEqual(identity[0], "The All-Rounder")
            self.assertTrue(all(0 <= value <= 1 for _, _, value, _ in axes))
            self.assertEqual(len(favorites_by_category(films)), 3 if films.Year.notna().any() else 0)

    def test_unrated_views_count_for_director_and_era(self):
        from ui.diary_insights import compare_ratings, personality_profile
        self.films.loc[:5, ["Rating", "Directors"]] = [None, '{"1":"Director A"}']
        identity, axes = personality_profile(self.films, compare_ratings(self.films))
        self.assertEqual(identity[0], "The Auteur Fan")
        self.assertIn("6 films", identity[1])
        self.assertEqual(len(axes), 5)

    def test_grouped_themes_and_distinct_posters(self):
        from ui.diary_insights import compare_ratings, favorites_by_category, signature_films
        self.films.loc[[1, 3, 5], "Keywords"] = ['["time travel"]', '["time loop"]', '["time machine"]']
        self.films.loc[[1, 3], "Collection"] = 100
        self.films.loc[[7, 9], "Collection"] = 200
        themes = favorite_themes(self.films)
        self.assertEqual([r.Name for r in themes[0][3]], ["Film 1", "Film 5"])
        rated = compare_ratings(self.films)
        preferences = favorites_by_category(rated)
        picks = signature_films(rated, preferences, themes)
        self.assertEqual(len(picks), 3)
        self.assertEqual(picks[0][1], "Defining film")
        self.assertFalse(any(r.Collection == 100 or r.Name == "Film 5" for r, _ in picks))
        self.assertLessEqual(sum(r.Collection == 200 for r, _ in picks), 1)
        self.assertTrue(all(reason for _, reason in picks))
        rated.loc[19, "Poster_URL"] = "poster"
        self.assertEqual([r.Name for r, _ in picks],
                         [r.Name for r, _ in signature_films(rated, preferences, themes)])

    def test_personality_matches_traits_and_signature_roles(self):
        from ui.diary_insights import compare_ratings, personality_profile, signature_films, personal_insights
        films = self.films.assign(Views=1, Votes=12000, Rating=4, Genres="Drama")
        films.loc[0, "Rating"] = 5
        films.loc[1, "Views"] = 12
        films.loc[2, "Votes"] = 500
        films.loc[3, "TMDB_Rating"] = 5
        films.loc[4, "Genres"] = "Western"
        rated = compare_ratings(films)
        (identity, _, secondary), axes = personality_profile(films, rated)
        self.assertNotEqual(identity, secondary[0])
        self.assertEqual(len(axes), 6)
        picks = signature_films(rated, {}, [])
        self.assertEqual([label for _, label in picks], [
            "Defining film", "Comfort film", "Personal discovery", "Against the crowd", "Unexpected favorite"])
        self.assertEqual(len({row.Name for row, _ in picks}), 5)
        films.loc[10:, ["Runtime", "Rating"]] = [80, 2]
        self.assertTrue(any("30 minutes longer" in text for text in personal_insights(films, compare_ratings(films))))

    def test_contradictions_use_other_ratings_and_skip_featured_films(self):
        from ui.diary_insights import contradictions
        films = self.films.assign(Genres="Drama", Rating=4.0)
        films.loc[:5, "Genres"] = "Horror"
        films.loc[:4, "Rating"] = 2
        films.loc[5, "Rating"] = 5
        row, reason = contradictions(films, [], [])["A genre exception"]
        self.assertEqual(row.Name, "Film 5")
        self.assertIn("2.00 stars", reason)
        self.assertFalse(contradictions(films, [(row, "Comfort film")], []))
        self.assertFalse(contradictions(films.assign(Genres=None, Year=None), [], []))
