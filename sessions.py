"""Private, device-scoped browser sessions. Run python sessions.py pair on the API host."""
import argparse
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path

from pydantic import BaseModel
from fastapi import Request
from fastapi.responses import JSONResponse

COOKIE = "__Host-hc"
ENDPOINT = "/api/v1/session"
LIFETIME = 30 * 86400


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


class Device(BaseModel):
    id: str
    name: str
    expires: int


class SessionInfo(BaseModel):
    id: str
    csrf: str
    expires: int
    devices: list[Device]


class Login(BaseModel):
    code: str
    name: str


class Revoke(BaseModel):
    id: str


class Sessions:
    def __init__(self):
        self.origin = os.environ.get("HC_WEB_ORIGIN", "")
        if self.origin and not re.fullmatch(r"https://[A-Za-z0-9.-]+(:[0-9]+)?|http://127[.]0[.]0[.]1:[0-9]+", self.origin):
            raise RuntimeError("Hibás HC_WEB_ORIGIN")
        self.path = Path(os.environ.get("HC_SESSION_DB", Path.home() / ".local/share/home-control/auth/sessions.sqlite3"))

    @contextmanager
    def db(self):
        self.path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        self.path.touch(mode=0o600, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.row_factory = sqlite3.Row
            conn.execute("CREATE TABLE IF NOT EXISTS pairing (code TEXT PRIMARY KEY, expires INTEGER)")
            conn.execute("""CREATE TABLE IF NOT EXISTS sessions
                (secret TEXT PRIMARY KEY, id TEXT UNIQUE, client TEXT, csrf TEXT, name TEXT, expires INTEGER)""")
            yield conn

    def pair(self):
        code = secrets.token_hex(8).upper()
        with self.db() as db:
            db.execute("DELETE FROM pairing")
            db.execute("INSERT INTO pairing VALUES (?,?)", (digest(code), int(time.time()) + 600))
        return code

    def authenticate(self, request):
        if not self.origin or request.headers.get("authorization"):
            return None
        if request.headers.get("origin", self.origin) != self.origin:
            return None
        if request.headers.get("sec-fetch-site", "same-origin") != "same-origin":
            return None
        if request.headers.get("x-home-control") != "web" and not (
            request.method == "GET" and request.url.path.startswith("/api/v1/media/video/")
        ):
            return None
        if request.method != "GET" and request.headers.get("origin") != self.origin:
            return None
        if request.method == "POST" and request.url.path == ENDPOINT + "/login":
            return "login"
        raw = request.cookies.get(COOKIE, "")
        if not re.fullmatch("[a-f0-9]{64}", raw):
            return None
        with self.db() as db:
            user = db.execute("SELECT * FROM sessions WHERE secret=? AND expires>?", (digest(raw), time.time())).fetchone()
        if user and request.method != "GET" and not hmac.compare_digest(
            user["csrf"].encode(), request.headers.get("x-hc-csrf", "").encode()
        ):
            return None
        return user

    def login(self, code, name, previous):
        now = int(time.time())
        raw = secrets.token_hex(32)
        with self.db() as db:
            used = db.execute("DELETE FROM pairing WHERE code=? AND expires>?",
                              (digest("".join(code.split()).replace("-", "").upper()), now))
            if not used.rowcount:
                return JSONResponse({"error": {"message": "Érvénytelen vagy lejárt párosítókód."}}, 401)
            db.execute("DELETE FROM sessions WHERE expires<=? OR secret=?", (now, digest(previous)))
            db.execute("INSERT INTO sessions VALUES (?,?,?,?,?,?)",
                       (digest(raw), secrets.token_hex(12), secrets.token_hex(32), secrets.token_hex(32),
                        name.strip()[:60] or "Böngésző", now + LIFETIME))
        response = JSONResponse({"ok": True})
        response.set_cookie(COOKIE, raw, max_age=LIFETIME, path="/", httponly=True, secure=True, samesite="strict")
        return response

    def register(self, app):
        @app.post(ENDPOINT + "/login", tags=["session"])
        async def login(request: Request, body: Login):
            return self.login(body.code, body.name, request.cookies.get(COOKIE, ""))

        @app.get(ENDPOINT, tags=["session"])
        async def current(request: Request) -> SessionInfo:
            user = request.state.browser
            with self.db() as db:
                rows = db.execute("SELECT id,name,expires FROM sessions WHERE expires>? ORDER BY expires DESC",
                                  (time.time(),)).fetchall()
            return dict(id=user["id"], csrf=user["csrf"], expires=user["expires"], devices=[dict(r) for r in rows])

        @app.post(ENDPOINT + "/revoke", tags=["session"])
        async def revoke(request: Request, body: Revoke):
            user = request.state.browser
            target = body.id
            with self.db() as db:
                db.execute("DELETE FROM sessions WHERE id=?", (target,))
            response = JSONResponse({"ok": True})
            if target == user["id"]:
                response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="strict")
            return response


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["pair", "revoke-all"])
    args = parser.parse_args()
    sessions = Sessions()
    if args.command == "pair":
        value = sessions.pair()
        print("-".join(value[i:i+4] for i in range(0, len(value), 4)))
    else:
        with sessions.db() as db:
            db.execute("DELETE FROM sessions")
            db.execute("DELETE FROM pairing")
