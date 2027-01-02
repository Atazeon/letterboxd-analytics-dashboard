from concurrent.futures import ThreadPoolExecutor
import psycopg
import os
import unittest
from uuid import uuid4

from scripts.migrate import migrate
from storage.saved_profiles import ProfileStore, PrivateProfile


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "Needs a test Postgres database")
class ProfileUpdateTests(unittest.TestCase):
    def setUp(self):
        self.store = ProfileStore(os.environ["TEST_DATABASE_URL"])
        self.addCleanup(self.store.pool.close)
        with self.store.connect() as db:
            migrate(db)
        self.store.cleanup()
        self.email = uuid4().hex + "@example.org"
        self.name = uuid4().hex[:24]

    def tearDown(self):
        with self.store.connect() as db:
            db.execute("DELETE FROM letterboxd_profiles WHERE username = %s", (self.name,))

    def test_cached_results_follow_profile_version(self):
        version = self.store.save(self.name, {"watched": []}, verified_email=self.email)
        self.store.load(self.name)[0]["watched"].append("local edit")
        self.assertEqual(self.store.load(self.name)[0]["watched"], [])
        for key in ("watchlist", "franchises"):
            self.store.result(self.name, version, key, "today", [{"id": 1}])
            self.assertEqual(self.store.result(self.name, version, key, "today"), [{"id": 1}])
            self.assertIsNone(self.store.result(self.name, version, key, "tomorrow"))
        self.store.save_matches(self.name, version, self.email, {})
        current = self.store.load(self.name)[1]
        self.store.result(self.name, version, "watchlist", "today", [{"id": 2}])
        self.assertIsNone(self.store.result(self.name, current, "watchlist", "today"))

    def test_matched_ids_survive_sessions_and_manual_corrections_take_priority(self):
        from unittest.mock import patch
        from streamlit.testing.v1 import AppTest

        def render():
            import pandas as pd
            import streamlit as st
            from ui.library import enrich_upload
            frame = pd.DataFrame({"Name": ["Example"], "Year": [2001], "Runtime": [None]})
            state = {"movies": {}, "error": "", "matched_ids": st.session_state["ids"]}
            enrich_upload(frame, state, st.session_state["matches"], "key", ["Runtime"])

        profile = {"rated": [{"title": "Example", "year": 2001, "rating": 4}], "watched": [{"title": "Example", "year": 2001}]}
        version = self.store.save(self.name, profile, verified_email=self.email)
        with patch("ui.saved_profile_ui.profile_store", return_value=self.store), patch(
            "core.movie_metadata.fetch_movie_metadata", return_value={"TMDB_ID": 51, "Runtime": 90}
        ) as fetch:
            for matches in ({}, {}, {"example:2001": 62}):
                app = AppTest.from_function(render)
                app.session_state["saved_version"] = (self.name, version)
                saved, _ = self.store.load(self.name)
                app.session_state["ids"] = saved.get("_matched_ids", {})
                if app.session_state["ids"]:
                    self.assertEqual(saved["rated"][0]["tmdb_id"], 51)
                    self.assertEqual(saved["watched"][0]["tmdb_id"], 51)
                app.session_state["matches"] = matches
                app.run(timeout=15)
                self.assertFalse(app.exception)
            self.assertEqual([call.args[3:] for call in fetch.call_args_list], [(), (51,), (62,)])

    def test_rankings_survive_a_second_session(self):
        from unittest.mock import patch
        from streamlit.testing.v1 import AppTest
        from ui.franchise_tracker import build_series

        def render():
            import pandas as pd
            import streamlit as st
            from ui.recommendation_ui import render_watchlist_ranking
            from ui.franchise_tracker import load_franchises

            profile = {"watched": [{"title": "First", "year": 2000}], "rated": [],
                       "watchlist": [{"title": "Next", "year": 2001}]}
            render_watchlist_ranking(profile, "test", "key")
            series = load_franchises(profile, "test", "key", pd.DataFrame(columns=["Name", "Year", "Watched Date"]))
            st.text(series[0].upcoming["title"])

        version = self.store.save(self.name, {}, verified_email=self.email)
        row = {"Film": "Next (2001)", "Predicted rating": 4, "Estimated range": "",
               "key": ("next", 2001), "id": 2, "poster": None}
        parts = [{"id": 1, "title": "First", "release_date": "2000-01-01"},
                 {"id": 2, "title": "Next", "release_date": "2001-01-01"}]
        series = build_series({"id": 3, "name": "Films", "parts": parts}, {1: (4, "")}, "2026-01-01")
        with patch("ui.saved_profile_ui.profile_store", return_value=self.store), \
                patch("ui.recommendation_ui.rank_watchlist", return_value=[row]) as rank, \
                patch("ui.franchise_tracker.franchise_progress", return_value=([series], 0)) as track:
            for _ in range(2):
                app = AppTest.from_function(render)
                app.session_state["saved_version"] = (self.name, version)
                app.run()
                self.assertFalse(app.exception)
                self.assertEqual(app.text[0].value, "Next")
                self.assertEqual(app.session_state["watchlist_ranking"][1], [row])
        rank.assert_called_once()
        track.assert_called_once()

    def test_update_and_undo_are_versioned(self):
        first = self.store.save(self.name, {"watched": []}, verified_email=self.email)
        original, _ = self.store.load(self.name)
        self.assertTrue(self.store.versions_current({self.name: first}))
        changed = {"watched": [{"title": "Arrival", "year": 2016}]}
        updated = self.store.save(self.name.upper(), changed, verified_email=self.email, expected_update=first)
        self.assertFalse(self.store.versions_current({self.name: first}))
        self.assertTrue(self.store.versions_current({self.name: updated}))
        self.assertIsNone(self.store.previous_export(self.name, first))
        self.assertEqual(self.store.previous_export(self.name, updated)["watched"], [])
        self.assertNotEqual(self.store.load(self.name)[0], original)
        with self.assertRaises(ValueError):
            self.store.save(self.name, {}, verified_email=self.email, expected_update=first)
        self.assertFalse(self.store.undo_save(self.name, first))
        self.assertTrue(self.store.undo_save(self.name, updated))
        self.assertEqual(self.store.load(self.name)[0], original)
        self.assertFalse(self.store.undo_save(self.name, updated))

    def test_pool_recovers_after_idle_disconnect(self):
        self.store.save(self.name, {"watched": []}, verified_email=self.email)
        with self.store.connect() as db:
            pid = db.info.backend_pid
        with psycopg.connect(os.environ["TEST_DATABASE_URL"]) as other:
            other.execute("SELECT pg_terminate_backend(%s, 2000)", (pid,))
        self.assertEqual(self.store.owner(self.name), self.email)
        with ThreadPoolExecutor(max_workers=12) as workers:
            rows = list(workers.map(self.store.load, [self.name] * 24))
        self.assertTrue(all(row[0] == {"watched": []} for row in rows))
        self.assertLessEqual(self.store.pool.get_stats()["pool_size"], 5)

    def test_verified_address_and_device(self):
        created = self.store.save(self.name, {}, verified_email=self.email, remember_token="token")
        self.assertEqual(self.store.owner(self.name), self.email)
        self.assertNotIn(self.email, str(self.store.load(self.name)))
        self.assertTrue(self.store.trusted(self.name, "token"))
        self.assertFalse(self.store.trusted(self.name, "other"))
        with self.assertRaises(ValueError):
            self.store.save(self.name, {}, verified_email="other@example.org", expected_update=created)
        with self.assertRaises(ValueError):
            self.store.manage(self.name, created, "other@example.org")
        self.store.manage(self.name, created, self.email, "new@example.org")
        self.assertFalse(self.store.trusted(self.name, "token"))
        self.assertEqual(self.store.owner(self.name), "new@example.org")
        self.store.manage(self.name, self.store.load(self.name)[1], "new@example.org")
        self.assertIsNone(self.store.load(self.name))

    def test_privacy_revokes_cached_profiles_and_survives_undo(self):
        other = ProfileStore(os.environ["TEST_DATABASE_URL"])
        self.addCleanup(other.pool.close)
        original = self.store.save(self.name, {"rated": []}, verified_email=self.email)
        self.assertIsNotNone(other.load(self.name))
        other.result(self.name, original, "watchlist", "today", ["hidden"])
        with self.assertRaises(ValueError):
            self.store.set_private(self.name, original, "wrong@example.org", True)
        private = self.store.set_private(self.name, original, self.email, True)
        self.assertFalse(other.versions_current({self.name: private}))
        self.assertIsNone(other.result(self.name, original, "watchlist", "today"))
        for version in (None, original):
            with self.assertRaises(PrivateProfile):
                other.load(self.name, unlocked=version)
        self.assertTrue(other.load(self.name, unlocked=private)[0]["_private"])
        with self.assertRaises(PrivateProfile):
            other.load(self.name)
        updated = self.store.save(self.name, {}, expected_update=private, verified_email=self.email)
        with self.assertRaises(PrivateProfile):
            other.load(self.name, unlocked=private)
        self.assertTrue(self.store.undo_save(self.name, updated))
        with self.assertRaises(PrivateProfile) as denied:
            other.load(self.name)
        self.store.set_private(self.name, denied.exception.version, self.email, False)
        self.assertFalse(other.load(self.name)[0]["_private"])

    def test_manual_recovery_requires_both_proofs_and_revokes_access(self):
        from unittest.mock import patch
        from scripts.recover_profile import recover
        first = self.store.save(self.name, {}, verified_email=self.email, private=True, remember_token="device")
        with patch("scripts.recover_profile.secrets.token_hex", return_value="secret"), patch("builtins.print"):
            for bio, reply, elapsed in [("wrong", "reply-secret", 1), ("LBA-secret", "wrong", 1),
                                        ("LBA-secret", "reply-secret", 1800)]:
                with patch("builtins.input", side_effect=[bio, reply]), patch(
                    "scripts.recover_profile.monotonic", side_effect=[0, elapsed]
                ), self.assertRaises(ValueError):
                    recover(self.store, self.name, "new@example.org")
                self.assertEqual(self.store.owner(self.name), self.email)
            with patch("builtins.input", side_effect=["LBA-secret", "reply-secret"]):
                recover(self.store, self.name, "new@example.org")
        self.assertFalse(self.store.trusted(self.name, "device"))
        self.assertEqual(self.store.owner(self.name), "new@example.org")
        with self.assertRaises(PrivateProfile):
            self.store.load(self.name, unlocked=first)

    def test_cooldown(self):
        self.store.reserve_email(self.email)
        with self.assertRaises(ValueError):
            self.store.reserve_email(self.email)

    def test_verified_matches_are_scoped_and_versioned(self):
        profile = {"watched": [{"title": "Arrival", "year": 2016}]}
        version = self.store.save(self.name, profile, verified_email=self.email)
        matches = {"arrival:2016": 329865}
        with self.assertRaises(ValueError):
            self.store.save_matches(self.name, version, "other@example.org", matches)
        self.store.save_matches(self.name, version, self.email, matches)
        loaded, updated = self.store.load(self.name)
        self.assertEqual(loaded["watched"][0]["tmdb_id"], 329865)
        with self.assertRaises(ValueError):
            self.store.save_matches(self.name, version, self.email, {})
        self.store.save_matches(self.name, updated, self.email, {})
        self.assertNotIn("tmdb_id", self.store.load(self.name)[0]["watched"][0])

    def test_cache_survives_restart_and_expires(self):
        from storage.metadata_cache import MovieCache
        cache = MovieCache(self.store.connect)
        cache.queue(1, b"film")
        cache.queue(2, b"x" * 16385)
        cache.flush()
        restarted = MovieCache(self.store.connect)
        self.assertEqual(restarted.take(1), b"film")
        self.assertIsNone(restarted.take(2))
        with self.store.connect() as db:
            db.execute("UPDATE tmdb_movies SET fetched = now() - interval '8 days' WHERE id = 1")
        self.assertIsNone(MovieCache(self.store.connect).take(1))

    def test_public_load_records_privately_and_verified_save_scores_once(self):
        from unittest.mock import Mock, patch
        from scripts.prediction_audit import prospective
        from core.prediction_tracking import MODEL
        from test_prediction_tracking import catalog, library
        from test_recommendations import film
        from datetime import datetime, timezone

        def drain():
            self.store.worker.submit(lambda: None).result(timeout=5)

        profile = library()
        first = self.store.save(self.name, profile, verified_email=self.email)
        get = Mock(side_effect=catalog)
        with patch("core.prediction_tracking.datetime") as clock:
            clock.now.return_value = datetime(2024, 1, 1, tzinfo=timezone.utc)
            public = self.store.load(self.name, get=get)
            drain()
        self.assertTrue(get.called)
        get.reset_mock()
        self.assertEqual(public, self.store.load(self.name, get=get))
        drain()
        get.assert_not_called()
        self.assertNotIn("_predictions", public[0])
        self.assertEqual(first, public[1])
        self.assertFalse(prospective(self.store))
        profile["rated"].append(film("2", rating=4, date="2025-01-01"))
        updated = self.store.save(self.name, profile, expected_update=first, verified_email=self.email, get=get)
        drain()
        self.assertEqual(prospective(self.store)[MODEL], [1])
        self.assertTrue(self.store.undo_save(self.name, updated))
        self.assertFalse(prospective(self.store))
        self.store.manage(self.name, self.store.load(self.name)[1], self.email)
        self.assertIsNone(self.store.load(self.name))

    def test_prediction_job_cannot_write_to_a_newer_profile(self):
        from unittest.mock import patch
        from test_prediction_tracking import catalog, library

        with patch.object(self.store.worker, "submit") as submit:
            first = self.store.save(self.name, library(), verified_email=self.email, get=catalog)
            self.store.load(self.name, get=catalog)
            submit.assert_called_once()
            version = self.store.save(self.name, {}, expected_update=first, verified_email=self.email)
            submit.call_args.args[0]()
        with self.store.connect() as db:
            current, updated = db.execute(
                "SELECT films, updated_at FROM letterboxd_profiles WHERE username = %s", (self.name,)
            ).fetchone()
        self.assertEqual(updated, version)
        self.assertNotIn("_predictions", current)

    def test_startup_cleans_expired_devices_and_limits_only(self):
        self.store.save(self.name, {}, verified_email=self.email)
        with self.store.connect() as db:
            db.execute("INSERT INTO profile_devices VALUES (%s, 'old', now()), (%s, 'valid', now()+interval '1 day')",
                       (self.name, self.name))
            db.execute("INSERT INTO profile_mail_limits VALUES (%s, now()-interval '25 hours')", (self.name,))
        self.store.cleanup()
        with self.store.connect() as db:
            self.assertEqual(db.execute("SELECT digest FROM profile_devices WHERE username=%s", (self.name,)).fetchall(), [("valid",)])
            self.assertIsNone(db.execute("SELECT 1 FROM profile_mail_limits WHERE recipient=%s", (self.name,)).fetchone())


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "Needs a test Postgres database")
class DatabaseUpgradeTests(unittest.TestCase):
    def setUp(self):
        url = os.environ["TEST_DATABASE_URL"]
        schema = "mail_" + uuid4().hex
        with psycopg.connect(url) as db:
            db.execute(f"CREATE SCHEMA {schema}")

        def cleanup():
            with psycopg.connect(url) as db:
                db.execute(f"DROP SCHEMA {schema} CASCADE")

        self.addCleanup(cleanup)
        self.store = ProfileStore(url)
        self.store.connect = lambda: psycopg.connect(url, options=f"-c search_path={schema}")
        with self.store.connect() as db:
            db.execute("CREATE TABLE profile_mail_limits (recipient TEXT PRIMARY KEY, sent_at TIMESTAMPTZ NOT NULL)")
            db.execute("""CREATE TABLE letterboxd_profiles (
                username TEXT PRIMARY KEY, films JSONB NOT NULL, updated_at TIMESTAMPTZ DEFAULT now(),
                management_digest TEXT NOT NULL)""")
            self.name = "legacy"
            self.email = "legacy@example.org"
            db.execute("""INSERT INTO letterboxd_profiles (username, management_digest, films)
                          VALUES ('legacy', 'digest', '{"watched": []}')""")
            migrate(db)
            migrate(db)

    def test_legacy_schema_and_undo_creation(self):
        self.store.save("newuser", {}, verified_email=self.email)
        old, version = self.store.load(self.name)
        self.assertEqual(old, {"watched": []})
        updated = self.store.save(self.name, {}, verified_email=self.email, expected_update=version)
        self.assertTrue(self.store.undo_save(self.name, updated))
        self.assertEqual(self.store.load(self.name)[0], old)

    def accepted(self, emails):
        def reserve(email):
            try:
                self.store.reserve_email(email)
                return True
            except ValueError:
                return False

        with ThreadPoolExecutor(max_workers=8) as pool:
            return sum(pool.map(reserve, emails))

    def advance(self, minutes):
        with self.store.connect() as db:
            db.execute("UPDATE profile_mail_limits SET sent_at = sent_at - make_interval(mins => %s)", (minutes,))

    def test_recipient_windows(self):
        email = "user@example.org"
        self.assertEqual(self.accepted([email, email.upper()] * 4), 1)
        for i in range(1, 10):
            self.advance(1)
            if i == 5:
                with self.assertRaisesRegex(ValueError, "Too many"):
                    self.store.reserve_email(email)
                self.advance(55)
            self.store.reserve_email(email)
        self.advance(60)
        with self.assertRaisesRegex(ValueError, "Too many"):
            self.store.reserve_email(email)
        self.advance(1320)
        self.store.reserve_email(email)

    def test_global_windows(self):
        emails = [f"user{i}@example.org" for i in range(8)]
        with self.store.connect() as db:
            db.execute("INSERT INTO profile_mail_limits SELECT i::text, now() FROM generate_series(1,49) i")
        self.assertEqual(self.accepted(emails), 1)
        self.advance(60)
        with self.store.connect() as db:
            db.execute("""INSERT INTO profile_mail_limits
                          SELECT i::text, now() - interval '2 hours' FROM generate_series(1,149) i""")
        self.assertEqual(self.accepted(emails), 1)
        self.advance(1440)
        self.assertEqual(self.accepted(emails), 8)
