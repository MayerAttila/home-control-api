import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from main import create_app
from household import Household

ENV = dict(HC_ACCESS="paired-media", HC_API_TOKEN="a"*64, HC_MEDIA_TOKEN="b"*64,
           HC_HOUSEHOLD_CLIENT="c"*64, HC_IMPORT_OWNER="d"*32)


@patch.dict(os.environ, ENV)
class HouseholdTests(unittest.TestCase):
    def test_paired(self):
        def handle(req):
            self.assertEqual(req.headers["x-hc-client"], "c"*64)
            return httpx.Response(200, json=dict(owner=owner, allowed=allowed))

        with TestClient(create_app(httpx.MockTransport(handle))) as c:
            c.headers.update({"Authorization": "Bearer "+"a"*64, "X-HC-Client": "e"*64})
            for owner, allowed in [("f"*32, True), ("d"*32, False)]:
                self.assertEqual(c.post("/api/v1/household", json={}).status_code, 403)
                self.assertEqual(c.post("/api/v1/devices/tv", json={"action": "off"}).status_code, 403)
                self.assertEqual(c.get("/api/v1/media/downloads").status_code, 403)
                self.assertEqual(c.post("/api/v1/media/jellyfin", json={"action": "personal"}).status_code, 403)
            owner, allowed = "d"*32, True
            self.assertEqual(c.post("/api/v1/media/jellyfin", json={"action": "storage"}).status_code, 200)
            self.assertEqual(c.post("/api/v1/media/jellyfin", json={"action": "selectProfile"}).status_code, 403)

    def test_revision(self):
        with tempfile.TemporaryDirectory() as d:
            h = Household()
            h.file = Path(d)/"settings.db"
            save = dict(revision=0, values=dict(room="Nappali"))
            self.assertIn("error", h.settings(dict(revision=0, values=dict(role="admin"))))
            self.assertEqual(h.settings(save)["revision"], 1)
            self.assertIn("error", h.settings(save))
            self.assertEqual(h.settings({})["values"], save["values"])
