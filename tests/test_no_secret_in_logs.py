"""Security requirement 12: never log or print payloads, keys or codes (#15).

Runs a full send and receive against the local relay with logging at DEBUG and
checks every captured record and every captured byte of stdout/stderr.
"""

import asyncio
import logging
from collections.abc import AsyncIterator

import pyperclip
import pytest
import pytest_asyncio

from eclip.client import receive_clipboard, send_clipboard
from eclip.crypto import encrypt
from eclip.relay import Relay, listen

SECRET = "correct horse battery staple"


@pytest_asyncio.fixture
async def local_relay() -> AsyncIterator[tuple[Relay, str]]:
    relay = Relay(ttl=30)
    async with listen(relay, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        yield relay, f"ws://127.0.0.1:{port}"


async def _wait_for_claim(relay: Relay) -> str:
    for _ in range(500):
        if relay.rooms:
            return next(iter(relay.rooms))
        await asyncio.sleep(0.01)
    raise AssertionError("sender did not claim a room")


def _captured_text(caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]) -> str:
    out, err = capsys.readouterr()
    records = "\n".join(
        f"{record.name} {record.levelname} {record.getMessage()}" for record in caplog.records
    )
    return "\n".join((out, err, records))


@pytest.mark.asyncio
async def test_a_full_transfer_leaks_no_secret_key_or_code(
    local_relay: tuple[Relay, str],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    relay, url = local_relay
    copied: list[str] = []
    monkeypatch.setattr(pyperclip, "paste", lambda: SECRET)
    monkeypatch.setattr(pyperclip, "copy", copied.append)
    monkeypatch.setattr(
        "eclip.client.generate_code",
        lambda nameplate: f"{nameplate}-guitar-orbit",
    )

    keys: list[bytes] = []

    def record_key(key: bytes, plaintext: bytes, nameplate: str) -> bytes:
        keys.append(key)
        return encrypt(key, plaintext, nameplate)

    monkeypatch.setattr("eclip.client.encrypt", record_key)
    caplog.set_level(logging.DEBUG)

    sender = asyncio.create_task(send_clipboard(url))
    nameplate = await _wait_for_claim(relay)
    code = f"{nameplate}-guitar-orbit"

    await asyncio.wait_for(receive_clipboard(code, url), timeout=10)
    await asyncio.wait_for(sender, timeout=10)

    assert copied == [SECRET]

    text = _captured_text(caplog, capsys)

    # The payload must never appear: not in stdout, stderr, or any log record.
    assert SECRET not in text
    # Nor any fragment long enough to reconstruct it.
    for start in range(len(SECRET) - 7):
        assert SECRET[start : start + 8] not in text, SECRET[start : start + 8]

    # The payload key must never appear, in any common text form.
    assert keys
    for key in keys:
        for form in (key.hex(), repr(key), key.decode("latin-1")):
            assert form not in text

    # The pairing code is shown to the user on purpose, once, as the sender's
    # `Code:` line, but it must never reach a log record (requirement 12).
    log_only = "\n".join(
        f"{record.name} {record.levelname} {record.getMessage()}" for record in caplog.records
    )
    assert code not in log_only


@pytest.mark.asyncio
async def test_the_code_is_printed_once_and_only_as_the_pairing_code(
    local_relay: tuple[Relay, str],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    relay, url = local_relay
    copy_calls: list[str] = []
    monkeypatch.setattr(pyperclip, "paste", lambda: "another secret")
    monkeypatch.setattr(pyperclip, "copy", copy_calls.append)
    monkeypatch.setattr(
        "eclip.client.generate_code",
        lambda nameplate: f"{nameplate}-guitar-orbit",
    )

    caplog.set_level(logging.DEBUG)

    sender = asyncio.create_task(send_clipboard(url))
    nameplate = await _wait_for_claim(relay)
    code = f"{nameplate}-guitar-orbit"
    await asyncio.wait_for(receive_clipboard(code, url), timeout=10)
    await asyncio.wait_for(sender, timeout=10)

    out, err = capsys.readouterr()
    assert code in out
    assert out.count(code) == 1
    assert f"Code: {code}" in out
    assert code not in err

    log_only = "\n".join(record.getMessage() for record in caplog.records)
    assert code not in log_only
