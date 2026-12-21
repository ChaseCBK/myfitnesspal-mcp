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

    def __init__(self, app, token: str, allowed_hosts: list[str] = ()):
        self.app = app
        self.expected = f"Bearer {token}".encode()
        self.allowed_hosts = {host.lower().encode() for host in allowed_hosts}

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
        if self.allowed_hosts and not self._host_allowed(scope):
            await _respond(
                send,
                421,
                json.dumps({"error": "invalid host"}).encode(),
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

    def _host_allowed(self, scope) -> bool:
        return dict(scope["headers"]).get(b"host", b"").lower() in self.allowed_hosts

    def _authorized(self, scope) -> bool:
        supplied = dict(scope["headers"]).get(b"authorization", b"")
        return hmac.compare_digest(supplied, self.expected)


def build_http_app(
    server, *, host: str, token: str | None, allowed_hosts: list[str]
) -> Any:
    if token:
        # The guard checks Host itself because mcp 2.3 (what Python 3.10
        # resolves) can't switch off the SDK's Origin check, which would
        # refuse any Claude surface sending an Origin we didn't list. The
        # bearer token is what stops browser-driven requests.
        security = None
        if allowed_hosts:
            security = TransportSecuritySettings(enable_dns_rebinding_protection=False)
        app = server.streamable_http_app(host=host, transport_security=security)
        return BearerTokenGuard(app, token, allowed_hosts=allowed_hosts)
    security = None
    if allowed_hosts:
        security = TransportSecuritySettings(
            enable_dns_rebinding_protection=True, allowed_hosts=allowed_hosts
        )
    return server.streamable_http_app(host=host, transport_security=security)
