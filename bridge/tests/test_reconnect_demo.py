"""The Android demo must distinguish a duplicate POST from a duplicate enqueue."""

from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from codexlink.api import create_app
from codexlink.delivery import Ledger


@pytest.fixture
def demo(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "tools"))
    import android_demo as fixture

    monkeypatch.setattr("codexlink.api.runtime_info", dict)
    monkeypatch.setattr(fixture, "sleep", lambda _: None)
    desktop = fixture.Demo()
    app = create_app(desktop, Ledger(tmp_path / "demo.sqlite"), "X" * 42)
    check = fixture.ReconnectCheck(app, desktop)
    check.tid = fixture.NORMAL
    with TestClient(check, headers={"Authorization": "Bearer " + "X" * 42}) as client:
        yield check, client, f"/api/v1/threads/{check.tid}"


def test_duplicate_attempt_fails_even_if_ledger_returns_same_receipt(demo):
    check, client, base = demo
    post = {"client_id": str(uuid4()), "text": "synthetic"}
    with client.websocket_connect(base + "/events") as ws:
        assert ws.receive_json()["type"] == "thread.snapshot"
        first = client.post(base + "/messages", json=post)
        assert first.status_code == 202 and check.valid()
    check.restart = True
    assert client.get("/api/v1/threads").status_code == 200
    with client.websocket_connect(base + "/events") as ws:
        assert ws.receive_json()["type"] == "thread.snapshot"
        assert check.recovered and check.valid()
        second = client.post(base + "/messages", json=post)
        assert second.json() == first.json()
        assert check.desktop.count[check.tid] == 1
        assert check.failed and not check.valid()


def test_recovery_requires_refresh_then_new_snapshot(demo):
    check, client, base = demo
    check.restart = True
    with client.websocket_connect(base + "/events") as ws:
        ws.receive_json()
        assert not check.recovered
        client.get("/api/v1/threads")
        assert not check.recovered
    with client.websocket_connect(base + "/events") as ws:
        ws.receive_json()
        assert check.recovered
    # Disconnect during the quiet period cannot count as a pass.
    assert check.failed


def test_post_without_initial_stream_cannot_pass(demo):
    check, client, base = demo
    post = {"client_id": str(uuid4()), "text": "synthetic"}
    assert client.post(base + "/messages", json=post).status_code == 202
    assert check.failed and not check.valid()
