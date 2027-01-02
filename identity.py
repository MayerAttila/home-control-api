"""Home Control accounts, separate from Jellyfin credentials and device pairing."""
import hashlib
import json
import os
import re
import sqlite3
import time
from contextlib import closing

PATH = "/api/v1/identity"
PAGES = ("overview", "tv", "library", "downloads", "discover", "server", "settings")


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def allowed(user, path, method, body):
    if not user:
        return False
    if user["role"] == "admin":
        return True
    rights = user["rights"]

    def can(page, write=False):
        return rights.get(page) in (("write",) if write else ("read", "write"))

    action = body.get("action")
    route = path.removeprefix("/api/v1/")
    if route == "weather":
        return can("overview") or can("settings")
    if route == "household":
        return can("settings", bool(body)) or (not body and can("tv"))
    if route == "media/import":
        return bool(user["profile"]) and can("library", True)
    if route == "media/jellyfin":
        if not user["profile"] or not isinstance(action, str):
            return False
        if action in ("profile", "login", "check", "cancelLogin", "serverStatus"):
            return can("library") or can("settings")
        if action in ("playItem", "browse", "episodes", "subtitle", "progress", "poster", "storage"):
            return can("library")
        if action in ("overview", "nowPlaying"):
            return can("library") or can("overview")
        if action in ("discoverIds", "seriesInventory"):
            return can("discover") or can("library")
        if action == "cast":
            return can("library") and can("tv", True)
        if action in ("favorite", "refresh", "importAccess"):
            return can("library", True)
        if action == "personal":
            op = body.get("input", {}).get("op")
            if op == "get":
                return can("settings") or can("discover")
            if op == "save":
                return can("discover", True)
            return op in ("appearance", "settings", "read", "clearRead") and can("settings", True)
        return False
    if route.startswith("media/video/"):
        return bool(user["profile"]) and can("library")
    if route == "devices/tv":
        read = action in ("status", "paired", "serverStatus") or (
            isinstance(action, dict) and action.get("kind") == "catalog")
        return can("tv", not read)
    if route == "media/catalog":
        return can("discover")
    if route == "monitor/status":
        return can("server")
    if route in ("media/transfers", "media/targets", "media/downloads") and method == "GET":
        return can("downloads")
    if route in ("media/downloads", "media/transfers/control", "media/control",
                 "media/uploads/movies", "media/uploads/series", "media/releases/search"):
        return can("downloads", True)
    return False


