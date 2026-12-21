"""Túnel SSH con un `ssh` falso en el PATH: abre, se reabre, explica el fallo y se cierra."""

from __future__ import annotations

import os
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

from ragmur_mcp.tunnel import FixedEndpoint, SshTunnel, TunnelError

# Escucha en el puerto local de `-L` como haría `ssh`, sin conectar a ningún sitio.
LISTENER = """\
import socket, sys, time
spec = sys.argv[sys.argv.index("-L") + 1]
host, port = spec.split(":")[0], int(spec.split(":")[1])
server = socket.socket()
server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
server.bind((host, port))
server.listen()
while True:
    connection, _ = server.accept()
    connection.close()
"""
FAILING = """\
import sys
sys.stderr.write("ssh: connect to host skynet port 22: No route to host\\n")
sys.exit(255)
"""


def fake_ssh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, body: str) -> None:
    script = tmp_path / "ssh"
    script.write_text(f"#!{sys.executable}\n{body}")
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")


async def test_fixed_endpoint_strips_the_trailing_slash() -> None:
    assert await FixedEndpoint("http://127.0.0.1:8200/").url() == "http://127.0.0.1:8200"


async def test_tunnel_opens_reopens_and_closes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_ssh(tmp_path, monkeypatch, LISTENER)
    tunnel = SshTunnel("skynet", 8200, connect_timeout=5)

    first = await tunnel.url()
    assert first.startswith("http://127.0.0.1:")
    assert await tunnel.url() == first

    process = tunnel._process
    assert process is not None
    process.kill()
    await process.wait()
    second = await tunnel.url()
    assert tunnel._process is not process and tunnel._process is not None
    assert second.startswith("http://127.0.0.1:")

    alive = tunnel._process
    await tunnel.close()
    assert alive.returncode is not None


async def test_tunnel_failure_carries_the_ssh_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_ssh(tmp_path, monkeypatch, FAILING)
    tunnel = SshTunnel("skynet", 8200, connect_timeout=2)

    with pytest.raises(TunnelError, match="No route to host"):
        await tunnel.url()
    await tunnel.close()


PARENT = """\
import asyncio
from ragmur_mcp.tunnel import SshTunnel

async def main():
    tunnel = SshTunnel("skynet", 8200, 5)
    await tunnel.url()
    print(tunnel._process.pid, flush=True)
    await asyncio.sleep(60)

asyncio.run(main())
"""


def _gone(pid: int) -> bool:
    try:
        state = Path(f"/proc/{pid}/stat").read_text().split(")")[-1].split()[0]
    except FileNotFoundError:
        return True
    return state in {"Z", "X"}


@pytest.mark.skipif(sys.platform != "linux", reason="PR_SET_PDEATHSIG is Linux only")
def test_tunnel_dies_when_its_parent_is_killed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_ssh(tmp_path, monkeypatch, LISTENER)
    script = tmp_path / "parent.py"
    script.write_text(PARENT)
    parent = subprocess.Popen(
        [sys.executable, str(script)], stdout=subprocess.PIPE, text=True, env=dict(os.environ)
    )
    assert parent.stdout is not None
    child = int(parent.stdout.readline())
    assert not _gone(child)

    parent.kill()
    parent.wait()
    deadline = time.monotonic() + 5
    while not _gone(child) and time.monotonic() < deadline:
        time.sleep(0.05)
    survived = not _gone(child)
    if survived:
        os.kill(child, signal.SIGKILL)
    assert not survived
