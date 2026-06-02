"""
Claude Code auth-injecting reverse proxy.

A client machine runs Claude Code with:
    ANTHROPIC_BASE_URL=http://<this-server>:8787
    ANTHROPIC_API_KEY=<PROXY_TOKEN>      # the shared proxy token, NOT the real key

This server validates the proxy token, strips the client's auth, injects the
real Anthropic API key, and transparently forwards every request to
api.anthropic.com (streaming SSE responses straight through).
"""
import os

import httpx
from fastapi import FastAPI, Request, Response
from fastapi.responses import StreamingResponse, JSONResponse

# ---- Configuration (from environment / .env) --------------------------------
UPSTREAM_BASE = os.environ.get("ANTHROPIC_BASE_URL", "https://api.anthropic.com").rstrip("/")
REAL_API_KEY = os.environ.get("ANTHROPIC_API_KEY")
# Shared secret clients must present (as their ANTHROPIC_API_KEY). Empty = no check.
PROXY_TOKEN = os.environ.get("PROXY_TOKEN", "")

if not REAL_API_KEY:
    raise SystemExit("ANTHROPIC_API_KEY (the real sk-ant-... key) must be set.")

# Headers we never forward upstream (client auth + hop-by-hop / managed-by-httpx).
_DROP_REQUEST_HEADERS = {
    "host", "x-api-key", "authorization", "content-length",
    "connection", "keep-alive", "proxy-authorization", "te",
    "trailer", "transfer-encoding", "upgrade", "accept-encoding",
}
# Headers we never copy back to the client (hop-by-hop / re-set by server).
_DROP_RESPONSE_HEADERS = {
    "content-length", "content-encoding", "transfer-encoding",
    "connection", "keep-alive", "trailer", "upgrade",
}

app = FastAPI(title="cc-proxy")

# One shared client for connection pooling. No timeout: Claude responses stream
# for a long time and we don't want to kill them.
_client = httpx.AsyncClient(timeout=None)


@app.on_event("shutdown")
async def _shutdown() -> None:
    await _client.aclose()


@app.get("/healthz")
async def healthz() -> dict:
    return {"ok": True}


@app.api_route("/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
async def proxy(path: str, request: Request) -> Response:
    # --- authenticate the client against the proxy token -------------------
    if PROXY_TOKEN:
        presented = request.headers.get("x-api-key") or ""
        auth = request.headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            presented = auth[7:].strip()
        if presented != PROXY_TOKEN:
            return JSONResponse(
                {"type": "error",
                 "error": {"type": "authentication_error",
                           "message": "Invalid proxy token."}},
                status_code=401,
            )

    # --- build the upstream request ----------------------------------------
    url = f"{UPSTREAM_BASE}/{path}"
    headers = {k: v for k, v in request.headers.items()
               if k.lower() not in _DROP_REQUEST_HEADERS}
    headers["x-api-key"] = REAL_API_KEY            # inject the real credential
    headers.pop("X-Api-Key", None)
    # Ask upstream for uncompressed bytes so we can stream them straight through
    # without having to decode/re-encode (httpx would otherwise request gzip/br).
    headers["accept-encoding"] = "identity"

    body = await request.body()

    upstream_req = _client.build_request(
        request.method, url,
        headers=headers,
        params=request.query_params,
        content=body,
    )
    upstream_resp = await _client.send(upstream_req, stream=True)

    resp_headers = {k: v for k, v in upstream_resp.headers.items()
                    if k.lower() not in _DROP_RESPONSE_HEADERS}

    async def relay():
        try:
            async for chunk in upstream_resp.aiter_raw():
                yield chunk
        finally:
            await upstream_resp.aclose()

    return StreamingResponse(
        relay(),
        status_code=upstream_resp.status_code,
        headers=resp_headers,
        media_type=upstream_resp.headers.get("content-type"),
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        app,
        host=os.environ.get("HOST", "0.0.0.0"),
        port=int(os.environ.get("PORT", "8787")),
    )
