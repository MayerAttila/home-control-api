import os
import tempfile
import unittest
from unittest.mock import patch

import httpx
from main import create_app
from sessions import Sessions, ENDPOINT


class BrowserTests(unittest.IsolatedAsyncioTestCase):
    async def test_device_lifecycle(self):
        origin = "https://home.test"
        clients = []

        def media(request):
            clients.append(request.headers["x-hc-client"])
            return httpx.Response(200, json={})

        with tempfile.TemporaryDirectory() as tmp, patch.dict(
            os.environ, HC_SESSION_DB=tmp + "/test.db", HC_WEB_ORIGIN=origin,
            HC_API_TOKEN="a"*40, HC_MEDIA_TOKEN="b"*40
        ):
            store = Sessions()
            app = create_app(httpx.MockTransport(media))

            def browser():
                return httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=app), base_url=origin,
                    headers={"Origin": origin, "X-Home-Control": "web", "X-HC-Client": "f"*64}
                )

            async with app.router.lifespan_context(app), browser() as first, browser() as other:
                login = ENDPOINT + "/login"
                revoke = ENDPOINT + "/revoke"
                for device in [first, other]:
                    body = {"code": store.pair(), "name": "Phone"}
                    self.assertEqual((await device.post(login, json=body, headers={"origin": "https://other.test"})).status_code, 401)
                    self.assertEqual((await device.post(login, json=body)).status_code, 200)
                    self.assertEqual((await device.post(login, json=body)).status_code, 401)
                    session = (await device.get(ENDPOINT)).json()
                    csrf = {"x-hc-csrf": session["csrf"]}
                    result = await device.post("/api/v1/media/jellyfin", json={"action": "profile"}, headers=csrf)
                    self.assertEqual(result.status_code, 200)
                self.assertEqual(len(set(clients)), 2)
                self.assertNotIn("f"*64, clients)
                target = {"id": session["id"]}
                self.assertEqual((await first.post(revoke, json=target)).status_code, 401)
                self.assertEqual((await first.post(revoke, json=target, headers=csrf)).status_code, 401)
                csrf = {"x-hc-csrf": (await first.get(ENDPOINT)).json()["csrf"]}
                self.assertEqual((await first.post(revoke, json=target, headers=csrf)).status_code, 200)
                self.assertEqual((await other.get(ENDPOINT)).status_code, 401)
                with store.db() as db:
                    db.execute("UPDATE sessions SET expires=0")
                self.assertEqual((await first.get(ENDPOINT)).status_code, 401)
