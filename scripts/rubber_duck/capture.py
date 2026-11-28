"""Debug capture: record each duck interaction in one predictable place.

Off unless ``--capture`` or ``RUBBER_DUCK_CAPTURE`` switches it on. When on,
every review writes one entry directory under the top level of the git repo
being reviewed, or under the home directory when the duck runs outside a repo,
so captures never spread across the filesystem:

    <repo or ~>/.steves-rubber-duck/<change>/<UTC timestamp>-<kind>/
        summary.md            readable account: where, which change, who reviewed
        call.json             the same, machine-readable, with every attempt
        packet.md             the review packet exactly as received on stdin
        output.<txt|json>     what the router printed
        NN-<role>-<tool>-<model>.md  one file per reviewer that replied

``<change>`` is ``--change`` when given, else the current git branch. Every
entry records the repo, working directory, branch, commit and whether the tree
had uncommitted changes, so it explains itself wherever it lands. The capture
root is private to the user and carries a ``.gitignore`` of ``*``, so
packets, which can hold unpublished code, never reach a commit or another
account by accident. A capture that cannot be written warns on stderr and never
changes the review's result or exit code.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from rubber_duck import process
from rubber_duck.common import Attempt, ReviewResult
from rubber_duck.constants import (
    CAPTURE_DIR_MODE,
    CAPTURE_DIR_NAME,
    CAPTURE_ENV,
    MAX_NAME_LENGTH,
    NO_REPO,
    TRUTHY_VALUES,
)

# Characters of the packet's first line kept as its goal in summary.md.
GOAL_PREVIEW_CHARS = 200

# Bound on the git calls that name the change; capture must never stall a review.
GIT_TIMEOUT_SECONDS = 5

# Decimal places kept on duration_seconds in call.json: millisecond resolution.
DURATION_DECIMALS = 3

# Entry directories sort chronologically and stay valid on every filesystem.
TIMESTAMP_FORMAT = "%Y%m%dT%H%M%SZ"

UNSAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def capture_enabled(flag: bool | None = None) -> bool:
    """Decide whether this run records a capture.

    Args:
        flag: ``--capture`` (``True``), ``--no-capture`` (``False``), or
            ``None`` when neither was passed.

    Returns:
        The flag when given, else whether ``RUBBER_DUCK_CAPTURE`` holds one of
        ``TRUTHY_VALUES``.
    """

    if flag is not None:
        return flag
    return os.environ.get(CAPTURE_ENV, "").strip().lower() in TRUTHY_VALUES


def safe_name(value: str) -> str:
    """Collapse a branch, change or file name into one safe path component.

    Args:
        value: Any text, such as ``feat/9-contexts``.

    Returns:
        The text with unsafe runs replaced by ``-`` and cut to
        ``MAX_NAME_LENGTH``, or ``NO_REPO`` when nothing safe remains.
    """

    cleaned = UNSAFE_NAME_RE.sub("-", value).strip("-.")[:MAX_NAME_LENGTH].rstrip("-.")
    return cleaned or NO_REPO


def _git_output(cwd: Path, *args: str) -> str | None:
    """Run one read-only git query through the router's bounded process runner.

    One wrapper because ``git_context`` asks several questions, and each must
    treat a missing git, a timeout or undecodable output as "unknown" rather
    than fail the capture.

    Args:
        cwd: Directory to ask git about.
        *args: Git arguments, such as ``("rev-parse", "--show-toplevel")``.

    Returns:
        Standard output without its trailing newline, which is ``""`` when git
        succeeded silently, or ``None`` when git failed.
    """

    try:
        # --no-optional-locks: never contend with the user's own git commands.
        result = process.run_process(
            ["git", "--no-optional-locks", *args], cwd=cwd, timeout_seconds=GIT_TIMEOUT_SECONDS
        )
    except (subprocess.SubprocessError, OSError, UnicodeError):
        return None
    return result.stdout.rstrip("\r\n") if result.returncode == 0 else None


def git_context(cwd: Path) -> dict[str, Any]:
    """Describe the change under review from git.

    ``symbolic-ref`` names the branch, including one with no commits yet, and
    fails on a detached HEAD, where the change is named ``detached-<sha>``.

    Args:
        cwd: Directory the duck ran from.

    Returns:
        ``repo`` (top-level path or ``None``), ``branch``, ``head`` (short
        sha), ``head_subject``, ``dirty`` (uncommitted changes, ``None`` when
        unknown) and ``change``, the safe name the entry is filed under.
    """

    repo = _git_output(cwd, "rev-parse", "--show-toplevel") or None
    if repo is None:
        return {"repo": None, "branch": None, "head": None, "head_subject": None, "dirty": None, "change": NO_REPO}
    branch = _git_output(cwd, "symbolic-ref", "--short", "-q", "HEAD") or None
    head = _git_output(cwd, "rev-parse", "--short", "HEAD") or None
    status = _git_output(cwd, "status", "--porcelain")
    if branch:
        change = safe_name(branch)
    elif head:
        change = safe_name(f"detached-{head}")
    else:
        change = NO_REPO
    return {
        "repo": repo,
        "branch": branch,
        "head": head,
        "head_subject": (_git_output(cwd, "log", "-1", "--format=%s") or None) if head else None,
        # git status prints nothing for a clean tree; None means it failed.
        "dirty": None if status is None else bool(status),
        "change": change,
    }


def capture_root(context: dict[str, Any]) -> Path:
    """Return where captures live: the repo's top level, else the home directory.

    Args:
        context: Result of ``git_context``.

    Returns:
        The ``.steves-rubber-duck`` directory to write under.

    Raises:
        OSError: If there is no repo and no usable home directory. An unset or
            empty ``HOME`` would otherwise resolve to the working directory,
            scattering captures across the filesystem.
    """

    if context["repo"]:
        return Path(context["repo"]) / CAPTURE_DIR_NAME
    # Python resolves an empty HOME to "." or "/" depending on version.
    if os.environ.get("HOME") == "":
        raise OSError("no home directory to capture into: HOME is empty")
    try:
        home = Path.home()
    except RuntimeError as exc:
        raise OSError(f"no home directory to capture into: {exc}") from exc
    if not home.is_absolute():
        raise OSError(f"no home directory to capture into: {home} is not absolute")
    return home / CAPTURE_DIR_NAME


def _refuse_symlink(path: Path) -> None:
    """Refuse a symlink where a capture directory or file belongs.

    A repo under review could plant ``.steves-rubber-duck`` as a link to
    anywhere, and following it would chmod that target and write packets there.

    Args:
        path: Path about to be created or written.

    Raises:
        OSError: If the path is a symlink, live or dangling.
    """

    if path.is_symlink():
        raise OSError(f"refusing to follow a symlink in the capture path: {path}")


def _write(path: Path, text: str) -> None:
    """Write a file atomically and readable by the owner only.

    Each writer gets a unique ``mkstemp`` sibling, so concurrent runs cannot
    collide, and a reader never sees a partial file.

    Args:
        path: Destination file.
        text: Content, encoded as UTF-8 with unencodable characters replaced.

    Raises:
        OSError: If the file cannot be written; the temporary file is removed.
    """

    handle, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", errors="replace") as stream:
            stream.write(text)
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


def _ensure_root(root: Path) -> None:
    """Create the capture root, owner-only, with a ``.gitignore`` of ``*``.

    Args:
        root: The ``.steves-rubber-duck`` directory.

    Raises:
        OSError: If it cannot be created, is a symlink, or exists as something
            other than a directory.
    """

    _refuse_symlink(root)
    # No parents=True: the repo top level or home directory must already exist.
    root.mkdir(mode=CAPTURE_DIR_MODE, exist_ok=True)
    root.chmod(CAPTURE_DIR_MODE)
    ignore = root / ".gitignore"
    _refuse_symlink(ignore)
    if not ignore.exists():
        _write(ignore, "# Steve's Rubber Duck debug captures: never commit these.\n*\n")


def _entry_dir(change_dir: Path, started: datetime, kind: str) -> Path:
    """Create a fresh entry directory, suffixing it when two runs share a second.

    The change directory is created once up front, so ``FileExistsError`` in
    the loop can only mean the entry itself exists. A symlink in its place is
    refused rather than followed or looped on.

    Args:
        change_dir: Directory grouping one change's entries.
        started: UTC time the review began.
        kind: Review kind, ``plan`` or ``code``.

    Returns:
        The new, empty entry directory.

    Raises:
        OSError: If the change directory cannot be created or is a symlink.
    """

    _refuse_symlink(change_dir)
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
    """Name and render one reviewer's critique file.

    Args:
        index: Position of the review in the report, from 1.
        result: The reviewer's critique and metadata.
        role: ``reviewer`` or ``fallback``.

    Returns:
        ``(file name, content)``: the critique below an HTML comment that
        repeats the header line the router prints.
    """

    name = safe_name(f"{index:02d}-{role}-{result.reviewer}-{result.model or 'cli-default'}") + ".md"
    header = (
        f"<!-- Reviewer: {result.reviewer} | Family: {result.family} | Model: {result.model or 'CLI default'} | "
        f"Tier: {result.tier} | Effort: {result.effort or 'n/a'} | Independence: {result.independence} -->\n\n"
    )
    return name, header + result.review + "\n"


def packet_goal(packet: str) -> str:
    """Return the packet's first line of prose, which by convention states the goal.

    Markdown headings such as ``# Goal`` are skipped, because they label the
    goal rather than state it; a packet of nothing but headings falls back to
    its first one.

    Args:
        packet: Review packet as received.

    Returns:
        That line, cut to ``GOAL_PREVIEW_CHARS``, or an empty string.
    """

    lines = [line.strip() for line in packet.splitlines() if line.strip()]
    prose = [line for line in lines if not line.startswith("#")]
    chosen = prose or lines
    return chosen[0][:GOAL_PREVIEW_CHARS] if chosen else ""


def render_summary(record: dict[str, Any]) -> str:
    """Render ``summary.md``: a readable account of one captured interaction.

    Args:
        record: The ``call.json`` record.

    Returns:
        Markdown naming where the duck ran, the change, the request, each
        reviewer and its file, and every failed attempt.
    """

    def value(item: Any, missing: str = "unknown") -> str:
        """Show a recorded value, or ``missing`` when it is absent."""

        return str(item) if item not in (None, "") else missing

    if record["repo"]:
        dirty = {True: "yes", False: "no"}.get(record["dirty"], "unknown")
        where = [
            f"- Repository: `{record['repo']}`",
            f"- Branch: `{value(record['branch'], 'detached HEAD')}`",
            f"- Commit: `{value(record['head'])}` {value(record['head_subject'], '')}".rstrip(),
            f"- Uncommitted changes: {dirty}",
        ]
    else:
        where = ["- Repository: none, the duck ran outside a git repo"]
    tools = record["panel_tools"]
    lines = [
        f"# 🦆 {record['kind']} review, {record['started']}",
        "",
        f"Goal (first line of the packet): {value(record['goal'], '(empty)')}",
        "",
        "## Where",
        "",
        f"- Working directory: `{value(record['cwd'], 'removed before the review began')}`",
        *where,
        f"- Filed under change: `{record['change']}`",
        "",
        "## Request",
        "",
        f"- Caller: {record['caller']} ({record['caller_family']})",
        f"- Tier: {record['tier_requested']} → {record['tier']}",
        f"- Reviewer: {record['reviewer']} | Reviewers requested: {record['reviewers_requested']}"
        f" | Panel tools: {', '.join(tools) if tools else 'all'}",
        f"- Timeout: {record['timeout_seconds']}s | Packet: `packet.md`, {record['packet_bytes']:,} bytes",
        f"- Router: steves-rubber-duck {record['version']} | Command: `{shlex.join(record['argv'])}`",
        "",
        "## Outcome",
        "",
        f"- Exit code: {record['exit_code']} | Duration: {record['duration_seconds']}s"
        f" | Output: `{record['output_file']}`",
    ]
    lines.extend(
        f"- `{item['file']}`: {item['role']} {item['reviewer']} "
        f"({value(item['model'], 'CLI default')}, {item['family']}, effort {value(item['effort'], 'n/a')},"
        f" {item['independence']})"
        for item in record["reviews"]
    )
    if not record["reviews"]:
        lines.append("- No reviewer replied.")
    if record["attempts"]:
        lines.extend(["", "## Failed or stepped-down attempts", ""])
        lines.extend(
            f"- {item['reviewer']} {value(item['model'], 'CLI default')}: {item['reason']}, {item['error']}"
            for item in record["attempts"]
        )
    return "\n".join(lines) + "\n"


def capture_context(change: str | None) -> dict[str, Any]:
    """Snapshot where the duck runs, before the review starts.

    Taken up front because a review can take minutes, in which the branch,
    commit or even the working directory may change.

    Args:
        change: Change name from ``--change``, or ``None`` to use the git branch.

    Returns:
        ``git_context`` plus ``cwd``, with ``change`` replaced by ``--change``
        when given. ``cwd`` is ``None`` if the working directory is already gone.
    """

    try:
        cwd = Path.cwd()
    except OSError:
        return {"repo": None, "branch": None, "head": None, "head_subject": None, "dirty": None,
                "change": NO_REPO, "cwd": None}
    context = git_context(cwd)
    if change and change.strip():
        context["change"] = safe_name(change)
    return {**context, "cwd": str(cwd)}


def write_capture(
    *,
    context: dict[str, Any],
    started: datetime,
    call: dict[str, Any],
    packet: str,
    reviews: list[tuple[str, ReviewResult]],
    attempts: list[Attempt],
    output: str,
    output_format: str,
    exit_code: int,
) -> Path | None:
    """Write one capture entry, reporting where on stderr.

    Args:
        context: ``capture_context`` taken before the review began. Its repo
            picks the root (the home directory when there is none) and its
            change names the change directory.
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

    Returns:
        The entry directory, or ``None`` when the capture could not be written,
        after a warning on stderr. Never raises for a write failure.
    """

    finished = datetime.now(timezone.utc)
    try:
        root = capture_root(context)
        _ensure_root(root)
        entry = _entry_dir(root / context["change"], started, call.get("kind", "review"))

        files: list[dict[str, Any]] = []
        for index, (role, result) in enumerate(reviews, start=1):
            name, body = _review_file(index, result, role)
            _write(entry / name, body)
            metadata = asdict(result)
            metadata.pop("review")
            files.append({"file": name, "role": role, **metadata})

        _write(entry / "packet.md", packet)
        output_file = f"output.{'json' if output_format == 'json' else 'txt'}"
        _write(entry / output_file, output + "\n")
        record = {
            **call,
            **context,
            "goal": packet_goal(packet),
            "output_file": output_file,
            "started": started.isoformat(),
            "finished": finished.isoformat(),
            "duration_seconds": round((finished - started).total_seconds(), DURATION_DECIMALS),
            "exit_code": exit_code,
            "packet_bytes": len(packet.encode("utf-8", errors="replace")),
            "reviews": files,
            "attempts": [asdict(item) for item in attempts],
        }
        _write(entry / "call.json", json.dumps(record, ensure_ascii=False, indent=2) + "\n")
        _write(entry / "summary.md", render_summary(record))
    except (OSError, UnicodeError) as exc:
        print(f"⚠️🦆 Capture not written: {exc}", file=sys.stderr)
        return None
    print(f"📼🦆 Captured to {entry}", file=sys.stderr)
    return entry
