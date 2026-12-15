import json
import sqlite3
import subprocess
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from codexlink import desktop
from codexlink.api import create_app, event
from codexlink.delivery import Ledger
from codexlink.desktop import Blocked, Desktop, Unavailable

TID = str(uuid4())
OTHER = str(uuid4())
TOKEN = "X" * 42
HEADERS = {"Authorization": f"Bearer {TOKEN}"}
BASE = f"/api/v1/threads/{TID}"
HISTORY = BASE + "/messages"
POST = {"client_id": str(uuid4()), "text": "synthetic input"}
QID = str(uuid4())


def sql(home, name, query, *args):
    with closing(sqlite3.connect(home / (name + ".sqlite"))) as c, c:
        c.execute(query, args)


def insert(home, n, kind, tid=TID, **kwargs):
    data = json.dumps(dict(type=kind, **kwargs))
    sql(
        home,
        "thread_history_1",
        "INSERT INTO thread_items VALUES (?,?,?,?,?,?)",
        tid,
        "turn",
        str(n),
        n,
        kind,
        data,
    )


@pytest.fixture
def source(tmp_path, monkeypatch):
    monkeypatch.setattr("codexlink.api.runtime_info", lambda: {"bundled": "test"})
    monkeypatch.setattr(desktop, "BUNDLED", tmp_path / "fake")
    desktop.BUNDLED.touch()
    (tmp_path / "config.toml").write_text('model_provider = "local"')
    sql(
        tmp_path,
        "state_5",
        "CREATE TABLE threads(id,title,cwd,updated_at,archived,model_provider,cli_version)",
    )
    for tid in (TID, OTHER):
        sql(
            tmp_path,
            "state_5",
            "INSERT INTO threads VALUES(?,?,?,?,?,?,?)",
            tid,
            "demo",
            "/private/demo",
            1,
            0,
            "local",
            "test",
        )
    sql(tmp_path, "queue_1", "CREATE TABLE queued_items(thread_id,id)")
    sql(
        tmp_path,
        "thread_history_1",
        "CREATE TABLE thread_turns(thread_id,turn_id,rollout_ordinal,status)",
    )
    sql(
        tmp_path,
        "thread_history_1",
        "INSERT INTO thread_turns VALUES (?,?,?,?)",
        TID,
        "turn",
        1,
        "completed",
    )
    sql(
        tmp_path,
        "thread_history_1",
        "CREATE TABLE thread_items(thread_id,turn_id,item_id,rollout_ordinal,item_type,item_json)",
    )
    insert(
        tmp_path,
        1,
        "userMessage",
        content=[{"type": "text", "text": "你好"}, {"type": "localImage", "path": "PRIVATE"}],
    )
    insert(tmp_path, 2, "commandExecution", text="PRIVATE")
    insert(tmp_path, 3, "reasoning", text="PRIVATE")
    insert(tmp_path, 4, "agentMessage", text="PRIVATE", phase="unknown")
    insert(tmp_path, 5, "agentMessage", text="ok", phase="final_answer")
    insert(tmp_path, 6, "agentMessage", tid=OTHER, text="PRIVATE")
    return Desktop(tmp_path, [TID], writable=[TID], idle=True, running=lambda: True)


@pytest.fixture
def ledger(tmp_path):
    return Ledger(tmp_path / "ledger.sqlite")


@pytest.fixture
def client(source, ledger):
    with TestClient(
        create_app(source, ledger, TOKEN, active=0.02, idle=0.02), headers=HEADERS
    ) as api:
        yield api


def test_read_only_and_fields(source):
    def hashes():
        return [sha256(f.read_bytes()).hexdigest() for f in sorted(source.home.iterdir())]

    before = hashes()
    with source.db("state_5") as db, pytest.raises(sqlite3.OperationalError):
        db.execute("DELETE FROM threads")
    data = source.snapshot(TID)
    assert [m["text"] for m in data["messages"]] == ["你好", "ok"]
    assert "PRIVATE" not in str(data) and "/private" not in str(data)
    assert hashes() == before


def test_scope_and_pages(client):
    assert client.get("/api/v1/projects").json() == ["demo"]
    assert [t["id"] for t in client.get("/api/v1/threads").json()] == [TID]
    assert client.get(f"/api/v1/threads/{OTHER}").status_code == 404
    assert client.post(f"/api/v1/threads/{OTHER}/messages", json=POST).status_code == 404
    first = client.get(HISTORY + "?limit=1")
    assert first.headers["Cache-Control"] == "no-store"
    assert first.json()["before"] == 5
    earlier = client.get(HISTORY + "?before=5").json()
    assert earlier["before"] is None and earlier["messages"][0]["text"] == "你好"
    assert client.get(HISTORY + "?limit=0").status_code == 422


