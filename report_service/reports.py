# -*- coding: utf-8 -*-
"""报告生命周期：创建、快照、修订、汇总与成品定位。"""
from __future__ import annotations

import json
import re
import shutil
from datetime import datetime
from pathlib import Path

from fastapi import HTTPException

from report_service.config import ID_RE, REPORT_ROOT, SNAPSHOT_DIR
from report_service.runner import (
    missing_artifacts,
    progress,
    read_status,
    runner,
    write_status,
)
from report_service.spec import SpecError, build_spec, normalize_report_type
from report_service.state import CURRENT_CHAT_DIR
from report_service.storage import (
    new_id,
    read_json,
    read_link,
    report_dir,
    session_id_for,
    write_json,
    write_link,
)


def artifact_stamp(target_dir: Path) -> tuple[int, ...]:
    stamps: list[int] = []
    for name in ("spec.json", "report.docx", "report.pdf",
                 "preview.html", "report.json"):
        path = target_dir / name
        if path.exists():
            stamps.append(path.stat().st_mtime_ns)
    for sub in ("chapters", "charts"):
        path = target_dir / sub
        if path.is_dir():
            stamps.extend(
                item.stat().st_mtime_ns
                for item in path.iterdir()
                if item.is_file()
            )
    return tuple(sorted(stamps))


def create_report(payload: dict, session_id: str = "") -> dict:
    report_id = new_id()
    try:
        spec = build_spec(payload, report_id)
    except SpecError as exc:
        raise HTTPException(400, str(exc)) from exc

    target_dir = REPORT_ROOT / report_id
    (target_dir / "work" / "mcp_raw").mkdir(parents=True, exist_ok=True)
    write_json(target_dir / "spec.json", spec)
    if session_id and ID_RE.match(session_id):
        write_json(target_dir / "session.json", {"session_id": session_id})
    write_status(
        target_dir,
        id=report_id,
        status="queued",
        stage="排队中",
        message="",
        error="",
        created_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        started_at="",
        finished_at="",
        duration_s=None,
    )
    runner.start(target_dir, spec)
    return {
        "id": report_id,
        "status": "queued",
        "status_url": f"/api/reports/{report_id}",
        "preview_url": f"/files/{report_id}/preview.html",
        "docx_url": f"/api/reports/{report_id}/docx",
        "pdf_url": f"/api/reports/{report_id}/pdf",
    }


def snapshot_report(target_dir: Path) -> Path:
    """把当前报告整体快照到 versions/<时间戳>/，供修订前回溯。"""
    base = target_dir / SNAPSHOT_DIR
    base.mkdir(parents=True, exist_ok=True)
    target = base / new_id()
    while target.exists():
        target = base / new_id()
    shutil.copytree(
        target_dir,
        target,
        ignore=shutil.ignore_patterns(
            SNAPSHOT_DIR, "chat.jsonl", "agent.log", "status.json", "mcp_raw"
        ),
    )
    write_json(
        target / "snapshot.json",
        {
            "snapshot_of": target_dir.name,
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        },
    )
    return target


def create_snapshot(source_id: str) -> dict:
    """原地修订：先给当前报告打快照，再在原目录里改，报告 ID 保持不变。"""
    target_dir = report_dir(source_id)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    snapshot = snapshot_report(target_dir)
    write_status(
        target_dir,
        id=source_id,
        status="running",
        stage="修订中",
        message=f"已快照到 versions/{snapshot.name}",
        error="",
        started_at=now,
        finished_at="",
        duration_s=None,
    )
    return {
        "id": source_id,
        "mode": "snapshot",
        "snapshot": snapshot,
        "dir": target_dir,
        "url": f"/chat/{source_id}",
        "started": datetime.now(),
    }


def create_revision(source_id: str) -> dict:
    """把源报告复制成新的修订版本，源目录保持不动（模板类报告用）。"""
    source = report_dir(source_id)
    new_report_id = new_id()
    new_dir = REPORT_ROOT / new_report_id
    shutil.copytree(
        source,
        new_dir,
        ignore=shutil.ignore_patterns(
            SNAPSHOT_DIR, "chat.jsonl", "agent.log", "status.json"
        ),
    )
    spec = read_json(new_dir / "spec.json")
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    spec["id"] = new_report_id
    spec["revision_of"] = source_id
    spec["created_at"] = now
    write_json(new_dir / "spec.json", spec)
    write_status(
        new_dir,
        id=new_report_id,
        status="running",
        stage="修订中",
        message=f"基于 {source_id} 生成新版本",
        error="",
        created_at=now,
        started_at=now,
        finished_at="",
        duration_s=None,
    )
    return {
        "id": new_report_id,
        "mode": "revision",
        "source_id": source_id,
        "dir": new_dir,
        "url": f"/chat/{new_report_id}",
        "started": datetime.now(),
    }


