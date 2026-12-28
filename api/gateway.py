"""Vercel ASGI entrypoint. Local Uvicorn and SQLite are never started here."""
import logging
import os
import re
from urllib.parse import parse_qs
from functools import lru_cache

from starlette.responses import JSONResponse

from server.app import HEADERS, create_app
from server.core import LOG, Settings
from server.turso import database
from server.providers import R2
from server.security import Keys, decode


@lru_cache(maxsize=1)
def runtime():
    env = os.environ
    LOG.setLevel(logging.INFO)
    storage_names = ("R2_ACCOUNT_ID", "R2_BUCKET", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY")
    storage = None
    if any(env.get(k) for k in storage_names):
        storage = R2(*(env[k] for k in storage_names))
    config = Settings(
        database=database(env),
        origin=env["SITE_ORIGIN"],
        keys=Keys(*(decode(env[k], 32) for k in ("MASTER_KEY", "SIGNING_SEED", "FIELD_KEY"))),
        minimum=int(env.get("MIN_BUILD", "1")), username=env["OWNER_USERNAME"],
        admin=env.get("ADMIN_UID", ""),
        max_sessions=int(env.get("MAX_SESSIONS", "1")),
        cooldown=int(env.get("RESET_SECONDS", "86400")),
    )
    return create_app(config, env["OWNER_PASSWORD"], vercel=True, storage=storage)


async def app(scope, receive, send):
    if scope["type"] == "lifespan":
        while True:
            message = await receive()
            if message["type"] == "lifespan.startup":
                await send({"type": "lifespan.startup.complete"})
            elif message["type"] == "lifespan.shutdown":
                await send({"type": "lifespan.shutdown.complete"})
                return
    # Accept both the original path and Vercel's rewritten function path.
    # This only selects an existing route. All authorization stays in the app.
    if scope["type"] == "http" and scope["path"] == "/api/gateway":
        query = parse_qs(scope.get("query_string", b"").decode("latin1"))
        routes = query.get("route", [])
        if len(routes) == 1 and re.fullmatch(r"/(?:api/(?:account|client)/[a-z-]+|manifest|client[.]jar)", routes[0]):
            scope = {**scope, "path": routes[0], "raw_path": routes[0].encode("ascii")}
    try:
        handler = runtime()
    except Exception as exc:
        LOG.error('{"event":"configuration_error","type":"%s","alert":true}', type(exc).__name__)
        handler = JSONResponse({"error": "Account service is not configured."}, status_code=503, headers=HEADERS)
    await handler(scope, receive, send)