def test_auth(source, ledger):
    with TestClient(create_app(source, ledger, TOKEN)) as client:
        assert client.get("/api/v1/health").status_code == 401
        assert client.post(HISTORY, json=POST).status_code == 401
        with (
            pytest.raises(WebSocketDisconnect),
            client.websocket_connect(BASE + "/events?token=" + TOKEN),
        ):
            pytest.fail("accepted query credential")


def test_missing_or_new_version_fails_closed(client, tmp_path):
    (tmp_path / "state_6.sqlite").touch()
    assert client.get(HISTORY).status_code == 503
    (tmp_path / "state_6.sqlite").unlink()
    (tmp_path / "queue_1.sqlite").unlink()
    assert client.get(HISTORY).status_code == 503
    assert not (tmp_path / "queue_1.sqlite").exists()


def test_archived(client, tmp_path):
    sql(tmp_path, "state_5", "UPDATE threads SET archived=1")
    assert client.get(HISTORY).status_code == 404
    assert client.get("/api/v1/threads").json() == []


def test_readonly_by_default(source, ledger):
    readonly = Desktop(source.home, [TID])
    with TestClient(create_app(readonly, ledger, TOKEN), headers=HEADERS) as c:
        assert c.post(HISTORY, json=POST).status_code == 403
    with pytest.raises(ValueError):
        Desktop(source.home, [TID], writable=[OTHER])


@pytest.mark.parametrize("status", ["waitingForApproval", "interrupted", "unknown", "completed"])
def test_blocked(source, status):
    source.idle = False
    sql(source.home, "thread_history_1", "UPDATE thread_turns SET status=?", status)
    with pytest.raises(Blocked):
        source.preflight(TID)


def test_provider_and_runtime_checks(source):
    source.running = lambda: False
    with pytest.raises(Blocked):
        source.preflight(TID)
    source.running = lambda: True
    (source.home / "config.toml").write_text('model_provider="elsewhere"')
    with pytest.raises(Blocked):
        source.preflight(TID)


def test_queue_argv_no_shell(source, monkeypatch):
    mock = Mock(
        return_value=subprocess.CompletedProcess([], 0, f"Queued message {QID} for thread {TID}.\n")
    )
    monkeypatch.setattr(subprocess, "run", mock)
    txt = "--resume\n中文; $test"
    assert source.enqueue(TID, txt) == QID
    assert mock.call_args.args[0] == [desktop.BUNDLED, "queue", "--thread", TID, "--message=" + txt]
    assert not mock.call_args.kwargs.get("shell")
    mock.return_value.stdout = f"Queued message {QID} for thread {OTHER}."
    assert source.enqueue(TID, txt) is None


def test_duplicate_conflict_and_receipt(client, source):
    source.enqueue = Mock(return_value=QID)
    r = client.post(HISTORY, json=POST)
    assert r.status_code == 202 and r.json()["state"] == "queued"
    assert client.post(HISTORY, json=POST).json() == r.json()
    assert client.post(HISTORY, json={**POST, "text": "changed"}).status_code == 409
    assert client.get(BASE + "/deliveries/" + POST["client_id"]).json() == r.json()
    assert source.enqueue.call_count == 1
    assert POST["text"].encode() not in (source.home / "ledger.sqlite").read_bytes()


def test_concurrent_retry(source, ledger):
    source.enqueue = Mock(return_value=QID)

    def duplicate(_):
        return ledger.send(source, TID, POST["client_id"], POST["text"])

    with ThreadPoolExecutor(6) as workers:
        results = list(workers.map(duplicate, range(12)))
    assert source.enqueue.call_count == 1
    assert all(r["queue_id"] in (None, QID) for r in results)
    assert duplicate(None)["queue_id"] == QID


def test_timeout_restart(source, ledger, monkeypatch):
    mock = Mock(side_effect=subprocess.TimeoutExpired([], 10))
    monkeypatch.setattr(subprocess, "run", mock)
    for db in (ledger, Ledger(ledger.path)):
        assert db.send(source, TID, POST["client_id"], POST["text"])["state"] == "unknown"
    assert mock.call_count == 1


@pytest.mark.parametrize("bad", ["", " ", "\0", "x" * 8193])
def test_input(client, bad):
    r = client.post(HISTORY, json={**POST, "text": bad})
    assert r.status_code == 422 and r.json() == {"detail": "invalid_request"}