def finalize_revision(state: dict) -> None:
    new_dir = state.get("dir") or (REPORT_ROOT / state["id"])
    spec = read_json(new_dir / "spec.json")
    missing = missing_artifacts(new_dir, spec)
    started = state.get("started") or datetime.now()
    finished = datetime.now()
    write_status(
        new_dir,
        status="failed" if missing else "succeeded",
        stage="修订失败" if missing else "已完成",
        message="修订完成" if not missing else "修订未完成",
        error=(
            "缺少产物：" + "、".join(missing)
            if missing
            else ""
        ),
        finished_at=finished.strftime("%Y-%m-%d %H:%M:%S"),
        duration_s=round((finished - started).total_seconds(), 1),
    )


def revision_tool(source_id: str, state: dict):
    from agentscope.tool import FunctionTool

    async def start_report_revision() -> str:
        """为当前报告创建修订版本：复制一份新报告目录，后续修改都在新目录进行。"""
        if not source_id:
            return "当前没有可修订的报告。"
        try:
            data = create_revision(source_id)
        except HTTPException as exc:
            return f"修订未开始：{exc.detail}"
        except OSError as exc:
            return f"修订未开始：{exc}"
        state.update(data)
        return json.dumps(
            {
                "report_id": data["id"],
                "report_dir": f"output/reports/{data['id']}",
                "url": data["url"],
                "source_report_id": source_id,
                "message": (
                    "已创建新版本报告目录，原报告保持不变。之后只在 report_dir "
                    "里修改 chapters/spec.json 并重新构建，不要修改原报告目录。"
                ),
            },
            ensure_ascii=False,
        )

    return FunctionTool(
        start_report_revision,
        is_concurrency_safe=False,
        is_read_only=False,
    )


def snapshot_tool(source_id: str, state: dict):
    from agentscope.tool import FunctionTool

    async def start_report_snapshot() -> str:
        """修订前给当前报告打版本快照（存 versions/），之后在原目录里改。"""
        if not source_id:
            return "当前没有可修订的报告。"
        try:
            data = create_snapshot(source_id)
        except HTTPException as exc:
            return f"快照未创建：{exc.detail}"
        except OSError as exc:
            return f"快照未创建：{exc}"
        state.update(data)
        return json.dumps(
            {
                "report_id": data["id"],
                "report_dir": f"output/reports/{data['id']}",
                "snapshot_dir": (
                    f"output/reports/{data['id']}/{SNAPSHOT_DIR}/"
                    f"{data['snapshot'].name}"
                ),
                "url": data["url"],
                "message": (
                    "已快照当前版本。之后在原报告目录里改 chapters 并重建 "
                    "report.docx / report.html；快照目录只读，不要修改，"
                    "成品文件名保持不变。"
                ),
            },
            ensure_ascii=False,
        )

    return FunctionTool(
        start_report_snapshot,
        is_concurrency_safe=False,
        is_read_only=False,
    )


def report_edit_tool(target_dir: Path, spec: dict, state: dict):
    """模板报告（日报/周报）修订出新目录；自由报告原地快照，目录与 ID 不变。"""
    report_type = str((spec or {}).get("report_type") or "").lower()
    if report_type in ("daily", "weekly"):
        return revision_tool(target_dir.name, state)
    return snapshot_tool(target_dir.name, state)


