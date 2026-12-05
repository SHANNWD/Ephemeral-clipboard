import argparse
import asyncio
import getpass
import math
import os
import sys
from collections.abc import Callable, Sequence
from typing import TypeVar

from . import __version__, protocol
from .client import DEFAULT_RELAY_URL, ClientError, receive_clipboard, send_clipboard
from .relay import Relay, serve

T = TypeVar("T", int, float)


def _positive(kind: Callable[[str], T]) -> Callable[[str], T]:
    def parse(text: str) -> T:
        value = kind(text)
        # isfinite refuses nan (which passes "<= 0") and inf (which turns the limit off)
        if not (math.isfinite(value) and value > 0):
            raise argparse.ArgumentTypeError(f"must be a finite number above zero, got {text}")
        return value

    return parse


def _port(text: str) -> int:
    port = int(text)
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError(f"must be from 1 to 65535, got {text}")
    return port


def _default_relay() -> str:
    """Relay used when ``--relay`` is absent: ``$ECLIP_RELAY`` or the built-in default.

    Read at parser-build time so the variable is honoured per invocation. An
    explicit ``--relay`` still wins, because a command-line value overrides an
    argument default.
    """
    return os.environ.get("ECLIP_RELAY") or DEFAULT_RELAY_URL


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="eclip",
        description="Send a secret from one computer to another.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    send_parser = subparsers.add_parser("send", help="Send the clipboard contents.")
    send_parser.add_argument("--stdin", action="store_true", help="Read UTF-8 text from stdin.")
    send_parser.add_argument(
        "--relay",
        default=_default_relay(),
        help="WebSocket relay URL. Defaults to $ECLIP_RELAY, then the built-in relay.",
    )
    receive_parser = subparsers.add_parser("receive", help="Receive a secret.")
    receive_parser.add_argument(
        "code",
        nargs="?",
        help=(
            "The short eclip code. Asked at a prompt when omitted, "
            "so it stays out of shell history."
        ),
    )
    receive_parser.add_argument("--stdout", action="store_true", help="Write the secret to stdout.")
    receive_parser.add_argument(
        "--relay",
        default=_default_relay(),
        help="WebSocket relay URL. Defaults to $ECLIP_RELAY, then the built-in relay.",
    )
    serve_parser = subparsers.add_parser("serve", help="Run the relay.")
    serve_parser.add_argument("--host", default="0.0.0.0")
    serve_parser.add_argument("--port", type=_port, default=8765)
    serve_parser.add_argument(
        "--ttl", type=_positive(float), default=300, help="Connection lifetime in seconds."
    )
    serve_parser.add_argument("--max-rooms", type=_positive(int), default=1000)
    serve_parser.add_argument("--max-ip-connections", type=_positive(int), default=20)
    serve_parser.add_argument(
        "--max-message", type=_positive(int), default=protocol.MAX_MESSAGE, help="In bytes."
    )
    return parser


def _resolve_code(code: str | None) -> str:
    """Return the code given on the command line, or ask for it without echoing.

    Passing the code as an argument puts it in the shell history and shows it in
    the process list while the command runs. Asking with ``getpass`` keeps it
    out of both. An explicit argument still wins, so scripted use is unchanged.
    """
    if code is not None:
        return code
    try:
        return getpass.getpass("Pairing code: ")
    except EOFError:
        # Ctrl+D or a closed stdin at the prompt: fail like every other CLI
        # error instead of letting a traceback escape.
        raise ClientError("No pairing code given.") from None


def main(argv: Sequence[str] | None = None) -> None:
    args = build_parser().parse_args(argv)

    try:
        if args.command == "send":
            asyncio.run(send_clipboard(args.relay, source=sys.stdin.buffer if args.stdin else None))
        elif args.command == "receive":
            code = _resolve_code(args.code)
            if args.stdout:
                asyncio.run(receive_clipboard(code, args.relay, output=sys.stdout.buffer))
            else:
                asyncio.run(receive_clipboard(code, args.relay))
        elif args.command == "serve":
            relay = Relay(args.ttl, args.max_rooms, args.max_ip_connections, args.max_message)
            asyncio.run(serve(args.host, args.port, relay))
    except ClientError as error:
        sys.exit(f"eclip: {error}")


if __name__ == "__main__":
    main()