def test_stream_and_reconnect(client, tmp_path):
    with client.websocket_connect(BASE + "/events") as ws:
        snap = ws.receive_json()
        assert snap["type"] == "thread.snapshot"
        sql(tmp_path, "queue_1", "INSERT INTO queued_items VALUES (?,?)", TID, QID)
        change = ws.receive_json()
        assert change["pending"] == 1 and change["base"] == snap["revision"]
        assert change["messages"] == [] and change["status"] == "completed"
        insert(tmp_path, 9, "agentMessage", text="new")
        msg = ws.receive_json()
        assert [m["text"] for m in msg["messages"]] == ["new"]
    with client.websocket_connect(BASE + "/events") as ws:
        assert ws.receive_json()["revision"] == client.get(HISTORY).json()["revision"]


def test_replaced_and_evicted():
    a = {"messages": [{"id": "1", "text": "a"}, {"id": "2", "text": "b"}]}
    b = {"messages": [{"id": "2", "text": "bc"}]}
    assert event(a, a) is None
    assert event(a, b)["removed"] == ["1"] and event(a, b)["messages"] == b["messages"]


def test_schema(source):
    sql(source.home, "queue_1", "ALTER TABLE queued_items DROP COLUMN id")
    with pytest.raises(Unavailable):
        source.snapshot(TID)


def test_reference_client_window():
    from codexlink.viewer import Window

    first = {"messages": [{"id": "1", "text": "a"}, {"id": "2", "text": "b"}]}
    second = {"messages": [{"id": "2", "text": "bc"}]}
    view = Window()
    with pytest.raises(ValueError):
        view.apply(event(first, second))
    view.apply(event(None, first))
    view.apply(event(first, second))
    assert list(view.rows.values()) == second["messages"]
    view.apply(event(None, first))
    assert list(view.rows.values()) == first["messages"]


def test_pair_ticket_is_single_use_and_not_an_api_token(source, ledger):
    from codexlink.pairing import paired_app

    app, ticket = paired_app(source, ledger)
    headers = {"Authorization": f"Bearer {ticket}"}
    path = "/api/v1/pair"
    with TestClient(app, base_url="https://testserver") as api:
        assert api.post(path).status_code == 401
        assert api.post(path, headers=HEADERS).status_code == 401
        assert api.get(HISTORY, headers=headers).status_code == 401
        with (
            pytest.raises(WebSocketDisconnect),
            api.websocket_connect(BASE + "/events", headers=headers),
        ):
            pass
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(lambda _: api.post(path, headers=headers), range(2)))
        assert sorted(r.status_code for r in responses) == [200, 401]
        response = next(r for r in responses if r.status_code == 200)
        assert response.headers["cache-control"] == "no-store"
        token = response.json()["token"]
        assert token != ticket and len(token) == 43
        assert api.post(path, headers=headers).status_code == 401
        session = {"Authorization": f"Bearer {token}"}
        assert api.get(HISTORY, headers=session).status_code == 200
        assert api.get(f"/api/v1/threads/{OTHER}", headers=session).status_code == 404
        with api.websocket_connect(BASE + "/events", headers=session) as ws:
            assert ws.receive_json()["type"] == "thread.snapshot"


def test_expired_or_cleartext_pair_fails(source, ledger):
    from codexlink.pairing import paired_app

    now = [0.0]
    app, ticket = paired_app(source, ledger, clock=lambda: now[0])
    headers = {"Authorization": f"Bearer {ticket}"}
    with TestClient(app) as api:
        assert api.post("/api/v1/pair", headers=headers).status_code == 401
    now[0] = 120.0
    with TestClient(app, base_url="https://testserver") as api:
        assert api.post("/api/v1/pair", headers=headers).status_code == 401


def test_private_bind_and_ephemeral_certificate(tmp_path):
    from codexlink.pairing import certificate, private_host

    for addr in ("", "::1", "localhost", "0.0.0.0", "127.0.0.1", "203.0.113.1", "169.254.1.2"):
        with pytest.raises(ValueError):
            private_host(addr)
    for octets in [(10, 0, 0, 1), (172, 31, 0, 1), (192, 168, 0, 1)]:
        host = ".".join(map(str, octets))
        assert private_host(host) == host
    cert, key, digest = certificate(tmp_path, host)
    assert len(digest) == 64 and key.stat().st_mode & 0o077 == 0
    subprocess.run(
        ["openssl", "x509", "-in", str(cert), "-checkip", host, "-noout"],
        check=True,
        capture_output=True,
    )
    assert certificate(tmp_path, host)[2] != digest
