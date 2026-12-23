"""Optional HTTPS preview credentials. A configured private model fails closed."""
import base64
import binascii
import os
import secrets

from fastapi.responses import JSONResponse


async def protect(request, call_next):
    if request.url.path == "/healthz":
        return await call_next(request)
    user = os.environ.get("ATLAS_PREVIEW_USER", "")
    password = os.environ.get("ATLAS_PREVIEW_PASSWORD", "")
    if user or password or any(os.environ.get(key) for key in ("COORDINATION_BUNDLE","ATLAS_CPU_BUNDLE","ATLAS_CASE_A_BUNDLE","ATLAS_RESEARCH_DATA","ATLAS_SMITED_URL")) or os.environ.get("ATLAS_REQUIRE_MODELS") == "1":
        if not user or not password:
            return JSONResponse({"status": "PREVIEW_AUTH_NOT_CONFIGURED"}, status_code=503)
        auth = request.headers.get("authorization", "").partition(" ")
        try:
            decoded = base64.b64decode(auth[2], validate=True) if auth[0].lower()=="basic" else b""
        except (binascii.Error, ValueError):
            decoded = b""
        expected = f"{user}:{password}".encode()
        if not secrets.compare_digest(decoded, expected):
            return JSONResponse({"status":"AUTHENTICATION_REQUIRED"}, status_code=401,
                                headers={"WWW-Authenticate": 'Basic realm="Electrolyte Atlas", charset="UTF-8"', "Cache-Control":"no-store"})
        response = await call_next(request)
        response.headers["Cache-Control"] = "private, no-store"
        return response
    return await call_next(request)
