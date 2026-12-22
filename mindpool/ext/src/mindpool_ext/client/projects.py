"""Folder projects: a local folder the AI works in, and nowhere else.

A project is one Octop expert whose backend is the upstream ``filesystem``
backend rooted at the folder (``virtual_mode``): file tools resolve inside the
folder, ``..`` and symlink escapes are refused, and there is no shell. Upstream
per-turn checkpoints give the change list, diff and whole-turn undo.

The registry lives in ``$OCTOP_HOME/mindpool/projects.json``.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import subprocess
import time
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from ..settings import mindpool_dir, octop_home

# Upstream keeps a scoped expert's own files (memory, sessions, checkpoints) in
# ``<folder>/.octop/workspaces/<id>``: they stay on this computer.
HIDDEN_DIRS = frozenset({".mindpool", ".octop", ".git", "node_modules", "__pycache__", ".venv"})
SCAN_DEPTH = 2
SCAN_LIMIT = 200

# Tools a folder project does not need; the shell is already absent because the
# backend is ``filesystem``.
PROJECT_TOOLS_DISABLED = (
    "browser_use",
    "desktop_screenshot",
    "octop_api",
    "read_env_file",
    "write_env_file",
)

_POSIX_SYSTEM = (
    "/bin",
    "/boot",
    "/dev",
    "/etc",
    "/lib",
    "/lib32",
    "/lib64",
    "/proc",
    "/root",
    "/run",
    "/sbin",
    "/sys",
    "/usr",
    "/var",
    "/System",
    "/Library",
    "/Applications",
    "/private",
)
# Parents whose direct children are whole disks (macOS external drives, Linux mounts).
_DISK_PARENTS = ("/Volumes", "/media", "/mnt")

_KIND_BY_EXT = {
    "文档": {".doc", ".docx", ".pdf", ".rtf", ".odt", ".pages", ".wps"},
    "表格": {".xls", ".xlsx", ".csv", ".tsv", ".numbers", ".et"},
    "演示": {".ppt", ".pptx", ".key", ".dps"},
    "文本": {".md", ".txt", ".markdown", ".rst", ".log"},
    "图片": {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".heic", ".bmp"},
    "代码": {
        ".py",
        ".js",
        ".ts",
        ".tsx",
        ".jsx",
        ".java",
        ".go",
        ".rs",
        ".c",
        ".cpp",
        ".h",
        ".cs",
        ".rb",
        ".php",
        ".sh",
        ".sql",
        ".html",
        ".css",
        ".json",
        ".yaml",
        ".yml",
        ".toml",
        ".xml",
    },  # fmt: skip
    "压缩包": {".zip", ".rar", ".7z", ".tar", ".gz", ".tgz"},
    "音视频": {".mp3", ".wav", ".m4a", ".mp4", ".mov", ".avi", ".mkv"},
}
_KEY_NAMES = ("readme", "说明", "需求", "方案", "计划", "总结", "报告", "合同", "index")


class ProjectError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class Project:
    project_id: str
    name: str
    path: str
    agent_id: str
    alias: str
    created_at: int
    # A company model id for this project's expert; empty follows the default.
    model: str = ""

    def public(self) -> dict[str, Any]:
        return asdict(self)


def _registry_path() -> Path:
    return mindpool_dir() / "projects.json"


def load_projects() -> list[Project]:
    path = _registry_path()
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out = []
    for item in raw if isinstance(raw, list) else []:
        try:
            fields = Project.__dataclass_fields__
            out.append(Project(**{k: item[k] for k in fields if k in item or k != "model"}))
        except (KeyError, TypeError):
            continue
    return out


def save_projects(projects: list[Project]) -> None:
    path = _registry_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(
        json.dumps([p.public() for p in projects], ensure_ascii=False, indent=2), encoding="utf-8"
    )
    os.replace(tmp, path)


def project_alias(path: str) -> str:
    """De-identified label sent to the server instead of the folder name or path."""
    return "P-" + hashlib.sha256(path.encode("utf-8")).hexdigest()[:8]


def is_project_expert(agent_id: str) -> bool:
    return any(p.agent_id == agent_id for p in load_projects())


def install_project_limits() -> None:
    """Keep computer use out of folder projects.

    It clicks and types anywhere on the computer, so a project's AI would no
    longer be limited to its folder. The page's switch is refused in routes.py;
    this also covers picking the connector in a chat.
    """
    from octop.infra.agents.manager import AgentManager
    from octop.infra.control.computer_use import COMPUTER_USE_CONNECTOR_KIND

    original = AgentManager._prepare_stream_request
    if getattr(original, "_mindpool", False):
        return

    def _prepare_stream_request(
        self: Any, agent_id: str, request: dict[str, Any]
    ) -> dict[str, Any]:
        names = request.get("mcp_servers")
        if names and is_project_expert(agent_id):
            kept = [n for n in names if not str(n).startswith(COMPUTER_USE_CONNECTOR_KIND)]
            request = {**request, "mcp_servers": kept}
        prepared: dict[str, Any] = original(self, agent_id, request)
        return prepared

    _prepare_stream_request._mindpool = True  # type: ignore[attr-defined]
    setattr(AgentManager, "_prepare_stream_request", _prepare_stream_request)  # noqa: B010


def _is_within(child: Path, parent: Path) -> bool:
    try:
        child.relative_to(parent)
    except ValueError:
        return False
    return True


def validate_folder(raw: str, existing: list[Project]) -> tuple[Path, Project | None]:
    """Resolve a folder the user picked; return it and the project already using it, if any."""
    text = (raw or "").strip()
    if not text:
        raise ProjectError("empty", "请选择一个文件夹")
    path = Path(text).expanduser()
    if not path.is_absolute():
        raise ProjectError("relative", "请填写完整路径，例如 /Users/你/Documents/项目A")
    try:
        path = path.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise ProjectError("missing", "找不到这个文件夹") from exc
    if not path.is_dir():
        raise ProjectError("not_directory", "这不是一个文件夹")
    is_disk = path.parent.as_posix() in _DISK_PARENTS or path.as_posix() in _DISK_PARENTS
    if len(path.parts) <= 1 or path == Path(path.anchor) or (os.name != "nt" and is_disk):
        raise ProjectError("disk_root", "不能把整块磁盘作为项目，请选择其中的一个文件夹")
    home = Path.home().resolve()
    if path == home:
        raise ProjectError("home_root", "不能把整个用户主目录作为项目，请选择其中的一个文件夹")
    if os.name == "nt":
        windir = Path(os.environ.get("WINDIR", r"C:\Windows")).resolve()
        progs = [Path(os.environ.get(k, "")) for k in ("ProgramFiles", "ProgramFiles(x86)")]
        for sysdir in [windir, *[p for p in progs if str(p) not in ("", ".")]]:
            if _is_within(path, sysdir.resolve()):
                raise ProjectError("system_dir", "系统目录不能作为项目")
    else:
        for prefix in _POSIX_SYSTEM:
            sysdir = Path(prefix)
            if path == sysdir or (_is_within(path, sysdir) and not _is_within(path, home)):
                raise ProjectError("system_dir", "系统目录不能作为项目")
    oh = octop_home().resolve()
    if _is_within(path, oh) or _is_within(oh, path):
        raise ProjectError("octop_home", "这个文件夹和 Octop 自己的数据目录重叠，请换一个")
    for proj in existing:
        other = Path(proj.path)
        if other == path:
            return path, proj
        if _is_within(path, other) or _is_within(other, path):
            raise ProjectError(
                "overlap", f"这个文件夹和已有项目「{proj.name}」重叠，请选择不重叠的文件夹"
            )
    if not os.access(path, os.R_OK | os.W_OK):
        raise ProjectError("permission", "没有这个文件夹的读写权限")
    return path, None


def _kind(name: str) -> str:
    ext = Path(name).suffix.lower()
    for kind, exts in _KIND_BY_EXT.items():
        if ext in exts:
            return kind
    return "其他"


def scan_overview(root: Path) -> dict[str, Any]:
    """What the opening card shows: two levels, at most 200 entries, names only."""
    entries: list[dict[str, Any]] = []
    kinds: Counter[str] = Counter()
    total_size = 0
    truncated = False

    def walk(d: Path, depth: int) -> None:
        nonlocal total_size, truncated
        try:
            children = sorted(d.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        except OSError:
            return
        for child in children:
            if child.name in HIDDEN_DIRS or child.name.startswith("."):
                continue
            if len(entries) >= SCAN_LIMIT:
                truncated = True
                return
            rel = child.relative_to(root).as_posix()
            if child.is_symlink():
                entries.append({"path": rel, "type": "link"})
                continue
            if child.is_dir():
                entries.append({"path": rel, "type": "dir", "depth": depth})
                if depth < SCAN_DEPTH:
                    walk(child, depth + 1)
                continue
            try:
                size = child.stat().st_size
            except OSError:
                size = 0
            total_size += size
            kind = _kind(child.name)
            kinds[kind] += 1
            entries.append(
                {"path": rel, "type": "file", "size": size, "kind": kind, "depth": depth}
            )

    walk(root, 1)
    files = [e for e in entries if e["type"] == "file"]
    key = [
        e["path"]
        for e in files
        if e.get("depth") == 1 and any(k in Path(e["path"]).stem.lower() for k in _KEY_NAMES)
    ]
    if len(key) < 5:
        office = [e for e in files if e.get("kind") in ("文档", "表格", "演示")]
        office.sort(key=lambda e: (e.get("depth", 9), -int(e.get("size", 0))))
        for e in office:
            if e["path"] not in key:
                key.append(e["path"])
            if len(key) >= 5:
                break
    return {
        "scanned_at": int(time.time()),
        "entries": entries,
        "file_count": len(files),
        "dir_count": sum(1 for e in entries if e["type"] == "dir"),
        "total_size": total_size,
        "kinds": dict(kinds.most_common()),
        "key_files": key[:8],
        "truncated": truncated,
    }


def overview_text(name: str, ov: dict[str, Any]) -> str:
    """Plain-text overview for the expert's instructions (names only, no file content)."""
    dirs = [e["path"] for e in ov["entries"] if e["type"] == "dir" and e.get("depth") == 1]
    kinds = "、".join(f"{k} {n} 个" for k, n in ov["kinds"].items()) or "暂无文件"
    lines = [
        f"项目名称：{name}",
        f"文件：{ov['file_count']} 个（{kinds}）",
        f"一级子文件夹：{'、'.join(dirs[:20]) or '无'}",
        f"关键文件：{'、'.join(ov['key_files']) or '无'}",
    ]
    if ov.get("truncated"):
        lines.append(f"（只列出了前 {SCAN_LIMIT} 项）")
    return "\n".join(lines)


