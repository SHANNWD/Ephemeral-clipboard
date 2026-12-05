import hmac

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from eclip.pake import PakeKeys, PakeSession, Role


def exchange(
    sender_code: str,
    receiver_code: str,
) -> tuple[PakeSession, PakeSession, PakeKeys, PakeKeys]:
    sender = PakeSession(sender_code, Role.SENDER)
    receiver = PakeSession(receiver_code, Role.RECEIVER)
    sender_message = sender.start()
    receiver_message = receiver.start()
    sender_keys = sender.finish(receiver_message)
    receiver_keys = receiver.finish(sender_message)
    return sender, receiver, sender_keys, receiver_keys


def test_matching_code_derives_keys_and_confirms_both_roles() -> None:
    sender, receiver, sender_keys, receiver_keys = exchange("7-guitar-orbit", "7-guitar-orbit")

    with sender_keys, receiver_keys:
        assert sender_keys.payload_key.copy_bytes() == receiver_keys.payload_key.copy_bytes()
        assert (
            sender_keys.confirmation_key.copy_bytes() == receiver_keys.confirmation_key.copy_bytes()
        )
        assert sender_keys.payload_key.copy_bytes() != sender_keys.confirmation_key.copy_bytes()
        assert sender.verify_confirmation(Role.RECEIVER, receiver.confirmation())
        assert receiver.verify_confirmation(Role.SENDER, sender.confirmation())


def test_wrong_code_fails_key_confirmation() -> None:
    sender, receiver, sender_keys, receiver_keys = exchange("7-guitar-orbit", "7-orbit-guitar")

    with sender_keys, receiver_keys:
        assert not sender.verify_confirmation(Role.RECEIVER, receiver.confirmation())
        assert not receiver.verify_confirmation(Role.SENDER, sender.confirmation())


def test_labels_match_the_protocol_spec(monkeypatch: pytest.MonkeyPatch) -> None:
    # Pins the wire labels in docs/PROTOCOL.md, which both sides of every other test share.
    secret = bytes(range(32))
    session = PakeSession("7-guitar-orbit", Role.SENDER)
    session.start()
    monkeypatch.setattr(session._session, "finish", lambda _: secret)
    keys = session.finish(b"peer")

    def hkdf(info: bytes) -> bytes:
        kdf = HKDF(algorithm=hashes.SHA256(), length=32, salt=b"eclip/v2/7", info=info)
        return kdf.derive(secret)

    with keys:
        assert keys.payload_key.copy_bytes() == hkdf(b"eclip/v2/payload-key")
        assert keys.confirmation_key.copy_bytes() == hkdf(b"eclip/v2/confirmation-key")
        assert session.confirmation() == hmac.digest(
            keys.confirmation_key.copy_bytes(),
            b"eclip/v2/key-confirmation/sender",
            "sha256",
        )


def test_nameplate_is_bound_to_derived_keys() -> None:
    sender, receiver, sender_keys, receiver_keys = exchange("7-guitar-orbit", "8-guitar-orbit")

    with sender_keys, receiver_keys:
        assert not sender.verify_confirmation(Role.RECEIVER, receiver.confirmation())


def test_invalid_code_is_rejected() -> None:
    with pytest.raises(ValueError, match="unknown word"):
        PakeSession("7-guitar-notaword", Role.SENDER)


def test_exchange_methods_enforce_session_order() -> None:
    session = PakeSession("7-guitar-orbit", Role.SENDER)

    with pytest.raises(RuntimeError, match="has not started"):
        session.finish(b"")
    with pytest.raises(RuntimeError, match="has not finished"):
        session.confirmation()

    session.start()
    with pytest.raises(RuntimeError, match="already started"):
        session.start()
