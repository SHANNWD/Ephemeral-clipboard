import subprocess
import sys

import pytest

from eclip.cli import build_parser
from eclip.client import DEFAULT_RELAY_URL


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


def test_stdio_flags_are_opt_in() -> None:
    parser = build_parser()
    assert not parser.parse_args(["send"]).stdin
    assert parser.parse_args(["send", "--stdin"]).stdin
    assert not parser.parse_args(["receive", "7-guitar-orbit"]).stdout
    assert parser.parse_args(["receive", "--stdout", "7-guitar-orbit"]).stdout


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


def test_relay_defaults_to_the_builtin_relay_without_the_variable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ECLIP_RELAY", raising=False)
    assert build_parser().parse_args(["send"]).relay == DEFAULT_RELAY_URL
    assert build_parser().parse_args(["receive", "7-guitar-orbit"]).relay == DEFAULT_RELAY_URL


def test_relay_reads_the_eclip_relay_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ECLIP_RELAY", "wss://relay.example")
    assert build_parser().parse_args(["send"]).relay == "wss://relay.example"
    assert build_parser().parse_args(["receive", "7-guitar-orbit"]).relay == "wss://relay.example"


def test_relay_flag_overrides_the_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ECLIP_RELAY", "wss://relay.example")
    args = build_parser().parse_args(["send", "--relay", "wss://flag.example"])
    assert args.relay == "wss://flag.example"
    args = build_parser().parse_args(["receive", "7-guitar-orbit", "--relay", "wss://flag.example"])
    assert args.relay == "wss://flag.example"


def test_relay_help_mentions_the_variable(capsys: pytest.CaptureFixture[str]) -> None:
    # The flag lives on the subcommands, so the subparser help is what matters.
    for argv in (["send", "--help"], ["receive", "--help"]):
        with pytest.raises(SystemExit):
            build_parser().parse_args(argv)
        assert "ECLIP_RELAY" in capsys.readouterr().out


def test_receive_prompts_for_the_code_when_omitted(monkeypatch: pytest.MonkeyPatch) -> None:
    import eclip.cli as cli

    prompted: list[str] = []
    seen: list[tuple[str, str]] = []

    def fake_getpass(prompt: str = "") -> str:
        prompted.append(prompt)
        return "7-guitar-orbit"

    async def fake_receive(code: str, relay_url: str) -> None:
        seen.append((code, relay_url))

    monkeypatch.setattr("getpass.getpass", fake_getpass)
    monkeypatch.setattr(cli, "receive_clipboard", fake_receive)
    # Keep the default-relay assertion stable when the caller has ECLIP_RELAY set.
    monkeypatch.delenv("ECLIP_RELAY", raising=False)

    cli.main(["receive"])

    assert prompted == ["Pairing code: "]
    assert seen == [("7-guitar-orbit", DEFAULT_RELAY_URL)]


def test_receive_still_accepts_the_code_argument(monkeypatch: pytest.MonkeyPatch) -> None:
    import eclip.cli as cli

    def fail_prompt(prompt: str = "") -> str:
        raise AssertionError("getpass must not be called when the code is an argument")

    seen: list[tuple[str, str]] = []

    async def fake_receive(code: str, relay_url: str) -> None:
        seen.append((code, relay_url))

    monkeypatch.setattr("getpass.getpass", fail_prompt)
    monkeypatch.setattr(cli, "receive_clipboard", fake_receive)

    cli.main(["receive", "7-guitar-orbit", "--relay", "wss://relay.example"])

    assert seen == [("7-guitar-orbit", "wss://relay.example")]


def test_receive_rejects_an_invalid_code_from_the_prompt(monkeypatch: pytest.MonkeyPatch) -> None:
    import eclip.cli as cli

    monkeypatch.setattr("getpass.getpass", lambda prompt="": "not-a-code")

    with pytest.raises(SystemExit, match="Invalid pairing code"):
        cli.main(["receive"])


def test_receive_reports_a_clean_error_when_the_prompt_is_cancelled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import eclip.cli as cli

    def eof(prompt: str = "") -> str:
        raise EOFError

    monkeypatch.setattr("getpass.getpass", eof)

    with pytest.raises(SystemExit, match="No pairing code given"):
        cli.main(["receive"])


def test_receive_help_mentions_the_prompt(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        build_parser().parse_args(["receive", "--help"])
    assert "prompt" in capsys.readouterr().out
