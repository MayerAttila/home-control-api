"""Opt-in Web Push for the single-worker mobile gateway."""
import asyncio
import base64
import json
import logging
import os
import re
import shutil
import sqlite3
import time
from contextlib import closing
from pathlib import Path

import httpx
from identity import digest

PATH = "/api/v1/push"
MESSAGES = {
    "ready": ("downloads", "A letöltött tartalom elérhető a médiatárban."),
    "failed": ("downloads", "Egy letöltés vagy import hibába ütközött."),
    "enabled": ("discover", "Új megjelenés a kívánságlistádról."),
    "available": ("library", "Egy várt cím bekerült a médiatárba."),
    "disk": ("server", "A médiameghajtó nem elérhető vagy írásvédett."),
    "space": ("server", "10% alá csökkent a szabad tárhely."),
    "heat": ("server", "A Jetson hőmérséklete elérte a 85 °C-ot."),
    "test": ("settings", "A mobilos értesítések működnek."),
}


def validate(sub):
    if not isinstance(sub, dict) or not isinstance(sub.get("keys"), dict):
        raise ValueError()
    endpoint = sub.get("endpoint")
    if not isinstance(endpoint, str) or not re.fullmatch(
        r"https://(?:web\.push\.apple\.com|fcm\.googleapis\.com|updates\.push\.services\.mozilla\.com)/[a-zA-Z0-9_:/=-]{12,2048}", endpoint
    ):
        raise ValueError()
    keys = {}
    for key, size in (("auth", 16), ("p256dh", 65)):
        value = sub["keys"].get(key)
        if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{20,90}={0,2}", value):
            raise ValueError()
        raw = base64.urlsafe_b64decode(value + "==")
        if len(raw) != size:
            raise ValueError()
        if key == "p256dh":
            from cryptography.hazmat.primitives.asymmetric import ec
            ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), raw)
        keys[key] = value
    return dict(endpoint=endpoint, keys=keys)


def permitted(user, prefs, kind):
    page = MESSAGES[kind][0]
    flag = "downloads" if page == "downloads" else "system" if page == "server" else kind
    return prefs.get(flag, True) and (user["role"] == "admin" or user["rights"].get(page) in ("read", "write"))


def transfers(items):
    events = {}
    for item in items:
        stage = (item.get("flow") or {}).get("stage")
        if item.get("state") in ("error", "missingFiles") or stage in ("failed", "error"):
            kind = "failed"
        elif stage == "ready":
            kind = "ready"
        else:
            continue
        events[digest(item["hash"] + kind + str(item.get("added_on")))] = kind
    return events


def system_events():
    events = {}
    disk = Path(os.getenv("HC_PUSH_MOUNT", "/mnt/media"))
    try:
        # ProtectSystem=strict makes this service's bind mounts read-only.
        # Check the underlying filesystem flags, not the service namespace flags.
        mounts = Path("/proc/self/mountinfo").read_text().splitlines()
        writable = any(line.split()[4] == str(disk) and "rw" in line.split()[-1].split(",")
                       for line in mounts)
        if not disk.is_mount() or not writable:
            events["disk"] = "disk"
        else:
            usage = shutil.disk_usage(disk)
            if usage.free < usage.total / 10:
                events["space"] = "space"
    except OSError:
        events["disk"] = "disk"
    for zone in Path("/sys/class/thermal").glob("thermal_zone*"):
        try:
            # Unavailable Jetson sensors can return EAGAIN (None on raw reads).
            with (zone / "temp").open("rb", buffering=0) as sensor:
                value = sensor.read(32)
            if value and int(value) >= 85000:
                events["heat"] = "heat"
        except (ValueError, OSError):
            continue
    return events


def send(sub, kind, key):
    import requests
    from pywebpush import WebPushException, webpush

    class Direct(requests.Session):
        def request(self, *args, **kwargs):
            kwargs["allow_redirects"] = False
            return super().request(*args, **kwargs)

    page, body = MESSAGES[kind]
    try:
        with Direct() as session:
            session.trust_env = False
            response = webpush(subscription_info=sub, data=json.dumps(dict(page=page, body=body, tag=kind)),
                               vapid_private_key=str(key), vapid_claims={"sub": "https://" + os.environ["HC_PWA_HOST"]},
                               timeout=10, ttl=3600, requests_session=session)
            return response.status_code
    except WebPushException as exc:
        return getattr(exc.response, "status_code", 503)
    except Exception:
        return 503


