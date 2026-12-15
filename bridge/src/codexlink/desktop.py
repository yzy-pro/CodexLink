"""Ubuntu desktop adapter. Never create, migrate or write Codex databases."""

import json
import os
import re
import sqlite3
import subprocess
import tomllib
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import UUID

BUNDLED = Path("/usr/lib/chatgpt/resources/codex")
SCHEMA = {
    "state_5": {"threads": "id title cwd updated_at archived model_provider cli_version"},
    "thread_history_1": {
        "thread_turns": "thread_id turn_id rollout_ordinal status",
        "thread_items": "thread_id turn_id item_id rollout_ordinal item_type item_json",
    },
    "queue_1": {"queued_items": "thread_id id"},
}


class Unavailable(Exception):
    """Unsupported layout, missing data source or temporarily unavailable desktop."""


class NotFound(Exception):
    pass


class Blocked(Exception):
    pass


def version(command):
    try:
        r = subprocess.run(command, capture_output=True, timeout=4, text=True, check=True)
        return r.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None


def runtime_info():
    return {
        "desktop": version(["dpkg-query", "-W", "-f=${Version}", "chatgpt"]),
        "bundled": version([BUNDLED, "--version"]),
        "queue_supported": version([BUNDLED, "queue", "--help"]) is not None,
    }


def server_running():
    for exe in Path("/proc").glob("[0-9]*/exe"):
        try:
            if (
                exe.lstat().st_uid == os.getuid()
                and exe.readlink() == BUNDLED
                and b"app-server" in exe.with_name("cmdline").read_bytes().split(b"\0")
            ):
                return True
        except OSError:
            continue
    return False


def visible(item_type, raw):
    item = json.loads(raw)
    if not isinstance(item, dict) or item.get("type") != item_type:
        return None
    if item_type == "agentMessage" and item.get("phase") in (None, "commentary", "final_answer"):
        value = item.get("text")
        if isinstance(value, str) and value:
            return "assistant", value
    if item_type == "userMessage" and isinstance(item.get("content"), list):
        parts = [
            c["text"]
            for c in item["content"]
            if isinstance(c, dict) and c.get("type") == "text" and isinstance(c.get("text"), str)
        ]
        if any(parts):
            return "user", "\n".join(parts)
    return None


class Desktop:
    def __init__(self, home: Path, allowed, *, writable=(), idle=False, running=server_running):
        self.home = home.resolve()
        self.allowed = frozenset(str(UUID(str(x))) for x in allowed)
        self.writable = frozenset(str(UUID(str(x))) for x in writable)
        if not self.writable <= self.allowed:
            raise ValueError("write access requires read access")
        self.idle = idle
        self.running = running

    @contextmanager
    def db(self, name):
        stem = name.rsplit("_", 1)[0]
        path = self.home / (name + ".sqlite")
        matches = {
            p for p in self.home.glob(stem + "_*.sqlite") if p.stem[len(stem) + 1 :].isdigit()
        }
        if matches != {path} or path.is_symlink():
            raise Unavailable(name)
        try:
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)) as conn:
                conn.execute("PRAGMA query_only=ON")
                conn.execute("PRAGMA trusted_schema=OFF")
                conn.execute("BEGIN")
                for table, fields in SCHEMA[name].items():
                    columns = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
                    if not columns.issuperset(fields.split()):
                        raise Unavailable(name)
                yield conn
        except (sqlite3.Error, ValueError, OSError) as exc:
            raise Unavailable(name) from exc

    def thread(self, tid):
        if tid not in self.allowed:
            raise NotFound
        with self.db("state_5") as db:
            row = db.execute(
                """SELECT title,cwd,updated_at,model_provider,cli_version
                FROM threads WHERE id=? AND archived=0""",
                (tid,),
            ).fetchone()
        if not row:
            raise NotFound
        try:
            provider = tomllib.loads((self.home / "config.toml").read_text()).get(
                "model_provider", "openai"
            )
        except (OSError, ValueError):
            provider = None
        return {
            "id": tid,
            "title": row[0],
            "project": Path(row[1]).name,
            "updated_at": row[2],
            "provider_match": bool(provider and provider == row[3]),
            "version": row[4],
        }

    def snapshot(self, tid, before=None, limit=50):
        thread = self.thread(tid)
        messages = []
        with self.db("thread_history_1") as db:
            turn = db.execute(
                """SELECT turn_id,status FROM thread_turns WHERE thread_id=?
                ORDER BY rollout_ordinal DESC LIMIT 1""",
                (tid,),
            ).fetchone()
            rows = db.execute(
                """SELECT item_id,turn_id,rollout_ordinal,item_type,item_json
                FROM thread_items WHERE thread_id=? AND rollout_ordinal < ?
                AND item_type IN ('userMessage','agentMessage')
                ORDER BY rollout_ordinal DESC""",
                (tid, before if before is not None else 2**63 - 1),
            )
            for iid, turn_id, ordinal, kind, raw in rows:
                content = visible(kind, raw)
                if content:
                    messages.append(
                        {
                            "id": iid,
                            "turn_id": turn_id,
                            "ordinal": ordinal,
                            "role": content[0],
                            "text": content[1],
                        }
                    )
                if len(messages) > limit:
                    break
        with self.db("queue_1") as db:
            pending = db.execute(
                "SELECT count(*) FROM queued_items WHERE thread_id=?", (tid,)
            ).fetchone()[0]
        return {
            "thread": thread,
            "status": turn[1] if turn else "unknown",
            "turn_id": turn[0] if turn else None,
            "pending": pending,
            "messages": messages[:limit][::-1],
            "before": messages[limit - 1]["ordinal"] if len(messages) > limit else None,
        }

    def preflight(self, tid):
        if tid not in self.writable:
            raise Blocked
        snap = self.snapshot(tid, limit=1)
        allowed_status = {"inProgress", "completed"} if self.idle else {"inProgress"}
        if (
            not snap["thread"]["provider_match"]
            or snap["status"] not in allowed_status
            or not self.running()
            or not BUNDLED.is_file()
        ):
            raise Blocked

    def enqueue(self, tid, text):
        if not text.strip() or "\0" in text or len(text) > 8192:
            raise Blocked
        self.preflight(tid)
        try:
            result = subprocess.run(
                [BUNDLED, "queue", "--thread", tid, "--message=" + text],
                env={**os.environ, "CODEX_HOME": str(self.home)},
                cwd=self.home,
                check=False,
                capture_output=True,
                timeout=10,
                stdin=subprocess.DEVNULL,
                text=True,
            )
            match = re.fullmatch(
                r"Queued message ([0-9a-f-]+) for thread " + re.escape(tid) + r"\.",
                result.stdout.strip(),
            )
            if result.returncode == 0 and match:
                return str(UUID(match[1]))
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
        return None  # Ambiguous. Never retry automatically.