class Accounts:
    def __init__(self, path="identity.sqlite3"):
        import django
        from django.conf import settings
        if not settings.configured:
            settings.configure(
                SECRET_KEY=os.environ["HC_DJANGO_SECRET"],
                DATABASES={"default": {"ENGINE":"django.db.backends.sqlite3","NAME":str(path),
                                       "OPTIONS":{"timeout":15,"transaction_mode":"IMMEDIATE"}}},
                INSTALLED_APPS=["django.contrib.contenttypes","django.contrib.auth","django.contrib.sessions","hc_accounts"],
                PASSWORD_HASHERS=["django.contrib.auth.hashers.PBKDF2PasswordHasher","hc_accounts.legacy.PreviousHasher"],
                SESSION_COOKIE_AGE=43200, PASSWORD_RESET_TIMEOUT=900, USE_TZ=True,
                DEFAULT_AUTO_FIELD="django.db.models.BigAutoField",
            )
            django.setup()
        if str(settings.DATABASES["default"]["NAME"]) != str(path):
            raise RuntimeError("Account database already configured")

    @staticmethod
    def execute(fn, *args):
        from django.db import connections
        try:
            return fn(*args)
        finally:
            connections.close_all()

    @staticmethod
    def migrate():
        from django.core.management import call_command
        call_command("migrate", interactive=False, run_syncdb=True, verbosity=0)

    @staticmethod
    def public(u):
        return dict(id=str(u.pk), name=u.username, email=u.email, enabled=u.is_active,
                    role="admin" if u.is_superuser else "user",
                    profile=u.membership.profile, rights=u.membership.rights,
                    seen=int(u.last_login.timestamp()) if u.last_login else None)

    @staticmethod
    def request(token):
        from django.contrib.sessions.backends.db import SessionStore
        from django.http import HttpRequest
        request = HttpRequest()
        request.session = SessionStore(token if re.fullmatch("[a-z0-9]{32}", token) else None)
        return request

    def current(self, token):
        from django.contrib.auth import get_user
        u = get_user(self.request(token))
        return self.public(u) if u.is_authenticated and u.is_active else None

    def login(self, name, password, remember=False):
        from django.contrib.auth import authenticate, login
        from django.contrib.auth.models import User
        from django.db import transaction
        from hc_accounts.models import Membership
        failure = {"error": "Hibás belépés vagy ideiglenesen zárolt fiók."}
        if not isinstance(name,str) or not isinstance(password,str) or len(password)>256:
            return failure
        req = self.request("")
        with transaction.atomic():
            account = User.objects.filter(username__iexact=name.strip()).first()
            member = account.membership if account else None
            if member and member.locked > time.time():
                return failure
            user = authenticate(req, username=account.username if account else name.strip(), password=password)
            if not user:
                if member:
                    member.failures = (member.failures+1)%5
                    member.locked = int(time.time())+300 if not member.failures else 0
                    member.save()
                return failure
            Membership.objects.filter(user=user).update(failures=0,locked=0)
            login(req,user)
            if remember is True:
                # Django's database session requires a non-null expiry.
                from datetime import datetime, timezone
                req.session.set_expiry(datetime(9999, 1, 1, tzinfo=timezone.utc))
            req.session.save()
            return {"session":req.session.session_key,"user":self.public(user)}

    @staticmethod
    def sessions(uid):
        from django.contrib.sessions.models import Session
        from django.utils.timezone import now
        return [s for s in Session.objects.filter(expire_date__gt=now()) if s.get_decoded().get("_auth_user_id")==str(uid)]

    def revoke(self, uid):
        for session in self.sessions(uid):
            session.delete()

    def save(self, data, actor=None):
        from django.contrib.auth.models import User
        from django.db import transaction
        from hc_accounts.models import Membership
        name, password = data.get("name"), data.get("password", "")
        role, rights = data.get("role"), data.get("rights", {})
        uid, profile = data.get("id"), data.get("profile") or None
        if not (isinstance(name, str) and re.fullmatch(r"[a-zA-Z0-9._-]{3,48}", name)
                and (uid is None or isinstance(uid,str) and re.fullmatch("[1-9][0-9]{0,15}",uid))
                and isinstance(password, str) and (uid and not password or 8 <= len(password) <= 256)
                and role in ("admin", "user") and isinstance(rights, dict)
                and all(k in PAGES and v in ("none", "read", "write") for k, v in rights.items())
                and isinstance(data.get("enabled"), bool)
                and (profile is None or isinstance(profile, str) and re.fullmatch("[a-f0-9]{32}", profile))):
            return {"error": "Ellenőrizd a nevet, a jogokat és a legalább 8 karakteres jelszót."}
        with transaction.atomic():
            if actor is None and User.objects.exists():
                return {"error":"Az első admin már létezik."}
            if actor and not User.objects.filter(pk=actor,is_active=True,is_superuser=True).exists():
                return {"error":"Nincs jogosultság."}
            user = User.objects.filter(pk=uid).first() if uid else User()
            if user is None or (uid and uid==actor and (
                    not data["enabled"] or role!="admin" or profile!=user.membership.profile)):
                return {"error":"Saját adminhozzáférésed nem módosítható így."}
            if (User.objects.filter(username__iexact=name).exclude(pk=uid).exists() or
                    profile and Membership.objects.filter(profile=profile).exclude(user_id=uid).exists()):
                return {"error":"A név vagy a Jellyfin-profil már foglalt."}
            if "email" in data:
                from django.core.validators import validate_email
                from django.core.exceptions import ValidationError
                email = str(data["email"]).strip()
                if email:
                    try:
                        validate_email(email)
                    except ValidationError:
                        return {"error": "Hibás e-mail-cím."}
                    if len(email)>254 or User.objects.filter(email__iexact=email).exclude(pk=uid).exists():
                        return {"error": "A cím túl hosszú vagy már foglalt."}
                user.email=email
            user.username=name
            user.is_active=data["enabled"]
            user.is_superuser=role=="admin"
            if password:
                user.set_password(password)
            user.save()
            Membership.objects.update_or_create(user=user,defaults=dict(profile=profile,rights=rights,failures=0,locked=0))
            if uid:
                self.revoke(uid)
            return {"ok":True}

    @staticmethod
    def recovery_code(uid):
        from django.contrib.auth.models import User
        from django.contrib.auth.tokens import default_token_generator
        account = User.objects.filter(pk=uid, is_active=True).first()
        if not account:
            return {"error": "A fiók nem aktív."}
        return {"code": default_token_generator.make_token(account)}

    def reset(self, body):
        from django.contrib.auth.models import User
        from django.contrib.auth.tokens import default_token_generator
        from django.db import transaction
        name, code, password = (body.get(k) for k in ("name", "code", "password"))
        if not isinstance(password, str) or not 8 <= len(password) <= 256:
            return {"error":"A jelszó 8–256 karakter legyen."}
        with transaction.atomic():
            account = User.objects.filter(username__iexact=str(name).strip(), is_active=True).first()
            if not account or not default_token_generator.check_token(account, str(code).strip()):
                return {"error":"Hibás felhasználónév vagy érvénytelen, lejárt kód."}
            account.set_password(password)
            account.save(update_fields=["password"])
            member = account.membership
            member.failures = member.locked = 0
            member.save()
            self.revoke(account.pk)
        return {"ok":True}

    def manage(self, token, body):
        from django.contrib.auth import logout
        from django.contrib.auth.models import User
        op = body.get("op")
        if op == "login":
            return self.login(body.get("name"), body.get("password"), body.get("remember"))
        if op == "reset":
            return self.reset(body)
        user = self.current(token)
        if op == "me":
            return {"user": user}
        if op == "logout":
            logout(self.request(token))
            return {"ok":True}
        if not user or user["role"]!="admin":
            return {"error":"Adminjog szükséges."}
        if op=="recovery":
            return self.recovery_code(body.get("id"))
        if op=="list":
            return {"users":[{**self.public(u),"sessions":len(self.sessions(u.pk))}
                             for u in User.objects.select_related("membership").order_by("username")]}
        if op=="revoke":
            self.revoke(body["id"])
            return {"ok":True}
        if op=="save":
            return self.save(body,user["id"])
        return {"error":"Ismeretlen művelet."}


