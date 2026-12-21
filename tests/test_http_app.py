import asyncio

import pytest

from myfitnesspal_mcp import config, http_app

TOKEN = "s3cret"


async def inner_app(scope, receive, send):
    if scope["type"] != "http":
        inner_app.seen.append(scope["type"])
        return
    await send(
        {"type": "http.response.start", "status": 200, "headers": [(b"x", b"y")]}
    )
    await send({"type": "http.response.body", "body": b"inner"})


inner_app.seen = []


def call(app, method, path, headers=()):
    scope = {
        "type": "http",
        "method": method,
        "path": path,
        "headers": [(k.lower().encode(), v.encode()) for k, v in headers],
    }
    messages = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        messages.append(message)

    asyncio.run(app(scope, receive, send))
    start = next(m for m in messages if m["type"] == "http.response.start")
    body = b"".join(
        m.get("body", b"") for m in messages if m["type"] == "http.response.body"
    )
    response_headers = {k.decode(): v.decode() for k, v in start["headers"]}
    return start["status"], response_headers, body


def guarded():
    return http_app.BearerTokenGuard(inner_app, TOKEN)


def test_healthz_open_without_token():
    status, _, body = call(guarded(), "GET", "/healthz")
    assert status == 200
    assert body == b"ok"


def test_valid_bearer_reaches_inner_app():
    status, _, body = call(
        guarded(), "POST", "/mcp", [("Authorization", f"Bearer {TOKEN}")]
    )
    assert status == 200
    assert body == b"inner"


@pytest.mark.parametrize(
    "header",
    [
        None,
        "Bearer wrong",
        f"bearer {TOKEN}",
        "Bearer",
        f"Bearer  {TOKEN}",
        f"Basic {TOKEN}",
        f"Bearer {TOKEN}x",
    ],
)
def test_rejects_missing_wrong_and_malformed(header):
    headers = [] if header is None else [("Authorization", header)]
    status, response_headers, body = call(guarded(), "POST", "/mcp", headers)
    assert status == 401
    assert response_headers["www-authenticate"] == "Bearer"
    assert TOKEN.encode() not in body


def test_mcp_with_trailing_slash_needs_token():
    status, _, _ = call(guarded(), "POST", "/mcp/")
    assert status == 401


@pytest.mark.parametrize(
    ("method", "path", "headers"),
    [
        ("POST", "/healthz", []),
        ("GET", "/", []),
        ("GET", "/.well-known/oauth-protected-resource", []),
        ("GET", "/.well-known/oauth-authorization-server", []),
        ("GET", "/", [("Authorization", f"Bearer {TOKEN}")]),
    ],
)
def test_other_paths_are_not_found_without_an_auth_challenge(method, path, headers):
    status, response_headers, body = call(guarded(), method, path, headers)
    assert status == 404
    assert "www-authenticate" not in response_headers
    assert body != b"inner"


def test_lifespan_passes_through():
    inner_app.seen.clear()

    async def receive():
        return {}

    async def send(message):
        pass

    asyncio.run(guarded()({"type": "lifespan"}, receive, send))
    assert inner_app.seen == ["lifespan"]


class FakeServer:
    def __init__(self):
        self.kwargs = None

    def streamable_http_app(self, **kwargs):
        self.kwargs = kwargs
        return inner_app


FLY_HOST = "myfitnesspal-mcp.fly.dev"
AUTH = ("Authorization", f"Bearer {TOKEN}")


def host_guarded():
    return http_app.BearerTokenGuard(inner_app, TOKEN, allowed_hosts=[FLY_HOST])


def test_guard_rejects_unlisted_host():
    status, _, body = call(
        host_guarded(), "POST", "/mcp", [AUTH, ("Host", "evil.example")]
    )
    assert status == 421
    assert body != b"inner"


def test_guard_accepts_listed_host_with_any_origin():
    headers = [
        AUTH,
        ("Host", "MyFitnessPal-MCP.fly.dev"),
        ("Origin", "https://claude.com"),
    ]
    status, _, body = call(host_guarded(), "POST", "/mcp", headers)
    assert status == 200
    assert body == b"inner"


def test_healthz_open_for_any_host():
    status, _, body = call(host_guarded(), "GET", "/healthz", [("Host", "10.0.0.7")])
    assert status == 200
    assert body == b"ok"


def test_build_http_app_checks_hosts_in_the_guard_not_the_sdk():
    server = FakeServer()
    app = http_app.build_http_app(
        server, host="0.0.0.0", token=TOKEN, allowed_hosts=[FLY_HOST]
    )
    assert server.kwargs["host"] == "0.0.0.0"
    assert server.kwargs["transport_security"].enable_dns_rebinding_protection is False
    status, _, _ = call(app, "POST", "/mcp", [AUTH, ("Host", "evil.example")])
    assert status == 421


def test_build_http_app_without_token_keeps_sdk_host_check():
    server = FakeServer()
    http_app.build_http_app(
        server, host="127.0.0.1", token=None, allowed_hosts=["localhost:8484"]
    )
    security = server.kwargs["transport_security"]
    assert security.enable_dns_rebinding_protection
    assert security.allowed_hosts == ["localhost:8484"]


def test_build_http_app_without_allowed_hosts_uses_sdk_default():
    server = FakeServer()
    http_app.build_http_app(server, host="127.0.0.1", token=None, allowed_hosts=[])
    assert server.kwargs["transport_security"] is None


def test_build_http_app_wraps_guard_only_with_token():
    with_token = http_app.build_http_app(
        FakeServer(), host="0.0.0.0", token=TOKEN, allowed_hosts=[]
    )
    without = http_app.build_http_app(
        FakeServer(), host="127.0.0.1", token=None, allowed_hosts=[]
    )
    assert isinstance(with_token, http_app.BearerTokenGuard)
    assert without is inner_app


def test_config_allowed_hosts_parsing(monkeypatch):
    monkeypatch.setenv("MFP_ALLOWED_HOSTS", " a.dev, ,b.dev ")
    assert config.allowed_hosts() == ["a.dev", "b.dev"]
    monkeypatch.delenv("MFP_ALLOWED_HOSTS")
    assert config.allowed_hosts() == []


def test_config_header_token(monkeypatch):
    monkeypatch.setenv("MCP_HEADER_TOKEN", TOKEN)
    assert config.header_token() == TOKEN
    monkeypatch.setenv("MCP_HEADER_TOKEN", "")
    assert config.header_token() is None
