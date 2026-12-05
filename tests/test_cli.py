import subprocess
import sys

import pytest

from eclip.cli import build_parser


def test_help_lists_subcommands() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "eclip.cli", "--help"],
        check=True,
        capture_output=True,
        text=True,
    )

    assert "send" in result.stdout
    assert "receive" in result.stdout
    assert "serve" in result.stdout


def test_send_and_receive_accept_relay_url() -> None:
    args = build_parser().parse_args(["send", "--relay", "ws://127.0.0.1:8765"])
    assert args.relay == "ws://127.0.0.1:8765"

    args = build_parser().parse_args(
        ["receive", "7-guitar-orbit", "--relay", "wss://relay.example"]
    )
    assert args.relay == "wss://relay.example"


def test_invalid_receive_code_prints_a_safe_error() -> None:
    from eclip.cli import main

    with pytest.raises(SystemExit, match="Invalid pairing code"):
        main(["receive", "not-a-code"])


def test_serve_limits_must_be_above_zero() -> None:
    for flag in ("--ttl", "--max-rooms", "--max-ip-connections", "--max-message"):
        with pytest.raises(SystemExit):
            build_parser().parse_args(["serve", flag, "0"])
    for text in ("-1", "nan", "inf"):
        with pytest.raises(SystemExit):
            build_parser().parse_args(["serve", "--ttl", text])
    for port in ("0", "65536", "http"):
        with pytest.raises(SystemExit):
            build_parser().parse_args(["serve", "--port", port])
    args = build_parser().parse_args(["serve", "--ttl", "0.5", "--max-rooms", "3"])
    assert (args.ttl, args.max_rooms, args.port) == (0.5, 3, 8765)
