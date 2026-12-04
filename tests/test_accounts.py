import base64
import hashlib
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from accounts import Login, LoginExpired


class BrowserLoginTests(unittest.TestCase):
    callback = "http://127.0.0.1:8788/auth/callback"

    def setUp(self):
        self.data = {"accounts": []}
        self.pool = {
            "CLIENT_ID": "public-id",
            "CLIENT_SECRET": "test-client-secret",
            "OAUTH_SCOPES": "openid email",
            "pool_transaction": lambda change: change(self.data),
            "fetch_google_userinfo": lambda access: {
                "email": "account@example.invalid",
                "email_verified": True,
            },
            "_next_account_id": lambda rows: "acc_1",
            "schedule_quota_refresh": Mock(),
        }
        self.login = Login(self.pool)
        self.login.exchange = Mock(
            return_value={
                "refresh_token": "fixture",
                "access_token": "fixture-access",
                "expires_in": 3600,
            }
        )

    def begin(self):
        cookie, url = self.login.begin(self.callback)
        query = parse_qs(urlsplit(url).query)
        self.assertEqual(query["redirect_uri"], [self.callback])
        return cookie, query

    def test_persistence_repeat_login_and_pkce(self):
        for result in ("added", "updated"):
            cookie, query = self.begin()
            params = {"state": query["state"], "code": ["fixture-code"]}
            self.assertEqual(self.login.complete(params, cookie, self.callback), result)
            _, verifier, _ = self.login.exchange.call_args.args
            expected = (
                base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
                .decode()
                .rstrip("=")
            )
            self.assertEqual(query["code_challenge"], [expected])
            with self.assertRaises(LoginExpired):
                self.login.complete(params, cookie, self.callback)
        self.assertEqual(len(self.data["accounts"]), 1)
        self.assertEqual(self.data["active_account_id"], "acc_1")

    def test_cancellation_and_browser_binding(self):
        cookie, query = self.begin()
        params = {"state": query["state"], "error": ["access_denied"]}
        with self.assertRaises(LoginExpired):
            self.login.complete(params, "another-browser", self.callback)
        self.assertEqual(
            self.login.complete(params, cookie, self.callback), "cancelled"
        )
        self.login.exchange.assert_not_called()
        self.assertFalse(self.data["accounts"])

    def test_expired_login_and_failed_exchange(self):
        cookie, query = self.begin()
        params = {"state": query["state"], "code": ["unused"]}
        with patch(
            "accounts.time.monotonic", return_value=float("inf")
        ), self.assertRaises(LoginExpired):
            self.login.complete(params, cookie, self.callback)
        self.login.exchange.side_effect = OSError("offline")
        with self.assertRaises(OSError):
            self.login.complete(params, cookie, self.callback)
        self.assertFalse(self.data["accounts"])
