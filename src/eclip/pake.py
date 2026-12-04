"""SPAKE2 key agreement and explicit peer key confirmation."""

import hmac
from dataclasses import dataclass
from enum import StrEnum
from typing import cast

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from spake2 import SPAKE2_A, SPAKE2_B

from . import protocol
from .wordlist import parse_code

_SENDER_ID = b"eclip sender"
_RECEIVER_ID = b"eclip receiver"
_LABEL = f"eclip/v{protocol.VERSION}"


class Role(StrEnum):
    SENDER = "sender"
    RECEIVER = "receiver"


@dataclass(frozen=True)
class PakeKeys:
    payload_key: bytes
    confirmation_key: bytes


class PakeSession:
    """One side of a SPAKE2 exchange for a human-readable eclip code."""

    def __init__(self, code: str, role: Role) -> None:
        nameplate, first_word, second_word = parse_code(code)
        password = f"{first_word}-{second_word}".encode("ascii")
        if role is Role.SENDER:
            self._session = SPAKE2_A(
                password,
                idA=_SENDER_ID,
                idB=_RECEIVER_ID,
            )
        else:
            self._session = SPAKE2_B(
                password,
                idA=_SENDER_ID,
                idB=_RECEIVER_ID,
            )

        self.role = role
        self._salt = f"{_LABEL}/{nameplate}".encode("ascii")
        self._started = False
        self._keys: PakeKeys | None = None

    def start(self) -> bytes:
        """Create this party's SPAKE2 message. Can be called only once."""
        if self._started:
            raise RuntimeError("SPAKE2 session already started")
        self._started = True
        return cast(bytes, self._session.start())

    def finish(self, peer_message: bytes) -> PakeKeys:
        """Complete SPAKE2 and derive separate payload and confirmation keys."""
        if not self._started:
            raise RuntimeError("SPAKE2 session has not started")
        if self._keys is not None:
            raise RuntimeError("SPAKE2 session already finished")

        shared_secret = self._session.finish(peer_message)
        self._keys = PakeKeys(
            payload_key=self._derive(shared_secret, f"{_LABEL}/payload-key".encode()),
            confirmation_key=self._derive(shared_secret, f"{_LABEL}/confirmation-key".encode()),
        )
        return self._keys

    def confirmation(self) -> bytes:
        """Return this party's role-bound HMAC key confirmation."""
        keys = self._require_keys()
        message = f"{_LABEL}/key-confirmation/{self.role.value}".encode()
        return hmac.digest(keys.confirmation_key, message, "sha256")

    def verify_confirmation(self, peer_role: Role, confirmation: bytes) -> bool:
        """Verify the peer's role-bound confirmation in constant time."""
        if peer_role is self.role:
            raise ValueError("peer role must be different from local role")
        keys = self._require_keys()
        message = f"{_LABEL}/key-confirmation/{peer_role.value}".encode()
        expected = hmac.digest(keys.confirmation_key, message, "sha256")
        return hmac.compare_digest(expected, confirmation)

    def _require_keys(self) -> PakeKeys:
        if self._keys is None:
            raise RuntimeError("SPAKE2 session has not finished")
        return self._keys

    def _derive(self, shared_secret: bytes, info: bytes) -> bytes:
        return HKDF(
            algorithm=hashes.SHA256(),
            length=32,
            salt=self._salt,
            info=info,
        ).derive(shared_secret)
