"""Bridge v1: authenticated local HTTP and live snapshots."""

import asyncio
import hashlib
import json
import secrets
import sqlite3
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, FastAPI, Query, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.requests import HTTPConnection

from .delivery import Conflict
from .desktop import Blocked, NotFound, Unavailable, runtime_info


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_id: UUID
    text: str = Field(min_length=1, max_length=8192)

    @field_validator("text")
    @classmethod
    def validate_text(cls, text):
        if not text.strip() or "\0" in text:
            raise ValueError("invalid text")
        return text


def revision(snap):
    return hashlib.sha256(json.dumps(snap, sort_keys=True).encode()).hexdigest()


def event(previous, current):
    """Versioned 50-message window. Replace changed text; never infer token deltas."""
    if current == previous:
        return None
    if previous is None:
        return {"type": "thread.snapshot", "revision": revision(current), **current}
    old = {m["id"]: m for m in previous["messages"]}
    new = {m["id"]: m for m in current["messages"]}
    return {
        **current,
        "type": "thread.updated",
        "base": revision(previous),
        "revision": revision(current),
        "messages": [m for key, m in new.items() if old.get(key) != m],
        "removed": sorted(old.keys() - new.keys()),
    }


def create_app(desktop, ledger, token, *, active=0.5, idle=3.0):
    if len(token) < 32 or not token.isascii() or not token.isprintable() or token.strip() != token:
        raise ValueError("invalid token")

    def valid(conn: HTTPConnection):
        return secrets.compare_digest(
            conn.headers.get("authorization", "").encode(), ("Bearer " + token).encode()
        )

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    router = APIRouter(prefix="/api/v1")
    info = runtime_info()

    @app.middleware("http")
    async def privacy(request, call_next):
        if not valid(request):
            return JSONResponse({"detail": "unauthorized"}, 401)
        if request.method == "POST":
            size = request.headers.get("content-length", "")
            if not size.isdecimal() or len(size) > 6 or int(size) > 100_000:
                return JSONResponse({"detail": "length_required_or_too_large"}, 413)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    def error(code, detail):
        async def handler(request, exc):
            return JSONResponse({"detail": detail}, code)

        return handler

    for exc, code, detail in [
        (NotFound, 404, "not_found"),
        (Blocked, 403, "delivery_blocked"),
        (Conflict, 409, "id_conflict"),
        (Unavailable, 503, "incompatible_or_unavailable"),
        (sqlite3.Error, 503, "ledger_unavailable"),
        (RequestValidationError, 422, "invalid_request"),
    ]:
        app.add_exception_handler(exc, error(code, detail))

    @router.get("/health")
    def health():
        return {"ok": True, "protocol": 1}

    @router.get("/capabilities")
    def capabilities():
        return {
            **info,
            "desktop_running": desktop.running(),
            "sync": "polling",
            "token_stream": False,
            "idle_opt_in": desktop.idle,
            "send_enabled": bool(desktop.writable),
        }

    @router.get("/threads")
    def threads():
        result = []
        for tid in desktop.allowed:
            try:
                s = desktop.snapshot(tid, limit=1)
            except NotFound:
                continue
            result.append(
                {
                    **s["thread"],
                    "status": s["status"],
                    "pending": s["pending"],
                    "write_scope": tid in desktop.writable,
                }
            )
        return sorted(result, key=lambda x: x["updated_at"], reverse=True)

    @router.get("/projects")
    def projects():
        return sorted({t["project"] for t in threads()})

    @router.get("/threads/{thread_id}")
    def thread(thread_id: UUID):
        return desktop.thread(str(thread_id))

    @router.get("/threads/{thread_id}/messages")
    def history(
        thread_id: UUID,
        before: Annotated[int | None, Query(ge=0, le=2**63 - 1)] = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 50,
    ):
        snap = desktop.snapshot(str(thread_id), before, limit)
        return {**snap, "revision": revision(snap)}

    @router.post("/threads/{thread_id}/messages", status_code=202)
    def send(thread_id: UUID, message: Message):
        tid = str(thread_id)
        desktop.thread(tid)
        if tid not in desktop.writable:
            raise Blocked
        return ledger.send(desktop, tid, str(message.client_id), message.text)

    @router.get("/threads/{thread_id}/deliveries/{client_id}")
    def receipt(thread_id: UUID, client_id: UUID):
        tid = str(thread_id)
        desktop.thread(tid)
        return ledger.receipt(tid, str(client_id))

    @app.websocket("/api/v1/threads/{thread_id}/events")
    async def watch(ws: WebSocket, thread_id: str):
        if not valid(ws) or thread_id not in desktop.allowed:
            await ws.close(code=1008)
            return
        await ws.accept()
        last = None
        try:
            while True:
                snap = await asyncio.to_thread(desktop.snapshot, thread_id)
                update = event(last, snap)
                if update:
                    await ws.send_json(update)
                    last = snap
                delay = active if snap["status"] == "inProgress" or snap["pending"] else idle
                try:
                    incoming = await asyncio.wait_for(ws.receive(), timeout=delay)
                except TimeoutError:
                    continue
                if incoming["type"] != "websocket.disconnect":
                    await ws.close(code=1008)
                return
        except NotFound:
            await ws.close(code=1008)
        except Unavailable:
            await ws.close(code=1013)
        except WebSocketDisconnect:
            return

    app.include_router(router)
    return app
