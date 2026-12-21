"""Runtime workaround for an upstream onboarding bug with folder-rooted experts.

For an expert whose backend is ``filesystem`` with a scoped ``root_dir``,
harness checks the onboarding marker by its host path through the virtual
backend, which maps it to ``<root>/<host path>`` — a nested copy of the host
path inside the user's folder. The check fails, so on the first turn:

* the expert's instructions and approval rules are left out, and
* harness writes the marker into that nested path, creating a stray folder
  such as ``Users/…`` or ``Volumes/…`` inside the project.

Folder projects write the marker at the real host path when they are created.
This wrapper lets the check also accept that real file. Report upstream
(octop-harness ``bootstrap_marker_exists``) and drop this once fixed.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any


def install_bootstrap_marker_fix() -> bool:
    """Patch harness once; return True when the patch is (already) in place."""
    try:
        from octop_harness import agent as harness_agent
        from octop_harness.middleware import bootstrap
    except ImportError:
        return False
    original = bootstrap.bootstrap_marker_exists
    if getattr(original, "_mindpool", False):
        return True

    def bootstrap_marker_exists(workspace: Any, *args: Any, **kwargs: Any) -> bool:
        if original(workspace, *args, **kwargs):
            return True
        marker = kwargs.get("bootstrap_marker")
        if marker is None and args:
            marker = args[0]
        if marker is None:
            # A relative default resolves under the workspace on the host.
            try:
                marker = workspace.resolve_path(None, default=bootstrap.BOOTSTRAPPED_MARKER)
            except Exception:
                return False
        # An absolute marker is already the host path; do not map it again.
        candidate = Path(str(marker))
        return candidate.is_absolute() and candidate.is_file()

    bootstrap_marker_exists._mindpool = True  # type: ignore[attr-defined]
    bootstrap.bootstrap_marker_exists = bootstrap_marker_exists
    if hasattr(harness_agent, "bootstrap_marker_exists"):
        harness_agent.bootstrap_marker_exists = bootstrap_marker_exists
    return True
