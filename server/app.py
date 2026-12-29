"""One HTTPS origin for the existing preview, account page and client API."""
import ipaddress
import json
import secrets
import time
import logging
import os
import ssl
from pathlib import Path
from urllib.parse import urlsplit

import uvicorn
from starlette.applications import Starlette
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.concurrency import run_in_threadpool
from starlette.responses import FileResponse, HTMLResponse, JSONResponse, Response
from starlette.routing import Route

from . import accounts, licenses
from .core import LOG, ROOT, Denied, Service, Settings, require
from .security import Keys, decode

WEB = {
    "login": accounts.login, "mfa": accounts.mfa, "refresh": accounts.refresh,
    "logout": accounts.logout, "me": accounts.me, "enroll": accounts.enroll,
    "confirm": accounts.confirm, "redeem": licenses.redeem, "pair": licenses.pair,
    "reset": licenses.reset, "issue": licenses.issue, "revoke": licenses.revoke,
    "inventory": licenses.inventory, "reset-device": licenses.reset_device,
    "license-details": licenses.details, "update-license": licenses.update_details,
    "bulk-issue": licenses.bulk_issue, "suspend-license": licenses.suspension, "extend-license": licenses.extend,
}
CLIENT = {"challenge": licenses.challenge, "lease": licenses.lease, "premium": licenses.premium,
          "activation-challenge": licenses.activation_challenge, "activate": licenses.activate}
ASSETS = {"site.js", "effects.css", "mark.svg", "uk.svg", "inter.ttf", "inter.woff2",
          "account.js", "account.css", "og.png", "robots.txt", "sitemap.xml",
          "peaks.webp", "watchtower.webp", "islands.webp", "aurora.webp",
          "404.html", "404.css", "legal.html", "legal-ru.html", "legal.css"}
HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; "
                               "img-src 'self'; font-src 'self'; connect-src 'self'; base-uri 'none'; "
                               "frame-ancestors 'none'; form-action 'self'; object-src 'none'",
    "Strict-Transport-Security": "max-age=31536000",
    "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer", "Cross-Origin-Resource-Policy": "same-origin",
    "Cache-Control": "no-store",
}


def secret(name):
    directory = os.environ.get("CREDENTIALS_DIRECTORY")
    if directory:
        return (Path(directory) / name).read_text().rstrip("\r\n")
    return os.environ[name]


def dispatch(service, ip, cookies, action, data):
    for attempt in range(5):
        try:
            with service.transaction(cookies) as c:
                c.limit("api", ip, 120, 60)
                if action in (accounts.login, accounts.enroll):
                    c.limit("password", ip, 20, 300)
                # All reads enforce expiration independently of garbage collection.
                if not service.remote or secrets.randbelow(64) == 0:
                    c.cleanup()
                result = action(c, data)
                response = result if isinstance(result, Response) else JSONResponse(result)
            return response
        except Exception as exc:
            if not service.postgres or attempt == 4 or not service.config.database.retryable(exc):
                raise
            time.sleep((10 + secrets.randbelow(30)) * 2**attempt / 1000)


