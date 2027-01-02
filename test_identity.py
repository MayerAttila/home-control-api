import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
import httpx
from fastapi.testclient import TestClient
from identity import Accounts, allowed
from main import create_app
from test_household import ENV


class IdentityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        with patch.dict("os.environ",HC_DJANGO_SECRET="test-only"):
            cls.accounts=Accounts(Path(cls.tmp.name)/"test.db")
        cls.accounts.migrate()

    @classmethod
    def tearDownClass(cls):
        from django.db import connections
        connections.close_all()
        cls.tmp.cleanup()

    def setUp(self):
        from django.contrib.auth.models import User
        from django.contrib.sessions.models import Session
        User.objects.all().delete()
        Session.objects.all().delete()
        self.base = dict(name="owner", password="sample88", enabled=True, role="admin", profile="d"*32)
        self.assertTrue(self.accounts.save(self.base)["ok"])
        self.token = self.accounts.login("owner", "sample88")["session"]
        self.admin = self.accounts.current(self.token)
        self.member = dict(self.base, role="user", name="viewer", profile="e"*32,
                           rights={"library": "read", "tv": "read", "downloads": "write"})
        self.assertTrue(self.accounts.save(self.member, self.admin["id"])["ok"])

    def test_pwa_peer(self):
        from pwa import Gateway
        directory = Path(self.tmp.name)
        (directory/"index.html").write_text("PWA")
        env = dict(ENV, HC_ACCOUNTS="1", HC_PWA_TAILSCALE_IP="")
        with patch.dict("os.environ",env), patch("identity.Accounts",return_value=self.accounts):
            host = "home.example.test"
            def check(peer, status):
                app = Gateway(create_app(),host,directory)
                with TestClient(app,base_url="https://"+host,client=(peer,1234)) as c:
                    self.assertEqual(c.get("/",headers={"X-Forwarded-For":"192.168.100.10"}).status_code,status)
                    if status == 200:
                        self.assertEqual(c.get("/api/v1/monitor/status",headers={"X-Home-Control":"web"}).status_code,401)
            check("100.64.1.2",403)
            with patch.dict("os.environ",HC_PWA_TAILSCALE_IP="100.64.1.2"):
                check("100.64.1.2",200)
                check("100.64.1.3",403)
                check("192.168.100.10",200)
                check("2001:db8::1",403)
            for value in ("100.64.0.0/10","203.0.113.1"):
                with patch.dict("os.environ",HC_PWA_TAILSCALE_IP=value), self.assertRaises((ValueError,RuntimeError)):
                    Gateway(create_app(),host,directory)

    def test_mobile(self):
        from pwa import Gateway
        directory = Path(self.tmp.name)
        (directory/"index.html").write_text("Home Control")
        env = dict(ENV, HC_ACCOUNTS="1")
        with patch.dict("os.environ", env), patch("identity.Accounts", return_value=self.accounts):
            host = "home.example.test"
            origin = "https://" + host
            app = Gateway(create_app(), host, directory)
            with TestClient(app, base_url=origin, client=("192.168.100.20", 12345)) as c:
                self.assertEqual(c.get("/").text,"Home Control")
                self.assertEqual(c.get("/main.py").status_code,404)
                self.assertEqual(c.get("/",headers={"host":"unexpected.example"}).status_code,403)
                path="/api/v1/identity"
                c.headers.update({"Origin":origin,"X-Home-Control":"web"})
                tv="/api/v1/devices/tv"
                self.assertEqual(c.post(tv,json={}).status_code,401)
                self.assertEqual(c.post(path,json={"op":"me"},headers={"Origin":"https://evil.example"}).status_code,403)
                self.assertEqual(c.post(path,json={"op":"me"},headers={"x-hc-session":self.token}).status_code,403)
                def call(op, **extra):
                    return c.post(path,json=dict(op=op,**extra))
                r=call("login",name="viewer",password="sample88")
                self.assertEqual(r.json()["user"]["role"], "user")
                self.assertNotIn("session", r.json())
                for flag in ("Secure","HttpOnly","SameSite=strict"):
                    self.assertIn(flag,r.headers["set-cookie"])
                self.assertEqual(call("me").json()["user"]["name"],"viewer")
                self.assertIn("error",call("list").json())
                self.assertEqual(c.post(tv,json={"action":"off"}).status_code,403)
                self.assertEqual(c.get("/api/v1/monitor/status").status_code,403)
                self.assertEqual(call("webSession").status_code,403)
                cookie=c.cookies.get("__Host-hc")
                self.assertTrue(call("logout").json()["ok"])
                self.assertIsNone(self.accounts.current(cookie))
                self.assertIsNone(call("me").json()["user"])
                self.assertTrue(call("login",name="owner",password="sample88",remember=True).json()["user"])
                self.assertEqual(len(call("list").json()["users"]),2)
                self.assertTrue(call("logout").json()["ok"])

    def test_upgrade(self):
        from django.contrib.auth.models import User
        from hashlib import scrypt
        import secrets
        salt=secrets.token_bytes(16)
        verifier=scrypt(b"sample88",salt=salt,n=32768,r=8,p=3,maxmem=67108864)
        User.objects.filter(username="owner").update(password=f"previous${salt.hex()}${verifier.hex()}")
        self.assertIn("session",self.accounts.login("owner","sample88"))
        self.assertTrue(User.objects.get(username="owner").password.startswith("pbkdf2_sha256$"))

    def test_remember_and_reset(self):
        a=self.accounts
        self.assertEqual(a.request(self.token).session.get_expiry_age(),43200)
        session=a.manage("",dict(op="login",name="viewer",password="sample88",remember=True))["session"]
        self.assertEqual(a.request(session).session.get_expiry_date().year,9999)
        self.assertEqual(a.current(session)["name"],"viewer")
        uid=a.current(session)["id"]
        self.assertIn("error",a.manage(session,dict(op="recovery",id=uid)))
        code=a.manage(self.token,dict(op="recovery",id=uid))["code"]
        body=dict(op="reset",name="viewer",password="new-password",code=code)
        self.assertIn("error",a.manage("",dict(body,name="owner")))
        with patch("django.contrib.auth.tokens.default_token_generator._now") as now:
            from datetime import datetime,timedelta
            now.return_value=datetime.now()+timedelta(minutes=16)
            self.assertIn("error",a.manage("",body))
        self.assertTrue(a.manage("",body)["ok"])
        self.assertIsNone(a.current(session))
        self.assertIn("error",a.manage("",body))
        self.assertIn("session",a.login("viewer","new-password"))

    def test_isolation(self):
        a = self.accounts
        self.assertIn("error", a.login("owner", "bad"))
        self.assertIn("error", a.save(dict(self.base, name="duplicate"), self.admin["id"]))
        self.assertIn("error", a.save(dict(self.admin, enabled=False), self.admin["id"]))
        token = a.login("viewer", "sample88")["session"]
        self.assertIn("error", a.manage(token, {"op":"list"}))
        self.assertIn("error", a.manage(token, dict(self.base, op="save")))
        viewer = a.current(token)
        self.assertTrue(a.manage(self.token, dict(viewer, enabled=False, op="save"))["ok"])
        self.assertFalse(a.current(token))
        self.assertIn("error", a.login("viewer", "sample88"))
        a.manage(self.token, {"op":"logout"})
        self.assertFalse(a.current(self.token))

    def test_mail_recovery(self):
        from django.contrib.auth.models import User
        from django.core.cache import cache
        cache.clear()
        User.objects.filter(username="viewer").update(email="saved@example.org")
        env=dict(ENV,HC_ACCOUNTS="1",RESEND_API_KEY="test",HC_EMAIL_FROM="home@example.org")
        with patch.dict("os.environ",env), patch("identity.Accounts",return_value=self.accounts), patch("recovery_mail.httpx.post") as post:
            post.return_value=httpx.Response(200,json={"id":"example"})
            with TestClient(create_app()) as c:
                c.headers.update({"Authorization":"Bearer "+"a"*64})
                def send(name):
                    return c.post("/api/v1/identity",json={"op":"emailRecovery","name":name,"email":"other@example.org"}).json()
                self.assertEqual(send("missing"),send("viewer"))
                self.assertEqual(send("viewer"),{"ok":True})
                post.assert_called_once()
                message=post.call_args.kwargs["json"]
                self.assertEqual(message["to"],["saved@example.org"])
                from urllib.parse import urlsplit, parse_qs
                from html import escape
                link=next(word for word in message["text"].split() if word.startswith("http://127.0.0.1:15371/reset#"))
                self.assertIn(escape(link),message["html"])
                fields=parse_qs(urlsplit(link).fragment)
                self.assertEqual(fields["name"],["viewer"])
                code=fields["code"][0]
                self.assertTrue(self.accounts.reset(dict(name="viewer",password="test-reset",code=code))["ok"])

    def test_routes(self):
        def handle(req):
            self.assertNotEqual(req.headers.get("x-hc-client"), "c"*64)
            return httpx.Response(200, json={"items":[]})
        with patch.dict("os.environ", dict(ENV, HC_ACCOUNTS="1",HC_DEVICES_TOKEN="g"*64)), patch("identity.Accounts", return_value=self.accounts):
            with TestClient(create_app(httpx.MockTransport(handle))) as c:
                c.headers.update({"Authorization":"Bearer "+"a"*64,"X-HC-Client":"c"*64})
                root = "/api/v1/"
                self.assertEqual(c.get(root+"media/downloads").status_code,403)
                login = c.post(root+"identity",json={"op":"login","name":"viewer","password":"sample88"}).json()
                c.headers["X-HC-Session"] = login["session"]
                for route, action, code in [
                    ("media/jellyfin","browse",200), ("media/jellyfin","playItem",200),
                    ("media/jellyfin","progress",200), ("media/jellyfin","favorite",403),
                    ("media/jellyfin","selectProfile",403), ("devices/tv","status",200),
                    ("devices/tv","sound",403), ("devices/tv","off",403), ("media/catalog","feed",403), ("household","save",403)]:
                    self.assertEqual(c.post(root+route,json={"action":action}).status_code, code)
                self.assertIn("error", c.post(root+"identity",json={"op":"profiles"}).json())
                self.assertTrue(allowed(self.member,root+"media/control","POST",{}))
                self.assertFalse(allowed(self.member,root+"media/import","POST",{}))
                c.post(root+"identity",json={"op":"logout"})
                self.assertEqual(c.get(root+"media/downloads").status_code,403)
