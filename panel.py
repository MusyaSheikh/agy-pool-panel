#!/usr/bin/env python3
"""Local web console for agy-pool. Python 3.8+, standard library only."""

import argparse
import datetime
import http.client
import json
import math
import os
import re
import runpy
import shutil
import subprocess
import time
from http.cookies import CookieError, SimpleCookie
from urllib.parse import parse_qs, urlsplit

from accounts import Login, LoginExpired
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

STATIC = Path(__file__).resolve().parent / "static"
FILES = {
    "/": ("index.html", "text/html"),
    "/style.css": ("style.css", "text/css"),
    "/app.js": ("app.js", "text/javascript"),
}
STRATEGIES = ("max_quota", "least_used", "round_robin")


def number(value):
    try:
        n = float(value)
        return n if math.isfinite(n) else None
    except (ValueError, TypeError, OverflowError):
        return None


def timestamp(value):
    n = number(value)
    if n is not None or not isinstance(value, str):
        return n
    try:
        return datetime.datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except (ValueError, OverflowError, OSError):
        return None


def quota(window, now):
    if not isinstance(window, dict):
        return None
    reset = timestamp(window.get("reset_time"))
    if reset is not None and reset <= now:
        return None
    n = number(window.get("fraction"))
    return round(100 * min(1, max(0, n)), 1) if n is not None else None


def snapshot(pool, live, now):
    if not isinstance(pool, dict) or not isinstance(pool.get("accounts"), list):
        raise TypeError("Invalid pool")
    rows = []
    for index, account in enumerate(pool["accounts"], 1):
        aid = account.get("id")
        q = account.get("last_quota") or {}
        short = quota(q.get("gemini_5h"), now)
        week = quota(q.get("gemini_weekly"), now)
        legacy = (
            quota(
                {
                    "fraction": q.get("remaining_fraction"),
                    "reset_time": q.get("reset_time"),
                },
                now,
            )
            if "gemini_5h" not in q and "gemini_weekly" not in q
            else None
        )
        status = account.get("status")
        if status not in ("auth_error", "validation_required"):
            if (number(account.get("rate_limited_until")) or 0) > now:
                status = "cooldown"
            elif (number(account.get("quota_exhausted_until")) or 0) > now or any(
                n is not None and n <= 0.5 for n in (short, week, legacy)
            ):
                status = "exhausted"
            else:
                status = "ready"
        label = "Аккаунт " + (
            aid[4:]
            if isinstance(aid, str) and re.fullmatch(r"acc_[0-9]{1,9}", aid)
            else str(index)
        )
        rows.append(
            {
                "label": label,
                "status": status,
                "active": bool(aid and aid == pool.get("active_account_id")),
                "short": short,
                "week": week,
                "legacy": legacy,
                "free": q.get("plan") == "free",
                "updated": timestamp(q.get("updated_at")),
                "count": max(
                    0,
                    int(
                        number(account.get("gen_count", account.get("request_count")))
                        or 0
                    ),
                ),
            }
        )
    events = []
    for event in pool.get("generation_events", []):
        ts = number(event.get("ts") if isinstance(event, dict) else event)
        if ts is not None and now - 14400 < ts <= now:
            events.append(int(ts))
    strategy = pool.get("strategy", "max_quota")
    return {
        "accounts": rows,
        "events": events,
        "now": int(now),
        "gateway": live,
        "strategy": strategy if strategy in STRATEGIES else None,
    }


