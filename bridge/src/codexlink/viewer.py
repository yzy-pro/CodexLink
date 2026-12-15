"""Loopback reference client; use --show-text only on a trusted terminal."""

import argparse
import json
from pathlib import Path
from uuid import UUID

from websockets.exceptions import WebSocketException
from websockets.sync.client import connect


class Window:
    def __init__(self):
        self.revision = None
        self.rows = {}

    def apply(self, event):
        if event["type"] == "thread.snapshot":
            self.rows.clear()
        elif event["type"] == "thread.updated" and self.revision and event["base"] == self.revision:
            for key in event["removed"]:
                self.rows.pop(key, None)
        else:
            raise ValueError("missing update; reconnect for a fresh snapshot")
        self.rows.update((m["id"], m) for m in event["messages"])
        self.revision = event["revision"]


def main():
    cli = argparse.ArgumentParser(prog="codexlink-view")
    cli.add_argument("--port", type=int, default=8765)
    cli.add_argument("--thread", type=UUID, required=True)
    cli.add_argument("--once", action="store_true")
    cli.add_argument("--show-text", action="store_true")
    args = cli.parse_args()
    state = Window()
    url = f"ws://127.0.0.1:{args.port}/api/v1/threads/{args.thread}/events"
    try:
        token = (Path.home() / ".local/state/codexlink/device.token").read_text().strip()
        with connect(
            url,
            additional_headers={"Authorization": "Bearer " + token},
            proxy=None,
            open_timeout=4,
            close_timeout=1,
        ) as ws:
            for raw in ws:
                e = json.loads(raw)
                state.apply(e)
                print(
                    e["type"],
                    "status=" + e["status"],
                    "pending=" + str(e["pending"]),
                    "visible=" + str(len(state.rows)),
                    "changed=" + str(len(e["messages"])),
                    flush=True,
                )
                if args.show_text:
                    for m in e["messages"]:
                        print(m["role"], json.dumps(m["text"], ensure_ascii=False), flush=True)
                if args.once:
                    return
    except KeyboardInterrupt:
        return
    except (WebSocketException, OSError, ValueError) as error:
        cli.exit(
            1, "Client disconnected: " + type(error).__name__ + "; check Bridge and permissions.\n"
        )
