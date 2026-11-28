"""Every name and value more than one place must agree on, defined once.

Environment variables, the recursion marker, exit codes and the debug-capture
layout live here so that the router, the reviewer prompt and the tests read one
definition. Routing tables (tools, families, complementary order) are domain
data and stay in ``common``.
"""

from __future__ import annotations

from enum import IntEnum


ENV_PREFIX = "RUBBER_DUCK"

# Set on every reviewer process, and stated in the reviewer prompt, so a duck
# never summons another duck.
CHILD_ENV = f"{ENV_PREFIX}_CHILD"
CHILD_VALUE = "1"

# Panel size, an integer or "all". Overridden by --reviewers.
REVIEWERS_ENV = f"{ENV_PREFIX}_REVIEWERS"

# Panel size when neither --reviewers nor REVIEWERS_ENV is given: one duck.
DEFAULT_REVIEWERS = "1"

# Comma-separated CLIs a panel may use. Overridden by --panel-tools.
PANEL_TOOLS_ENV = f"{ENV_PREFIX}_PANEL_TOOLS"

# Seconds each reviewer call may run. Overridden by --timeout-seconds.
TIMEOUT_SECONDS_ENV = f"{ENV_PREFIX}_TIMEOUT_SECONDS"

# Path to a model catalogue replacing data/models.json.
MODELS_FILE_ENV = f"{ENV_PREFIX}_MODELS_FILE"

# Codex model for every Codex route without a route-specific override.
CODEX_MODEL_ENV = f"{ENV_PREFIX}_CODEX_MODEL"

# Set to ENABLED_VALUE to skip runtime model discovery.
NO_DISCOVERY_ENV = f"{ENV_PREFIX}_NO_DISCOVERY"
ENABLED_VALUE = "1"

# Debug capture switch. Overridden by --capture / --no-capture.
CAPTURE_ENV = f"{ENV_PREFIX}_CAPTURE"

# Values of CAPTURE_ENV, in any case, that switch capture on.
TRUTHY_VALUES = ("1", "true", "yes", "on")

# Suffixes of the per-route override RUBBER_DUCK_<TOOL>_<FAMILY>_<TIER>_<SUFFIX>.
ROUTE_MODEL_SUFFIX = "MODEL"
ROUTE_EFFORT_SUFFIX = "EFFORT"

# Directory debug captures are written to, at the top level of the repo under
# review, or in the home directory outside a repo.
CAPTURE_DIR_NAME = ".steves-rubber-duck"

# Captures can hold unpublished code, so only the owner may read them.
CAPTURE_DIR_MODE = 0o700

# Change directory used outside a git repo, or when git cannot name the change.
NO_REPO = "no-repo"

# Longest change or file name written, well inside the 255-byte filesystem limit.
MAX_NAME_LENGTH = 120

# Largest review packet accepted on stdin, in bytes.
MAX_INPUT_BYTES = 500_000

# Default seconds each reviewer call may run.
DEFAULT_TIMEOUT_SECONDS = 180


class ExitCode(IntEnum):
    """Exit statuses of the router, which callers and CI may branch on."""

    OK = 0
    USAGE = 2
    UNAVAILABLE = 4
    NESTED = 5


def route_env(tool: str, family: str, tier: str, suffix: str) -> str:
    """Name the per-route override variable for one tool, family and tier.

    Args:
        tool: Reviewer CLI name, such as ``agy``.
        family: Model family, such as ``google``.
        tier: Capability tier, ``medium`` or ``high``.
        suffix: ``ROUTE_MODEL_SUFFIX`` or ``ROUTE_EFFORT_SUFFIX``.

    Returns:
        For example ``RUBBER_DUCK_AGY_GOOGLE_HIGH_MODEL``.
    """

    return f"{ENV_PREFIX}_{tool.upper()}_{family.upper()}_{tier.upper()}_{suffix}"
