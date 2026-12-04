import pytest

from eclip import protocol
from eclip.crypto import DecryptionError, decrypt, encrypt


def test_encrypt_decrypt_round_trip() -> None:
    key = bytes(range(32))
    plaintext = b"a secret payload"

    envelope = encrypt(key, plaintext, "7")

    assert len(envelope) == 12 + len(plaintext) + 16
    assert decrypt(key, envelope, "7") == plaintext


@pytest.mark.parametrize("index", range(12 + len(b"a secret payload") + 16))
def test_tampering_with_nonce_or_ciphertext_is_rejected(index: int) -> None:
    key = bytes(range(32))
    envelope = bytearray(encrypt(key, b"a secret payload", "7"))
    envelope[index] ^= 1

    with pytest.raises(DecryptionError, match="ciphertext authentication failed"):
        decrypt(key, bytes(envelope), "7")


def test_wrong_nameplate_is_rejected() -> None:
    key = bytes(range(32))
    envelope = encrypt(key, b"a secret payload", "7")

    with pytest.raises(DecryptionError, match="ciphertext authentication failed"):
        decrypt(key, envelope, "8")


def test_wrong_protocol_version_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    key = bytes(range(32))
    envelope = encrypt(key, b"a secret payload", "7")
    monkeypatch.setattr(protocol, "VERSION", protocol.VERSION + 1)

    with pytest.raises(DecryptionError, match="ciphertext authentication failed"):
        decrypt(key, envelope, "7")


def test_wrong_key_is_rejected() -> None:
    key = bytes(range(32))
    envelope = encrypt(key, b"a secret payload", "7")

    with pytest.raises(DecryptionError, match="ciphertext authentication failed"):
        decrypt(bytes(reversed(range(32))), envelope, "7")


def test_authentication_error_does_not_expose_plaintext_or_key() -> None:
    key = b"secret-key-material-0123456789ab"
    plaintext = b"private plaintext"
    envelope = bytearray(encrypt(key, plaintext, "7"))
    envelope[-1] ^= 1

    with pytest.raises(DecryptionError) as exc_info:
        decrypt(key, bytes(envelope), "7")

    error_message = str(exc_info.value)
    assert plaintext.decode() not in error_message
    assert key.decode() not in error_message


def test_malformed_envelope_fails_without_exposing_sensitive_values() -> None:
    key = b"secret-key-material-0123456789ab"
    plaintext = b"private plaintext"

    with pytest.raises(DecryptionError) as exc_info:
        decrypt(key, b"too short", "7")

    error_message = str(exc_info.value)
    assert plaintext.decode() not in error_message
    assert key.decode() not in error_message


@pytest.mark.parametrize("nameplate", ("0", "07", "-1", "room", "７"))
def test_invalid_nameplate_is_rejected(nameplate: str) -> None:
    with pytest.raises(ValueError, match="nameplate"):
        encrypt(bytes(range(32)), b"payload", nameplate)
