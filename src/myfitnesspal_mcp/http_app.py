import hmac
import json
from typing import Any

from mcp.server.transport_security import TransportSecuritySettings

HEALTH_PATH = "/healthz"
MCP_PATH = "/mcp"


async def _respond(send, status: int, body: bytes, headers: list) -> None:
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})


class BearerTokenGuard:
    """GET /healthz is open for Fly's health check. /mcp needs
    Authorization: Bearer <token>, the header the claude.ai connector sends.
    Every other path is a plain 404: a 401 there would look like an OAuth
    challenge to a client probing /.well-known, and send it down a sign-in
    flow this server doesn't offer."""

    def __init__(self, app, token: str):
        self.app = app
        self.expected = f"Bearer {token}".encode()

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        if scope["method"] == "GET" and scope["path"] == HEALTH_PATH:
            await _respond(send, 200, b"ok", [(b"content-type", b"text/plain")])
            return
        if scope["path"].rstrip("/") != MCP_PATH:
            await _respond(
                send,
                404,
                json.dumps({"error": "not found"}).encode(),
                [(b"content-type", b"application/json")],
            )
            return
        if not self._authorized(scope):
            await _respond(
                send,
                401,
                json.dumps({"error": "unauthorized"}).encode(),
                [
                    (b"content-type", b"application/json"),
                    (b"www-authenticate", b"Bearer"),
                ],
            )
            return
        await self.app(scope, receive, send)

    def _authorized(self, scope) -> bool:
        supplied = dict(scope["headers"]).get(b"authorization", b"")
        return hmac.compare_digest(supplied, self.expected)


def build_http_app(
    server, *, host: str, token: str | None, allowed_hosts: list[str]
) -> Any:
    security = None
    if allowed_hosts:
        # The bearer token already stops browser-driven requests, so an
        # Origin allowlist could only lock out a Claude surface whose Origin
        # we didn't guess.
        security = TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=allowed_hosts,
            validate_origin=False,
        )
    app = server.streamable_http_app(host=host, transport_security=security)
    if token:
        return BearerTokenGuard(app, token)
    return app