def create_app(settings, owner_password, *, vercel=False, **kwargs):
    service = Service(settings, owner_password, **kwargs)
    host = urlsplit(settings.origin).netloc

    async def api(request):
        namespace, name = request.path_params["namespace"], request.path_params["name"]
        web = namespace == "account"
        action = (WEB if web else CLIENT if namespace == "client" else {}).get(name)
        require(action, 404)
        origin = request.headers.getlist("origin")
        require(origin == [settings.origin] if web else not origin)
        if web:
            require(request.headers.get("x-aethra") == "1"
                    and request.headers.get("sec-fetch-site", "same-origin") == "same-origin")
        require(request.headers.get("content-type", "").split(";")[0].strip().lower() == "application/json", 415)
        body = bytearray()
        async for part in request.stream():
            require(len(body)+len(part) <= 32768, 413)
            body.extend(part)
        try:
            data = json.loads(body)
        except (ValueError, RecursionError):
            raise Denied(400, "Invalid JSON")
        require(isinstance(data, dict), 400)
        ip = request.client.host if request.client else "unknown"
        if vercel:
            # Trust these headers only in the Vercel entry point, never on a VPS.
            forwarded = (request.headers.getlist("x-vercel-forwarded-for")
                         or request.headers.getlist("x-forwarded-for"))
            require(len(forwarded) == 1, 400)
            try:
                ip = str(ipaddress.ip_address(forwarded[0].strip()))
            except ValueError:
                raise Denied(400, "Invalid client address")
        return await run_in_threadpool(dispatch, service, ip, request.cookies if web else {}, action, data)

    def page(request):
        name = request.path_params.get("name", "")
        if vercel:
            # The CDN serves only the allowlisted files built into public/.
            # Release downloads are intentionally not exposed by this deployment.
            return Response(status_code=404)
        if name in ("manifest", "client.jar") and service.storage:
            return service.storage.download(name)
        if name in ("", "index.html"):
            html = (ROOT.parent / "index.html").read_text()
            return HTMLResponse(html.replace("__SITE_ORIGIN__", settings.origin.rstrip("/")))
        if name == "account":
            return FileResponse(ROOT / "account.html")
        if name in ("robots.txt", "sitemap.xml"):
            body = (ROOT.parent / name).read_text().replace("__SITE_ORIGIN__", settings.origin.rstrip("/"))
            media = "text/plain" if name == "robots.txt" else "application/xml"
            return Response(body, media_type=media)
        if name in ASSETS:
            folder = ROOT if name.startswith("account.") else ROOT.parent
            media = {"inter.woff2":"font/woff2","inter.ttf":"font/ttf"}.get(name)
            return FileResponse(folder / name, media_type=media)
        if name in ("manifest", "client.jar") and settings.releases:
            path = settings.releases / name
            if path.is_file():
                return FileResponse(path, media_type="application/octet-stream")
        return Response(status_code=404)

    app = Starlette(routes=[Route("/api/{namespace}/{name}", api, methods=["POST"]),
                            Route("/", page), Route("/{name}", page)])
    app.state.service = service

    async def secure(request, call_next):
        try:
            https = request.url.scheme == "https"
            if vercel:
                https = request.headers.getlist("x-forwarded-proto") == ["https"]
            require(https and request.headers.getlist("host") == [host], 400)
            response = await call_next(request)
        except Denied as exc:
            response = JSONResponse({"error": exc.message}, status_code=exc.status)
        except Exception as exc:
            LOG.error('{"event":"server_failure","alert":true,"type":"%s"}', type(exc).__name__)
            response = JSONResponse({"error": "Service unavailable"}, status_code=503)
        response.headers.update(HEADERS)
        return response

    app.add_middleware(BaseHTTPMiddleware, dispatch=secure)
    return app


def main():
    os.umask(0o077)
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    LOG.setLevel(logging.INFO)
    env = os.environ
    settings = Settings(
        Path(env["DB_PATH"]), env["SITE_ORIGIN"],
        Keys(decode(secret("MASTER_KEY"), 32), decode(secret("SIGNING_SEED"), 32), decode(secret("FIELD_KEY"), 32)),
        int(env["MIN_BUILD"]), username=env["OWNER_USERNAME"], admin=env.get("ADMIN_UID", ""),
        max_sessions=int(env.get("MAX_SESSIONS", "1")), cooldown=int(env.get("RESET_SECONDS", "86400")),
        releases=Path(env["RELEASE_DIR"]) if env.get("RELEASE_DIR") else None)
    config = uvicorn.Config(create_app(settings, secret("OWNER_PASSWORD")), host=env.get("BIND", "127.0.0.1"),
                            port=int(env.get("PORT", "8443")), proxy_headers=False, access_log=False,
                            ssl_certfile=env["TLS_CERT"], ssl_keyfile=env["TLS_KEY"],
                            limit_concurrency=64, timeout_keep_alive=5)
    config.load()
    config.ssl.minimum_version = ssl.TLSVersion.TLSv1_3
    uvicorn.Server(config).run()


if __name__ == "__main__":
    main()
