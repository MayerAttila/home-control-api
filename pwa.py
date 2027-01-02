"""LAN and optional single-device HTTPS entry point for the shared frontend and account API."""
import os
from ipaddress import ip_address, ip_network
from pathlib import Path
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from main import create_app

LAN = ip_network("192.168.100.0/24")


def create_pwa():
    host = os.environ["HC_PWA_HOST"]
    directory = Path(os.environ["HC_PWA_DIST"])
    if not (directory / "index.html").is_file():
        raise RuntimeError("Missing PWA build")
    return Gateway(create_app(), host, directory)


class Gateway:
    def __init__(self, app, host, directory):
        if os.getenv("HC_ACCESS") != "paired-media" or os.getenv("HC_ACCOUNTS") != "1" or not os.getenv("HC_HOUSEHOLD_CLIENT"):
            raise RuntimeError("PWA requires household accounts")
        peer = os.getenv("HC_PWA_TAILSCALE_IP")
        self.peer = ip_address(peer) if peer else None
        if self.peer and self.peer not in ip_network("100.64.0.0/10"):
            raise RuntimeError("Expected a single Tailscale IPv4 address")
        self.api = app
        self.host = host
        self.files = StaticFiles(directory=directory, html=True)

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            return await self.api(scope, receive, send)
        if scope["type"] != "http":
            return await send({"type": "websocket.close"})
        request = Request(scope)
        path, method = scope["path"], scope["method"]
        headers = request.headers
        origin = "https://" + self.host
        is_api = path.startswith("/api/v1/")
        video = path.startswith("/api/v1/media/video/") and method == "GET"
        if (scope["scheme"] != "https" or not request.client or (ip_address(request.client.host) not in LAN
                and ip_address(request.client.host) != self.peer)
                or headers.get("host") not in (self.host, self.host + ":443")
                or method not in ("GET", "HEAD", "POST")
                or headers.get("origin", origin) != origin
                or (method == "POST" and (not is_api or headers.get("origin") != origin))
                or (is_api and (headers.get("sec-fetch-site", "same-origin") != "same-origin"
                    or (not video and headers.get("x-home-control") != "web")
                    or path.startswith(("/api/v1/session", "/api/v1/media/seerr", "/api/v1/openapi"))
                    or "authorization" in headers or any(k.startswith("x-hc-") and k != "x-hc-csrf" for k in headers)))):
            return await Response(status_code=403)(scope, receive, send)

        async def secured(message):
            if message["type"] == "http.response.start":
                message["headers"].extend([
                    (b"x-content-type-options", b"nosniff"),
                    (b"x-frame-options", b"DENY"),
                    (b"referrer-policy", b"no-referrer"),
                    (b"content-security-policy", b"frame-ancestors 'none'; base-uri 'none'; form-action 'self'"),
                ])
                if not is_api:
                    message["headers"].append((b"cache-control", b"no-cache"))
            await send(message)

        if is_api:
            scope["hc.pwa"] = True
            return await self.api(scope, receive, secured)
        try:
            await self.files(scope, receive, secured)
        except HTTPException as exc:
            await Response(status_code=exc.status_code)(scope, receive, secured)
