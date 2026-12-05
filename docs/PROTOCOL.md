# Ephemeral Clipboard protocol

Protocol version 2.

This document describes the messages between an `eclip` client and the relay. The relay code is in `src/eclip/relay.py`. The version, the frame limit and the error codes are in `src/eclip/protocol.py`. The relay and the client import them from there.

## Terms

- **Relay:** the server that pairs two clients and forwards their messages. It never reads the content of a forwarded message.
- **Sender:** the client that claims a room and sends the secret.
- **Receiver:** the client that joins the room and receives the secret.
- **Nameplate:** the room number. It is a decimal string from `"1"` to the room cap of the relay, for example `"7"`. It is the first part of a code such as `7-guitar-orbit`. It is not secret.
- **Room:** one sender and at most one receiver, paired on one nameplate.

## Transport

The protocol runs over WebSocket. The default port is 8765. A public relay must use `wss://` (WebSocket over TLS).

Each message is one WebSocket text frame that holds one JSON object. A frame can hold at most 64 KiB (65,536 bytes), and this limit includes the JSON envelope. If a frame is larger, the relay closes the connection with close code 1009.

The encrypted secret envelope travels base64-encoded inside the JSON `payload`. Base64 makes data one third larger, so one frame carries about 48 KiB of ciphertext.

## Versions

The current version is 2. Each `claim`, `join` and `pake-failed` must contain `"version": 2` as a JSON integer. If the version is missing or different, the relay replies with the error `unsupported-version`.

Each error message from the relay contains the version that the relay speaks. A client can use it to tell the user to update.

If you change the wire format, increase the version in `src/eclip/protocol.py` and in this document.

## Client messages

Each client message has an `action` field.

`claim` asks for a new room. The relay replies with `claimed`.

```json
{"action": "claim", "version": 2}
```

`join` enters the room of a nameplate. The relay replies with `joined` to the receiver and sends `receiver-ready` to the sender. A room accepts a new receiver after a failed attempt, as long as fewer than three attempts have failed.

```json
{"action": "join", "nameplate": "7", "version": 2}
```

`message` sends data to the other member of the room. The relay forwards `payload` and `payloadType` without changes. The `payload` can be any JSON value. The `nameplate` field is optional. If it is present, it must be the nameplate of your own room.

```json
{"action": "message", "payload": "<base64>", "payloadType": "pake"}
```

`pake-failed` reports a failed attempt. Only the sender can report it, because a person who guesses codes joins as the receiver and would never report. The sender sends `pake-failed` for each SPAKE2 run that ends without a valid confirmation from the receiver. It sends it before it starts the next run. If no receiver joined yet, the relay replies `no-receiver-yet` and does not count it. The relay allows three failed attempts per room. The third closes the room and both connections.

```json
{"action": "pake-failed", "version": 2}
```

For the first two attempts, both clients receive `attempt-failed` with the number of attempts remaining.

The receiver stops after one failure: it reports the wrong code and the user runs `eclip receive` again. The receiver does not retry the same wrong code, because one mistyped code would otherwise use up all three attempts.

When the receiver disconnects after an `attempt-failed`, and the room still has attempts left, the relay keeps the room and the sender, and the next `join` sends a new `receiver-ready` to the sender. The sender then starts a new SPAKE2 run on the same connection. Failed attempts are counted on the room, so the three-guess limit spans receivers: three failures in total close the room, however many receivers produced them.

A receiver disconnect at any other point, and a sender disconnect at any point, deletes the room. For the third attempt, both clients receive `too-many-attempts` and the room closes.

## Relay messages

Each relay message has a `type` field.

- `claimed`: `{"type": "claimed", "nameplate": "7"}`. The relay sends it to the sender after a `claim`.
- `joined`: `{"type": "joined"}`. The relay sends it to the receiver after a `join`.
- `receiver-ready`: `{"type": "receiver-ready"}`. The relay sends it to the sender when a receiver joins.
- `message`: `{"type": "message", "payload": ..., "payloadType": "..."}`. This is a message from the other member of the room.
- `attempt-failed`: `{"type": "attempt-failed", "remaining": 2, "version": 2}`. A key confirmation failed. The room stays open for another attempt.
- `error`: `{"type": "error", "error": "room-full", "version": 2}`. The `error` field holds one of the codes below.

## Error codes

After most errors, the connection stays open and the client can try again. After `too-many-connections`, `expired` and `too-many-attempts`, the relay closes the connection.

