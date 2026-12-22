"""Put the Mindpool brand on a built dashboard (the theme's dist folder).

Upstream source keeps its Octop names. After the theme is built this script:

* copies the Mindpool icons, logos and mascot pictures over the upstream ones
  (same file names, so nothing in the code has to change);
* replaces the user-visible word ``Octop`` with ``Mindpool`` in the built text
  files, leaving code-level names alone (``OctopUser``, ``X-Octop-*``,
  ``OCTOP_*``, ``octop-mascot``, file names such as ``OctopCard.<hash>.js``);
* removes the pre-compressed ``.br`` / ``.gz`` copies of every file it changed,
  so the server cannot send the old version;
* checks the result: no user-visible ``Octop`` left, and every protected
  identifier appears exactly as often as before.

Usage: python3 mindpool/brand/apply.py <dist-dir>
"""

from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PRODUCT = "Mindpool"
# A standalone word: not part of an identifier, path, header or file name.
VISIBLE = re.compile(r"(?<![\w/.-])Octop(?![\w-])")
TEXT_EXT = {".html", ".js", ".mjs", ".css", ".json", ".svg", ".txt", ".webmanifest"}
PROTECTED = (
    "OCTOP_",
    "X-Octop-",
    "octopTheme",
    "octop-mascot",
    "octop-assistant",
    "OctopUser",
    "OctopServer",
    "OctopError",
    "OctopConfig",
    "TencentCloud/Octop",
)

# brand file → file name in the dashboard build
ASSETS = {
    "web/favico.svg": "favico.svg",
    "svg/logo_vertical_dark.svg": "logo_vertical_dark.svg",
    "svg/logo_vertical_white.svg": "logo_vertical_white.svg",
    "svg/mindpool-mark.svg": "logo_mark.svg",
    "web/logo_horizontal_dark.png": "logo_horizontal_dark.png",
    "web/logo_horizontal_white.png": "logo_horizontal_white.png",
    "web/apple-touch-icon.png": "apple-touch-icon.png",
    "web/pwa-192.png": "pwa-192.png",
    "web/pwa-512.png": "pwa-512.png",
    "mascot/mindpool-mascot-type.webp": "octop-mascot-type.webp",
    "mascot/mindpool-mascot-peek.webp": "octop-mascot-peek.webp",
    "mascot/mindpool-mascot-tasks.png": "octop-mascot-tasks.png",
    "mascot/mindpool-mascot-empty.png": "octop-mascot-empty.png",
}
# Upstream animations with no Mindpool version; the dashboard only uses the webp.
REMOVE = ("octop-mascot-type.webm", "octop-mascot-peek.webm")


def _drop_compressed(path: Path) -> None:
    for ext in (".br", ".gz"):
        side = path.with_name(path.name + ext)
        if side.exists():
            side.unlink()


def _counts(text: str) -> dict[str, int]:
    return {p: text.count(p) for p in PROTECTED}


def apply(dist: Path) -> dict[str, int]:
    if not (dist / "index.html").is_file():
        raise SystemExit(f"{dist} is not a dashboard build (no index.html)")
    for src, dest in ASSETS.items():
        target = dist / dest
        shutil.copyfile(HERE / src, target)
        _drop_compressed(target)
    for name in REMOVE:
        (dist / name).unlink(missing_ok=True)
        _drop_compressed(dist / name)

    changed = replaced = 0
    problems: list[str] = []
    for path in sorted(dist.rglob("*")):
        if not path.is_file() or path.suffix not in TEXT_EXT:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        new, n = VISIBLE.subn(PRODUCT, text)
        if not n:
            continue
        if _counts(new) != _counts(text):
            problems.append(f"{path}: a protected name changed")
            continue
        path.write_text(new, encoding="utf-8")
        _drop_compressed(path)
        changed += 1
        replaced += n

    left = [
        str(p.relative_to(dist))
        for p in dist.rglob("*")
        if p.is_file()
        and p.suffix in TEXT_EXT
        and VISIBLE.search(p.read_text(encoding="utf-8", errors="ignore"))
    ]
    if problems or left:
        raise SystemExit("brand check failed:\n" + "\n".join(problems + [f"left: {x}" for x in left]))
    return {"files": changed, "replacements": replaced, "assets": len(ASSETS)}


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    print("brand:", apply(Path(sys.argv[1])))
