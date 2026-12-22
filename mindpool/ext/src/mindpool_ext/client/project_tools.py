"""What a folder project adds to its expert: full-text search and Office files.

**Search.** Each project gets a small SQLite full-text index of the text in its
folder (plain text, Markdown, CSV, code, Word, Excel, PowerPoint and PDF). It
is brought up to date before each search by comparing modification times, so
there is no watcher and nothing runs in the background. The index lives in the
Mindpool data directory, not in the employee's folder.

**Office files.** Project experts have no shell, so the upstream Office skill
cannot run. ``create_office_file`` writes a Word, Excel or PowerPoint file
from structured content, inside the folder only and never over an existing
file. Upstream undo keeps text only, so these files are journaled here and the
project panel can remove them.

The expert's tools are built once and shared; each call finds its project from
the conversation it runs in.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import threading
import time
import zipfile
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field

from ..settings import mindpool_dir
from .projects import HIDDEN_DIRS, Project, _is_within, load_projects

logger = logging.getLogger(__name__)

TEXT_SUFFIXES = frozenset(
    [
        ".txt",
        ".md",
        ".markdown",
        ".csv",
        ".tsv",
        ".json",
        ".yaml",
        ".yml",
        ".xml",
        ".html",
        ".htm",
        ".log",
        ".ini",
        ".toml",
        ".cfg",
        ".conf",
        ".py",
        ".js",
        ".ts",
        ".tsx",
        ".jsx",
        ".java",
        ".go",
        ".rs",
        ".c",
        ".h",
        ".cpp",
        ".cs",
        ".php",
        ".rb",
        ".sh",
        ".sql",
        ".css",
        ".less",
        ".vue",
        ".rst",
        ".tex",
    ]
)
OFFICE_SUFFIXES = frozenset({".docx", ".xlsx", ".pptx", ".pdf"})
MAX_FILES = 20000
MAX_BYTES = 20 * 1024 * 1024
MAX_TEXT = 400_000
SNIPPET = 160
_locks: dict[str, threading.Lock] = {}


def _lock(key: str) -> threading.Lock:
    return _locks.setdefault(key, threading.Lock())


# ── reading files ────────────────────────────────────────────────────────────


def _xml_text(data: bytes) -> str:
    import html

    text = re.sub(rb"<[^>]+>", b" ", data).decode("utf-8", "replace")
    return re.sub(r"\s+", " ", html.unescape(text))


def extract_text(path: Path) -> str:
    """Searchable text of one file; empty for anything else."""
    suffix = path.suffix.lower()
    try:
        if suffix in TEXT_SUFFIXES:
            raw = path.read_bytes()[:MAX_TEXT]
            for enc in ("utf-8", "gb18030"):
                try:
                    return raw.decode(enc)
                except UnicodeDecodeError:
                    continue
            return raw.decode("utf-8", "replace")
        if suffix in (".docx", ".pptx", ".xlsx"):
            parts = []
            with zipfile.ZipFile(path) as z:
                for name in sorted(z.namelist()):
                    if (
                        (suffix == ".docx" and name.startswith("word/") and name.endswith(".xml"))
                        or (suffix == ".pptx" and name.startswith("ppt/slides/slide"))
                        or (
                            suffix == ".xlsx"
                            and (
                                name == "xl/sharedStrings.xml" or name.startswith("xl/worksheets/")
                            )
                        )
                    ):
                        parts.append(_xml_text(z.read(name)))
                    if sum(map(len, parts)) > MAX_TEXT:
                        break
            return " ".join(parts)[:MAX_TEXT]
        if suffix == ".pdf":
            from pypdf import PdfReader

            reader = PdfReader(str(path))
            out = []
            for page in reader.pages[:200]:
                out.append(page.extract_text() or "")
                if sum(map(len, out)) > MAX_TEXT:
                    break
            return "\n".join(out)[:MAX_TEXT]
    except Exception as exc:  # a broken file must not stop the index
        logger.info("mindpool index: cannot read %s: %s", path.name, exc)
    return ""


def _walk(root: Path) -> list[Path]:
    out: list[Path] = []
    stack = [root]
    while stack and len(out) < MAX_FILES:
        d = stack.pop()
        try:
            entries = list(d.iterdir())
        except OSError:
            continue
        for e in entries:
            if e.name in HIDDEN_DIRS or e.name.startswith("~$"):
                continue
            if e.is_symlink():
                continue
            if e.is_dir():
                stack.append(e)
            elif e.suffix.lower() in TEXT_SUFFIXES | OFFICE_SUFFIXES:
                out.append(e)
    return out


# ── the index ────────────────────────────────────────────────────────────────


class ProjectIndex:
    def __init__(self, project: Project) -> None:
        self.project = project
        self.root = Path(project.path).resolve()
        self.db_path = mindpool_dir() / "index" / f"{project.project_id}.db"

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path))
        conn.execute(
            "CREATE TABLE IF NOT EXISTS files (path TEXT PRIMARY KEY, mtime REAL, size INTEGER)"
        )
        conn.execute(
            "CREATE VIRTUAL TABLE IF NOT EXISTS docs USING fts5(path UNINDEXED, body, "
            "tokenize='trigram')"
        )
        return conn

    def refresh(self) -> dict[str, int]:
        """Bring the index up to date with the folder; returns what changed."""
        with _lock(self.project.project_id):
            conn = self._connect()
            try:
                known = {r[0]: (r[1], r[2]) for r in conn.execute("SELECT * FROM files")}
                seen: set[str] = set()
                added = updated = 0
                for f in _walk(self.root):
                    try:
                        st = f.stat()
                    except OSError:
                        continue
                    if st.st_size > MAX_BYTES:
                        continue
                    rel = f.relative_to(self.root).as_posix()
                    seen.add(rel)
                    if known.get(rel) == (st.st_mtime, st.st_size):
                        continue
                    body = extract_text(f)
                    conn.execute("DELETE FROM docs WHERE path = ?", (rel,))
                    conn.execute("INSERT INTO docs(path, body) VALUES (?, ?)", (rel, body))
                    conn.execute(
                        "INSERT OR REPLACE INTO files(path, mtime, size) VALUES (?, ?, ?)",
                        (rel, st.st_mtime, st.st_size),
                    )
                    if rel in known:
                        updated += 1
                    else:
                        added += 1
                gone = [p for p in known if p not in seen]
                for p in gone:
                    conn.execute("DELETE FROM docs WHERE path = ?", (p,))
                    conn.execute("DELETE FROM files WHERE path = ?", (p,))
                conn.commit()
                total = int(conn.execute("SELECT COUNT(*) FROM files").fetchone()[0])
            finally:
                conn.close()
        return {"added": added, "updated": updated, "removed": len(gone), "files": total}

    def search(self, query: str, k: int = 10) -> list[dict[str, Any]]:
        q = " ".join(query.split())[:200]
        if not q:
            return []
        self.refresh()
        conn = self._connect()
        try:
            terms = [t for t in q.split(" ") if t]
            if all(len(t) >= 3 for t in terms):
                fts = " AND ".join('"' + t.replace('"', '""') + '"' for t in terms)
                rows = conn.execute(
                    "SELECT path, body FROM docs WHERE docs MATCH ? ORDER BY rank LIMIT ?",
                    (fts, k),
                ).fetchall()
            else:  # trigram needs three characters; short words use a plain scan
                where = " AND ".join("body LIKE ?" for _ in terms)
                rows = conn.execute(
                    f"SELECT path, body FROM docs WHERE {where} LIMIT ?",
                    (*[f"%{t}%" for t in terms], k),
                ).fetchall()
            # file names count too
            names = conn.execute(
                "SELECT path, '' FROM files WHERE path LIKE ? LIMIT ?", (f"%{terms[0]}%", k)
            ).fetchall()
        finally:
            conn.close()
        out: list[dict[str, Any]] = []
        seen: set[str] = set()
        for path, body in list(rows) + list(names):
            if path in seen:
                continue
            seen.add(path)
            out.append({"path": path, "snippet": snippet(body, terms)})
            if len(out) >= k:
                break
        return out


def snippet(body: str, terms: list[str]) -> str:
    if not body:
        return ""
    low = body.lower()
    pos = min((p for t in terms if (p := low.find(t.lower())) >= 0), default=0)
    start = max(0, pos - SNIPPET // 3)
    text = re.sub(r"\s+", " ", body[start : start + SNIPPET]).strip()
    return ("…" if start else "") + text + ("…" if start + SNIPPET < len(body) else "")


# ── Office files ─────────────────────────────────────────────────────────────


class Sheet(BaseModel):
    name: str = Field(default="Sheet1", max_length=31)
    rows: list[list[str | int | float | None]] = Field(default_factory=list, max_length=20000)


class Slide(BaseModel):
    title: str = Field(default="", max_length=200)
    bullets: list[str] = Field(default_factory=list, max_length=30)
    notes: str = Field(default="", max_length=4000)


class OfficeContent(BaseModel):
    """docx: markdown (# headings, - bullets, | tables |, paragraphs); xlsx: sheets; pptx: slides."""

    markdown: str = Field(default="", max_length=200_000)
    sheets: list[Sheet] = Field(default_factory=list, max_length=50)
    slides: list[Slide] = Field(default_factory=list, max_length=200)
    title: str = Field(default="", max_length=200)


class OfficeError(Exception):
    pass


def _docx(path: Path, c: OfficeContent) -> None:
    from docx import Document

    doc = Document()
    if c.title:
        doc.add_heading(c.title, level=0)
    table: list[list[str]] = []

    def flush() -> None:
        if not table:
            return
        rows = [r for r in table if not all(re.fullmatch(r":?-{2,}:?", x.strip()) for x in r)]
        width = max(len(r) for r in rows)
        t = doc.add_table(rows=len(rows), cols=width)
        t.style = "Table Grid"
        for i, r in enumerate(rows):
            for j, cell in enumerate(r):
                t.cell(i, j).text = cell.strip()
        table.clear()

    for line in c.markdown.splitlines():
        s = line.rstrip()
        if s.startswith("|") and s.endswith("|"):
            table.append(s.strip("|").split("|"))
            continue
        flush()
        if not s.strip():
            continue
        if m := re.match(r"^(#{1,6})\s+(.*)", s):
            doc.add_heading(m.group(2).strip(), level=min(len(m.group(1)), 4))
        elif m := re.match(r"^\s*[-*]\s+(.*)", s):
            doc.add_paragraph(m.group(1), style="List Bullet")
        elif m := re.match(r"^\s*\d+[.)]\s+(.*)", s):
            doc.add_paragraph(m.group(1), style="List Number")
        else:
            doc.add_paragraph(s.strip())
    flush()
    doc.save(str(path))


def _xlsx(path: Path, c: OfficeContent) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    wb.remove(wb.active)
    for i, sheet in enumerate(c.sheets or [Sheet()]):
        ws = wb.create_sheet(title=(sheet.name or f"Sheet{i + 1}")[:31])
        for row in sheet.rows:
            ws.append(row)
        if sheet.rows:
            for cell in ws[1]:
                cell.font = Font(bold=True)
    wb.save(str(path))


def _pptx(path: Path, c: OfficeContent) -> None:
    from pptx import Presentation

    prs = Presentation()
    if c.title:
        s = prs.slides.add_slide(prs.slide_layouts[0])
        s.shapes.title.text = c.title
    for sl in c.slides:
        s = prs.slides.add_slide(prs.slide_layouts[1])
        s.shapes.title.text = sl.title
        body = s.placeholders[1].text_frame
        for i, b in enumerate(sl.bullets):
            p = body.paragraphs[0] if i == 0 else body.add_paragraph()
            p.text = b
        if sl.notes:
            s.notes_slide.notes_text_frame.text = sl.notes
    prs.save(str(path))


WRITERS = {".docx": _docx, ".xlsx": _xlsx, ".pptx": _pptx}


def create_office(project: Project, rel: str, content: OfficeContent) -> Path:
    root = Path(project.path).resolve()
    rel = (rel or "").strip().replace("\\", "/").lstrip("/")
    target = (root / rel).resolve()
    if not rel or not _is_within(target, root) or target == root:
        raise OfficeError("只能写在项目文件夹里")
    if any(part in HIDDEN_DIRS for part in target.relative_to(root).parts):
        raise OfficeError("不能写进隐藏目录")
    writer = WRITERS.get(target.suffix.lower())
    if writer is None:
        raise OfficeError("文件名要以 .docx、.xlsx 或 .pptx 结尾")
    if target.exists():
        raise OfficeError(f"{rel} 已经存在；换一个文件名，不会覆盖原文件")
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.part")
    try:
        writer(tmp, content)
        tmp.replace(target)
    finally:
        if tmp.exists():
            tmp.unlink()
    return target


# ── journal of files the tool made ───────────────────────────────────────────


def _journal_path() -> Path:
    return mindpool_dir() / "office_files.json"


def journal() -> list[dict[str, Any]]:
    try:
        data = json.loads(_journal_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return data if isinstance(data, list) else []


def note_created(project: Project, rel: str, thread_id: str) -> None:
    items = [
        *journal(),
        {
            "project_id": project.project_id,
            "path": rel,
            "thread_id": thread_id,
            "ts": int(time.time()),
        },
    ]
    path = _journal_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(items[-2000:], ensure_ascii=False), encoding="utf-8")


def created_files(project: Project) -> list[dict[str, Any]]:
    root = Path(project.path)
    out = []
    for item in reversed(journal()):
        if item.get("project_id") != project.project_id:
            continue
        f = root / str(item["path"])
        out.append({**item, "exists": f.exists(), "size": f.stat().st_size if f.exists() else 0})
    return out


def remove_created(project: Project, rel: str) -> bool:
    """Undo for an Office file the tool made: only files in the journal."""
    if not any(
        i.get("project_id") == project.project_id and i.get("path") == rel for i in journal()
    ):
        raise OfficeError("只能删除由 AI 生成的 Office 文件")
    target = (Path(project.path).resolve() / rel).resolve()
    if not _is_within(target, Path(project.path).resolve()):
        raise OfficeError("只能删除项目文件夹里的文件")
    if target.exists():
        target.unlink()
        return True
    return False


# ── the tools ────────────────────────────────────────────────────────────────

SEARCH_DESCRIPTION = (
    "在当前项目文件夹里全文检索（含 Word、Excel、PowerPoint、PDF 的文字）。"
    "找资料、找某个说法在哪个文件里时先用它，再用 read_file 读原文。query 写关键词。"
)
OFFICE_DESCRIPTION = (
    "在当前项目文件夹里新建 Word、Excel 或 PowerPoint 文件（不会覆盖已有文件）。"
    "path 是相对项目的路径，扩展名决定类型：.docx 用 markdown（# 标题、- 列表、| 表格 |、段落）；"
    ".xlsx 用 sheets（每个 {name, rows}，第一行是表头）；.pptx 用 slides（每页 {title, bullets, notes}）。"
    "title 可选，作为文档标题或封面页。"
)


def project_for_thread(rt: Any, thread_id: str) -> Project | None:
    alias = rt.project_alias_for_thread(thread_id) if thread_id else ""
    return next((p for p in load_projects() if p.alias == alias), None) if alias else None


def build(rt: Any) -> list[Any]:
    from langchain_core.tools import StructuredTool

    from octop.infra.agents.middleware.thread_artifacts import current_thread_id

    def current() -> Project | None:
        return project_for_thread(rt, current_thread_id())

    async def search_project_files(
        query: Annotated[str, Field(description="关键词", max_length=200)],
        k: Annotated[int, Field(description="最多返回几条", ge=1, le=30)] = 10,
    ) -> str:
        project = current()
        if project is None:
            return "这个工具只能在文件夹项目里用。"
        import asyncio

        hits = await asyncio.to_thread(ProjectIndex(project).search, query, k)
        if not hits:
            return "项目里没有找到。"
        return "\n".join(f"- {h['path']}：{h['snippet']}" for h in hits)

    async def create_office_file(
        path: Annotated[
            str, Field(description="相对项目的路径，如 报告/周报.docx", max_length=300)
        ],
        markdown: Annotated[str, Field(description=".docx 的内容", max_length=200_000)] = "",
        sheets: Annotated[list[dict[str, Any]] | None, Field(description=".xlsx 的工作表")] = None,
        slides: Annotated[list[dict[str, Any]] | None, Field(description=".pptx 的幻灯片")] = None,
        title: Annotated[str, Field(description="文档标题，可选", max_length=200)] = "",
    ) -> str:
        project = current()
        if project is None:
            return "这个工具只能在文件夹项目里用。"
        try:
            content = OfficeContent(
                markdown=markdown,
                sheets=[Sheet.model_validate(s) for s in sheets or []],
                slides=[Slide.model_validate(s) for s in slides or []],
                title=title,
            )
            import asyncio

            target = await asyncio.to_thread(create_office, project, path, content)
        except (OfficeError, ValueError) as exc:
            return f"没有生成：{exc}"
        rel = target.relative_to(Path(project.path).resolve()).as_posix()
        note_created(project, rel, current_thread_id())
        return f"已生成 {rel}（{target.stat().st_size} 字节）。员工可以在项目的“成果”里打开。"

    return [
        StructuredTool.from_function(
            coroutine=search_project_files,
            name="search_project_files",
            description=SEARCH_DESCRIPTION,
        ),
        StructuredTool.from_function(
            coroutine=create_office_file, name="create_office_file", description=OFFICE_DESCRIPTION
        ),
    ]


Kind = Literal["docx", "xlsx", "pptx"]
