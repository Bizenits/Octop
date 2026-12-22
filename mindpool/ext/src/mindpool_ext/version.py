"""The Mindpool product version (1.1.0 and up), as opposed to this package's own.

Computers report it when they enroll and on every call, and the server shows
it on its health page, so the admin can see who runs what. Read in order:
``MINDPOOL_VERSION`` (the desktop client sets it from the installer), a
``_product_version.txt`` written next to this file when an image or installer
is built, then ``mindpool/VERSION`` of a source checkout.
"""

from __future__ import annotations

import os
from functools import cache
from pathlib import Path

UNKNOWN = "0.0.0"


@cache
def product_version() -> str:
    env = (os.environ.get("MINDPOOL_VERSION") or "").strip()
    if env:
        return env[:40]
    here = Path(__file__).resolve().parent
    candidates = [here / "_product_version.txt"]
    candidates += [p / "mindpool" / "VERSION" for p in here.parents]
    for path in candidates:
        try:
            text = path.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if text:
            return text[:40]
    return UNKNOWN
