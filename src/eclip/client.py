"""End-to-end sender and receiver flows for the clipboard client."""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import math
import sys
from typing import Any, BinaryIO, NoReturn
from urllib.parse import urlparse

import pyperclip
import websockets
from websockets.asyncio.client import ClientConnection

from . import protocol
from .crypto import DecryptionError, decrypt, encrypt
from .pake import PakeKeys, PakeSession, Role
from .wordlist import generate_code, parse_code

DEFAULT_RELAY_URL = "ws://127.0.0.1:8765"
_ROOM_WAIT_SECONDS = 300
_COUNTDOWN_INTERVAL = 1
_NONCE_BYTES = 12
_AUTH_TAG_BYTES = 16
_LOCAL_RELAY_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


def warn_if_insecure_relay(relay_url: str) -> None:
    """Warn on stderr when connecting to a non-local relay over unencrypted ws://."""
    parsed = urlparse(relay_url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme == "ws" and host not in _LOCAL_RELAY_HOSTS:
        print(
            f"Warning: relay URL '{relay_url}' uses unencrypted ws:// instead of wss://.",
            file=sys.stderr,
        )


class ClientError(Exception):
    """A safe, user-facing client error that never includes secret data."""


def _relay_error(message: dict[str, Any]) -> NoReturn:
    code = message.get("error")
    messages = {
        "expired": "The relay room expired.",
        "room-not-found": "The room was not found or has expired.",
        "room-full": "The room already has a receiver.",
        "relay-full": "The relay has no free rooms.",
        "too-many-attempts": "Wrong pairing code; the room closed after 3 failed attempts.",
        "too-many-connections": "The relay connection limit was reached.",
        "no-receiver-yet": "No receiver has joined the relay room yet.",
        "unsupported-version": "The client and relay use incompatible protocol versions.",
        "already-in-room": "This client is already connected to a relay room.",
        "not-in-room": "This client is no longer connected to its relay room.",
    }
    if isinstance(code, str) and code in messages:
        raise ClientError(messages[code])
    if isinstance(code, str):
        raise ClientError(f"Relay error: {code}.")
    raise ClientError("The relay returned an invalid error response.")


async def _receive_response(websocket: ClientConnection) -> dict[str, Any]:
    try:
        raw = await websocket.recv()
    except websockets.exceptions.ConnectionClosed:
        raise ClientError("The relay closed the connection unexpectedly.") from None

    try:
        message = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError):
        raise ClientError("The relay returned an invalid response.") from None
    if not isinstance(message, dict):
        raise ClientError("The relay returned an invalid response.")
    if message.get("type") == "error":
        _relay_error(message)
    if not isinstance(message.get("type"), str):
        raise ClientError("The relay returned an invalid response.")
    return message


def _expect_type(message: dict[str, Any], expected: str) -> dict[str, Any]:
    if message.get("type") != expected:
        raise ClientError("The relay returned an unexpected response.")
    return message


async def _expect_response(websocket: ClientConnection, expected: str) -> dict[str, Any]:
    return _expect_type(await _receive_response(websocket), expected)


async def _send_json(websocket: ClientConnection, message: dict[str, Any]) -> None:
    raw = json.dumps(message)
    if len(raw.encode("utf-8")) > protocol.MAX_MESSAGE:
        raise ClientError("The clipboard contents are too large for one relay message.")
    await websocket.send(raw)


async def _send_action(websocket: ClientConnection, message: dict[str, Any]) -> None:
    await _send_json(websocket, message)


async def _send_payload(
    websocket: ClientConnection,
    payload_type: str,
    payload: bytes,
) -> None:
    await _send_action(
        websocket,
        {
            "action": "message",
            "payload": base64.b64encode(payload).decode("ascii"),
            "payloadType": payload_type,
        },
    )


async def _receive_payload(websocket: ClientConnection, expected_type: str) -> bytes:
    message = await _expect_response(websocket, "message")
    payload = message.get("payload")
    if message.get("payloadType") != expected_type or not isinstance(payload, str):
        raise ClientError("The relay returned an unexpected message.")
    try:
        return base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError):
        raise ClientError("The relay returned invalid encoded data.") from None


