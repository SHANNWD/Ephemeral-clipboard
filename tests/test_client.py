import asyncio
import sys
from collections.abc import AsyncIterator

import pyperclip
import pytest
import pytest_asyncio

from eclip.client import ClientError, receive_clipboard, send_clipboard
from eclip.crypto import encrypt
from eclip.relay import Relay, listen


@pytest_asyncio.fixture
async def local_relay() -> AsyncIterator[tuple[Relay, str]]:
    relay = Relay(ttl=30)
    async with listen(relay, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        yield relay, f"ws://127.0.0.1:{port}"


async def wait_for_claim(relay: Relay) -> str:
    for _ in range(500):
        if relay.rooms:
            return next(iter(relay.rooms))
        await asyncio.sleep(0.01)
    raise AssertionError("sender did not claim a room")


@pytest.mark.asyncio
async def test_send_and_receive_round_trip_through_local_relay(
    local_relay: tuple[Relay, str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    relay, url = local_relay
    secret = "clipboard secret"
    copied: list[str] = []
    monkeypatch.setattr(pyperclip, "paste", lambda: secret)
    monkeypatch.setattr(pyperclip, "copy", copied.append)
    monkeypatch.setattr(
        "eclip.client.generate_code",
        lambda nameplate: f"{nameplate}-guitar-orbit",
    )

    sender = asyncio.create_task(send_clipboard(url))
    nameplate = await wait_for_claim(relay)
    await receive_clipboard(f"{nameplate}-guitar-orbit", url)
    await asyncio.wait_for(sender, timeout=10)

    assert copied == [secret]
    assert relay.rooms == {}
    output = capsys.readouterr()
    assert secret not in output.out + output.err


@pytest.mark.asyncio
async def test_stdio_round_trip_through_local_relay(local_relay: tuple[Relay, str]) -> None:
    _, url = local_relay
    secret = "piped café\r\n".encode()
    command = [sys.executable, "-u", "-m", "eclip.cli"]
    sender = await asyncio.create_subprocess_exec(
        *command,
        "send",
        "--stdin",
        "--relay",
        url,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
    )
    try:
        assert sender.stdin is not None and sender.stdout is not None
        sender.stdin.write(secret)
        await sender.stdin.drain()
        sender.stdin.close()
        line = await asyncio.wait_for(sender.stdout.readline(), timeout=10)
        assert line.startswith(b"Code: ")
        code = line.removeprefix(b"Code: ").strip().decode()
        receiver = await asyncio.create_subprocess_exec(
            *command,
            "receive",
            "--stdout",
            code,
            "--relay",
            url,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            output, errors = await asyncio.wait_for(receiver.communicate(), timeout=10)
            assert receiver.returncode == 0, errors
            assert output == secret
            assert errors == b""
        finally:
            if receiver.returncode is None:
                receiver.kill()
                await receiver.wait()
        assert await asyncio.wait_for(sender.wait(), timeout=10) == 0
        assert secret not in await sender.stdout.read()
    finally:
        if sender.returncode is None:
            sender.kill()
            await sender.wait()


@pytest.mark.asyncio
async def test_wrong_code_fails_without_sending_or_copying_payload(
    local_relay: tuple[Relay, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    relay, url = local_relay
    copied: list[str] = []
    encrypted: list[bool] = []
    monkeypatch.setattr(pyperclip, "paste", lambda: "do not send")
    monkeypatch.setattr(pyperclip, "copy", copied.append)
    monkeypatch.setattr(
        "eclip.client.generate_code",
        lambda nameplate: f"{nameplate}-guitar-orbit",
    )
    original_encrypt = encrypt

    def record_encrypt(key: bytes, plaintext: bytes, nameplate: str) -> bytes:
        encrypted.append(True)
        return original_encrypt(key, plaintext, nameplate)

    monkeypatch.setattr("eclip.client.encrypt", record_encrypt)
    sender = asyncio.create_task(send_clipboard(url))
    nameplate = await wait_for_claim(relay)
    receiver = asyncio.create_task(receive_clipboard(f"{nameplate}-orbit-guitar", url))
    results = await asyncio.wait_for(
        asyncio.gather(sender, receiver, return_exceptions=True),
        timeout=10,
    )

    assert all(isinstance(result, ClientError) for result in results)
    assert all("Wrong pairing code" in str(result) for result in results)
    assert not encrypted
    assert not copied
    assert relay.rooms == {}


@pytest.mark.asyncio
async def test_missing_room_and_expired_room_have_clear_errors(
    local_relay: tuple[Relay, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    relay, url = local_relay
    with pytest.raises(ClientError, match="not found or has expired"):
        await receive_clipboard("999-guitar-orbit", url)

    relay.ttl = 0.2
    monkeypatch.setattr(pyperclip, "paste", lambda: "clipboard secret")
    monkeypatch.setattr(
        "eclip.client.generate_code",
        lambda nameplate: f"{nameplate}-guitar-orbit",
    )
    sender = asyncio.create_task(send_clipboard(url))
    await wait_for_claim(relay)
    with pytest.raises(ClientError, match="relay room expired"):
        await asyncio.wait_for(sender, timeout=3)