def gateway():
    conn = http.client.HTTPConnection(
        os.environ.get("AGY_GATEWAY_HOST", "127.0.0.1"), 8899, timeout=1
    )
    try:
        conn.request("GET", "/_agy_pool/health")
        response = conn.getresponse()
        health = json.loads(response.read(65536))
        if (
            response.status == 200
            and health["status"] == "ok"
            and isinstance(health["in_flight"], dict)
        ):
            return {
                "online": True,
                "inFlight": sum(max(0, int(n)) for n in health["in_flight"].values()),
            }
    except (
        OSError,
        http.client.HTTPException,
        ValueError,
        KeyError,
        TypeError,
        OverflowError,
    ):
        pass
    finally:
        conn.close()
    return {"online": False, "inFlight": None}


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, body, mime="application/json"):
        if mime == "application/json":
            body = json.dumps(body, ensure_ascii=False, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; style-src 'self'; object-src 'none'; "
            "frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
        )
        self.end_headers()
        self.wfile.write(body)

    def valid_host(self):
        port = self.server.server_port
        return self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}")

    def log_request(self, code="-", size="-"):
        # The OAuth callback query contains a single-use code.
        self.log_message("%s %s %s", self.command, self.path.split("?", 1)[0], code)

    def callback_url(self):
        return "http://" + self.headers["Host"] + "/auth/callback"

    def finish_login(self):
        cookies = SimpleCookie()
        result = "failed"
        try:
            cookies.load(self.headers.get("Cookie", ""))
            session = cookies.get("pool_login")
            if not self.server.login or session is None:
                raise LoginExpired()
            params = parse_qs(urlsplit(self.path).query, max_num_fields=20)
            result = self.server.login.complete(
                params, session.value, self.callback_url()
            )
        except LoginExpired:
            result = "expired"
        except (
            CookieError,
            OSError,
            ValueError,
            TypeError,
            KeyError,
            http.client.HTTPException,
        ):
            pass
        self.send_response(303)
        self.send_header("Location", "/#accounts/" + result)
        if result != "expired":
            self.send_header(
                "Set-Cookie",
                "pool_login=; Max-Age=0; Path=/auth/callback; HttpOnly; SameSite=Lax",
            )
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def do_GET(self):
        if not self.valid_host():
            return self.reply(403, {"error": "Недопустимый адрес."})
        if self.path.split("?", 1)[0] == "/auth/callback":
            return self.finish_login()
        if self.path in FILES:
            name, mime = FILES[self.path]
            return self.reply(200, (STATIC / name).read_bytes(), mime)
        if self.path != "/api/state":
            return self.reply(404, {"error": "Страница не найдена."})
        now = time.time()
        try:
            try:
                pool = json.loads(self.server.state_file.read_bytes())
            except FileNotFoundError:
                pool = {"accounts": []}
            data = snapshot(pool, gateway(), now)
            data["editable"] = bool(self.server.binary)
            return self.reply(200, data)
        except (ValueError, TypeError, AttributeError, OSError):
            return self.reply(
                503,
                {
                    "error": "Не удалось прочитать состояние пула. Проверьте файл и права доступа."
                },
            )

    def do_POST(self):
        if not self.valid_host() or self.headers.get(
            "Origin"
        ) != "http://" + self.headers.get("Host", ""):
            return self.reply(403, {"error": "Недопустимый источник."})
        if self.path == "/api/accounts/login":
            if not self.server.login:
                return self.reply(
                    503,
                    {
                        "error": "Для входа запустите комплект Docker или установите agy-pool."
                    },
                )
            try:
                cookie, url = self.server.login.begin(self.callback_url())
            except RuntimeError:
                return self.reply(
                    429, {"error": "Слишком много попыток входа. Повторите позже."}
                )
            self.send_response(200)
            self.send_header(
                "Set-Cookie",
                f"pool_login={cookie}; HttpOnly; SameSite=Lax; Path=/auth/callback; Max-Age=600",
            )
            body = json.dumps({"url": url}).encode()
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path != "/api/strategy":
            return self.reply(404, {"error": "Адрес не найден."})
        try:
            size = int(self.headers.get("Content-Length", 0))
            if (
                self.headers.get_content_type() != "application/json"
                or not 0 < size <= 256
            ):
                raise ValueError()
            data = json.loads(self.rfile.read(size))
            if (
                not isinstance(data, dict)
                or set(data) != {"strategy"}
                or data["strategy"] not in STRATEGIES
            ):
                raise ValueError()
        except (TypeError, ValueError):
            return self.reply(400, {"error": "Недопустимая стратегия."})
        if not self.server.binary:
            return self.reply(
                503, {"error": "Установите agy-pool и перезапустите панель."}
            )
        else:
            try:
                subprocess.run(
                    [self.server.binary, "config", "strategy", data["strategy"]],
                    timeout=8,
                    check=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    stdin=subprocess.DEVNULL,
                )
            except (subprocess.SubprocessError, OSError):
                return self.reply(
                    503, {"error": "agy-pool не смог сохранить стратегию."}
                )
        self.reply(200, {"ok": True})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8787)
    args = parser.parse_args()
    with ThreadingHTTPServer(
        (os.environ.get("AGY_PANEL_BIND", "127.0.0.1"), args.port), Handler
    ) as server:
        server.binary = shutil.which("agy-pool")
        server.login = Login(runpy.run_path(server.binary)) if server.binary else None
        folder = Path(os.environ.get("AGY_GEMINI_DIR") or "~/.gemini").expanduser()
        server.state_file = folder / "agy-pool-accounts.json"
        print(f"AGY Pool · http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
