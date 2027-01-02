"""Home Control client API. All device and media policy stays downstream."""
import asyncio
import json
import logging
import secrets
import time
import hmac
import os
import re
from typing import Literal
from contextlib import asynccontextmanager
from contextvars import ContextVar

import httpx
from fastapi import BackgroundTasks, APIRouter, Body, Depends, Header, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.security import HTTPBearer
from pydantic import ValidationError
from starlette.exceptions import HTTPException

import models as m
from sessions import Sessions, ENDPOINT


log = logging.getLogger("home_control.api")
if os.getenv("HC_LOG_REQUESTS") == "1":
    log.setLevel(logging.INFO)
    log.addHandler(logging.StreamHandler())
    log.propagate = False


trace = ContextVar("request_id", default="")


async def identify(request):
    if request.url.host == "127.0.0.1" and trace.get():
        request.headers["X-Request-ID"] = trace.get()


class GatewayError(Exception):
    def __init__(self, status, code, message, service=None):
        self.status = status
        self.error = m.Problem(code=code, message=message, service=service)


def problem(exc):
    return JSONResponse(m.Error(error=exc.error).model_dump(), exc.status,
                        headers={"WWW-Authenticate": "Bearer"} if exc.status == 401 else {})


def create_app(transport=None):
    access = os.getenv("HC_ACCESS", "")
    if access not in ("", "monitor-targets", "paired-media"):
        raise RuntimeError("Unknown HC_ACCESS mode")
    read_only = access == "monitor-targets"
    paired = access == "paired-media"
    home = None
    if paired:
        import paired_media
        if os.getenv("HC_HOUSEHOLD_CLIENT") is not None:
            import household
            home = household.Household()
    accounts = None
    if home and os.getenv("HC_ACCOUNTS") == "1":
        import identity
        accounts = identity.Accounts()
    token = os.environ.get("HC_API_TOKEN", "")
    devices = os.environ.get("HC_DEVICES_TOKEN", "")
    internal = os.environ.get("HC_MEDIA_TOKEN", "")
    if token == internal or not all(re.fullmatch(r"[!-~]{32,256}", x) for x in (token, internal)):
        raise RuntimeError("HC_API_TOKEN és HC_MEDIA_TOKEN szükséges, két különböző 32–256 karakteres kulcs.")

    @asynccontextmanager
    async def lifespan(app):
        async with httpx.AsyncClient(transport=transport, trust_env=False,
                                     event_hooks={"request": [identify]}, follow_redirects=False, timeout=20) as client:
            app.state.client = client
            task = asyncio.create_task(app.state.push.run()) if hasattr(app.state, "push") else None
            try:
                yield
            finally:
                if task:
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)

    app = FastAPI(title="Home Control", version="1.4.0", lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url="/api/v1/openapi.json")

    if accounts and os.getenv("HC_PUSH_ENABLED") == "1":
        from mobile_push import Push
        app.state.push = Push(accounts)

    sessions = Sessions()
    sessions.register(app)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        started = time.monotonic()
        request_id = secrets.token_hex(12)
        trace.set(request_id)
        upload = request.url.path in ("/api/v1/media/uploads/movies", "/api/v1/media/uploads/series")
        limit = 10485760 if upload else (1048576 if request.url.path == "/api/v1/media/jellyfin" else 4096)
        web = paired and request.url.path.startswith("/api/v1/media/seerr/")
        if home and request.url.path == household.SETTINGS:
            limit = 131072
        if web or request.url.path == "/api/v1/media/import":
            limit = 2097152
        public = request.url.path in ("/health/live", "/api/v1/openapi.json")
        mobile = request.scope.get("hc.pwa") is True
        if mobile and not accounts:
            return Response(status_code=403)
        auth = request.headers.get("authorization", "").encode()
        browser = sessions.authenticate(request) if not public and not auth else None
        if browser and browser != "login":
            request.state.browser = browser
            request.scope["headers"] = [(k, v) for k, v in request.scope["headers"] if k.lower() != b"x-hc-client"]
            request.scope["headers"].append((b"x-hc-client", browser["client"].encode()))
        bearer = not request.url.path.startswith(ENDPOINT) and hmac.compare_digest(auth, ("Bearer " + token).encode())
        if not public and not browser and not bearer and not mobile:
            result = problem(GatewayError(401, "unauthorized", "Érvénytelen API-kulcs."))
        elif paired and request.url.path != "/health/live" and (
                not (bearer or mobile) or not ((mobile and request.url.path in ("/api/v1/weather", "/api/v1/push") and request.method == "POST") or
                               paired_media.allowed(request.method, request.url.path) or
                               home and household.extra(request.method, request.url.path) or
                               accounts and request.method == "POST" and request.url.path == identity.PATH)):
            result = problem(GatewayError(403, "restricted", "Ez a művelet nem érhető el."))
        elif (home and not accounts and request.url.path not in {"/health/live", household.JELLY}
              and not await home.permitted(app.state.client, internal)):
            result = problem(GatewayError(403, "restricted", "A párosított adminprofil szükséges."))
        elif read_only and (request.method != "GET" or request.url.path not in {
                "/health/live", "/health/ready", "/api/v1/monitor/status", "/api/v1/media/targets"}):
            result = problem(GatewayError(403, "read_only", "Ebben az üzemmódban a kérés nem engedélyezett."))
        elif (request.method == "POST" or web) and (
            "transfer-encoding" in request.headers or
            not re.fullmatch(r"[0-9]{1,8}", request.headers.get("content-length", "0" if web else "")) or
            int(request.headers.get("content-length", "0")) > limit
        ):
            result = problem(GatewayError(413, "body_limit", f"Legfeljebb {limit} bájt küldhető megadott hosszal."))
        elif upload and request.headers.get("content-type") != "application/octet-stream":
            result = problem(GatewayError(415, "media_type", "Bináris torrentfájl szükséges."))
        else:
            try:
                client_id = home.client if home else None
                if accounts and request.url.path != "/health/live":
                    credential = (request.cookies.get("__Host-hc", "") if request.scope.get("hc.pwa") else request.headers.get("x-hc-session", ""))
                    from starlette.concurrency import run_in_threadpool
                    user = await run_in_threadpool(accounts.execute, accounts.current, credential)
                    request.state.account = user
                    if mobile and not user and request.url.path != identity.PATH:
                        return problem(GatewayError(401, "unauthorized", "Jelentkezz be újra."))
                    if mobile and request.url.path == "/api/v1/push" and hasattr(app.state, "push"):
                        from starlette.responses import JSONResponse
                        try:
                            data = await request.json()
                            if not isinstance(data, dict):
                                raise ValueError()
                            value = await run_in_threadpool(app.state.push.handle, user, credential, data)
                            return JSONResponse(value, headers={"Cache-Control": "no-store"})
                        except ValueError:
                            return problem(GatewayError(400, "push", "Érvénytelen feliratkozás."))
                    if request.url.path != identity.PATH:
                        body = {}
                        if request.url.path in (household.JELLY, household.ROOT+"devices/tv", household.SETTINGS):
                            try:
                                body = await request.json()
                            except ValueError:
                                body = None
                        if not isinstance(body, dict) or not identity.allowed(user, request.url.path, request.method, body):
                            return problem(GatewayError(403, "restricted", "Nincs jogosultságod ehhez a művelethez."))
                        if user["profile"] != home.owner:
                            client_id = identity.digest(home.client + user["id"] + str(user["profile"]))
                if home:
                    request.scope["headers"] = [(k, v) for k, v in request.scope["headers"] if k.lower() != b"x-hc-client"]
                    request.scope["headers"].append((b"x-hc-client", client_id.encode()))
                result = await call_next(request)
            except Exception:
                result = problem(GatewayError(500, "internal_error", "Belső API-hiba."))
        result.headers["Cache-Control"] = "no-store"
        result.headers["X-Request-ID"] = request_id
        if result.status_code >= 400 or os.getenv("HC_LOG_REQUESTS") == "1":
            # Never log raw URLs, request bodies, credentials or upstream exceptions.
            event = dict(service="api", request_id=request_id, status=result.status_code,
                         route=getattr(request.scope.get("route"), "path", "unmatched"),
                         duration_ms=round((time.monotonic() - started) * 1000))
            log.log(logging.ERROR if result.status_code >= 500 else
                    logging.WARNING if result.status_code >= 400 else logging.INFO, json.dumps(event))
        return result

    @app.exception_handler(GatewayError)
    async def downstream_error(request, exc):
        return problem(exc)

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return problem(GatewayError(422, "invalid_request", "Ellenőrizd a kérést az API-leírás alapján."))

    @app.exception_handler(HTTPException)
    async def routing(request, exc):
        return problem(GatewayError(exc.status_code, "http_error", "A kérés nem teljesíthető."))

    async def upstream(path, schema, body=None, timeout=20):
        monitor = path == "/status"
        service = "monitor" if monitor else "media"
        port = 8765 if monitor else (8789 if path == "/media/catalog" else 8787)
        headers = {} if monitor else {"Authorization": "Bearer " + internal}
        binary = isinstance(body, bytes)
        if binary:
            headers["Content-Type"] = "application/octet-stream"
        try:
            async with asyncio.timeout(timeout):
                result = await app.state.client.request(
                    "GET" if body is None else "POST", f"http://127.0.0.1:{port}{path}",
                    headers=headers, content=body if binary else None, timeout=timeout,
                    json=body.model_dump(exclude_none=True) if body and not binary else None)
            if result.status_code in (400, 409, 429):
                raise GatewayError(result.status_code, "service_rejected",
                                   "A szolgáltatás elutasította a kérést.", service)
            if result.status_code in (401, 403):
                raise GatewayError(502, "service_auth", "Hibás belső hitelesítés.", service)
            if result.status_code == 503:
                raise GatewayError(503, "unavailable", "A szolgáltatás nem elérhető.", service)
            if result.status_code != 200:
                raise GatewayError(502, "service_error", "Hibás szolgáltatásválasz.", service)
            return schema.model_validate_json(result.content)
        except (TimeoutError, httpx.TimeoutException):
            raise GatewayError(504, "timeout", "Lejárt a válaszidő.", service) from None
        except httpx.HTTPError:
            raise GatewayError(503, "unavailable", "A szolgáltatás nem elérhető.", service) from None
        except ValidationError:
            raise GatewayError(502, "invalid_response", "Érvénytelen szolgáltatásválasz.", service) from None

    @app.get("/health/live", tags=["health"])
    async def live() -> m.Done:
        return m.Done(ok=True)

    routes = APIRouter(dependencies=[Depends(HTTPBearer(auto_error=False))],
                       responses={code: {"model": m.Error} for code in
                                  (400, 401, 409, 413, 422, 429, 500, 502, 503, 504)})

    @routes.get("/health/ready", tags=["health"], responses={503: {"model": m.Readiness}})
    async def ready(response: Response) -> m.Readiness:
        async def probe(path, schema):
            try:
                await upstream(path, schema, timeout=5)
                return True
            except GatewayError:
                return False
        media, monitor = await asyncio.gather(probe("/media/targets", m.Targets),
                                              probe("/status", m.Status))
        if not (media and monitor):
            response.status_code = 503
        return m.Readiness(ready=media and monitor, services=dict(media=media, monitor=monitor))

    @routes.post("/api/v1/weather", tags=["weather"])
    async def weather(body: m.Weather):
        from weather import lookup
        try:
            return {"result": await lookup(app.state.client, body.action, body.input)}
        except (ValueError, KeyError, TypeError, httpx.HTTPError):
            raise GatewayError(503, "weather", "Az időjárás nem érhető el.") from None

    @routes.get("/api/v1/monitor/status", tags=["monitor"])
    async def status() -> m.Status:
        return await upstream("/status", m.Status)

    @routes.get("/api/v1/media/targets", tags=["media"])
    async def targets() -> m.Targets:
        return await upstream("/media/targets", m.Targets)

    @routes.get("/api/v1/media/downloads", tags=["media"])
    async def downloads() -> m.Downloads:
        return await upstream("/media/downloads", m.Downloads)

    @routes.post("/api/v1/media/releases/search", tags=["media"])
    async def search(body: m.Movie | m.Series) -> m.Releases:
        return await upstream("/media/releases/search", m.Releases, body, timeout=60)

    @routes.post("/api/v1/media/downloads", tags=["media"])
    async def add(body: m.Add) -> m.Accepted:
        return await upstream("/media/downloads", m.Accepted, body, timeout=60)

    @routes.post("/api/v1/media/control", tags=["media"])
    async def control(body: m.Control) -> m.Done:
        return await upstream("/media/control", m.Done, body)

    @routes.get("/api/v1/media/transfers", tags=["media"], response_model_exclude_unset=True)
    async def transfers() -> m.Transfers:
        return await upstream("/media/transfers", m.Transfers, timeout=60)

    @routes.post("/api/v1/media/uploads/{folder}", tags=["media"], responses={415: {"model": m.Error}})
    async def upload(folder: Literal["movies", "series"],
                     body: bytes = Body(media_type="application/octet-stream")) -> m.Accepted:
        return await upstream("/media/uploads/" + folder, m.Accepted, body, timeout=90)

    @routes.post("/api/v1/media/transfers/control", tags=["media"])
    async def transfer_control(body: m.TransferControl) -> m.Done:
        return await upstream("/media/transfers/control", m.Done, body)

    @routes.post("/api/v1/media/catalog", tags=["media"], response_model_exclude_unset=True)
    async def catalog(body: m.CatalogFeed | m.CatalogOptions | m.CatalogDetail | m.CatalogTrailer) -> m.Catalog:
        result = await upstream("/media/catalog", m.Catalog, body, timeout=23)
        if result.error:
            raise GatewayError(502, "catalog_error", "A katalógus nem érhető el. Ellenőrizd a Media beállításait.", "media")
        return result

    def jelly_headers(client_id):
        return {"Authorization": "Bearer " + internal, "X-HC-Client": client_id}

    @routes.post("/api/v1/devices/tv", tags=["devices"])
    async def tv(body: m.Television, client_id: str = Header(alias="X-HC-Client", pattern=r"^[a-f0-9]{64}$")) -> dict:
        if not re.fullmatch(r"[!-~]{32,256}", devices) or devices in (token, internal):
            raise GatewayError(503, "devices_unconfigured", "A Devices szolgáltatás nincs beállítva.")
        try:
            r = await app.state.client.post("http://127.0.0.1:8791/devices/tv",
                                            headers={"Authorization": "Bearer " + devices, "X-HC-Client": client_id},
                                            json=body.model_dump(exclude_none=True), timeout=240)
            r.raise_for_status()
            return r.json()
        except (ValueError, httpx.HTTPError):
            raise GatewayError(503, "unavailable", "A Devices szolgáltatás nem elérhető.") from None

    @routes.post("/api/v1/media/jellyfin", tags=["media"])
    async def jellyfin(body: m.Jellyfin, request: Request, client_id: str = Header(alias="X-HC-Client", pattern=r"^[a-f0-9]{64}$")) -> dict:
        if accounts:
            profile = request.state.account["profile"]
            if not profile or body.action in {"selectProfile", "libraryUpload"}:
                raise GatewayError(403, "restricted", "Nincs társított profil vagy tiltott művelet.")
            if body.action in {"storage","refresh"}:
                client_id = home.client
            if body.action == "importAccess" and profile != home.owner:
                return {"allowed":True, "owner":profile}
            if body.action in {"login", "check"}:
                body.input = {"expected": profile}
        if home and not accounts and body.action not in {"profile", "login", "check", "cancelLogin", "logout", "serverStatus"}:
            if body.action in {"selectProfile", "libraryUpload"} or not await home.permitted(app.state.client, internal):
                raise GatewayError(403, "restricted", "A párosított adminprofil szükséges.")
        try:
            r = await app.state.client.post("http://127.0.0.1:8790/media/jellyfin",
                                            json=body.model_dump(), headers=jelly_headers(client_id), timeout=65)
            r.raise_for_status()
            return r.json()
        except (ValueError, httpx.HTTPError):
            raise GatewayError(503, "unavailable", "A Jellyfin szolgáltatás nem elérhető.", "media") from None

    @routes.get("/api/v1/media/video/{item}", tags=["media"], response_class=StreamingResponse)
    async def video(item: str, request: Request,
                    client_id: str = Header(alias="X-HC-Client", pattern=r"^[a-f0-9]{64}$")):
        if not re.fullmatch(r"[a-fA-F0-9]{32}", item):
            raise GatewayError(422, "invalid_request", "Hibás azonosító.")
        headers = jelly_headers(client_id)
        headers["Accept-Encoding"] = "identity"
        if "range" in request.headers:
            headers["Range"] = request.headers["range"]
        params = {k: v for k, v in request.query_params.items() if k in ("audio", "source", "ticks")}
        client = app.state.client
        req = client.build_request("GET", "http://127.0.0.1:8790/media/video/" + item,
                                   params=params, headers=headers, timeout=90)
        try:
            r = await client.send(req, stream=True)
        except httpx.HTTPError:
            raise GatewayError(503, "unavailable", "A videó nem érhető el.", "media") from None
        if r.status_code not in (200, 206, 416):
            await r.aclose()
            raise GatewayError(502, "stream_error", "A videó nem játszható le.", "media")

        async def chunks():
            try:
                async for chunk in r.aiter_raw():
                    yield chunk
            finally:
                await r.aclose()

        allowed = ("content-length", "content-type", "content-range", "accept-ranges")
        return StreamingResponse(chunks(), status_code=r.status_code,
                                 headers={k: v for k, v in r.headers.items() if k in allowed})

    if paired:
        if accounts:
            @routes.post(identity.PATH, tags=["identity"])
            async def account(request: Request, body: dict, background: BackgroundTasks):
                from starlette.concurrency import run_in_threadpool
                credential = (request.cookies.get("__Host-hc", "") if request.scope.get("hc.pwa") else request.headers.get("x-hc-session", ""))
                op = body.get("op")
                mobile = request.scope.get("hc.pwa")
                if mobile and op == "webSession":
                    return Response(status_code=403)
                if op == "emailRecovery":
                    import recovery_mail
                    return recovery_mail.enqueue(body, background, accounts)
                if op == "webSession":
                    user = request.state.account
                    if not user or not user["profile"] or not identity.allowed(user, household.JELLY, "POST", {"action":"browse"}):
                        return {"error": "A médiatárhoz kapcsolt profil szükséges."}
                    client = home.client if user["profile"] == home.owner else identity.digest(home.client + user["id"] + user["profile"])
                    response = await app.state.client.post("http://127.0.0.1:8790/media/jellyfin",
                        headers=jelly_headers(client), json={"action": "webSession", "input": {}}, timeout=20)
                    data = response.json()
                    return data if data.get("profile") == user["profile"] else {"error": "Kapcsold össze a Jellyfin-profilt."}
                if op in ("profiles", "createProfile", "save"):
                    user = request.state.account
                    if not user or user["role"] != "admin":
                        return {"error": "Adminjog szükséges."}
                    if op != "save" or body.get("profile"):
                        response = await app.state.client.post("http://127.0.0.1:8790/media/jellyfin",
                            headers=jelly_headers(home.client), json={"action": "createProfile" if op == "createProfile" else "profiles",
                            "input": {"name": body.get("name"), "password": body.get("password"),
                                      "visible": body.get("visible") is True} if op == "createProfile" else {}}, timeout=15)
                        data = response.json()
                        if op != "save":
                            return data
                        if not any(p["id"] == body["profile"] and (body["role"] == "admin" or not p["admin"])
                                   for p in data.get("profiles", [])):
                            return {"error": "Ismeretlen vagy adminisztrátori Jellyfin-profil."}
                result = await run_in_threadpool(accounts.execute, accounts.manage, credential, body)
                if not mobile:
                    return result
                key = result.pop("session", None)
                response = JSONResponse(result)
                if op == "login" and key:
                    response.set_cookie("__Host-hc", key, secure=True, httponly=True, samesite="strict",
                                        max_age=31536000 if body.get("remember") is True else None)
                elif op == "logout":
                    response.delete_cookie("__Host-hc", secure=True, httponly=True, samesite="strict")
                return response

        if home:
            @routes.post(household.SETTINGS, tags=["household"])
            def settings(request: Request, body: dict):
                return home.settings(body, request.state.account if accounts else None)

        paired_media.register(routes, app, upstream, internal)
    app.include_router(routes)
    return app
