"""Offline Android fixture: synthetic sessions only, no desktop access or model calls."""

import argparse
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


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--desktop-update", action="store_true")
    parser.add_argument("--lan", metavar="PRIVATE_IPV4")
    args = parser.parse_args()
    with TemporaryDirectory() as tmp, patch("codexlink.api.runtime_info", return_value={}):
        desktop = Demo(args.desktop_update)
        ledger = Ledger(Path(tmp) / "demo.sqlite")
        if args.lan:
            from codexlink.pairing import serve_paired

            desktop.allowed.pop(LOST)
            desktop.writable.remove(LOST)
            serve_paired(desktop, ledger, args.lan, 18765)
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

        uvicorn.run(app, host="127.0.0.1", port=18765, access_log=False, log_level="warning")


if __name__ == "__main__":
    main()
