"""Pruebas del túnel SSH con reintentos (R11). Sin red: ``ssh`` se simula."""

from __future__ import annotations

from typing import Any
from unittest.mock import Mock

import pytest

from eval.phase1 import skynet


def _dead(code: int = 255) -> Mock:
    proc = Mock()
    proc.poll.return_value = code
    proc.returncode = code
    return proc


def test_once_fails_fast_when_ssh_dies(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(skynet, "Popen", Mock(return_value=_dead()))
    monkeypatch.setattr(skynet, "_free_local_port", lambda: 40001)
    with pytest.raises(skynet.SkynetError, match="murió"):
        skynet._open_tunnel_once("host", 6333, timeout=30.0)


def test_retries_then_succeeds_after_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []
    sleeps: list[float] = []
    good = Mock()

    def fake_once(host: str, remote_port: int, timeout: float) -> Any:
        calls.append(remote_port)
        if len(calls) < 3:
            raise skynet.SkynetError("ssh no respondió")
        return good, 40002

    monkeypatch.setattr(skynet, "_open_tunnel_once", fake_once)
    monkeypatch.setattr("eval.phase1.skynet.time.sleep", sleeps.append)
    proc, local = skynet.open_tunnel("host", 6333, backoff=(3.0, 10.0))
    assert (proc, local) == (good, 40002)
    assert len(calls) == 3
    assert sleeps == [3.0, 10.0]


def test_gives_up_after_all_attempts_with_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []
    once = Mock(side_effect=skynet.SkynetError("sin ruta"))
    monkeypatch.setattr(skynet, "_open_tunnel_once", once)
    monkeypatch.setattr("eval.phase1.skynet.time.sleep", sleeps.append)
    with pytest.raises(skynet.SkynetError, match="tras 4 intentos"):
        skynet.open_tunnel("host", 5432, attempts=4, backoff=(1.0, 2.0))
    assert once.call_count == 4
    assert sleeps == [1.0, 2.0, 2.0]


def test_tunnel_options_fail_loud_and_keepalive() -> None:
    opts = " ".join(skynet.TUNNEL_SSH_OPTIONS)
    assert "ExitOnForwardFailure=yes" in opts
    assert "ServerAliveInterval=15" in opts
    assert "BatchMode=yes" in opts
