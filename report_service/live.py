# -*- coding: utf-8 -*-
"""生成过程中的实时快照：章节内容、执行任务与当前进度。

章节直接读 chapters/*.md，复用技能里的渲染规则；任务项来自 MCP 调用索引
（只读 index.jsonl 元数据，不读原始档案），这样前端能像普通智能体一样
逐条展开「查了什么、返回多少条、耗时多久」。
"""
from __future__ import annotations

import importlib.util
import json
import re
import sys
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SKILL_SCRIPTS = {
    "daily": PROJECT_ROOT / "skills" / "air-quality-report" / "scripts",
    "weekly": PROJECT_ROOT / "skills" / "air-quality-weekly-report" / "scripts",
}

_renderers: dict[str, dict | None] = {}
_index_cache: dict[str, tuple[int, int, list[dict]]] = {}
_SHARED_MODULES = ("build_preview", "md_utils", "template_style")
SKELETON_MARKER = "SKELETON:DO-NOT-COPY"


def count_written_chapters(report_dir: Path) -> int:
    """chapters/ 里写完的章节数：提纲（含哨兵）和被整段复制的提纲都不算。"""
    count = 0
    for path in (report_dir / "chapters").glob("*.md"):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        if SKELETON_MARKER in text or not text.strip():
            continue
        count += 1
    return count


def report_type_of(report_dir: Path, spec: dict) -> str:
    value = str(spec.get("report_type") or "").strip().lower()
    if value in ("weekly", "daily"):
        return value
    if (report_dir / "work" / "stats" / "weekly_template.json").exists():
        return "weekly"
    return "daily"


