import os
import unittest
from unittest.mock import patch

import httpx
from main import create_app

API = "A" * 40
MEDIA = "B" * 40
HASH = "f" * 40
AUTH = {"Authorization": "Bearer " + API}
METRICS = dict(version=1, cpu=1, memory=10, uptime=100, temp=None, gpu=None,
               total=0, free=0, services={"Jellyfin": False}, connected=False, remote="")


class Gateway(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.failure = None
        with patch.dict(os.environ, HC_API_TOKEN=API, HC_MEDIA_TOKEN=MEDIA):
            app = create_app(httpx.MockTransport(self.handle))
        await self.enterAsyncContext(app.router.lifespan_context(app))
        self.client = await self.enterAsyncContext(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"))

    async def test_error_log_is_redacted(self):
        with self.assertLogs("home_control.api", "WARNING") as logs:
            response = await self.client.get("/api/v1/media/video/private-item?key=private-value",
                                             headers={"Authorization": "Bearer private-token"})
        self.assertEqual(response.status_code, 401)
        self.assertIn(response.headers["x-request-id"], logs.output[0])
        self.assertNotIn("private-", logs.output[0])

    async def test_request_id_is_forwarded_only_internally(self):
        r = await self.client.get("/api/v1/monitor/status", headers=AUTH)
        self.assertEqual(self.calls[-1].headers["x-request-id"], r.headers["x-request-id"])
        await self.client.post("/api/v1/weather", json={"action": "search", "input": "Budapest"}, headers=AUTH)
        self.assertNotIn("x-request-id", self.calls[-1].headers)

    async def test_weather(self):
        for action, value in [("search", "Budapest"), ("current", {"lat": 47.50123, "lon": 19.04567})]:
            r = await self.client.post("/api/v1/weather", json={"action": action, "input": value}, headers=AUTH)
            self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["result"]["temp"], 2)
        self.assertEqual(self.calls[-1].url.params["latitude"], "47.5")
        self.assertNotIn("authorization", self.calls[-1].headers)

    def handle(self, request):
        self.calls.append(request)
        if request.url.host == "geocoding-api.open-meteo.com":
            return httpx.Response(200, json={"results": []})
        if request.url.host == "api.open-meteo.com":
            return httpx.Response(200, json={"current": dict(temperature_2m=1.6, weather_code=0, is_day=1,
                                                         wind_speed_10m=2, relative_humidity_2m=55)})
        if request.url.port == 8765:
            self.assertNotIn("authorization", request.headers)
            self.assertEqual(request.headers["host"], "127.0.0.1:8765")
            return httpx.Response(200, json=METRICS)
        if request.url.port == 8789:
            self.assertEqual(request.url.path, "/media/catalog")
            self.assertEqual(request.headers["authorization"], "Bearer " + MEDIA)
            return httpx.Response(200, json={"cards": [], "configured": True, "token": MEDIA})
        self.assertEqual(request.url.port, 8787)
        self.assertEqual(request.headers["authorization"], "Bearer " + MEDIA)
        if self.failure:
            if isinstance(self.failure, Exception):
                raise self.failure
            return self.failure
        result = {
            ("GET", "/media/targets"): {"targets": [], "secret": MEDIA},
            ("GET", "/media/downloads"): {"jobs": []},
            ("POST", "/media/releases/search"): {"releases": []},
            ("POST", "/media/downloads"): {"accepted": True, "id": HASH},
            ("POST", "/media/control"): {"ok": True},
        }
        return httpx.Response(200, json=result[request.method, request.url.path])

    async def test_category_language_round_trip(self):
        rows = [dict(id=str(i), name="Example.2020.1080p", kind="film", **extra)
                for i, extra in enumerate([{"categoryLanguage":"hun"}, {"categoryLanguage":"eng"},
                                           {}, {"categoryLanguage":None}])]
        self.failure = httpx.Response(200, json={"releases":rows})
        r = await self.client.post("/api/v1/media/releases/search", headers=AUTH,
                                   json=dict(id="movie:1", title="Example", year="2020"))
        self.assertEqual(r.status_code, 200)
        self.assertEqual([x.get("categoryLanguage") for x in r.json()["releases"]],
                         ["hun", "eng", None, None])

    async def test_config(self):
        with patch.dict(os.environ, HC_API_TOKEN=MEDIA, HC_MEDIA_TOKEN=MEDIA):
            with self.assertRaises(RuntimeError):
                create_app()

    async def test_monitor_targets_only(self):
        with patch.dict(os.environ, HC_API_TOKEN=API, HC_MEDIA_TOKEN=MEDIA, HC_ACCESS="monitor-targets"):
            app = create_app(httpx.MockTransport(self.handle))
        async with app.router.lifespan_context(app), httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            for path in ("/health/ready", "/api/v1/monitor/status", "/api/v1/media/targets"):
                self.assertEqual((await client.get(path)).status_code, 401)
                self.assertEqual((await client.get(path, headers=AUTH)).status_code, 200)
            for method in ("GET", "POST"):
                r = await client.request(method, "/api/v1/media/downloads", headers=AUTH)
                self.assertEqual(r.status_code, 403)

    async def test_health(self):
        self.assertEqual((await self.client.get("/health/live")).json(), {"ok": True})
        self.assertFalse(self.calls)
        self.assertTrue((await self.client.get("/health/ready", headers=AUTH)).json()["ready"])

    async def test_auth(self):
        for headers in [{}, {"authorization": "Bearer " + MEDIA}]:
            self.assertEqual((await self.client.get("/health/ready", headers=headers)).status_code, 401)
        self.assertFalse(self.calls)

    async def test_contract(self):
        schema = (await self.client.get("/api/v1/openapi.json")).json()
        self.assertEqual(len(schema["paths"]), 18)
        self.assertIn("security", schema["paths"]["/api/v1/media/downloads"]["post"])
        self.assertNotIn(MEDIA, str(schema))
        for route in ["monitor/status", "media/targets", "media/downloads"]:
            r = await self.client.get("/api/v1/" + route, headers=AUTH)
            self.assertEqual(r.status_code, 200, r.text)
            self.assertNotIn(MEDIA, r.text)
        for route, body in [
            ("releases/search", dict(id="tv:1", title="Példa", season=0, episode=1)),
            ("releases/search", dict(id="movie:1", title="Film", year="2020")),
            ("downloads", dict(releaseId="sample", targetId="movies")),
            ("control", dict(id=HASH, action="stop")),
        ]:
            r = await self.client.post("/api/v1/media/" + route, headers=AUTH, json=body)
            self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(len(self.calls), 7)

    async def test_reject(self):
        for data, code in [(dict(id=HASH, action="delete"), 422), ({"x":"x"*4096}, 413)]:
            r = await self.client.post("/api/v1/media/control", headers=AUTH, json=data)
            self.assertEqual(r.status_code, code)
            self.assertIn("error", r.json())
        self.assertEqual((await self.client.get("/api/v1/other", headers=AUTH)).status_code, 404)
        self.assertFalse(self.calls)

    async def test_catalog(self):
        for body in [{"feed":"movie","filters":{"genre":"7"}}, {"detail":"tv:3","season":0},
                     {"feed":"tv","options":"provider"}, {"trailer":"movie:9"}]:
            result = await self.client.post("/api/v1/media/catalog", json=body, headers=AUTH)
            self.assertEqual(result.json(), {"cards": [], "configured": True})
        for body in [{"token":"secret"}, {"detail":"../"}, {"feed":"bad"}]:
            result = await self.client.post("/api/v1/media/catalog", json=body, headers=AUTH)
            self.assertEqual(result.status_code, 422)
        self.assertEqual(len(self.calls), 4)

    async def test_jellyfin_client_required(self):
        for action, extra in [("profile", {}), ("fetch", {"X-HC-Client":"a"*64})]:
            r = await self.client.post("/api/v1/media/jellyfin", json={"action":action}, headers={**AUTH,**extra})
            self.assertEqual(r.status_code, 422)
        self.assertFalse(self.calls)

    async def test_binary_limits(self):
        path = "/api/v1/media/uploads/movies"
        headers = {**AUTH, "Content-Type": "application/octet-stream"}
        for url, content, auth, code in [
            (path, b"data", {}, 401),
            (path, b"data", AUTH, 415),
            (path, bytes(10485761), headers, 413),
            (path.replace("movies", "other"), b"data", headers, 422),
        ]:
            r = await self.client.post(url, headers=auth, content=content)
            self.assertEqual(r.status_code, code)
        self.assertFalse(self.calls)

    async def test_paired_media_contract(self):
        def handler(req):
            self.calls.append(req)
            self.assertEqual(req.headers["authorization"], "Bearer " + MEDIA)
            if req.url.path == "/media/transfers":
                return httpx.Response(200, json={"items":[dict(hash=HASH, name="Test", size=1, progress=1,
                    dlspeed=0, upspeed=0, save_path="/data/series", state="stalledUP", ratio=2.5,
                    uploaded=100, seeding_time=200, flow=dict(stage="ready", total=1, playable=[dict(id="abc")]),
                    trackers=[dict(host="test", status=2, dns=False, secret=MEDIA)])]})
            if req.url.path == "/media/import":
                self.assertEqual(req.url.port, 8792)
                return httpx.Response(200, json={"offset":524288})
            if req.url.path == "/media/acquisition/status":
                return httpx.Response(200, json={"ok":True,"acquisition":"available"})
            return httpx.Response(200, json={"ok":True})
        with patch.dict(os.environ, HC_API_TOKEN=API, HC_MEDIA_TOKEN=MEDIA, HC_ACCESS="paired-media"):
            app = create_app(httpx.MockTransport(handler))
        async with app.router.lifespan_context(app), httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),base_url="http://test/api/v1/") as c:
            self.assertEqual((await c.get("media/transfers")).status_code,401)
            self.assertEqual((await c.post("devices/tv", headers=AUTH)).status_code,403)
            self.assertEqual((await c.post("media/transfers/control", headers=AUTH,
                             json=dict(id=HASH,action="delete"))).status_code,422)
            self.assertFalse(self.calls)
            r=await c.get("media/transfers",headers=AUTH)
            self.assertNotIn(MEDIA,r.text)
            item=r.json()["items"][0]
            self.assertEqual((item["ratio"],item["flow"]["playable"][0]["id"]),(2.5,"abc"))
            r=await c.post("media/import",json=dict(owner="a"*32,op="chunk",id="test",
                           offset=0,data="A"*699052),headers=AUTH)
            self.assertEqual(r.json(),{"offset":524288})
            r=await c.post("media/acquisition/status",headers=AUTH,json=dict(id="movie:1",owner="a"*32))
            self.assertEqual(r.json()["acquisition"],"available")
            for action in ("stop","start"):
                r=await c.post("media/transfers/control",headers=AUTH,json=dict(id=HASH,action=action))
                self.assertEqual(r.json(),{"ok":True})

    async def test_unavailable(self):
        self.failure = httpx.ConnectError("offline")
        r = await self.client.get("/health/ready", headers=AUTH)
        self.assertEqual(r.status_code, 503)
        self.assertEqual(r.json()["services"], dict(media=False, monitor=True))
        self.assertEqual((await self.client.get("/api/v1/monitor/status", headers=AUTH)).json(), METRICS)

    async def test_failures(self):
        for fault, status in [(httpx.ReadTimeout("timeout"), 504),
                              (httpx.Response(401), 502),
                              (httpx.Response(409, text=MEDIA), 409),
                              (httpx.Response(200, text=MEDIA), 502)]:
            self.calls.clear()
            self.failure = fault
            r = await self.client.post("/api/v1/media/downloads", headers=AUTH,
                                 json=dict(releaseId="sample", targetId="movies"))
            self.assertEqual(r.status_code, status, r.text)
            self.assertEqual(r.json()["error"]["service"], "media")
            self.assertNotIn(MEDIA, r.text)
            self.assertEqual(len(self.calls), 1)
