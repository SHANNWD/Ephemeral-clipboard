"""User-facing output must be plain ASCII so non-UTF-8 consoles can print it (#47).

The countdown used a Unicode ellipsis, which came out as a replacement character
when stdout was redirected on Windows and cannot be encoded by some code pages.
The source check below covers every display string in the two user-facing
modules, not only the one that was broken.
"""

from __future__ import annotations

from pathlib import Path

import pytest

USER_FACING_MODULES = ("client.py", "cli.py")


@pytest.mark.parametrize("module", USER_FACING_MODULES)
def test_user_facing_module_source_is_ascii(module: str) -> None:
    source = (Path(__file__).parent.parent / "src" / "eclip" / module).read_text(encoding="utf-8")
    offenders = [
        (number, line.strip())
        for number, line in enumerate(source.splitlines(), 1)
        if any(ord(char) > 127 for char in line)
    ]
    assert offenders == [], f"{module} contains non-ASCII characters: {offenders}"


@pytest.mark.parametrize("doc", ["README.md", "docs/project-plan.md"])
def test_docs_quote_the_ascii_countdown(doc: str) -> None:
    """Docs must quote the line the program actually prints (#47 review)."""
    text = (Path(__file__).parent.parent / doc).read_text(encoding="utf-8")
    assert "Waiting for receiver" in text, doc
    for line in text.splitlines():
        if "Waiting for receiver" in line:
            line.encode("ascii")  # the quoted line must be printable on any code page


def test_waiting_line_literal_is_ascii() -> None:
    """Read the real countdown literal out of the source rather than rebuilding it."""
    source = (Path(__file__).parent.parent / "src" / "eclip" / "client.py").read_text(
        encoding="utf-8"
    )
    lines = [line for line in source.splitlines() if "Waiting for receiver" in line]
    assert len(lines) == 1, lines
    line = lines[0]
    line.encode("ascii")  # raises UnicodeEncodeError if a non-ASCII character sneaks in
    assert "Waiting for receiver..." in line
    assert "\u2026" not in line and "…" not in line