async def _wait_for_receiver(websocket: ClientConnection) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + _ROOM_WAIT_SECONDS
    try:
        while True:
            remaining = deadline - loop.time()
            if remaining <= 0:
                raise ClientError("Timed out waiting for a receiver.")
            minutes, seconds = divmod(math.ceil(remaining), 60)
            print(
                f"\rWaiting for receiver... (expires in {minutes}:{seconds:02})",
                end="",
                flush=True,
            )
            try:
                response = await asyncio.wait_for(
                    _receive_response(websocket),
                    timeout=min(_COUNTDOWN_INTERVAL, remaining),
                )
            except TimeoutError:
                continue
            _expect_type(response, "receiver-ready")
            return
    finally:
        print()


def _finish_session(session: PakeSession, peer_message: bytes) -> PakeKeys:
    try:
        return session.finish(peer_message)
    except ValueError:
        raise ClientError("The relay sent invalid key-exchange data.") from None


def _payload_message_size(plaintext_bytes: int) -> int:
    envelope_bytes = plaintext_bytes + _NONCE_BYTES + _AUTH_TAG_BYTES
    base64_bytes = 4 * ((envelope_bytes + 2) // 3)
    message = {"action": "message", "payload": "", "payloadType": "payload"}
    json_overhead = len(json.dumps(message).encode("utf-8"))
    return json_overhead + base64_bytes


def _max_secret_bytes() -> int:
    low, high = 0, protocol.MAX_MESSAGE
    while low < high:
        candidate = (low + high + 1) // 2
        if _payload_message_size(candidate) <= protocol.MAX_MESSAGE:
            low = candidate
        else:
            high = candidate - 1
    return low


def _format_kb(size: int) -> str:
    return f"{size / 1024:.1f}".removesuffix(".0") + " KB"


async def send_clipboard(
    relay_url: str = DEFAULT_RELAY_URL, *, source: BinaryIO | None = None
) -> None:
    """Send UTF-8 text from the clipboard or an explicit input stream."""
    max_secret_bytes = _max_secret_bytes()
    if source is None:
        try:
            plaintext = pyperclip.paste()
        except pyperclip.PyperclipException:
            raise ClientError("Could not read the clipboard.") from None
        if not plaintext:
            raise ClientError("The clipboard is empty.")
    else:
        try:
            data = source.read(max_secret_bytes + 1)
        except OSError:
            raise ClientError("Could not read standard input.") from None
        if not data:
            raise ClientError("Standard input is empty.")
        if len(data) > max_secret_bytes:
            raise ClientError(
                f"Standard input is too large; eclip can send at most "
                f"{_format_kb(max_secret_bytes)}."
            )
        try:
            plaintext = data.decode("utf-8")
        except UnicodeDecodeError:
            raise ClientError("Standard input is not valid UTF-8 text.") from None

    plaintext_bytes = plaintext.encode("utf-8")
    if len(plaintext_bytes) > max_secret_bytes:
        raise ClientError(
            f"The clipboard holds {_format_kb(len(plaintext_bytes))}, but eclip can send "
            f"at most {_format_kb(max_secret_bytes)}."
        )

    warn_if_insecure_relay(relay_url)
    try:
        async with websockets.connect(relay_url, max_size=protocol.MAX_MESSAGE) as websocket:
            await _send_action(
                websocket,
                {"action": "claim", "version": protocol.VERSION},
            )
            claim = await _expect_response(websocket, "claimed")
            nameplate = claim.get("nameplate")
            if not isinstance(nameplate, str):
                raise ClientError("The relay returned an invalid room name.")
            try:
                code = generate_code(nameplate)
            except ValueError:
                raise ClientError("The relay returned an invalid room name.") from None

            print(f"Code: {code}")

            while True:
                # Wait inside the loop: after a failed attempt the receiver
                # disconnects, the relay keeps the room, and the next receiver
                # triggers another `receiver-ready`.
                await _wait_for_receiver(websocket)

                session = PakeSession(code, Role.SENDER)
                await _send_payload(websocket, "pake", session.start())
                peer_message = await _receive_payload(websocket, "pake")
                keys = _finish_session(session, peer_message)
                with keys:
                    await _send_payload(websocket, "confirm", session.confirmation())
                    peer_confirmation = await _receive_payload(websocket, "confirm")
                    if not session.verify_confirmation(Role.RECEIVER, peer_confirmation):
                        await _send_action(
                            websocket,
                            {"action": "pake-failed", "version": protocol.VERSION},
                        )
                        response = await _receive_response(websocket)
                        _expect_type(response, "attempt-failed")
                        continue

                    envelope = encrypt(
                        keys.payload_key.copy_bytes(),
                        plaintext_bytes,
                        nameplate,
                    )
                    await _send_payload(websocket, "payload", envelope)
                    print("Secret sent.")
                    return
    except ClientError:
        raise
    except (OSError, TimeoutError, websockets.exceptions.WebSocketException):
        raise ClientError("Could not complete the relay connection.") from None


async def receive_clipboard(
    code: str, relay_url: str = DEFAULT_RELAY_URL, *, output: BinaryIO | None = None
) -> None:
    """Copy one received value to the clipboard or write it to an explicit stream."""
    try:
        nameplate, _, _ = parse_code(code)
    except ValueError:
        raise ClientError("Invalid pairing code.") from None

    warn_if_insecure_relay(relay_url)
    try:
        async with websockets.connect(relay_url, max_size=protocol.MAX_MESSAGE) as websocket:
            await _send_action(
                websocket,
                {
                    "action": "join",
                    "nameplate": nameplate,
                    "version": protocol.VERSION,
                },
            )
            await _expect_response(websocket, "joined")

            while True:
                session = PakeSession(code, Role.RECEIVER)
                peer_message = await _receive_payload(websocket, "pake")
                await _send_payload(websocket, "pake", session.start())
                keys = _finish_session(session, peer_message)
                with keys:
                    sender_confirmation = await _receive_payload(websocket, "confirm")
                    sender_confirmed = session.verify_confirmation(
                        Role.SENDER,
                        sender_confirmation,
                    )
                    await _send_payload(websocket, "confirm", session.confirmation())

                    response = await _receive_response(websocket)
                    if response.get("type") == "attempt-failed":
                        # Do not retry the same wrong code: that burned all three
                        # attempts at once and ended the sender's session.
                        raise ClientError(
                            "Wrong pairing code. Check the code and run `eclip receive` again."
                        )
                    if not sender_confirmed:
                        raise ClientError("The sender could not confirm the pairing code.")
                    _expect_type(response, "message")
                    if response.get("payloadType") != "payload":
                        raise ClientError("The relay returned an unexpected message.")
                    encoded_envelope = response.get("payload")
                    if not isinstance(encoded_envelope, str):
                        raise ClientError("The relay returned invalid encrypted data.")
                    try:
                        envelope = base64.b64decode(encoded_envelope, validate=True)
                    except (binascii.Error, ValueError):
                        raise ClientError("The relay returned invalid encrypted data.") from None
                    try:
                        plaintext_bytes = decrypt(
                            keys.payload_key.copy_bytes(),
                            envelope,
                            nameplate,
                        )
                    except DecryptionError:
                        raise ClientError(
                            "The received payload could not be authenticated."
                        ) from None
                    try:
                        plaintext = plaintext_bytes.decode("utf-8")
                    except UnicodeDecodeError:
                        raise ClientError(
                            "The received payload was not valid clipboard text."
                        ) from None

                    if output is not None:
                        try:
                            output.write(plaintext_bytes)
                            output.flush()
                        except OSError:
                            raise ClientError("Could not write to standard output.") from None
                        return
                    try:
                        pyperclip.copy(plaintext)
                    except pyperclip.PyperclipException:
                        raise ClientError(
                            "Could not write the received value to the clipboard."
                        ) from None
                    print("Received. Copied to the clipboard.")
                    return
    except ClientError:
        raise
    except (OSError, TimeoutError, websockets.exceptions.WebSocketException):
        raise ClientError("Could not complete the relay connection.") from None
