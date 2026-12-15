"""Durable at-most-once dispatch. No chat text or device secrets in the ledger."""

import sqlite3
from contextlib import closing
from hashlib import sha256

from .desktop import Blocked, NotFound, Unavailable


class Conflict(Exception):
    pass


class Ledger:
    def __init__(self, path):
        self.path = path
        path.touch(mode=0o600, exist_ok=True)
        with closing(sqlite3.connect(path)) as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS deliveries (
               client_id TEXT PRIMARY KEY, thread_id TEXT NOT NULL,
               digest TEXT NOT NULL, queue_id TEXT)""")

    def receipt(self, tid, cid):
        with closing(sqlite3.connect(self.path)) as conn:
            row = conn.execute(
                "SELECT queue_id FROM deliveries WHERE client_id=? AND thread_id=?", (cid, tid)
            ).fetchone()
        if row is None:
            raise NotFound
        return {"client_id": cid, "state": "queued" if row[0] else "unknown", "queue_id": row[0]}

    def send(self, desktop, tid, cid, text):
        # Commit first. If the process dies after reservation, remain unknown until manual review.
        digest = sha256(text.encode()).hexdigest()
        with closing(sqlite3.connect(self.path)) as conn:
            with conn:
                claim = conn.execute(
                    "INSERT OR IGNORE INTO deliveries VALUES(?,?,?,NULL)", (cid, tid, digest)
                )
                if not claim.rowcount:
                    prior = conn.execute(
                        "SELECT thread_id,digest FROM deliveries WHERE client_id=?", (cid,)
                    ).fetchone()
                    if prior != (tid, digest):
                        raise Conflict
                    return self.receipt(tid, cid)
                desktop.preflight(tid)
            try:
                queue_id = desktop.enqueue(tid, text)
            except (Blocked, NotFound, Unavailable):
                queue_id = None
            if queue_id:
                with conn:
                    conn.execute(
                        "UPDATE deliveries SET queue_id=? WHERE client_id=?", (queue_id, cid)
                    )
        return self.receipt(tid, cid)
