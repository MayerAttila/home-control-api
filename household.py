"""Private, single paired household. Never accept identity from a renderer."""
import json
import os
import re
import sqlite3
from pathlib import Path

import httpx

ROOT = "/api/v1/"
JELLY = ROOT + "media/jellyfin"
SETTINGS = ROOT + "household"
KEYS = {"room", "homeDevices", "lgDevices", "lgSelected", "homeWeatherPlace",
        "weatherAuto", "weatherIp"}


def extra(method, path):
    return ((method == "POST" and path in {JELLY, SETTINGS, ROOT+"media/catalog", ROOT+"devices/tv"})
            or (method == "GET" and re.fullmatch(ROOT+r"media/video/[a-fA-F0-9]{32}", path)))


def valid(values):
    if not isinstance(values, dict) or len(values) > 80:
        return False
    for key, value in values.items():
        if key not in KEYS and not re.fullmatch(r"tvApps:[\w.:-]{1,128}", key):
            return False
        if not isinstance(value, str) or len(value) > 32768:
            return False
        kind = {"homeDevices": dict, "homeWeatherPlace": dict, "lgDevices": list}.get(key)
        if key.startswith("tvApps:"):
            kind = list
        if kind:
            try:
                parsed = json.loads(value)
                if not isinstance(parsed, kind):
                    return False
                if key == "lgDevices" and not all(isinstance(d, dict) and isinstance(d.get("ip"), str)
                                                  and isinstance(d.get("id"), str) for d in parsed):
                    return False
            except (ValueError, RecursionError):
                return False
    return True


class Household:
    def __init__(self):
        self.client = os.environ["HC_HOUSEHOLD_CLIENT"]
        self.owner = os.environ["HC_IMPORT_OWNER"]
        if not re.fullmatch("[a-f0-9]{64}", self.client) or not re.fullmatch("[a-f0-9]{32}", self.owner):
            raise RuntimeError("Invalid pairing")
        self.file = Path("household.sqlite3")

    async def permitted(self, http, key):
        try:
            response = await http.post("http://127.0.0.1:8790/media/jellyfin",
                headers={"Authorization": "Bearer "+key, "X-HC-Client": self.client},
                json={"action": "importAccess"}, timeout=6)
            data = response.json()
            return (response.status_code == 200 and isinstance(data, dict)
                    and data.get("allowed") is True and data.get("owner") == self.owner)
        except (ValueError, httpx.HTTPError):
            return False

    def settings(self, body, account=None):
        owner = self.owner if not account or account["profile"] == self.owner else "hc-"+account["id"]
        db = sqlite3.connect(self.file)
        try:
            with db:
                db.execute("CREATE TABLE IF NOT EXISTS settings(owner TEXT PRIMARY KEY, rev INTEGER, data TEXT)")
                db.execute("BEGIN IMMEDIATE")
                row = db.execute("SELECT rev,data FROM settings WHERE owner=?", (owner,)).fetchone()
                rev, data = row or (0, "{}")
                if body:
                    if set(body) != {"revision", "values"} or not valid(body["values"]):
                        return {"error": "Érvénytelen beállítás."}
                    if type(body["revision"]) is not int or body["revision"] != rev:
                        return {"error": "A beállítások megváltoztak. Frissítsd az ablakot."}
                    data = json.dumps(body["values"], ensure_ascii=False)
                    rev += 1
                    db.execute("INSERT OR REPLACE INTO settings VALUES (?,?,?)", (owner, rev, data))
                values = json.loads(data)
                if account and account["role"] == "user":
                    rights = account["rights"]
                    if rights.get("settings") not in ("read","write"):
                        values = {}
                    if rights.get("tv") in ("read","write"):
                        shared = db.execute("SELECT data FROM settings WHERE owner=?", (self.owner,)).fetchone()
                        if shared:
                            for key,value in json.loads(shared[0]).items():
                                if key in ("lgDevices","lgSelected","homeDevices"):
                                    values.setdefault(key,value)
                return {"revision": rev, "values": values, "role": account["role"] if account else "admin"}
        finally:
            db.close()
