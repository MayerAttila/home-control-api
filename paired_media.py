"""Private laptop routes. Only registered for the mTLS paired-media deployment."""
import httpx
from fastapi import Request
from fastapi.responses import JSONResponse, Response
import models as m


def allowed(method, path):
    if path.startswith("/api/v1/media/seerr/"):
        return method in {"GET", "POST", "PUT", "DELETE", "PATCH"}
    if method == "GET":
        return path in {"/health/live", "/health/ready", "/api/v1/monitor/status",
                        "/api/v1/media/targets", "/api/v1/media/transfers", "/api/v1/media/downloads"}
    return method == "POST" and path in {
        "/api/v1/media/downloads", "/api/v1/media/releases/search", "/api/v1/media/control",
        "/api/v1/media/transfers/control", "/api/v1/media/uploads/movies", "/api/v1/media/uploads/series",
        "/api/v1/media/import", "/api/v1/media/acquisition/status", "/api/v1/media/acquisition/request"}


def register(routes, app, upstream, internal):
    @routes.post("/api/v1/media/acquisition/{action}", tags=["media"])
    async def acquisition(action: m.AcquisitionAction, body: m.Acquisition):
        return await upstream("/media/acquisition/"+action, m.AcquisitionResult, body, timeout=60)

    @routes.post("/api/v1/media/import", tags=["media"])
    async def library_upload(body: m.LibraryPart, request: Request):
        if hasattr(request.state, "account"):
            import os
            if body.owner != request.state.account["profile"]:
                return JSONResponse({"error":"Hibás profil."}, 403)
            body.owner = os.environ["HC_IMPORT_OWNER"]
        try:
            timeout = 1800 if body.op == "finish" else 60
            response = await app.state.client.post("http://127.0.0.1:8792/media/import",
                headers={"Authorization":"Bearer "+internal}, json=body.model_dump(exclude_none=True), timeout=timeout)
            if response.status_code in (200, 409, 403):
                return JSONResponse(response.json(), status_code=response.status_code)
        except (ValueError, httpx.HTTPError):
            pass
        return JSONResponse({"error":"A Jetson importálója nem érhető el."}, 503)

    # Seerr's own browser session is required. Never forward the gateway bearer,
    # client certificates, Seerr automation key or cookies from another request.
    @routes.api_route("/api/v1/media/seerr/{path:path}", methods=["GET","POST","PUT","PATCH","DELETE"],
                      include_in_schema=False)
    async def seerr(request: Request, path: str):
        headers = {k:v for k,v in request.headers.items()
                   if k in ("content-type", "accept", "cookie", "accept-language", "x-csrf-token")}
        url = httpx.URL("http://127.0.0.1:5055/").copy_with(path="/"+path, query=request.scope["query_string"])
        try:
            async with httpx.AsyncClient(trust_env=False, timeout=45) as client:
                result = await client.request(request.method, url, headers=headers, content=await request.body())
            forwarded = {k:v for k,v in result.headers.items() if k in ("content-type","location","content-security-policy")}
            response = Response(result.content, result.status_code, headers=forwarded)
            for cookie in result.headers.get_list("set-cookie"):
                response.headers.append("set-cookie", cookie)
            return response
        except httpx.HTTPError:
            return Response(status_code=502)
