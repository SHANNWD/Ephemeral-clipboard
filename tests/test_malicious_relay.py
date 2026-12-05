import asyncio
import base64
import json
from collections.abc import AsyncIterator

import pyperclip
import pytest
import pytest_asyncio
from websockets.asyncio.server import ServerConnection

from eclip.client import ClientError, receive_clipboard, send_clipboard
from eclip.relay import Relay, listen
from eclip.secure_mem import SecureBuffer


class RecordingRelay(Relay):
    def __init__(self, max_rooms: int = 1000) -> None:
        super().__init__(ttl=30, max_rooms=max_rooms)
        self.forwarded_messages: list[bytes] = []

    async def _dispatch(self, websocket: ServerConnection, raw: str | bytes) -> None:
        self.forwarded_messages.append(raw.encode() if isinstance(raw, str) else raw)
        await super()._dispatch(websocket, raw)


class TamperingRelay(RecordingRelay):
    def __init__(self) -> None:
        super().__init__()
        self.tampered = False

    async def _dispatch(self, websocket: ServerConnection, raw: str | bytes) -> None:
        message = json.loads(raw)
        if (
            isinstance(message, dict)
            and message.get("action") == "message"
            and message.get("payloadType") == "payload"
        ):
            payload = message.get("payload")
            if isinstance(payload, str):
                envelope = bytearray(base64.b64decode(payload, validate=True))
                envelope[12] ^= 1
                message["payload"] = base64.b64encode(envelope).decode("ascii")
                raw = json.dumps(message)
                self.tampered = True
        await super()._dispatch(websocket, raw)


class ReplayRelay(RecordingRelay):
    def __init__(self) -> None:
        super().__init__(max_rooms=1)
        self.saved_payload: str | None = None
        self.replayed = False

    async def _dispatch(self, websocket: ServerConnection, raw: str | bytes) -> None:
        message = json.loads(raw)
        if (
            isinstance(message, dict)
            and message.get("action") == "message"
            and message.get("payloadType") == "payload"
        ):
            payload = message.get("payload")
            if isinstance(payload, str):
                if self.saved_payload is None:
                    self.saved_payload = payload
                else:
                    message["payload"] = self.saved_payload
                    raw = json.dumps(message)
                    self.replayed = True
        await super()._dispatch(websocket, raw)


@pytest_asyncio.fixture
async def recording_relay() -> AsyncIterator[tuple[RecordingRelay, str]]:
    relay = RecordingRelay()
    async with listen(relay, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        yield relay, f"ws://127.0.0.1:{port}"


async def _wait_for_claim(relay: Relay) -> str:
    for _ in range(500):
        if relay.rooms:
            return next(iter(relay.rooms))
        await asyncio.sleep(0.01)
    raise AssertionError("sender did not claim a room")


async def _start_transfer(
    relay: Relay,
    relay_url: str,
) -> tuple[asyncio.Task[None], asyncio.Task[None], str]:
    sender = asyncio.create_task(send_clipboard(relay_url))
    nameplate = await _wait_for_claim(relay)
    receiver = asyncio.create_task(receive_clipboard(f"{nameplate}-guitar-orbit", relay_url))
    return sender, receiver, nameplate


@pytest.mark.asyncio
async def test_requirements_1_and_2_recording_relay_never_sees_secrets(
    recording_relay: tuple[RecordingRelay, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    relay, relay_url = recording_relay
    plaintext = "PLAINTEXT-SENTINEL-7b6f250f"
    copied: list[str] = []
    clipboard = {"value": plaintext}
    key_material: list[bytes] = []
    original_copy_bytes = SecureBuffer.copy_bytes
    monkeypatch.setattr(pyperclip, "paste", lambda: clipboard["value"])
    monkeypatch.setattr(pyperclip, "copy", copied.append)
    monkeypatch.setattr(
        "eclip.client.generate_code",
        lambda nameplate: f"{nameplate}-guitar-orbit",
    )

    def record_key_material(buffer: SecureBuffer) -> bytes:
        key = original_copy_bytes(buffer)
        key_material.append(key)
        return key

    monkeypatch.setattr(SecureBuffer, "copy_bytes", record_key_material)
    sender, receiver, nameplate = await _start_transfer(relay, relay_url)
    results = await asyncio.wait_for(
        asyncio.gather(sender, receiver, return_exceptions=True),
        timeout=10,
    )

    assert len(results) == 2
    assert results[0] is None
    assert results[1] is None
    assert copied == [plaintext]
    transcript = b"\n".join(relay.forwarded_messages)
    assert plaintext.encode() not in transcript
    assert f"{nameplate}-guitar-orbit".encode() not in transcript
    assert b"guitar" not in transcript
    assert b"orbit" not in transcript
    assert key_material
    for key in key_material:
        assert key not in transcript
        assert key.hex().encode() not in transcript
        assert base64.b64encode(key) not in transcript

    forwarded = [json.loads(message) for message in relay.forwarded_messages]
    payload_types = {
        message.get("payloadType") for message in forwarded if isinstance(message, dict)
    }
    assert {"pake", "confirm", "payload"} <= payload_types


@pytest.mark.asyncio
async def test_requirement_4_tampered_ciphertext_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    relay = TamperingRelay()
    copied: list[str] = []
    monkeypatch.setattr(pyperclip, "paste", lambda: "TAMPER-SENTINEL")
    monkeypatch.setattr(pyperclip, "copy", copied.append)
    monkeypatch.setattr(
        "eclip.client.generate_code",
        lambda nameplate: f"{nameplate}-guitar-orbit",
    )

    async with listen(relay, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        sender, receiver, _ = await _start_transfer(relay, f"ws://127.0.0.1:{port}")
        results = await asyncio.wait_for(
            asyncio.gather(sender, receiver, return_exceptions=True),
            timeout=10,
        )

    assert results[0] is None
    assert isinstance(results[1], ClientError)
    assert "could not be authenticated" in str(results[1]).lower()
    assert relay.tampered
    assert not copied


@pytest.mark.asyncio
async def test_requirement_4_replayed_ciphertext_is_rejected_in_new_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    relay = ReplayRelay()
    copied: list[str] = []
    clipboard = {"value": "FIRST-TRANSFER"}
    monkeypatch.setattr(pyperclip, "paste", lambda: clipboard["value"])
    monkeypatch.setattr(pyperclip, "copy", copied.append)
    monkeypatch.setattr(
        "eclip.client.generate_code",
        lambda nameplate: f"{nameplate}-guitar-orbit",
    )

    async with listen(relay, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        relay_url = f"ws://127.0.0.1:{port}"

        sender, receiver, first_nameplate = await _start_transfer(relay, relay_url)
        first_result = await asyncio.wait_for(
            asyncio.gather(sender, receiver, return_exceptions=True),
            timeout=10,
        )
        assert len(first_result) == 2
        assert first_result[0] is None
        assert first_result[1] is None
        assert copied == ["FIRST-TRANSFER"]

        clipboard["value"] = "SECOND-TRANSFER"
        sender, receiver, second_nameplate = await _start_transfer(relay, relay_url)
        second_result = await asyncio.wait_for(
            asyncio.gather(sender, receiver, return_exceptions=True),
            timeout=10,
        )

    assert first_nameplate == second_nameplate == "1"
    assert second_result[0] is None
    assert isinstance(second_result[1], ClientError)
    assert "could not be authenticated" in str(second_result[1]).lower()
    assert relay.replayed
    assert copied == ["FIRST-TRANSFER"]
