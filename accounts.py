"""Google loopback OAuth for the pinned agy-pool storage format."""

import base64
import hashlib
import json
import secrets
import threading
import time
import urllib.parse
import urllib.request


class LoginExpired(ValueError):
    pass


class Login:
    lifetime = 600

    def __init__(self, pool):
        self.pool = pool
        self.pending = {}
        self.lock = threading.Lock()

    def begin(self, callback):
        state = secrets.token_urlsafe(32)
        cookie = secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(48)
        now = time.monotonic()
        with self.lock:
            self.pending = {
                key: item for key, item in self.pending.items() if item[0] > now
            }
            if len(self.pending) >= 64:
                raise RuntimeError("Too many pending sign-ins")
            self.pending[state] = (now + self.lifetime, cookie, verifier, callback)

        challenge = base64.urlsafe_b64encode(
            hashlib.sha256(verifier.encode()).digest()
        ).rstrip(b"=")
        params = dict(
            client_id=self.pool["CLIENT_ID"],
            redirect_uri=callback,
            response_type="code",
            scope=self.pool["OAUTH_SCOPES"],
            access_type="offline",
            prompt="consent select_account",
            state=state,
            code_challenge_method="S256",
            code_challenge=challenge,
        )
        return (
            cookie,
            "https://accounts.google.com/o/oauth2/v2/auth?"
            + urllib.parse.urlencode(params),
        )

    def complete(self, params, cookie, callback):
        state = params.get("state", [""])[0]
        with self.lock:
            item = self.pending.get(state)
            if (
                not item
                or item[0] <= time.monotonic()
                or item[3] != callback
                or not secrets.compare_digest(cookie.encode(), item[1].encode())
            ):
                raise LoginExpired()
            del self.pending[state]
        if params.get("error") == ["access_denied"]:
            return "cancelled"
        code = params.get("code", [""])[0]
        if not code or params.get("error"):
            raise ValueError("Invalid callback")
        tokens = self.exchange(code, item[2], callback)
        access = tokens.get("access_token")
        refresh = tokens.get("refresh_token")
        if not access or not refresh:
            raise ValueError("Incomplete token response")
        profile = self.pool["fetch_google_userinfo"](access)
        email = profile.get("email")
        if (
            not isinstance(email, str)
            or not email
            or profile.get("email_verified") is not True
        ):
            raise ValueError("Missing verified identity")
        now = int(time.time())
        fields = dict(
            email=email,
            refresh_token=refresh,
            access_token=access,
            token_expiry=now + int(tokens["expires_in"]),
            updated_at=now,
            id_token=tokens.get("id_token", ""),
        )

        def store(pool):
            accounts = pool["accounts"]
            account = next(
                (
                    a
                    for a in accounts
                    if a.get("email", "").casefold() == email.casefold()
                ),
                None,
            )
            created = account is None
            if created:
                account = dict(
                    id=self.pool["_next_account_id"](accounts),
                    created_at=now,
                    request_count=0,
                    gen_count=0,
                    error_count=0,
                    last_quota={},
                )
                accounts.append(account)
            account.update(fields)
            if not account.get("name"):
                account["name"] = profile.get("name") or ""
            for key in ("status", "validation_url", "rate_limited_until"):
                account.pop(key, None)
            if not pool.get("active_account_id"):
                pool["active_account_id"] = account["id"]
            return created, account.copy()

        created, account = self.pool["pool_transaction"](store)
        self.pool["schedule_quota_refresh"](account)
        return "added" if created else "updated"

    def exchange(self, code, verifier, callback):
        body = urllib.parse.urlencode(
            dict(
                code=code,
                code_verifier=verifier,
                redirect_uri=callback,
                grant_type="authorization_code",
                client_id=self.pool["CLIENT_ID"],
                client_secret=self.pool["CLIENT_SECRET"],
            )
        ).encode()
        with urllib.request.urlopen(
            "https://oauth2.googleapis.com/token", body, timeout=15
        ) as response:
            return json.load(response)
