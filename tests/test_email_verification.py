import time
from unittest.mock import Mock, patch

from dashboard_case import DashboardCase

from storage.email_verification import Challenge, request_auth


class VerificationTests(DashboardCase):
    def setUp(self):
        self.action = ("save", "profile", "upload", None)
        self.code = Challenge(self.action, "user@example.org", time.monotonic())

    @patch("storage.email_verification.request_auth")
    def test_single_use_bound_to_action(self, auth):
        auth.return_value = {"token": "test", "user": {"emailVerified": True, "email": self.code.email}}
        with self.assertRaises(ValueError):
            self.code.verify(("delete",), "000001")
        auth.assert_not_called()
        self.assertEqual(self.code.verify(self.action, "000001"), self.code.email)
        with self.assertRaises(ValueError):
            self.code.verify(self.action, "000001")
        auth.assert_called_once()

    @patch("storage.email_verification.request_auth")
    def test_expiry_and_attempts(self, auth):
        auth.side_effect = ValueError("invalid")
        for _ in range(4):
            with self.assertRaises(ValueError):
                self.code.verify(self.action, "123456")
        self.assertEqual(auth.call_count, 3)
        self.code.attempts = 0
        self.code.started -= 601
        with self.assertRaises(ValueError):
            self.code.verify(self.action, "123456")
        self.assertEqual(auth.call_count, 3)

    @patch("storage.email_verification.request_auth")
    def test_wrong_or_unverified_address(self, auth):
        for email, verified in [("wrong@example.org", True), (self.code.email, False)]:
            auth.return_value = {"token": "test", "user": {"email": email, "emailVerified": verified}}
            with self.assertRaises(ValueError):
                self.code.verify(self.action, "123456")

    @patch("storage.email_verification.request_auth")
    def test_missing_email(self, auth):
        with self.assertRaises(ValueError):
            Challenge.send(Mock(), self.action, "")
        auth.assert_not_called()

    @patch("storage.email_verification.requests.post")
    def test_unconfigured_deployments_cannot_send(self, post):
        for url, origin in [("", ""), ("https://auth.example.org", ""), ("", "https://app.example.org"),
                            ("http://auth.example.org", "https://app.example.org"),
                            ("https://auth.example.org", "https://app.example.org/path")]:
            with patch("storage.email_verification.setting", side_effect=[url, origin]):
                with self.assertRaisesRegex(ValueError, "configured"):
                    Challenge.send(Mock(), self.action, self.code.email)
        post.assert_not_called()

    @patch("storage.email_verification.requests.post")
    @patch("storage.email_verification.setting", new={"NEON_AUTH_URL": "https://auth.example.org/base/",
                                              "APP_ORIGIN": "https://app.example.org/"}.get)
    def test_rate_limited(self, post):
        post.return_value.status_code = 429
        with self.assertRaisesRegex(ValueError, "Too many"):
            request_auth("sign-in/email-otp", email=self.code.email, otp="123456")
        self.assertEqual(post.call_args.args[0], "https://auth.example.org/base/sign-in/email-otp")
        self.assertEqual(post.call_args.kwargs["headers"]["Origin"], "https://app.example.org")