PROJECT_RULES = """你在用户电脑上的一个项目文件夹里工作。规则：
1. 只读写这个项目文件夹里的文件。文件工具里的路径以 / 开头，/ 就是项目文件夹本身。
2. 成果文件直接保存到项目文件夹里合适的位置，完成后告诉用户文件名和位置。
3. 删除文件前要先得到用户确认；不要尝试执行命令或脚本。
4. 改动已有文件前先读一遍，只改需要改的部分。
5. 二进制文件（图片、压缩包等）不要整体读取，只根据文件名和大小判断。"""


def project_instructions(name: str, ov: dict[str, Any]) -> str:
    return f"{PROJECT_RULES}\n\n项目概况（打开项目时扫描）：\n{overview_text(name, ov)}"


def workspace_host_path(agent_config: dict[str, Any]) -> Path | None:
    """On-disk path of the expert's own workspace inside the project folder."""
    from octop.infra.agents.workspace.dir import resolve_workspace_host_path

    raw = agent_config.get("workspace_dir")
    if not isinstance(raw, str) or not raw.strip():
        return None
    return Path(resolve_workspace_host_path(raw, agent_config))


def mark_onboarded(agent_config: dict[str, Any]) -> None:
    """Skip upstream's first-chat onboarding for a project expert.

    Until the marker exists Octop drops the expert's instructions and harness
    runs the BOOTSTRAP.md interview; on completion harness writes the marker
    through the virtual path, which lands in a nested copy of the host path
    inside the user's folder. Writing it at the real host path first avoids
    both: harness reads fall back to the host path.
    """
    ws = workspace_host_path(agent_config)
    if ws is None:
        return
    system_dir = ws / str(agent_config.get("system_files_path") or ".octop")
    system_dir.mkdir(parents=True, exist_ok=True)
    (system_dir / ".bootstrapped").touch()
    (ws / "BOOTSTRAP.md").unlink(missing_ok=True)