- `invalid-json`: the frame is not valid JSON. Bad UTF-8, nesting that is too deep, and numbers that are too long also give this error.
- `invalid-message`: the JSON is not an object, `action` is not a string, or `nameplate` is present and is not a string.
- `unsupported-version`: a `claim`, `join` or `pake-failed` has a missing or different version.
- `unknown-action`: the `action` is not `claim`, `join`, `message` or `pake-failed`.
- `already-in-room`: a connection that is already in a room sent `claim` or `join`.
- `relay-full`: all nameplates are in use.
- `room-not-found`: no room has this nameplate, or the `join` has no nameplate.
- `room-full`: the room already has a receiver.
- `not-in-room`: a connection that is not in a room sent `message` or `pake-failed`, the `nameplate` is not its own room, or the receiver sent `pake-failed`.
- `no-receiver-yet`: the sender sent `message` or `pake-failed` before a receiver joined.
- `too-many-connections`: the IP address has too many open connections.
- `expired`: the connection reached the end of its lifetime.
- `too-many-attempts`: the sender reported three failed attempts. The relay closes the room.

## Room lifecycle

A connection goes through these states:

1. **New:** the connection is open and has no room. It can send `claim` or `join`.
2. **Waiting:** the sender has a room without a receiver. A `message` from the sender gets `no-receiver-yet`.
3. **Paired:** the room has a sender and a receiver. The relay forwards each `message` to the other member.
4. **Closed:** the relay deleted the room and closed both connections.

The relay deletes a room in these cases:

- The sender sends a `message` with `payloadType` set to `"payload"`. The relay forwards it first. A receiver message with this `payloadType` is forwarded, and the room stays.
- A member disconnects.
- The connection of a member reaches the end of its lifetime. Both members get the error `expired`.
- The sender reports three failed attempts. Both members get `too-many-attempts`.

When the relay deletes a room, it closes both connections with close code 1000.

## Limits

Each limit is a setting of `eclip serve`.

- **Lifetime** (`--ttl`, default 300 seconds): each connection lives at most this long, counted from when it connects. A room ends at the latest when the connection of its sender ends. The relay then sends `expired` and closes the connection. This also closes connections that never claim or join a room.
- **Rooms** (`--max-rooms`, default 1000): nameplates go from 1 to this number. When all are in use, a `claim` gets `relay-full`.
- **Connections per IP address** (`--max-ip-connections`, default 20): a new connection over the limit gets `too-many-connections` and is closed. The relay counts the address of the socket. Behind a reverse proxy, all clients have the address of the proxy.
- **Frame size** (`--max-message`, default 65,536 bytes): a larger frame closes the connection with close code 1009.

## Close codes

- 1000: the relay deleted the room, the lifetime ended, or the relay refused the connection.
- 1009: the frame is larger than the frame limit.
- 1011: an internal error in the relay. This is a bug. Report it.

## SPAKE2 and key confirmation

The two words in the code are the SPAKE2 password; the nameplate is not secret and is used only to route the clients. The sender uses SPAKE2 role A with identities `eclip sender` and `eclip receiver`; the receiver uses role B with the same identities. A wrong code produces different shared secrets.

Each side derives two independent 32-byte keys from the SPAKE2 shared secret using HKDF-SHA256. Both use the salt `eclip/v2/<nameplate>`. The payload-key info is `eclip/v2/payload-key`; the confirmation-key info is `eclip/v2/confirmation-key`.

A confirmation is HMAC-SHA256 over `eclip/v2/key-confirmation/<role>`, using the confirmation key. The role is `sender` or `receiver`; peers verify the other role's confirmation with a constant-time comparison. Confirmation values are base64-encoded in the `payload` field. A client never sends a payload after a confirmation that does not match. The receiver still sends its own confirmation, so that the sender sees the failure and sends `pake-failed`.

The relay sees only SPAKE2 messages and confirmation MACs. It does not get the password or a verifier that permits an offline dictionary check.

## End-to-end messages

The two clients send these messages to each other inside `message`. The relay does not read them. The order is:

1. The sender sends `payloadType` `"pake"` with SPAKE2 message A.
2. The receiver sends `"pake"` with SPAKE2 message B.
3. The sender sends `"confirm"` with its key confirmation.
4. The receiver sends `"confirm"` with its key confirmation.
5. The sender sends `"payload"` with the base64-encoded encrypted envelope. The relay forwards it and deletes the room.

If a key confirmation fails, the client stops and sends no payload.

## Encrypted payload envelope

The sender encrypts the plaintext with ChaCha20-Poly1305 and the 32-byte payload key from SPAKE2. Each payload key encrypts exactly one message, so a random nonce is safe. The envelope is the 12-byte random nonce, then the ciphertext, then the 16-byte authentication tag. The sender base64-encodes the envelope into the `payload` field. The receiver takes the first 12 bytes as the nonce and decrypts the rest.

Both sides use `eclip/v2/<nameplate>` as the associated data. This binds the encrypted payload to this protocol version and room nameplate. Decryption fails if the nonce, ciphertext, tag, protocol version, nameplate, or key has changed.
