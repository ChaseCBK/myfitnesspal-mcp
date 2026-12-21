import logging
import stat

import pytest

from myfitnesspal_mcp import auth, config, seed


class FakeConnect:
    def __init__(self, result=0, profile_failed=False):
        self.result = result
        self.profile_failed = profile_failed
        self.calls = []

    def __call__(self, cookies):
        self.calls.append(cookies)
        return self.result, self.profile_failed


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("MFP_MCP_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("MFP_COOKIE", raising=False)
    monkeypatch.delenv("MFP_SEED_COOKIE", raising=False)
    return tmp_path


def test_no_seed_env_does_nothing():
    connect = FakeConnect()
    assert seed.seed_from_env(connect=connect) is False
    assert connect.calls == []


def test_seeds_once_and_records_hash(monkeypatch):
    monkeypatch.setenv("MFP_SEED_COOKIE", " tok ")
    connect = FakeConnect()

    assert seed.seed_from_env(connect=connect) is True
    assert connect.calls == [{auth.SESSION_COOKIE: "tok"}]
    marker = config.seed_marker_path()
    assert stat.S_IMODE(marker.stat().st_mode) == 0o600
    assert "tok" not in marker.read_text()

    assert seed.seed_from_env(connect=connect) is False
    assert len(connect.calls) == 1


def test_changed_seed_reseeds(monkeypatch):
    connect = FakeConnect()
    monkeypatch.setenv("MFP_SEED_COOKIE", "tok")
    seed.seed_from_env(connect=connect)
    monkeypatch.setenv("MFP_SEED_COOKIE", "tok2")

    assert seed.seed_from_env(connect=connect) is True
    assert connect.calls[-1] == {auth.SESSION_COOKIE: "tok2"}


def test_rejected_seed_retries_next_boot(monkeypatch, caplog):
    monkeypatch.setenv("MFP_SEED_COOKIE", "tok")
    connect = FakeConnect(result=1)

    with caplog.at_level(logging.ERROR):
        assert seed.seed_from_env(connect=connect) is False
    assert not config.seed_marker_path().exists()
    assert "MFP_SEED_COOKIE" in caplog.text
    assert "tok" not in caplog.text

    seed.seed_from_env(connect=connect)
    assert len(connect.calls) == 2


def test_mfp_cookie_env_wins(monkeypatch, caplog):
    monkeypatch.setenv("MFP_SEED_COOKIE", "tok")
    monkeypatch.setenv("MFP_COOKIE", "other")
    connect = FakeConnect()

    with caplog.at_level(logging.WARNING):
        assert seed.seed_from_env(connect=connect) is False
    assert connect.calls == []
    assert "MFP_COOKIE" in caplog.text


def test_failed_profile_seed_retries_next_boot(monkeypatch, caplog):
    monkeypatch.setenv("MFP_SEED_COOKIE", "tok")
    connect = FakeConnect(profile_failed=True)

    with caplog.at_level(logging.WARNING):
        assert seed.seed_from_env(connect=connect) is False
    assert not config.seed_marker_path().exists()
    assert "auto-refresh" in caplog.text
    assert "tok" not in caplog.text

    seed.seed_from_env(connect=connect)
    assert len(connect.calls) == 2
