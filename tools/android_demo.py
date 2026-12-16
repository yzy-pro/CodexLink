"""Offline Android fixture: synthetic sessions only, no desktop access or model calls."""

import argparse
import asyncio
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from unittest.mock import patch
from uuid import UUID, uuid4

import uvicorn
from fastapi.responses import Response

from codexlink.api import create_app
from codexlink.delivery import Ledger
from codexlink.desktop import Blocked, NotFound

NORMAL, LOST, BLOCKED, READ_ONLY = (str(UUID(int=n)) for n in range(1, 5))


class Demo:
    def __init__(self, desktop_update=False):
        self.desktop_update = desktop_update
        self.reveal_at = None
        self.allowed = {
            NORMAL: "Queue",
            LOST: "Lost receipt",
            BLOCKED: "Blocked",
            READ_ONLY: "Reader",
        }
        self.writable = {NORMAL, LOST, BLOCKED}

        self.idle = True
        self.count = dict.fromkeys(self.allowed, 0)

    def running(self):
        return True

    def thread(self, tid):
        if tid not in self.allowed:
            raise NotFound
        return {
            "id": tid,
            "title": self.allowed[tid],
            "project": "Sandbox",
            "updated_at": int(tid[-1]),
        }

    def snapshot(self, tid, before=None, limit=50):
        thread = self.thread(tid)
        total = self.count[tid]
        line = {
            "id": "demo",
            "ordinal": 1,
            "role": "assistant",
            "turn_id": "demo",
            "text": f"Mock calls: {total}",
        }
        messages = [line]
        if self.desktop_update and tid == READ_ONLY:
            if self.reveal_at is None and limit > 1:
                self.reveal_at = monotonic() + 6
            if self.reveal_at is not None and monotonic() >= self.reveal_at:
                messages.extend(
                    [
                        {
                            "id": "from-pc",
                            "ordinal": 2,
                            "role": "user",
                            "turn_id": "next",
                            "text": "Desktop input",
                        },
                        {
                            "id": "answer",
                            "ordinal": 3,
                            "role": "assistant",
                            "turn_id": "next",
                            "text": "Desktop reply",
                        },
                    ]
                )
        return {
            "thread": thread,
            "status": "completed",
            "pending": 0,
            "turn_id": "demo",
            "messages": messages[-limit:],
            "before": None,
        }

    def preflight(self, tid):
        if tid not in {NORMAL, LOST}:
            raise Blocked

    def enqueue(self, tid, text):
        self.preflight(tid)
        self.count[tid] += 1
        sleep(0.8)
        return str(uuid4())


# Order matters: a late duplicate from an earlier scenario must fail the whole run.
CASES = {BLOCKED: (403, 0), NORMAL: (202, 1), LOST: (503, 1)}


class ReconnectCheck:
    """Count attempts before ledger deduplication; never inspect headers or message bodies."""

    def __init__(self, app, desktop):
        self.app = app
        self.desktop = desktop
        self.posts = {}
        self.live = set()
        self.refreshed = False
        self.tid = None
        self.failed = False
        self.stop_at = 0.0
        self.recovered = False
        self.restart = False

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        base = f"/api/v1/threads/{self.tid}"
        post = scope.get("method") == "POST" and path != "/api/v1/pair"
        stream = scope["type"] == "websocket" and path == base + "/events"
        if post:
            if path != base + "/messages" or not self.live or self.tid in self.posts:
                self.failed = True
            self.posts[self.tid] = None

        async def observe(message):
            await send(message)
            if message["type"] == "http.response.start":
                if post:
                    self.posts[self.tid] = message["status"]
                    self.stop_at = monotonic() + 1
                elif path == "/api/v1/threads" and message["status"] == 200:
                    self.refreshed = True
            if (
                stream
                and message["type"] == "websocket.send"
                and json.loads(message["text"])["type"] == "thread.snapshot"
            ):
                self.live.add(observe)
                if self.restart and self.refreshed and not self.recovered:
                    self.recovered = True
                    self.stop_at = monotonic() + 18

        try:
            await self.app(scope, receive, observe)
        finally:
            if observe in self.live and self.recovered and monotonic() < self.stop_at:
                self.failed = True
            self.live.discard(observe)

    def valid(self):
        status, count = CASES[self.tid]
        return (
            not self.failed
            and self.posts.get(self.tid) == status
            and self.desktop.count[self.tid] == count
        )

    async def run(self, **options):
        config = uvicorn.Config(self, access_log=False, log_level="warning", **options)
        for self.tid in CASES:
            name = self.desktop.allowed[self.tid]
            self.recovered = False
            print(f"{name}: send once, then hands off", flush=True)
            for self.restart in (False, True):
                self.refreshed = False
                self.stop_at = monotonic() + (45 if self.restart else 120)
                server = uvicorn.Server(config)
                task = asyncio.create_task(server.serve())
                try:
                    while not task.done() and not self.failed and monotonic() < self.stop_at:
                        await asyncio.sleep(0.1)
                    ok = self.valid() and bool(self.live) and not task.done()
                finally:
                    server.should_exit = True
                    await task
                if not ok or not self.valid() or (self.restart and not self.recovered):
                    raise SystemExit(f"{name}: FAIL (timeout, disconnect or unexpected delivery)")
                if not self.restart:
                    print(f"{name}: offline 4s", flush=True)
                    await asyncio.sleep(4)
                else:
                    print(
                        f"{name}: PASS status={self.posts[self.tid]} posts=1 "
                        f"calls={self.desktop.count[self.tid]} quiet=18s",
                        flush=True,
                    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--desktop-update", action="store_true")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--lan", metavar="PRIVATE_IPV4")
    mode.add_argument("--tailnet", action="store_true", help="Tailscale read-only demo")
    mode.add_argument(
        "--check-reconnect",
        action="store_true",
        help="loopback only: verify no resend after reconnect",
    )
    args = parser.parse_args()
    with TemporaryDirectory() as tmp, patch("codexlink.api.runtime_info", return_value={}):
        desktop = Demo(args.desktop_update)
        ledger = Ledger(Path(tmp) / "demo.sqlite")
        if args.lan or args.tailnet:
            from codexlink.pairing import serve_paired

            desktop.allowed.pop(LOST)
            desktop.writable.remove(LOST)
            if args.tailnet:
                desktop.allowed = {READ_ONLY: desktop.allowed[READ_ONLY]}
                desktop.writable.clear()
            try:
                serve_paired(desktop, ledger, args.lan, 18765, tailnet=args.tailnet)
            except (OSError, ValueError, subprocess.SubprocessError):
                parser.error("cannot start private pairing; check network, terminal and port")
            return
        app = create_app(desktop, ledger, "X" * 42, idle=0.4)

        @app.middleware("http")
        async def simulate_loss(request, call_next):
            response = await call_next(request)
            if (
                request.method == "POST"
                and request.url.path == f"/api/v1/threads/{LOST}/messages"
                and response.status_code == 202
            ):
                # The real ledger committed, but the client cannot tell from this response.
                return Response(status_code=503)
            return response

        if args.check_reconnect:
            asyncio.run(ReconnectCheck(app, desktop).run(host="127.0.0.1", port=18765))
            return
        uvicorn.run(app, host="127.0.0.1", port=18765, access_log=False, log_level="warning")


if __name__ == "__main__":
    main()
