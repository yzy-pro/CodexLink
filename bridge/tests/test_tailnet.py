import socket
import ssl
import subprocess
from unittest.mock import Mock, call

import pytest

from codexlink import pairing

HOST = ".".join(map(str, (100, 72, 1, 9)))
PORT = 18765


def test_tailnet_discovers_exactly_one_node_address(monkeypatch):
    probe = Mock(return_value=subprocess.CompletedProcess([], 0, HOST + "\n", ""))
    monkeypatch.setattr(pairing.subprocess, "run", probe)
    assert pairing.local_tailnet_host() == HOST
    probe.assert_called_once_with(
        ["tailscale", "ip", "-4"], check=True, capture_output=True, text=True, timeout=5
    )
    probe.return_value.stdout = f"{HOST}\n{HOST}\n"
    with pytest.raises(ValueError):
        pairing.local_tailnet_host()


@pytest.mark.parametrize(
    "octets",
    [
        (100, 63, 1, 9),
        (100, 128, 1, 9),
        (100, 100, 0, 40),
        (100, 100, 100, 100),
        (100, 115, 92, 1),
        (100, 115, 93, 254),
        (100, 101, 102, 103),
        (10, 1, 1, 2),
        (127, 0, 0, 1),
        (203, 0, 113, 40),
    ],
)
def test_tailnet_rejects_outside_range_or_reserved(octets):
    with pytest.raises(ValueError):
        pairing.tailnet_host(".".join(map(str, octets)))


def test_lan_rejects_tailnet_and_tailnet_rejects_write_before_discovery(monkeypatch):
    with pytest.raises(ValueError):
        pairing.private_host(HOST)
    monkeypatch.setattr(pairing.sys.stdout, "isatty", lambda: True)
    discover = Mock()
    monkeypatch.setattr(pairing, "local_tailnet_host", discover)
    for supplied, writable in [(HOST, set()), (None, {"allowed"})]:
        with pytest.raises(ValueError, match="read-only"):
            pairing.serve_paired(Mock(writable=writable), None, supplied, PORT, tailnet=True)
    discover.assert_not_called()


def test_confirmation_of_interface_binding_or_no_listen():
    sock = Mock()
    pairing.bind_paired(sock, HOST, PORT, tailnet=True)
    assert sock.mock_calls == [
        call.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, b"tailscale0\0"),
        call.bind((HOST, PORT)),
    ]
    for error in (PermissionError, OSError):
        sock.reset_mock()
        sock.setsockopt.side_effect = error
        with pytest.raises(error):
            pairing.bind_paired(sock, HOST, PORT, tailnet=True)
        sock.bind.assert_not_called()


def test_private_interface_binding_supported_on_running_kernel():
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, b"lo\0")
        assert sock.getsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, 16) == b"lo\0"


def test_tailnet_qr_san_and_new_ticket(tmp_path, monkeypatch):
    # Exercise the real QR, TLS config and PEM creation, not a real VPN or network listener.
    monkeypatch.setattr(pairing.sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr(pairing, "local_tailnet_host", lambda: HOST)
    sock = Mock()
    context = Mock()
    context.__enter__ = Mock(return_value=sock)
    context.__exit__ = Mock()
    monkeypatch.setattr(pairing.socket, "socket", lambda: context)
    qr = Mock()
    monkeypatch.setattr(pairing.qrcode, "QRCode", lambda **kwargs: qr)
    monkeypatch.setattr(pairing, "paired_app", lambda *args: (Mock(), "Z" * 43))

    def verified_config(app, **kwargs):
        pem = kwargs["ssl_certfile"]
        assert kwargs["host"] == HOST and kwargs["port"] == PORT
        assert not kwargs["proxy_headers"] and not kwargs["access_log"]
        result = subprocess.run(
            ["openssl", "x509", "-in", pem, "-checkip", HOST, "-noout"],
            check=True,
            capture_output=True,
            text=True,
        )
        assert "does match" in result.stdout
        with open(pem) as fp:
            der = ssl.PEM_cert_to_DER_cert(fp.read())
        import hashlib

        return hashlib.sha256(der).hexdigest()

    monkeypatch.setattr(pairing.uvicorn, "Config", verified_config)
    server = Mock()

    def capture(digest):
        qr.add_data.assert_called_once_with(f"CLT1:{HOST}:{PORT}:{digest}:" + "Z" * 43)
        return server

    monkeypatch.setattr(pairing.uvicorn, "Server", capture)
    pairing.serve_paired(Mock(writable=set()), Mock(), None, PORT, tailnet=True)
    server.run.assert_called_once_with(sockets=[sock])
