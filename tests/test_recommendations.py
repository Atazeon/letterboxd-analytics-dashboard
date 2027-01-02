import io
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

import pandas as pd
from dashboard_case import DashboardCase
from streamlit.testing.v1 import AppTest

from core.diary_data import normalize_diary
from core.export_profile import make_profile, read_profile
from core.movie_metadata import MetadataError, MovieNotFound
from core.recommendations import (
    franchise_note,
    movie_age_rating,
    rank_movies,
    recommend,
    recommendation_batch,
    resolve_movie,
    watched_movie,
)
from ui.recommendation_ui import movie_card


def film(title, year=2000, rating=5, **kwargs):
    return {'title':title,'year':year,'rating':rating,'date':'2026-01-01',**kwargs}


def movie(identifier, title, year=2000, runtime=110, genre=1, director=1, collection=None):
    return {'id':identifier,'title':title,'original_title':title,'release_date':f'{year}-01-01', 'runtime':runtime,
            'genres':[{'id':genre,'name':'Drama' if genre==1 else 'Horror'}], 'credits':{'crew':[{'id':director,'name':f'Director {director}','job':'Director'}],'cast':[]},
            'original_language':'en','vote_count':1000,'vote_average':7.5,'adult':False,'poster_path':None,'overview':'A test synopsis.', 'belongs_to_collection':{'id':collection} if collection else None}