if __name__ == "__main__":
    os.umask(0o077)
    accounts = Accounts()
    import sys
    if sys.argv[1:]==["recovery"]:
        from django.contrib.auth.models import User
        if not sys.stdin.isatty():
            raise SystemExit("Interaktív terminál szükséges.")
        u=User.objects.get(username__iexact=input("Home Control admin: ").strip(),is_active=True,is_superuser=True)
        print(accounts.recovery_code(u.pk)["code"])
        raise SystemExit()
    accounts.migrate()
    from django.contrib.auth.models import User
    from django.db import transaction
    from hc_accounts.models import Membership
    from pathlib import Path
    if not User.objects.exists() and Path("accounts.sqlite3").is_file():
        with closing(sqlite3.connect("file:accounts.sqlite3?mode=ro",uri=True)) as db, transaction.atomic():
            db.row_factory=sqlite3.Row
            for row in db.execute("SELECT * FROM accounts"):
                user=User.objects.create(username=row["name"],is_superuser=row["role"]=="admin",
                    is_active=bool(row["enabled"]),password="previous$"+row["salt"].hex()+"$"+row["verifier"].hex())
                Membership.objects.create(user=user,profile=row["profile"],rights=json.loads(row["rights"]))
    if not User.objects.exists():
        import getpass
        password=getpass.getpass("Home Control admin (min. 8): ")
        if password!=getpass.getpass("Jelszo ujra: "):
            raise SystemExit("Eltérő jelszavak")
        print(accounts.save(dict(name="MayerAttila",password=password,role="admin",enabled=True,
                                 profile=os.environ["HC_IMPORT_OWNER"])))
