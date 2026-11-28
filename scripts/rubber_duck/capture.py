"""Debug capture: record each duck interaction under the working directory.

Off unless ``--capture`` or ``RUBBER_DUCK_CAPTURE`` switches it on. When on, every review writes one entry
directory:

    .steves-rubber-duck/<change>/<UTC timestamp>-<kind>/
        call.json            what was called, how it was routed, every attempt
        packet.md            the review packet exactly as received on stdin
        output.<txt|json>    what the router printed
        NN-<tool>-<model>.md one file per reviewer that returned a critique

``<change>`` is the current git branch unless ``--change`` or
``RUBBER_DUCK_CAPTURE_CHANGE`` names it. The capture root is private to the user and gets a ``.gitignore`` of
``*``, so packets, which can hold unpublished code, never reach a commit or
another account by accident. A capture that cannot be written warns on stderr
and never changes the review's result or exit code.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from rubber_duck.common import Attempt, ReviewResult


CAPTURE_DIR_NAME = ".steves-rubber-duck"

CAPTURE_ENV = "RUBBER_DUCK_CAPTURE"

CHANGE_ENV = "RUBBER_DUCK_CAPTURE_CHANGE"

# Captures can hold unpublished code, so only the owner may read them.
PRIVATE_DIR_MODE = 0o700

# Keeps every path component well inside the 255-byte filesystem limit.
MAX_NAME_LENGTH = 120

# Values of RUBBER_DUCK_CAPTURE that switch capture on.
TRUTHY = ("1", "true", "yes", "on")

# Change name used outside a git work tree or when the branch cannot be read.
NO_CHANGE = "no-change"

# Bound on the git calls that name the change; capture must never stall a review.
GIT_TIMEOUT_SECONDS = 5

# Entry directories sort chronologically and stay valid on every filesystem.
TIMESTAMP_FORMAT = "%Y%m%dT%H%M%SZ"

UNSAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def capture_enabled(flag: bool | None = None) -> bool:
    """Return whether capture is on: the flag wins, else ``RUBBER_DUCK_CAPTURE``."""

    if flag is not None:
        return flag
    return os.environ.get(CAPTURE_ENV, "").strip().lower() in TRUTHY


def safe_name(value: str) -> str:
    """Collapse a branch or change name into one safe path component."""

    cleaned = UNSAFE_NAME_RE.sub("-", value).strip("-.")[:MAX_NAME_LENGTH].rstrip("-.")
    return cleaned or NO_CHANGE


def _git(cwd: Path, *args: str) -> str | None:
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=GIT_TIMEOUT_SECONDS,
            check=False,
        )
    except (subprocess.SubprocessError, OSError):
        return None
    output = result.stdout.strip()
    return output if result.returncode == 0 and output else None


def detect_change(cwd: Path) -> str:
    """Name the change from the git branch, or the short commit when detached."""

    # symbolic-ref also names a branch with no commits yet, and fails when detached.
    branch = _git(cwd, "symbolic-ref", "--short", "-q", "HEAD")
    if branch is None:
        commit = _git(cwd, "rev-parse", "--short", "HEAD")
        branch = f"detached-{commit}" if commit else None
    return safe_name(branch) if branch else NO_CHANGE


def _write(path: Path, text: str) -> None:
    """Write through a temporary sibling so a reader never sees a partial file."""

    # A unique temporary name per writer, so concurrent first runs cannot race,
    # and mkstemp creates it readable by the owner only.
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", errors="replace") as stream:
            stream.write(text)
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


def _ensure_root(root: Path) -> None:
    root.mkdir(mode=PRIVATE_DIR_MODE, parents=True, exist_ok=True)
    root.chmod(PRIVATE_DIR_MODE)
    ignore = root / ".gitignore"
    if not ignore.exists():
        _write(ignore, "# Steve's Rubber Duck debug captures: never commit these.\n*\n")


def _entry_dir(change_dir: Path, started: datetime, kind: str) -> Path:
    """Create a fresh entry directory, suffixing it when two runs share a second."""

    # Created once up front, so FileExistsError below can only mean the entry
    # itself exists; a dangling symlink here raises instead of looping forever.
    change_dir.mkdir(exist_ok=True)
    stem = f"{started.strftime(TIMESTAMP_FORMAT)}-{kind}"
    suffix = 1
    while True:
        candidate = change_dir / (stem if suffix == 1 else f"{stem}-{suffix}")
        try:
            candidate.mkdir()
            return candidate
        except FileExistsError:
            suffix += 1


def _review_file(index: int, result: ReviewResult, role: str) -> tuple[str, str]:
    name = safe_name(f"{index:02d}-{role}-{result.reviewer}-{result.model or 'cli-default'}") + ".md"
    header = (
        f"<!-- Reviewer: {result.reviewer} | Family: {result.family} | Model: {result.model or 'CLI default'} | "
        f"Tier: {result.tier} | Effort: {result.effort or 'n/a'} | Independence: {result.independence} -->\n\n"
    )
    return name, header + result.review + "\n"


def write_capture(
    *,
    change: str | None,
    started: datetime,
    call: dict[str, Any],
    packet: str,
    reviews: list[tuple[str, ReviewResult]],
    attempts: list[Attempt],
    output: str,
    output_format: str,
    exit_code: int,
) -> Path | None:
    """Write one capture entry, returning its directory, or ``None`` on failure.

    Args:
        change: Change name from ``--change``, or ``None`` to fall back to
            ``RUBBER_DUCK_CAPTURE_CHANGE`` and then the git branch.
        started: UTC time the review began, which names the entry.
        call: What was called and how it resolved, recorded in ``call.json``.
        packet: Review packet exactly as received.
        reviews: ``(role, result)`` for each critique, in report order. The role
            is ``reviewer`` for an independent duck and ``fallback`` for a
            fresh-session review of the caller's own tool.
        attempts: Every failed or stepped-down attempt.
        output: What the router printed on stdout.
        output_format: ``text`` or ``json``, which names the output file.
        exit_code: The router's exit code.
    """

    finished = datetime.now(timezone.utc)
    try:
        # Inside the guard: the working directory may have gone during the review.
        cwd = Path.cwd()
        root = cwd / CAPTURE_DIR_NAME
        _ensure_root(root)
        change = (change or os.environ.get(CHANGE_ENV, "")).strip()
        change_name = safe_name(change) if change else detect_change(cwd)
        entry = _entry_dir(root / change_name, started, call.get("kind", "review"))

        files: list[dict[str, Any]] = []
        for index, (role, result) in enumerate(reviews, start=1):
            name, body = _review_file(index, result, role)
            _write(entry / name, body)
            metadata = asdict(result)
            metadata.pop("review")
            files.append({"file": name, "role": role, **metadata})

        _write(entry / "packet.md", packet)
        _write(entry / f"output.{'json' if output_format == 'json' else 'txt'}", output + "\n")
        record = {
            **call,
            "change": change_name,
            "cwd": str(cwd),
            "started": started.isoformat(),
            "finished": finished.isoformat(),
            "duration_seconds": round((finished - started).total_seconds(), 3),
            "exit_code": exit_code,
            "packet_bytes": len(packet.encode("utf-8", errors="replace")),
            "reviews": files,
            "attempts": [asdict(item) for item in attempts],
        }
        _write(entry / "call.json", json.dumps(record, ensure_ascii=False, indent=2) + "\n")
    except (OSError, UnicodeError) as exc:
        print(f"⚠️🦆 Capture not written: {exc}", file=sys.stderr)
        return None
    print(f"📼🦆 Captured to {entry}", file=sys.stderr)
    return entry