class RecommendationTests(DashboardCase):
    def setUp(self):
        self.enterContext(patch("ui.recommendation_ui.tmdb_get", return_value={"results": []}))
        self.enterContext(patch("ui.recommendation_ui.provider_plans", return_value={}))

    def diary(self):
        return normalize_diary(pd.DataFrame([{'Name':'Favorite','Year':2000,'Rating':5,'Watched Date':'2025-01-01'}, {'Name':'Favorite','Year':2000,'Rating':4,'Watched Date':'2026-01-01'}]))

    def test_full_export_uses_current_ratings_and_all_watched(self):
        buffer=io.BytesIO()
        with ZipFile(buffer,'w') as archive:
            archive.writestr('diary.csv','unused by this parser')
            archive.writestr('ratings.csv','Date,Name,Year,Rating\n2026-01-01,Favorite,2000,2\n')
            archive.writestr('watched.csv','Date,Name,Year\n2026-01-01,Seen elsewhere,2001\n')
            archive.writestr('watchlist.csv','Date,Name,Year\n2026-01-01,Unseen,2002\n')
            archive.writestr('deleted/ratings.csv','invalid')
        profile=read_profile(buffer.getvalue(),'export.zip',self.diary())
        self.assertEqual(profile['rated'][0]['rating'],2)
        self.assertEqual({item['title'] for item in profile['watched']},{'Favorite','Seen elsewhere'})
        self.assertEqual(profile['watchlist'][0]['title'],'Unseen')

    def test_rewatches_do_not_inflate_profile(self):
        profile=make_profile(self.diary())
        self.assertEqual(len(profile['rated']),1)
        self.assertEqual(profile['rated'][0]['rating'],4)
        self.assertEqual(len(profile['watched']),1)

    def test_ratings_file_is_authoritative(self):
        ratings=pd.DataFrame(columns=['Name','Year','Rating'])
        self.assertFalse(make_profile(self.diary(),ratings=ratings)['rated'])

    def test_watched_alias_and_year_difference(self):
        item=movie(1,'English title',2001)
        item['original_title']='Original title'
        self.assertTrue(watched_movie(item,[film('Original title',2000)]))
        self.assertFalse(watched_movie(item,[film('Different title',2001)]))

    def test_future_and_seen_are_excluded(self):
        seed=movie(1,'Favorite')
        candidates=[movie(2,'Seen',2002),movie(5,'Future',2099),movie(6,'Good pick',2006,90)]
        result=rank_movies(candidates,[(seed,5)],5,{},set(),[film('Seen',2002)],today=date(2026,1,1))
        self.assertEqual([item['id'] for item in result],[6])
        rewatches=rank_movies(candidates,[(seed,5)],5,{},set(),[film('Seen',2002)],allow_rewatches=True,today=date(2026,1,1))
        self.assertEqual({item['id'] for item in rewatches},{2,6})

    def test_taste_outweighs_community_popularity(self):
        liked=movie(1,'Liked',genre=1,director=1)
        disliked=movie(2,'Disliked',genre=2,director=2)
        fitting=movie(3,'Fits',genre=1,director=1)
        popular=movie(4,'Popular',genre=2,director=2)
        popular['vote_average']=9.5
        popular['vote_count']=100000
        result=rank_movies([popular,fitting],[(liked,5),(disliked,1)],3,{}, {4}, [])
        self.assertEqual(result[0]['id'],3)
        self.assertTrue(any('Director 1' in reason and 'Liked' in reason for reason in result[0]['reasons']))
        self.assertFalse(any('Disliked' in reason for reason in result[0]['reasons']))

    def test_franchise_penalty_improves_variety(self):
        seed=movie(1,'Favorite')
        first=movie(2,'Sequel 1',collection=10)
        second=movie(3,'Sequel 2',collection=10)
        other=movie(4,'Different film',collection=20)
        result=rank_movies([first,second,other],[(seed,5)],5,{},set(),[],limit=2)
        self.assertEqual({item['belongs_to_collection']['id'] for item in result},{10,20})

    def test_different_favorites_get_represented(self):
        seed=movie(1,'Favorite')
        candidates=[movie(2,'From second favorite'),movie(3,'From first favorite'),movie(4,'Also from first favorite')]
        links={2:['Second favorite'],3:['First favorite'],4:['First favorite']}
        result=rank_movies(candidates,[(seed,5)],5,links,set(),[],limit=2)
        self.assertIn(2,[item['id'] for item in result])

    def test_empty_diary_can_use_export_ratings(self):
        diary=normalize_diary(pd.DataFrame(columns=['Name','Year','Rating','Watched Date']),allow_empty=True)
        ratings=pd.DataFrame([{'Name':'Favorite','Year':2000,'Rating':5}])
        self.assertEqual(len(make_profile(diary,ratings=ratings)['rated']),1)

    def test_superhero_picks_are_capped_across_studios(self):
        seed = movie(1, "Favorite")
        candidates = [movie(i, f"Pick {i}") for i in range(2, 16)]
        for item in candidates:
            item["genres"].insert(0, {"id": item["id"] % 4 + 10, "name": "Lead genre"})
        for item in candidates[:7]:
            item["keywords"] = {"keywords": [{"name": "superhero"}]}
        candidates[6]["keywords"] = {}
        candidates[6]["production_companies"] = [{"name": "DC Studios"}]
        links = {item["id"]: ["Favorite"] for item in candidates[:7]}
        result = rank_movies(candidates, [(seed, 5)], 5, links, set(), [])
        self.assertEqual(sum(item["id"] < 9 for item in result), 3)
        self.assertEqual(len(result), 10)

    def test_lead_genre_cap_applies_even_when_all_candidates_fit(self):
        seed = movie(1, "Favorite")
        candidates = [movie(i, f"Drama {i}") for i in range(2, 9)]
        candidates.append(movie(9, "Horror", genre=2))
        result = rank_movies(candidates, [(seed, 5)], 5, {9: ["Favorite"]}, set(), [])
        self.assertEqual(sum(item["genres"][0]["id"] == 1 for item in result), 3)
        self.assertIn(9, [item["id"] for item in result])

    def test_age_rating_limit_excludes_unknown_and_higher_ratings(self):
        seed = movie(1, "Favorite")
        candidates = [movie(i, title) for i, title in enumerate(("PG film", "R film", "Unknown"), 2)]
        for item, rating in zip(candidates, ("PG", "R")):
            item["release_dates"] = {"results": [{"iso_3166_1": "US", "release_dates": [{"certification": rating}]}]}
        result = rank_movies(candidates, [(seed, 5)], 5, {}, set(), [], max_age_rating="PG-13")
        self.assertEqual([(m["title"], m["age_rating"]) for m in result], [("PG film", "PG")])
        candidates[1]["release_dates"]["results"][0]["release_dates"][0]["certification"] = "NC-17"
        result = rank_movies(candidates, [(seed, 5)], 5, {}, set(), [])
        self.assertEqual({m["title"] for m in result}, {"PG film", "R film", "Unknown"})
        result = rank_movies(candidates, [(seed, 5)], 5, {}, set(), [], max_age_rating="R / NC-17")
        self.assertEqual({m["age_rating"] for m in result}, {"PG", "NC-17"})

    def test_age_rating_equivalents_and_us_priority(self):
        releases = lambda country, label: {"iso_3166_1": country, "release_dates": [{"certification": label}]}
        for regions, expected in [
            ([releases("US", "G")], (0, "G")),
            ([releases("US", "PG")], (0, "PG")),
            ([releases("US", "TV-MA")], (2, "TV-MA")),
            ([releases("GB", "15")], (2, "15 (GB)")),
            ([releases("CA", "14A"), releases("AU", "MA 15+")], (2, "MA 15+ (AU)")),
            ([releases("GB", "18"), releases("US", "R")], (2, "R")),
        ]:
            self.assertEqual(movie_age_rating({"release_dates": {"results": regions}}), expected)

    def fake_catalog(self):
        seed=movie(1,'Favorite')
        seen=movie(2,'Seen',2002)
        pick=movie(3,'Watchlist pick',2003)
        other=movie(4,'Other pick',2004)
        seed['recommendations']={'results':[seen,pick,other]}
        catalog={item['id']:item for item in [seed,seen,pick,other]}
        def get(path,**params):
            if path=='search/movie':
                return {'results':[item for item in catalog.values() if item['title']==params['query']]}
            return catalog[int(path.split('/')[1])]
        return get

    def test_end_to_end_watchlist_only_and_watched_exclusion(self):
        profile={'rated':[film('Favorite')], 'watched':[film('Favorite'),film('Seen',2002)], 'watchlist':[film('Watchlist pick',2003),film('Seen',2002)]}
        result=recommend(profile,self.fake_catalog(),watchlist_only=True)
        self.assertEqual([item['title'] for item in result['movies']],['Watchlist pick'])
        result=recommend(profile,self.fake_catalog())
        self.assertEqual({item['title'] for item in result['movies']},{'Watchlist pick','Other pick'})
        self.assertTrue(all(item['reasons'] for item in result['movies']))
        for item in result["movies"]:
            card = movie_card(item, None, None, histories=result["histories"])
            self.assertIn("Predicted rating", card)
            self.assertIn("5.0 / 5 ★", card)
            self.assertIn("confidence", card)
        result = recommend(profile, self.fake_catalog(), exclude_watchlist=True)
        self.assertEqual([item['title'] for item in result['movies']], ['Other pick'])

    def test_cached_taste_survives_filter_changes_and_expires(self):
        profile = {"rated": [film("Favorite")], "watched": [], "watchlist": [film("Watchlist pick", 2003)]}
        cache = {}
        from core.movie_metadata import rated_movie
        with patch("core.recommendations.rated_movie", wraps=rated_movie) as resolve:
            def picks(**filters):
                return recommend(profile, self.fake_catalog(), cache=cache, **filters)["movies"]
            self.assertEqual([m["id"] for m in picks(watchlist_only=True)], [3])
            self.assertEqual({m["id"] for m in picks()}, {2, 3, 4})
            self.assertEqual({m["id"] for m in picks(dismissed_ids={3})}, {2, 4})
            self.assertEqual(resolve.call_count, 1)
            cache["expires"] = 0
            picks()
            self.assertEqual(resolve.call_count, 2)
            with patch("core.recommendations.MODEL", "new-model"):
                picks()
            self.assertEqual(resolve.call_count, 3)

    def test_discovery_broadens_the_pool_without_returning_watched_films(self):
        profile = {
            "rated": [film("Favorite")],
            "watched": [film("Favorite"), film("Seen", 2002)],
            "watchlist": [film("Watchlist pick", 2003)],
        }
        unseen = movie(7, "Discovered film", 2006)
        base_catalog = self.fake_catalog()

        def get(path, **params):
            if path == "discover/movie":
                return {"results": [unseen, movie(2, "Seen", 2002)]}
            if path == "movie/7":
                return unseen
            return base_catalog(path, **params)

        result = recommend(profile, get, candidate_pool=True)
        titles = {item["title"] for item in result["movies"]}
        self.assertIn("Discovered film", titles)
        self.assertNotIn("Seen", titles)
        watchlist = recommend(profile, get, candidate_pool=True, watchlist_only=True)
        self.assertEqual([item["title"] for item in watchlist["movies"]], ["Watchlist pick"])

    def test_missing_tmdb_candidate_does_not_abort_recommendations(self):
        catalog = self.fake_catalog()

        def get(path, **params):
            if path == "movie/3":
                raise MovieNotFound("Missing movie")
            return catalog(path, **params)

        profile = {
            "rated": [film("Favorite")],
            "watched": [film("Favorite"), film("Seen", 2002)],
            "watchlist": [],
        }
        self.assertEqual([movie["id"] for movie in recommend(profile, get)["movies"]], [4])

    def test_no_rating_history_asks_for_ratings(self):
        result=recommend({'rated':[],'watched':[],'watchlist':[]},lambda *args: self.fail('No API request expected'))
        self.assertFalse(result['movies'])
        self.assertIn('fresh export',result['notes'][0])

    def test_wrong_search_match_not_used(self):
        self.assertIsNone(resolve_movie(film('Favorite'),lambda *args,**kwargs:{'results':[movie(1,'Unrelated')], 'titles':[]}))

    def test_alternate_title_resolves_without_guessing(self):
        target=movie(63,'Twelve Monkeys',1995)
        def get(path,**params):
            if path=='search/movie':
                return {'results':[target]}
            self.assertEqual(path,'movie/63/alternative_titles')
            return {'titles':[{'title':'12 Monkeys'}]}
        self.assertEqual(resolve_movie(film('12 Monkeys',1995),get)['id'],63)

    def test_alternate_title_in_watched_history_is_excluded(self):
        candidate=movie(63,'Twelve Monkeys',1995)
        candidate['alternative_titles']={'titles':[{'title':'12 Monkeys'}]}
        self.assertTrue(watched_movie(candidate,[film('12 Monkeys',1995)]))
        self.assertFalse(rank_movies([candidate],[(movie(1,'Favorite'),5)],5,{},set(),[film('12 Monkeys',1995)]))

    def test_provider_plans_and_free_filter(self):
        from ui.recommendation_ui import group_services, matches_streaming

        providers = [
            {"provider_id": 1, "provider_name": "Subscription"},
            {"provider_id": 2, "provider_name": "Ad channel"},
            {"provider_id": 3, "provider_name": "Rental store"},
            {"provider_id": 4, "provider_name": "Mixed"},
        ]
        plans = {1: ["flatrate"], 2: ["ads"], 3: ["rent", "buy"], 4: ["free", "flatrate"]}
        self.assertEqual(group_services(providers, plans), {"Subscription": {1}, "Mixed": {4}})
        movie = {"streaming": {"free": [providers[3]]}}
        self.assertFalse(matches_streaming(movie, {4}, False))
        self.assertTrue(matches_streaming(movie, set(), False, include_free=True))

    def test_recommendation_ui_and_session_isolation(self):
        script=str(Path(__file__).resolve().parents[1]/'dashboard.py')
        result={'movies':[{**movie(i,title,2004),'reasons':['Because you liked Favorite.']} for i,title in [(4,'Recommendation'),(5,'Another pick'),(6,'Third'),(7,'Fourth')]], 'notes':['A test profile.']}
        with patch.dict('os.environ',{'TMDB_API_KEY':'test-key'}), patch('ui.recommendation_ui.recommend',return_value=result) as engine:
            app=AppTest.from_file(script).run()
            next(button for button in app.button if button.label == "Try Atazeon’s example").click().run()
            app.button(key="nav_auto_awesome").click().run()
            self.assertFalse(app.exception)
            next(button for button in app.button if button.label=='Find recommendations').click().run()
            self.assertFalse(app.exception)
            self.assertEqual(engine.call_count,1)
            self.assertTrue(any('Recommendation (2004)' in block.value for block in app.get('html')))
            regions = {"results": [{"iso_3166_1": "CA", "english_name": "Canada"}]}
            with patch("ui.recommendation_ui.tmdb_get", side_effect=lambda path, *_, **kw: regions if path.endswith("regions") else {"results": []}):
                app.run()
                app.selectbox(key="recommendation_watch_region").select("CA").run()
                self.assertFalse(app.exception)
                self.assertFalse(any("Recommendation (2004)" in block.value for block in app.get("html")))
            other=AppTest.from_file(script).run()
            next(button for button in other.button if button.label == "Try Atazeon’s example").click().run()
            self.assertFalse(any('Recommendation (2004)' in block.value for block in other.get('html')))

    def test_watchlist_filter_resets_when_switching_to_example(self):
        buffer=io.BytesIO()
        with ZipFile(buffer,'w') as archive:
            archive.writestr('diary.csv','Name,Year,Rating,Watched Date\nSe7en,1995,5,2026-12-01\n')
            archive.writestr('watchlist.csv','Name,Year\nUnseen,2000\n')
        class UploadedExport(io.BytesIO):
            name='export.zip'
        script=str(Path(__file__).resolve().parents[1]/'dashboard.py')
        with patch('streamlit.file_uploader',return_value=UploadedExport(buffer.getvalue())), patch('ui.recommendation_ui.recommend',return_value={'movies':[],'notes':[]}):
            app=AppTest.from_file(script).run()
            app.button[0].click().run()
            app.button(key="nav_auto_awesome").click().run()
            next(box for box in app.selectbox if box.label == "Watchlist").select("Watchlist only")
            next(button for button in app.button if button.label=='Find recommendations').click().run()
            self.assertEqual(next(box for box in app.selectbox if box.label == "Watchlist").value, "Watchlist only")
            with patch("streamlit.file_uploader", return_value=None):
                next(button for button in app.button if button.label == "Try Atazeon’s example").click().run()
                app.button(key="nav_auto_awesome").click().run()
            self.assertFalse(app.exception)
            self.assertEqual(next(box for box in app.selectbox if box.label == "Watchlist").value, "Include watchlist films")

    def test_unseen_series_starts_with_first_film(self):
        seed = movie(1, "Favorite")
        first = movie(2, "First", 2001, collection=10)
        sequel = movie(3, "Sequel", 2003, collection=10)
        seed["recommendations"] = {"results": [sequel]}
        catalog = {item["id"]: item for item in (seed, first, sequel)}

        def get(path, **params):
            if path == "search/movie":
                return {"results": [seed]}
            if path == "collection/10":
                return {"parts": [sequel, first]}
            return catalog[int(path.split("/")[1])]

        profile = {"rated": [film("Favorite")], "watched": [film("Favorite")], "watchlist": []}
        result = recommend(profile, get, allow_rewatches=True)
        self.assertEqual([item["id"] for item in result["movies"]], [2])
        self.assertIn("first film", result["movies"][0]["reasons"][0])
        profile["watched"].append(film("First", 2001))
        self.assertEqual([item["id"] for item in recommend(profile, get)["movies"]], [3])

    def test_franchise_note_uses_release_order_and_watched_history(self):
        first = movie(1, "The Godfather", 1972)
        second = movie(2, "The Godfather Part II", 1974)
        third = movie(3, "The Godfather Part III", 1990)
        parts = [third, second, first]
        self.assertIsNone(franchise_note(first, parts, []))
        self.assertIn("You’ve already seen The Godfather", franchise_note(second, parts, [film("The Godfather", 1972)]))
        self.assertIn("watching The Godfather first", franchise_note(second, parts, []))

    def test_genre_discovery_has_one_slot_and_obeys_filters(self):
        history = [(movie(100, "Favorite"), 5)]
        familiar = [movie(i, f"Familiar {i}") for i in range(1, 9)]
        unusual = [movie(i, f"Unusual {i}", genre=2, director=2) for i in range(10, 13)]
        unusual[1]["vote_count"] = 3
        picks = rank_movies(familiar + unusual, history, 5, {}, set(), {12}, diversify=False, explore=True)
        self.assertEqual([m["id"] for m in picks if m.get("rare_genre")], [10])
        regular = recommendation_batch(picks, [])
        self.assertFalse(any(m.get("explore_genre") for m in regular))
        batch = recommendation_batch(picks, regular, explore=True)
        self.assertEqual(len(batch), 4)
        self.assertEqual(batch[-1]["id"], 10)
        self.assertIn("Try something different · Horror", movie_card(batch[-1], None, None))
        connected = movie(13, "Familiar director", genre=2)
        choices = rank_movies(familiar + [connected], history, 5, {}, set(), set(), diversify=False, explore=True)
        self.assertEqual(recommendation_batch(choices, [], explore=True)[-1]["explore_genre"], "Horror")
        self.assertEqual(len(recommendation_batch(familiar, [], explore=True)), 4)
        self.assertFalse(rank_movies(unusual, history, 5, {}, set(), set(), max_age_rating="PG", explore=True))

    def test_tv_adaptations_excluded_but_film_spinoffs_remain(self):
        items = [movie(i, f"Film {i}") for i in range(1, 5)]
        for item, tag in zip(items, ["based on tv series", "television spin-off", "spin-off"]):
            item["keywords"] = {"keywords": [{"name": tag}]}
        items[3]["belongs_to_collection"] = {"id": 19387}
        items.append(movie(16320, "Serenity"))
        picks = rank_movies(items, [(movie(100, "Favorite"), 5)], 5, {}, set(), set(), explore=True)
        self.assertEqual([m["id"] for m in picks], [3])

    def test_batches_are_varied_and_do_not_repeat(self):
        items = [
            {**movie(i, f"Film {i}", genre=i % 4 + 1, director=i), "features": {
                "genres": [(i % 4 + 1, "")], "directors": [(i, "")]
            }}
            for i in range(1, 9)
        ]
        first = recommendation_batch(items, [])
        second = recommendation_batch(items, first)
        self.assertEqual([len(first), len(second)], [4, 4])
        self.assertFalse({m["id"] for m in first} & {m["id"] for m in second})
        self.assertEqual(recommendation_batch(items[:-1], first), [])
        self.assertEqual(recommendation_batch(items[:5], first), [])
        for batch in (first, second):
            self.assertEqual(len({m["features"]["genres"][0][0] for m in batch}), 4)

    def test_batches_allow_overlap_but_never_repeat_films(self):
        items = [{**movie(i, f"Film {i}"), "features": {"genres": [(1, "Drama")], "directors": [(2, "Alex")]}}
                 for i in range(8)]
        items[0]["shared_unseen"] = True
        first = recommendation_batch(items, [])
        self.assertEqual(first, items[:4])
        self.assertEqual(recommendation_batch(items, first), items[4:])
        duplicates = [dict(items[0], id=20), dict(items[1], title="Alias")]
        self.assertEqual(recommendation_batch(items[:7] + duplicates, first), [])

    def test_previous_themes_and_collections_are_deprioritized(self):
        def themed(i):
            return dict(movie(i, str(i), collection=10), keywords={"keywords": [{"id": 11, "name": "superhero"}]})
        items = [themed(2), dict(themed(3), belongs_to_collection=None)] + [movie(i, str(i)) for i in range(4, 8)]
        self.assertEqual(recommendation_batch(items, [themed(1)]), items[2:])

    def test_low_ratings_can_still_use_watchlist(self):
        profile = {"rated": [film("Favorite", rating=2)], "watchlist": [film("Watchlist pick", 2003)], "watched": []}
        result = recommend(profile, self.fake_catalog())
        self.assertEqual([m["id"] for m in result["movies"]], [3])
        self.assertFalse(recommend(profile, self.fake_catalog(), exclude_watchlist=True)["movies"])

    def test_streaming_aliases_keep_add_ons_separate(self):
        from ui.recommendation_ui import group_services
        providers = [{"provider_id": i, "provider_name": name} for i, name in enumerate(
            ("Prime Video", "Amazon Prime Video", "Max", "HBO Max", "Max Amazon Channel"), 1)]
        self.assertEqual(group_services(providers, {}), {"Amazon Prime Video": {1, 2}, "HBO Max": {3, 4}, "Max Amazon Channel": {5}})

    def test_ui_api_failure_is_retryable(self):
        script=str(Path(__file__).resolve().parents[1]/'dashboard.py')
        with patch.dict('os.environ',{'TMDB_API_KEY':'test-key'}), patch('ui.recommendation_ui.recommend',side_effect=[MetadataError('Temporarily unavailable'), {'movies': [], 'notes': ['Retry successful']}]):
            app=AppTest.from_file(script).run()
            next(button for button in app.button if button.label == "Try Atazeon’s example").click().run()
            app.button(key="nav_auto_awesome").click().run()
            next(button for button in app.button if button.label=='Find recommendations').click().run()
            self.assertFalse(app.exception)
            self.assertTrue(app.warning)
            next(button for button in app.button if button.label == "Retry failed lookups").click().run()
            self.assertFalse(app.exception)
            self.assertTrue(any(info.value == "Retry successful" for info in app.info))


if __name__=='__main__':
    unittest.main()