def remove_nested_marker(project: Project, agent_config: dict[str, Any]) -> bool:
    """Remove the stray ``<folder>/<host path>/…/.bootstrapped`` the upstream bug left.

    Only that one file and the directories above it that end up empty are
    removed, never anything else in the folder.
    """
    ws = workspace_host_path(agent_config)
    if ws is None:
        return False
    root = Path(project.path).resolve()
    system = str(agent_config.get("system_files_path") or ".octop")
    nested = root / str(ws / system / ".bootstrapped").lstrip("/\\")
    if not nested.is_file() or not _is_within(nested, root):
        return False
    nested.unlink()
    parent = nested.parent
    while parent != root and _is_within(parent, root):
        try:
            parent.rmdir()  # only succeeds when empty
        except OSError:
            break
        parent = parent.parent
    return True


def resolve_inside(project: Project, rel: str) -> Path:
    """Resolve a project-relative path, refusing anything that leaves the folder."""
    root = Path(project.path).resolve()
    rel = (rel or "").strip().lstrip("/\\")
    target = (root / rel).resolve()
    if not _is_within(target, root):
        raise ProjectError("outside", "只能打开项目文件夹里的文件")
    if not target.exists():
        raise ProjectError("missing", "文件不存在，可能已被移动或删除")
    return target


def open_native(target: Path, *, reveal: bool) -> None:
    """Open with the system default app, or show it in Finder / Explorer."""
    system = platform.system()
    if system == "Darwin":
        cmd = ["open", "-R", str(target)] if reveal else ["open", str(target)]
    elif system == "Windows":
        if reveal:
            cmd = ["explorer", f"/select,{target}"]
        else:
            os.startfile(str(target))  # type: ignore[attr-defined]
            return
    else:
        cmd = ["xdg-open", str(target.parent if reveal else target)]
    try:
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as exc:
        raise ProjectError("open_failed", f"无法打开：{exc}") from exc
