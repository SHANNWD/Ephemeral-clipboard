from contextlib import asynccontextmanager
from typing import Any

import pytest
import websockets

import eclip.client as client_module
from eclip.client import ClientError, receive_clipboard, warn_if_insecure_relay


def test_warns_for_remote_ws_relay(capsys: pytest.CaptureFixture[str]) -> None:
    warn_if_insecure_relay("ws://example.com:8765")
    captured = capsys.readouterr()
    assert "wss://" in captured.err
    assert captured.out == ""


def test_no_warning_for_loopback_ws_relay(capsys: pytest.CaptureFixture[str]) -> None:
    for url in ("ws://127.0.0.1:8765", "ws://localhost:8765", "ws://[::1]:8765"):
        warn_if_insecure_relay(url)
    captured = capsys.readouterr()
    assert captured.err == ""


def test_no_warning_for_wss_relay(capsys: pytest.CaptureFixture[str]) -> None:
    warn_if_insecure_relay("wss://example.com:8765")
    captured = capsys.readouterr()
    assert captured.err == ""


@pytest.mark.asyncio
async def test_receive_clipboard_warns_for_remote_ws_relay(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    @asynccontextmanager
    async def _fake_connect(*_args: Any, **_kwargs: Any) -> Any:
        raise OSError("blocked in unit test")
        yield  # pragma: no cover

    monkeypatch.setattr(client_module, "parse_code", lambda _code: ("1", "alpha", "beta"))
    monkeypatch.setattr(websockets, "connect", _fake_connect)

    with pytest.raises(ClientError):
        await receive_clipboard("1-alpha-beta", relay_url="ws://example.com:8765")

    captured = capsys.readouterr()
    assert "wss://" in captured.err
