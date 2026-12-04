"""Authenticated encryption for one payload per derived key."""

import re
import secrets

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305

from . import protocol
from .wordlist import _NAMEPLATE

_NONCE_LENGTH = 12
_TAG_LENGTH = 16


class DecryptionError(ValueError):
    """Raised when an encrypted payload cannot be authenticated."""


def _associated_data(nameplate: str) -> bytes:
    if re.fullmatch(_NAMEPLATE, nameplate) is None:
        raise ValueError("nameplate must be a positive decimal string")
    return f"eclip/v{protocol.VERSION}/{nameplate}".encode("ascii")


def encrypt(key: bytes, plaintext: bytes, nameplate: str) -> bytes:
    """Encrypt one payload, returning its nonce followed by ciphertext and tag.

    The key must be used for exactly one payload.
    """
    nonce = secrets.token_bytes(_NONCE_LENGTH)
    ciphertext = ChaCha20Poly1305(key).encrypt(nonce, plaintext, _associated_data(nameplate))
    return nonce + ciphertext


def decrypt(key: bytes, envelope: bytes, nameplate: str) -> bytes:
    """Authenticate and decrypt a nonce-prefixed payload envelope."""
    associated_data = _associated_data(nameplate)
    if len(envelope) < _NONCE_LENGTH + _TAG_LENGTH:
        raise DecryptionError("ciphertext authentication failed")

    nonce, ciphertext = envelope[:_NONCE_LENGTH], envelope[_NONCE_LENGTH:]
    try:
        return ChaCha20Poly1305(key).decrypt(nonce, ciphertext, associated_data)
    except InvalidTag:
        raise DecryptionError("ciphertext authentication failed") from None