async def generate_report_tool(
    city: str,
    date: str = "",
    outline: str = "",
    format_requirements: str = "",
    word_limit: int = 0,
    title: str = "",
    export_format: str = "word",
    report_type: str = "daily",
    start_date: str = "",
    end_date: str = "",
) -> str:
    """为指定城市生成一份空气质量日报或周报，后台异步执行。

    Args:
        city: 城市全称，如 长沙市、株洲市、湘潭市。
        date: 日报的分析日期，格式 YYYY-MM-DD；留空表示今天。
        outline: 用户给出的大纲内容要求（章节标题与每章写作要点），原样传入。
        format_requirements: 用户给出的报告格式要求，原样传入。
        word_limit: 正文目标字数，如 1500；没有要求就填 0。
        title: 报告标题，如 长沙市空气质量日报；没有就留空。
        export_format: 导出格式，word 或 pdf；默认 word。
        report_type: 报告类型，daily（日报）或 weekly（周报）；默认 daily。
        start_date: 周报统计开始日期 YYYY-MM-DD，仅 report_type=weekly 时使用。
        end_date: 周报统计结束日期 YYYY-MM-DD，仅 report_type=weekly 时使用。
    """
    if not (city or "").strip():
        return (
            "未启动：这个工具只生成标准空气质量日报/周报，必须指定城市和分析日期。"
            "如果用户要的是基于数据自由组织的分析报告（只给了大纲或没提城市），"
            "请改用 mcp-data-report 技能，不要在这里硬凑。"
        )
    kind = normalize_report_type(report_type)
    today = datetime.now().date().isoformat()
    payload = {
        "city": (city or "").strip(),
        "report_type": kind,
        "export_format": (export_format or "word").strip().lower(),
    }
    if kind == "weekly":
        if (end_date or "").strip():
            payload["end_date"] = end_date.strip()
        elif (date or "").strip():
            payload["end_date"] = date.strip()
        else:
            payload["end_date"] = today
        if (start_date or "").strip():
            payload["start_date"] = start_date.strip()
    else:
        payload["date"] = (date or "").strip() or today
    if (outline or "").strip():
        payload["framework_text"] = outline.strip()
    if (format_requirements or "").strip():
        payload["format_requirements"] = format_requirements.strip()
    if (title or "").strip():
        payload["title"] = title.strip()
    try:
        limit = int(word_limit or 0)
    except (TypeError, ValueError):
        limit = 0
    if limit > 0:
        payload["word_limit"] = limit
    current_chat_dir = CURRENT_CHAT_DIR.get()
    try:
        data = create_report(
            payload, current_chat_dir.name if current_chat_dir is not None else ""
        )
    except HTTPException as exc:
        return f"报告未启动：{exc.detail}"
    if current_chat_dir is not None and not read_link(current_chat_dir):
        write_link(current_chat_dir, data["id"])
    url = f"/chat/{data['id']}"
    kind_label = "周报" if kind == "weekly" else "日报"
    return json.dumps(
        {
            "report_id": data["id"],
            "status": "queued",
            "report_type": kind,
            "url": url,
            "message": (
                f"已开始生成{kind_label}，进度会显示在当前对话里；"
                f"完整报告页 {url}"
            ),
        },
        ensure_ascii=False,
    )


def report_summary(
    target_dir: Path, spec: dict, session_id: str = ""
) -> dict:
    status = read_status(target_dir)
    prog = progress(target_dir, spec)
    result = read_json(target_dir / "report.json")
    versions_dir = target_dir / SNAPSHOT_DIR
    versions = (
        sorted(item.name for item in versions_dir.iterdir() if item.is_dir())
        if versions_dir.is_dir()
        else []
    )
    state = status.get("status")
    if not state:
        state = "succeeded" if prog["has_docx"] and prog["has_preview"] else "unknown"
    return {
        "id": target_dir.name,
        "report_type": spec.get("report_type") or "daily",
        "title": spec.get("title", ""),
        "city": spec.get("city", ""),
        "date": spec.get("date", ""),
        "start_date": spec.get("start_date", ""),
        "end_date": spec.get("end_date", ""),
        "created_at": spec.get("created_at", ""),
        "session_id": session_id or session_id_for(target_dir.name),
        "status": state,
        "stage": status.get("stage") or prog["stage"],
        "error": status.get("error", ""),
        "duration_s": status.get("duration_s"),
        "versions": versions,
        "word_count": result.get("word_count"),
        "word_limit": spec.get("word_limit"),
        "progress": prog,
        "urls": {
            "preview": f"/files/{target_dir.name}/preview.html",
            "docx": f"/api/reports/{target_dir.name}/docx",
            "pdf": f"/api/reports/{target_dir.name}/pdf",
        },
    }


def pick_deliverable(target_dir: Path, name: str) -> Path | None:
    """成品文件：优先固定名，缺失时回退到同类变体（report_redheader.docx 等）。

    模型偶尔会把主成品改名成带用途后缀的变体，平台只认固定名就会 404；
    这里兜一层，取最新的同类文件，保证下载不断。
    """
    fixed = target_dir / name
    if fixed.is_file():
        return fixed
    stem, ext = name.rsplit(".", 1)
    candidates = [
        item
        for item in target_dir.glob(f"{stem}*.{ext}")
        if item.is_file() and not item.name.startswith("~$")
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda item: item.stat().st_mtime)


def safe_filename(title: str, suffix: str) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", title).strip(" .")
    return (name or "report")[:80] + suffix
