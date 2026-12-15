"""Offline Android fixture: synthetic sessions only, no desktop access or model calls."""

from pathlib import Path
from tempfile import TemporaryDirectory
from time import sleep
from unittest.mock import patch
from uuid import UUID, uuid4

import uvicorn
from fastapi.responses import Response

from codexlink.api import create_app
from codexlink.delivery import Ledger
from codexlink.desktop import Blocked, NotFound

NORMAL, LOST, BLOCKED, READ_ONLY = (str(UUID(int=n)) for n in range(1, 5))


class Demo:
    def __init__(self):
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
        return {
            "thread": thread,
            "status": "completed",
            "pending": 0,
            "turn_id": "demo",
            "messages": [line],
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
    with TemporaryDirectory() as tmp, patch("codexlink.api.runtime_info", return_value={}):
        app = create_app(Demo(), Ledger(Path(tmp) / "demo.sqlite"), "X" * 42, idle=0.4)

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