class Push:
    def __init__(self, accounts, root=Path(".")):
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
        from py_vapid import Vapid
        self.accounts = accounts
        self.key = root / "push-private.pem"
        self.db = root / "push.sqlite3"
        self.db.touch(mode=0o600, exist_ok=True)
        if not self.key.exists():
            vapid = Vapid()
            vapid.generate_keys()
            self.key.touch(mode=0o600, exist_ok=False)
            vapid.save_key(str(self.key))
        pub = Vapid.from_file(str(self.key)).public_key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
        self.public = base64.urlsafe_b64encode(pub).decode().rstrip("=")
        self.query("""CREATE TABLE IF NOT EXISTS devices (
            id TEXT PRIMARY KEY, sid TEXT, uid TEXT, profile TEXT, sub TEXT, seen TEXT, tested INTEGER DEFAULT 0)""")

    def query(self, sql, args=()):
        with closing(sqlite3.connect(self.db)) as con, con:
            con.row_factory = sqlite3.Row
            return con.execute(sql, args).fetchall()

    def handle(self, user, token, body):
        sid = digest(token)
        op = body.get("op")
        device = digest(str(body.get("endpoint", "")))
        args = (device, sid, user["id"])
        where = " WHERE id=? AND sid=? AND uid=?"
        if op == "unsubscribe":
            self.query("DELETE FROM devices" + where, args)
            return dict(active=False)
        if not permitted(user, {}, "test") or (user["role"] != "admin" and user["rights"].get("settings") != "write"):
            return dict(error="A bekapcsoláshoz beállítási írásjog szükséges.")
        if op == "subscribe":
            sub = validate(body.get("subscription"))
            self.query("INSERT OR REPLACE INTO devices(id,sid,uid,profile,sub,seen) VALUES(?,?,?,?,?,?)",
                       (digest(sub["endpoint"]), sid, user["id"], user["profile"], json.dumps(sub), "{}"))
            return dict(active=True)
        rows = self.query("SELECT * FROM devices" + where, args)
        if op == "status":
            return dict(active=bool(rows), publicKey=self.public)
        if op == "test" and rows:
            now = int(time.time())
            if not self.query("UPDATE devices SET tested=?" + where + " AND tested<? RETURNING id",
                              (now, *args, now-15)):
                return dict(error="Várj 15 másodpercet az újabb próbával.")
            code = send(json.loads(rows[0]["sub"]), "test", self.key)
            if code in (404, 410):
                self.query("DELETE FROM devices" + where, args)
                return dict(active=False, error="Lejárt a feliratkozás. Kapcsold be újra.")
            if 200 <= code < 300:
                return dict(active=True)
            return dict(error=f"A próbaüzenet küldése sikertelen ({code}).")
        raise ValueError()

    def current(self, sid):
        from django.contrib.sessions.models import Session
        from django.utils.timezone import now
        for token in Session.objects.filter(expire_date__gt=now()).values_list("session_key", flat=True):
            if digest(token) == sid:
                return self.accounts.current(token)

    def poll(self):
        rows = self.query("SELECT * FROM devices")
        if not rows:
            return
        common = {"system": system_events()}
        try:
            response = httpx.get("http://127.0.0.1:8787/media/transfers", trust_env=False, timeout=20,
                                 headers={"Authorization": "Bearer " + os.environ["HC_MEDIA_TOKEN"]})
            common["downloads"] = transfers(response.raise_for_status().json()["items"])
        except (httpx.HTTPError, ValueError, KeyError):
            pass  # Keep the last good baseline on service outages.
        for row in rows:
            try:
                self.process(row, common)
            except Exception:
                logging.warning("Push device update failed")

    def process(self, row, common):
        args = (row["id"], row["sid"])
        user = self.accounts.execute(self.current, row["sid"])
        if not user or user["id"] != row["uid"] or user["profile"] != row["profile"] or (
            user["role"] != "admin" and user["rights"].get("settings") != "write"
        ):
            self.query("DELETE FROM devices WHERE id=? AND sid=?", args)
            return
        prefs = {}
        groups = dict(common)
        if user["profile"]:
            folder = Path(os.getenv("HC_PUSH_PERSONAL", "../household/jellyfin/personal"))
            file = folder / (digest(user["profile"]) + ".json")
            if file.exists():
                prefs = json.loads(file.read_text(encoding="utf-8"))
            groups["personal"] = {a["key"]: a["kind"] for a in prefs.get("alerts", [])
                                  if a["kind"] in ("enabled", "available") and not a.get("read")}
        seen = json.loads(row["seen"])
        for group, events in groups.items():
            previous = set(seen.get(group, events if group != "system" else []))
            accepted = set(events)
            for kind in set(events.values()):
                new = {k for k in events.keys() - previous if events[k] == kind}
                if not new or not permitted(user, prefs, kind):
                    continue
                if not self.query("SELECT id FROM devices WHERE id=? AND sid=?", args):
                    return
                code = send(json.loads(row["sub"]), kind, self.key)
                if code in (404, 410):
                    self.query("DELETE FROM devices WHERE id=? AND sid=?", args)
                    return
                if not 200 <= code < 300:
                    accepted -= new
            seen[group] = sorted(accepted)
        self.query("UPDATE devices SET seen=? WHERE id=? AND sid=?", (json.dumps(seen), *args))

    async def run(self):
        while True:
            try:
                await asyncio.to_thread(self.poll)
            except Exception:
                logging.warning("Push polling failed")
            await asyncio.sleep(60)
