"""USB by default; optional private TLS uses an approved network and a fresh ticket."""

import argparse
import json
import os
import secrets
import stat
import subprocess
from pathlib import Path
from uuid import UUID

from .desktop import Desktop, runtime_info, server_running


def main():
    cli = argparse.ArgumentParser(prog="codexlink")
    cli.add_argument("command", choices=["doctor", "serve", "init-token", "pair"])
    cli.add_argument("--thread", action="append", type=UUID, default=[])
    cli.add_argument("--send-to", action="append", type=UUID, default=[])
    cli.add_argument("--allow-loaded-idle", action="store_true")
    cli.add_argument("--port", type=int, default=8765)
    network = cli.add_mutually_exclusive_group()
    network.add_argument("--lan", metavar="PRIVATE_IPV4")
    network.add_argument("--tailnet", action="store_true", help="Tailscale read-only IPv4 preview")
    args = cli.parse_args()
    if (args.command == "pair") != (args.lan is not None or args.tailnet):
        cli.error("pair requires --lan PRIVATE_IPV4 or --tailnet; other commands reject both")
    if args.tailnet and (args.send_to or args.allow_loaded_idle):
        cli.error("--tailnet is read-only in this preview")
    home = Path(os.getenv("CODEX_HOME", Path.home() / ".codex"))
    desktop = Desktop(home, args.thread, writable=args.send_to, idle=args.allow_loaded_idle)
    if args.command == "doctor":
        print(json.dumps({**runtime_info(), "server_running": server_running()}))
        for tid in desktop.allowed:
            snap = desktop.snapshot(tid)
            print(
                json.dumps(
                    {
                        "status": snap["status"],
                        "pending": snap["pending"],
                        "visible_in_window": len(snap["messages"]),
                        "provider_match": snap["thread"]["provider_match"],
                    }
                )
            )
        return
    os.umask(0o077)
    state = Path.home() / ".local/state/codexlink"
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    if state.is_symlink() or state.stat().st_mode & 0o077 or state.stat().st_uid != os.getuid():
        cli.error("private state directory required (0700)")
    secret = state / "device.token"
    if args.command == "init-token":
        if secret.exists():
            cli.error("device.token exists, refusing to overwrite")
        with secret.open("x") as f:
            f.write(secrets.token_urlsafe(32) + "\n")
        print("Token saved:", secret)
        return
    if not args.thread:
        cli.error("select at least one --thread UUID")
    if args.command == "pair":
        from .delivery import Ledger
        from .pairing import serve_paired

        try:
            serve_paired(
                desktop,
                Ledger(state / "deliveries.sqlite"),
                args.lan,
                args.port,
                tailnet=args.tailnet,
            )
        except (OSError, ValueError, subprocess.SubprocessError):
            if args.tailnet:
                cli.error(
                    "tailnet pairing unavailable: check Tailscale IPv4, tailscale0, "
                    "private terminal, port and OpenSSL"
                )
            cli.error("pairing unavailable: check private IPv4, terminal, port and OpenSSL")
        return
    if not secret.is_file() or secret.is_symlink() or stat.S_IMODE(secret.stat().st_mode) != 0o600:
        cli.error("run init-token first; device.token requires 0600")
    import uvicorn

    from .api import create_app
    from .delivery import Ledger

    app = create_app(desktop, Ledger(state / "deliveries.sqlite"), secret.read_text().strip())
    uvicorn.run(
        app,
        host="127.0.0.1",
        port=args.port,
        access_log=False,
        proxy_headers=False,
        log_level="warning",
    )


if __name__ == "__main__":
    main()
