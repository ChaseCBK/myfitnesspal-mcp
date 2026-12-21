import pytest
import uvicorn

from myfitnesspal_mcp import cli, http_app, seed, server


@pytest.fixture
def served(monkeypatch):
    calls = {"uvicorn": [], "seeded": 0}

    def fake_run(app, **kwargs):
        calls["uvicorn"].append((app, kwargs))

    def fake_seed():
        calls["seeded"] += 1
        return False

    monkeypatch.setattr(uvicorn, "run", fake_run)
    monkeypatch.setattr(seed, "seed_from_env", fake_seed)
    monkeypatch.setattr(
        server.mcp, "streamable_http_app", lambda **kwargs: "sdk-app", raising=False
    )
    monkeypatch.delenv("MCP_HEADER_TOKEN", raising=False)
    monkeypatch.delenv("MFP_ALLOWED_HOSTS", raising=False)
    return calls


def test_refuses_public_bind_without_token(served):
    with pytest.raises(SystemExit) as exc:
        cli.serve_http("0.0.0.0", 8080)
    assert "MCP_HEADER_TOKEN" in str(exc.value)
    assert served["uvicorn"] == []
    assert served["seeded"] == 0


def test_loopback_without_token_serves_unguarded(served):
    cli.serve_http("127.0.0.1", 8484)
    app, kwargs = served["uvicorn"][0]
    assert app == "sdk-app"
    assert kwargs["host"] == "127.0.0.1"
    assert kwargs["port"] == 8484
    assert served["seeded"] == 1


def test_public_bind_with_token_serves_guarded(served, monkeypatch):
    monkeypatch.setenv("MCP_HEADER_TOKEN", "t")
    cli.serve_http("0.0.0.0", 8080)
    app, kwargs = served["uvicorn"][0]
    assert isinstance(app, http_app.BearerTokenGuard)
    assert kwargs["host"] == "0.0.0.0"


def test_seed_exception_still_serves(served, monkeypatch, caplog):
    def exploding_seed():
        raise OSError("disk full secret-ish detail")

    monkeypatch.setattr(seed, "seed_from_env", exploding_seed)
    with caplog.at_level("ERROR"):
        cli.serve_http("127.0.0.1", 8484)
    assert len(served["uvicorn"]) == 1
    assert "OSError" in caplog.text
    assert "secret-ish" not in caplog.text
