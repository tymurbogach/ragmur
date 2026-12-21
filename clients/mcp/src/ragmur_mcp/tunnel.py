"""Camino hasta el proxy de la pantalla: una URL fija o un túnel SSH propio.

El túnel se abre en la primera llamada, en un puerto libre del portátil, y se
reabre si muere. En Linux, `ssh` recibe una señal de muerte ligada a este proceso:
si el agente mata el servidor sin avisar, el túnel no se queda huérfano.
"""

from __future__ import annotations

import asyncio
import contextlib
import ctypes
import logging
import os
import signal
import socket
import sys
from collections.abc import Callable
from typing import Protocol

logger = logging.getLogger(__name__)

# `prctl(PR_SET_PDEATHSIG, señal)`: el núcleo manda la señal al hijo cuando muere el padre.
PR_SET_PDEATHSIG = 1
STOP_SECONDS = 5.0


class TunnelError(Exception):
    """El túnel SSH no se pudo abrir."""


class Endpoint(Protocol):
    """De dónde sale la URL base del proxy."""

    async def url(self) -> str:
        """Devuelve la URL base, preparando el camino si hace falta."""
        ...

    async def close(self) -> None:
        """Libera lo que se abrió."""
        ...


class FixedEndpoint:
    """URL dada en la configuración: no abre nada."""

    def __init__(self, url: str) -> None:
        self._url = url.rstrip("/")

    async def url(self) -> str:
        return self._url

    async def close(self) -> None:
        return None


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _die_with_parent() -> Callable[[], None]:
    """Prepara, en el padre, la función que el hijo ejecuta antes de convertirse en `ssh`."""
    libc = ctypes.CDLL(None, use_errno=True)
    parent = os.getpid()

    def hook() -> None:
        libc.prctl(PR_SET_PDEATHSIG, signal.SIGTERM)
        # Si el padre murió antes de la llamada, la señal ya no llegará nunca.
        if os.getppid() != parent:
            os._exit(1)

    return hook


async def _accepts(port: int) -> bool:
    try:
        _, writer = await asyncio.open_connection("127.0.0.1", port)
    except OSError:
        return False
    writer.close()
    with contextlib.suppress(OSError):
        await writer.wait_closed()
    return True


class SshTunnel:
    """Túnel `ssh -L` hasta el proxy de la pantalla, uno por proceso."""

    def __init__(self, host: str, remote_port: int, connect_timeout: float) -> None:
        self._host = host
        self._remote_port = remote_port
        self._connect_timeout = connect_timeout
        self._process: asyncio.subprocess.Process | None = None
        self._drain: asyncio.Task[None] | None = None
        self._port = 0
        self._lock = asyncio.Lock()

    async def url(self) -> str:
        async with self._lock:
            if self._process is None or self._process.returncode is not None:
                await self._open()
            return f"http://127.0.0.1:{self._port}"

    async def close(self) -> None:
        async with self._lock:
            await self._stop()

    async def _open(self) -> None:
        await self._stop()
        port = _free_port()
        process = await asyncio.create_subprocess_exec(
            "ssh",
            "-N",
            "-o",
            "BatchMode=yes",
            "-o",
            "ExitOnForwardFailure=yes",
            "-o",
            f"ConnectTimeout={max(1, round(self._connect_timeout))}",
            "-o",
            "ServerAliveInterval=15",
            "-o",
            "ServerAliveCountMax=2",
            "-o",
            "LogLevel=ERROR",
            "-L",
            f"127.0.0.1:{port}:127.0.0.1:{self._remote_port}",
            self._host,
            # La entrada y la salida estándar son el canal MCP: `ssh` no puede tocarlas.
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
            preexec_fn=_die_with_parent() if sys.platform == "linux" else None,
        )
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._connect_timeout + STOP_SECONDS
        while loop.time() < deadline and process.returncode is None:
            if await _accepts(port):
                self._process, self._port = process, port
                self._drain = asyncio.create_task(self._log_stderr(process))
                logger.info("ssh tunnel open", extra={"host": self._host, "port": port})
                return
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(process.wait(), 0.2)
        await self._terminate(process)
        reason = b""
        if process.stderr is not None:
            reason = await process.stderr.read()
        text = reason.decode(errors="replace").strip()[-300:] or "timed out"
        raise TunnelError(f"cannot open the SSH tunnel to {self._host}: {text}")

    async def _log_stderr(self, process: asyncio.subprocess.Process) -> None:
        # Leer siempre el error estándar: si la tubería se llena, `ssh` se bloquea.
        if process.stderr is None:
            return
        async for line in process.stderr:
            logger.warning("ssh: %s", line.decode(errors="replace").rstrip())

    async def _stop(self) -> None:
        process, self._process = self._process, None
        drain, self._drain = self._drain, None
        if process is not None:
            await self._terminate(process)
        if drain is not None:
            drain.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await drain

    @staticmethod
    async def _terminate(process: asyncio.subprocess.Process) -> None:
        if process.returncode is not None:
            return
        process.terminate()
        try:
            await asyncio.wait_for(process.wait(), STOP_SECONDS)
        except TimeoutError:
            process.kill()
            await process.wait()