def _load_renderer(report_type: str) -> dict | None:
    """按报告类型加载技能里的预览渲染器。

    两个技能有同名模块（build_preview / md_utils / template_style），
    加载时临时清掉共享模块名，避免日报的表样式被周报复用。
    """
    if report_type in _renderers:
        return _renderers[report_type]
    scripts = SKILL_SCRIPTS.get(report_type)
    if scripts is None or not (scripts / "build_preview.py").is_file():
        _renderers[report_type] = None
        return None

    saved = {
        name: sys.modules.pop(name)
        for name in _SHARED_MODULES
        if name in sys.modules
    }
    sys.path.insert(0, str(scripts))
    try:
        spec = importlib.util.spec_from_file_location(
            f"_report_preview_{report_type}",
            scripts / "build_preview.py",
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        renderer = {
            "parse_blocks": module.parse_blocks,
            "to_html": module.to_html,
            "table_html": module.template_table_html,
            "strip_heading": module.strip_first_heading,
            "count_words": module.count_words,
        }
    except Exception:  # noqa: BLE001
        renderer = None
    finally:
        try:
            sys.path.remove(str(scripts))
        except ValueError:
            pass
        for name in _SHARED_MODULES:
            sys.modules.pop(name, None)
        sys.modules.update(saved)
    _renderers[report_type] = renderer
    return renderer


def _chapter_title(parse_blocks, markdown: str, fallback: str) -> str:
    for block in parse_blocks(markdown):
        if block["type"] == "heading":
            return block["text"]
        if block["type"] == "paragraph":
            break
    return fallback


def _table_renderer(report_dir: Path, spec: dict, renderer: dict):
    report_type = report_type_of(report_dir, spec)
    stats_dir = report_dir / "work" / "stats"
    table_html = renderer["table_html"]
    if report_type == "weekly":
        if not (stats_dir / "weekly_template.json").exists():
            return None
        return lambda block: table_html(block)
    if not (stats_dir / "daily_template.json").exists():
        return None
    target = spec.get("date") or ""
    return lambda block: table_html(block, target)


def live_chapters(report_dir: Path, spec: dict) -> list[dict]:
    renderer = _load_renderer(report_type_of(report_dir, spec))
    files = sorted((report_dir / "chapters").glob("*.md"))
    if renderer is None or not files:
        return []
    parse_blocks = renderer["parse_blocks"]
    to_html = renderer["to_html"]
    strip_heading = renderer["strip_heading"]
    count_words = renderer["count_words"]
    outline = spec.get("outline") or []
    table_renderer = _table_renderer(report_dir, spec, renderer)

    chapters: list[dict] = []
    for index, path in enumerate(files, start=1):
        try:
            markdown = path.read_text(encoding="utf-8")
            stat = path.stat()
        except OSError:
            continue
        if SKELETON_MARKER in markdown:
            # 提纲或照抄提纲的草稿不算正文，等模型写出真实内容再显示
            continue
        fallback = (
            outline[index - 1].get("title", "")
            if index - 1 < len(outline)
            else f"第{index}章"
        )
        title = fallback or _chapter_title(parse_blocks, markdown, fallback)
        try:
            body = to_html(
                strip_heading(markdown, title), table_renderer=table_renderer
            )
        except Exception:  # noqa: BLE001
            body = ""
        chapters.append({
            "index": index,
            "title": title,
            "html": body,
            "words": count_words(markdown),
            "updated_ms": int(stat.st_mtime * 1000),
        })
    return chapters


def _draft_index(file_name: str, spec: dict, known: int) -> int:
    match = re.match(r"^(\d+)", file_name)
    if match:
        return int(match.group(1))
    stem = file_name[:-3] if file_name.endswith(".md") else file_name
    outline = spec.get("outline") or []
    for index, chapter in enumerate(outline, start=1):
        title = str(chapter.get("title") or "").strip()
        if title and (title in stem or stem in title):
            return index
    return known + 1


def live_draft(report_dir: Path, spec: dict, active: bool,
               known: int) -> dict | None:
    """正在写的章节草稿：章节文件落盘前直接显示模型流出的正文。"""
    if not active:
        return None
    path = report_dir / "work" / "live_stream.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    content = str(data.get("content") or "")
    file_name = str(data.get("file_name") or "")
    if not content.strip() or not file_name:
        return None
    updated_ms = int(data.get("updated_ms") or 0)
    chapter_path = report_dir / "chapters" / file_name
    try:
        if chapter_path.exists() and chapter_path.stat().st_mtime * 1000 >= updated_ms:
            return None
    except OSError:
        pass

    renderer = _load_renderer(report_type_of(report_dir, spec))
    if renderer is None:
        return None
    parse_blocks = renderer["parse_blocks"]
    to_html = renderer["to_html"]
    strip_heading = renderer["strip_heading"]
    count_words = renderer["count_words"]
    outline = spec.get("outline") or []
    index = _draft_index(file_name, spec, known)
    fallback = (
        str(outline[index - 1].get("title") or "")
        if index - 1 < len(outline)
        else ""
    )
    title = fallback or _chapter_title(
        parse_blocks, content, "正在生成"
    )
    table_renderer = _table_renderer(report_dir, spec, renderer)
    try:
        html = to_html(strip_heading(content), table_renderer=table_renderer)
    except Exception:  # noqa: BLE001
        html = ""
    return {
        "index": index,
        "title": title,
        "html": html,
        "words": count_words(content),
        "updated_ms": updated_ms,
        "streaming": True,
    }


def _read_index(path: Path) -> list[dict]:
    try:
        stat = path.stat()
    except OSError:
        return []
    key = str(path)
    cached = _index_cache.get(key)
    if cached and cached[0] == stat.st_mtime_ns and cached[1] == stat.st_size:
        return cached[2]
    rows: list[dict] = []
    try:
        with path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    continue
    except OSError:
        return []
    _index_cache[key] = (stat.st_mtime_ns, stat.st_size, rows)
    return rows


def _current_task_title(prog: dict) -> str:
    if not prog.get("mcp_calls") and not prog.get("api_fetch"):
        return "数据取数"
    if not prog.get("has_stats"):
        return "统计汇总"
    total = prog.get("chapters_total") or 0
    chapters = prog.get("chapters") or 0
    if not chapters or (total and chapters < total):
        return "逐章撰写"
    return "文档排版"


def live_tasks(report_dir: Path, prog: dict, spec: dict,
               active: bool, chapters: list[dict] | None = None) -> list[dict]:
    index = report_dir / "work" / "mcp_raw" / "index.jsonl"
    rows = _read_index(index)
    tasks: list[dict] = []

    if rows:
        total_rows = sum(
            row["rows"] for row in rows
            if isinstance(row.get("rows"), int)
        )
        duration = sum(
            float(row["duration_ms"]) for row in rows
            if isinstance(row.get("duration_ms"), (int, float))
        )
        failed = any(
            str(row.get("state") or "OK").upper() == "ERROR"
            for row in rows
        )
        facts = [{"label": "调用", "value": f"{len(rows)} 次"}]
        if total_rows:
            facts.append({"label": "返回", "value": f"{total_rows} 条"})
        if duration:
            facts.append({
                "label": "耗时",
                "value": f"{duration / 1000:.1f} 秒",
            })
        tasks.append({
            "index": 1,
            "title": "数据取数",
            "state": "failed" if failed else "done",
            "facts": facts,
        })
    elif prog.get("api_fetch"):
        kind = "周报" if (spec or {}).get("report_type") == "weekly" else "日报"
        tasks.append({
            "index": 1,
            "title": "数据取数",
            "state": "done",
            "facts": [{"label": "接口", "value": f"{kind}数据 1 次"}],
        })

    if prog.get("has_stats"):
        weekly = (spec or {}).get("report_type") == "weekly"
        facts = [{
            "label": "统计",
            "value": "三表与章节素材" if weekly else "六参数与站点汇总",
        }]
        if prog.get("charts"):
            facts.append({"label": "图表", "value": f"{prog['charts']} 张"})
        tasks.append({
            "index": len(tasks) + 1,
            "title": "统计汇总",
            "state": "done",
            "facts": facts,
        })

    chapters = chapters or []
    total = prog.get("chapters_total") or 0
    if chapters:
        finished = not total or len(chapters) >= total or not active
        tasks.append({
            "index": len(tasks) + 1,
            "title": "逐章撰写",
            "state": "done" if finished else "running",
            "facts": [
                {
                    "label": "进度",
                    "value": f"{len(chapters)}/{total or len(chapters)} 章",
                },
                {
                    "label": "字数",
                    "value": (
                        f"{sum(c.get('words') or 0 for c in chapters)} 字"
                    ),
                },
            ],
        })

    if (
        prog.get("has_docx")
        and prog.get("has_preview")
        and (prog.get("has_pdf") or spec.get("export_format") != "pdf")
    ):
        facts = [{"label": "文档", "value": "report.docx"}]
        if prog.get("has_pdf"):
            facts.append({"label": "PDF", "value": "report.pdf"})
        facts.append({"label": "预览", "value": "preview.html"})
        tasks.append({
            "index": len(tasks) + 1,
            "title": "文档排版",
            "state": "done",
            "facts": facts,
        })

    if active and not any(task["state"] == "running" for task in tasks):
        current = _current_task_title(prog)
        seen = {task["title"] for task in tasks}
        if current not in seen:
            tasks.append({
                "index": len(tasks) + 1,
                "title": current,
                "state": "running",
                "facts": [],
            })

    if active:
        seen = {task["title"] for task in tasks}
        for title in ("数据取数", "统计汇总", "逐章撰写", "文档排版"):
            if title not in seen:
                tasks.append({
                    "index": len(tasks) + 1,
                    "title": title,
                    "state": "pending",
                    "facts": [],
                })
    return tasks


def live_thoughts(prog: dict, active: bool,
                  spec: dict | None = None) -> list[dict]:
    items: list[dict] = []

    def add(text: str, state: str) -> None:
        items.append({"text": text, "state": state})

    calls = prog.get("mcp_calls") or 0
    chapters = prog.get("chapters") or 0
    total = prog.get("chapters_total") or 0

    api_fetch = bool(prog.get("api_fetch"))
    if calls:
        add("读取任务单与技能说明", "done")
        add(f"数据取数完成（{calls} 次调用）", "done")
    elif api_fetch:
        add("读取任务单与技能说明", "done")
        kind = "周报" if (spec or {}).get("report_type") == "weekly" else "日报"
        add(f"{kind}接口取数完成", "done")
    elif active:
        add("正在读取任务单与技能说明", "active")

    if prog.get("has_stats"):
        add("统计汇总完成", "done")
    elif active and (calls or api_fetch):
        add("正在统计汇总", "active")

    if chapters:
        finished = not total or chapters >= total or not active
        add(
            f"逐章撰写完成（{chapters}/{total or chapters}）",
            "done" if finished else "active",
        )
    elif active and prog.get("has_stats"):
        add("正在逐章撰写", "active")

    wants_pdf = (spec or {}).get("export_format") == "pdf"
    if (
        prog.get("has_docx")
        and prog.get("has_preview")
        and (prog.get("has_pdf") or not wants_pdf)
    ):
        add("文档排版完成", "done")
    elif active and chapters:
        add("正在组装交付文档", "active")
    return items[-5:]


def live_elapsed(status: dict) -> int:
    duration = status.get("duration_s")
    if duration:
        try:
            return int(round(float(duration)))
        except (TypeError, ValueError):
            pass
    started = str(status.get("started_at") or "")
    if not started:
        return 0
    try:
        start = datetime.strptime(started, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return 0
    return max(0, int((datetime.now() - start).total_seconds()))
