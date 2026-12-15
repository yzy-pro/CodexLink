"""Opt-in private IPv4 listener. One short-lived QR ticket, one in-memory session."""

import hashlib
import ipaddress
import secrets
import socket
import ssl
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

import qrcode
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .api import create_app

PRIVATE = tuple(
    ipaddress.ip_network((n, bits))
    for n, bits in (
        (0x0A000000, 8),
        (0xAC100000, 12),
        (0xC0A80000, 16),
    )
)


def private_host(value: str) -> str:
    address = ipaddress.IPv4Address(value)
    if not any(address in block for block in PRIVATE):
        raise ValueError("requires an RFC1918 IPv4 address")
    return str(address)


def certificate(directory, host):
    """Return the temporary cert, private key and SHA-256 fingerprint of the DER leaf."""
    cert, key = directory / "server.crt", directory / "server.key"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "ec",
            "-pkeyopt",
            "ec_paramgen_curve:P-256",
            "-nodes",
            "-days",
            "1",
            "-sha256",
            "-subj",
            "/CN=CodexLink",
            "-addext",
            f"subjectAltName=IP:{private_host(host)}",
            "-addext",
            "basicConstraints=critical,CA:FALSE",
            "-addext",
            "extendedKeyUsage=serverAuth",
            "-keyout",
            str(key),
            "-out",
            str(cert),
        ],
        check=True,
        capture_output=True,
        timeout=15,
    )
    der = ssl.PEM_cert_to_DER_cert(cert.read_text())
    return cert, key, hashlib.sha256(der).hexdigest()


def paired_app(desktop, ledger, *, clock=time.monotonic):
    ticket = secrets.token_urlsafe(32)
    session = secrets.token_urlsafe(32)
    expires = clock() + 120
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.post("/api/v1/pair")
    async def exchange(request: Request):
        nonlocal ticket
        headers = {"Cache-Control": "no-store"}
        # One event loop, no await between checking and consuming the ticket.
        supplied = request.headers.get("authorization", "").encode()
        if (
            request.url.scheme != "https"
            or not ticket
            or clock() >= expires
            or not secrets.compare_digest(supplied, ("Bearer " + ticket).encode())
        ):
            return JSONResponse({"detail": "invalid_ticket"}, 401, headers=headers)
        ticket = None
        return JSONResponse({"token": session}, headers=headers)

    app.mount("/", create_app(desktop, ledger, session))
    return app, ticket


def serve_paired(desktop, ledger, host, port):
    host = private_host(host)
    if not 1024 <= port <= 65535 or not sys.stdout.isatty():
        raise ValueError("pair requires a private terminal and a non-privileged port")
    with TemporaryDirectory() as tmp, socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((host, port))
        cert, key, fingerprint = certificate(Path(tmp), host)
        app, ticket = paired_app(desktop, ledger)
        config = uvicorn.Config(
            app,
            host=host,
            port=port,
            ssl_certfile=str(cert),
            ssl_keyfile=str(key),
            access_log=False,
            proxy_headers=False,
            log_level="warning",
        )
        qr = qrcode.QRCode(border=4)
        qr.add_data(f"CL1:{host}:{port}:{fingerprint}:{ticket}")
        print("仅用自己的手机扫码 · 120 秒内有效一次 · Ctrl+C 结束会话")
        qr.print_ascii(tty=True)
        uvicorn.Server(config).run(sockets=[sock])