class ProfileFlowTests(DashboardCase):
    def setUp(self):
        from datetime import datetime, timezone
        from pathlib import Path

        from streamlit.testing.v1 import AppTest

        self.store = Mock()
        self.store.trusted.return_value = False
        self.profile = {"rated": [], "watched": [], "watchlist": [], "diary": []}
        self.version = datetime.now(timezone.utc)
        self.store.load.return_value = self.profile, self.version
        self.store.owner.return_value = "original@example.org"
        self.enterContext(patch("ui.saved_profile_ui.profile_store", return_value=self.store))
        self.enterContext(patch.dict("os.environ", {"TMDB_API_KEY": ""}))
        self.auth = self.enterContext(patch("storage.email_verification.request_auth", side_effect=self.provider))
        self.app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "dashboard.py"), default_timeout=10)

    @staticmethod
    def provider(path, email, **body):
        if path == "sign-in/email-otp":
            return {"token": "test", "user": {"emailVerified": True, "email": email}}
        return {"success": True}

    def click(self, label):
        next(b for b in self.app.button if b.label == label).click().run()
        self.assertFalse(self.app.exception)

    def fill(self, label, text):
        next(t for t in self.app.text_input if t.label == label).set_value(text)

    def load(self):
        self.app.run()
        self.fill("Saved Letterboxd username", "example")
        self.click("Open diary")

    def test_shared_link_preserves_remembered_profile_and_allows_switching(self):
        self.app.query_params["profile"] = "Example"
        self.app.session_state["last_profile"] = "other"
        self.app.run()
        self.assertFalse(self.app.exception)
        self.assertEqual(self.app.session_state["diary_source"], ("saved", "example"))
        self.assertEqual(self.app.session_state["last_profile"], "other")
        self.assertEqual(self.app.code[0].value, "https://letterboxdanalytics.streamlit.app/?profile=example")
        self.auth.assert_not_called()
        self.click("Try Atazeon’s example")
        self.assertNotIn("profile", self.app.query_params)
        self.assertEqual(self.app.session_state["diary_source"], ("example",))

    def test_invalid_and_missing_profile_links(self):
        self.store.load.return_value = None
        for username in ("bad/name", "missing"):
            self.app.query_params["page"] = "watchlist"
            self.app.query_params["profile"] = username
            self.app.run()
            self.assertFalse(self.app.exception)
            self.assertTrue(self.app.warning)
            self.assertNotIn("profile", self.app.query_params)
            self.assertNotIn("page", self.app.query_params)
            self.assertNotIn("diary_source", self.app.session_state)

    def test_first_save(self):
        self.first_save(False)

    def test_private_first_save(self):
        self.first_save(True)

    def test_unlinked_profile_without_email_column(self):
        self.store.owner.return_value = None
        self.first_save(False, legacy=True)
        self.assertEqual(self.store.save.call_args.kwargs["expected_update"], self.version)

    def first_save(self, private, legacy=False):
        from test_upload import HEADER, Upload, ZipFile

        upload = Upload(HEADER.encode())
        with ZipFile(upload, "a") as archive:
            address = "ignored@example.org" if private else ""
            archive.writestr("profile.csv", "Username\nExample\n" if legacy else f"Username,Email Address\nExample,{address}\n")
        if not legacy:
            self.store.load.return_value = None
        self.store.save.return_value = self.version
        self.app.run()
        self.app.file_uploader[0].upload(upload.name, upload.getvalue(), "application/zip")
        self.click("Open diary")
        if not legacy:
            visibility = next(c for c in self.app.checkbox if c.label == "Private profile")
            self.assertFalse(visibility.value)
            if private:
                visibility.check().run()
        self.assertEqual(next(t for t in self.app.text_input if t.label == "Email address").value, "")
        self.fill("Email address", "invalid")
        self.click("Save profile")
        self.auth.assert_not_called()
        self.store.reserve_email.assert_not_called()
        self.assertIn("Enter a valid email address.", [e.value for e in self.app.error])
        self.fill("Email address", " First@Example.org ")
        self.click("Save profile")
        self.store.save.assert_not_called()
        self.assertEqual(self.auth.call_args.kwargs["email"], "first@example.org")
        self.fill("Verification code", "000001")
        next(c for c in self.app.checkbox if c.label.startswith("Remember")).check()
        self.click("Verify and save")
        self.assertEqual(self.store.save.call_args.kwargs["verified_email"], "first@example.org")
        self.assertTrue(self.store.save.call_args.kwargs["remember_token"])
        self.assertEqual(self.store.save.call_args.kwargs["private"], private)

    def test_private_link_requires_email_and_omits_share_button(self):
        from storage.saved_profiles import PrivateProfile
        def load(name, get=None, unlocked=None):
            if unlocked != self.version:
                raise PrivateProfile(self.version)
            return dict(self.profile, _private=True), self.version

        self.store.load.side_effect = load
        self.app.query_params["profile"] = "Example"
        self.app.session_state["movie_pair"] = {"private": True}
        self.app.session_state["compare_films"] = {1: "old"}
        self.app.run()
        self.assertFalse(self.app.metric)
        self.assertNotIn("movie_pair", self.app.session_state)
        self.assertNotIn("compare_films", self.app.session_state)
        self.auth.assert_not_called()
        self.click("Send verification code")
        self.assertEqual(self.auth.call_args.kwargs["email"], "original@example.org")
        self.fill("Verification code", "123456")
        self.click("Open private profile")
        self.assertTrue(self.app.metric)
        self.assertFalse(self.app.code)
        self.assertIn("Make public", [b.label for b in self.app.button])

    def test_visibility_needs_fresh_verification(self):
        self.store.trusted.return_value = True
        self.load()
        self.click("Make private")
        self.store.set_private.assert_not_called()
        self.fill("Verification code", "123456")
        self.click("Verify and change privacy")
        self.store.set_private.assert_called_once_with("example", self.version, "original@example.org", True)

    def test_delete_needs_confirmation_and_fresh_code(self):
        self.store.trusted.return_value = True
        self.load()
        self.click("Delete profile")
        self.auth.assert_not_called()
        next(c for c in self.app.checkbox if c.label.startswith("Permanently")).check()
        self.click("Delete profile")
        self.store.manage.assert_not_called()
        self.fill("Verification code", "123456")
        self.app.session_state["recommendation_cache"] = {"old": True}
        self.app.session_state["browser_example"] = "credential"
        with patch("ui.saved_profile_ui.profile_memory", return_value={}) as memory:
            self.click("Verify and delete profile")
        self.assertEqual(memory.call_args.kwargs["data"], {"action": "delete", "username": "example"})
        for key in ("diary_source", "browser_example", "recommendation_cache"):
            self.assertNotIn(key, self.app.session_state)
        self.store.manage.assert_called_once_with("example", self.version, "original@example.org", None)

    def test_change_requires_both_emails(self):
        self.load()
        self.fill("New email address", "new@example.org")
        self.click("Change email")
        for recipient in ("original@example.org", "new@example.org"):
            self.store.manage.assert_not_called()
            self.assertEqual(self.auth.call_args.kwargs["email"], recipient)
            self.fill("Verification code", "123456")
            self.click("Verify email")
        self.store.manage.assert_called_once_with("example", self.version, "original@example.org", "new@example.org")
