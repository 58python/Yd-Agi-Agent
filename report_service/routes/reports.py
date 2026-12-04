# -*- coding: utf-8 -*-
"""报告 API：创建、列表、详情、实时进度、下载与文件访问。"""
from __future__ import annotations

import os
import shutil

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import FileResponse, RedirectResponse

from report_service.adoption import ensure_platform_files
from report_service.config import CHAT_ROOT, REPORT_ROOT
from report_service.live import (
    live_chapters,
    live_draft,
    live_elapsed,
    live_tasks,
    live_thoughts,
)
from report_service.mcp_check import mcp_ready, mcp_url
from report_service.reports import (
    create_report as create_report_task,
    pick_deliverable,
    report_summary,
    safe_filename,
)
from report_service.runner import progress, read_status
from report_service.spec import template_payload
from report_service.state import CHAT_LOCKS, GENERAL_LOCKS
from report_service.storage import (
    linked_sessions,
    model_ready,
    read_chat,
    read_json,
    read_link,
    report_dir as resolve_report_dir,
    session_id_for,
)
from report_service.text import clean_reply

router = APIRouter()


@router.get("/api/health")
async def health() -> dict:
    mcp_ok, mcp_error = mcp_ready()
    model_ok, model_error = model_ready()
    return {
        "mcp": {
            "ok": mcp_ok,
            "url": mcp_url(),
            "error": mcp_error,
        },
        "model": {
            "ok": model_ok,
            "name": os.getenv("MODEL", ""),
            "error": model_error,
        },
    }


@router.get("/api/template")
async def template(city: str = "长沙市", report_type: str = "daily") -> dict:
    return template_payload(city, report_type)


@router.post("/api/reports")
async def create_report(payload: dict = Body(...)) -> dict:
    model_ok, model_error = model_ready()
    if not model_ok:
        raise HTTPException(400, model_error)
    return create_report_task(payload)


@router.get("/api/reports")
async def list_reports() -> dict:
    items: list[dict] = []
    linked = linked_sessions()
    if REPORT_ROOT.exists():
        for item in REPORT_ROOT.iterdir():
            if not item.is_dir():
                continue
            spec = read_json(item / "spec.json")
            if not spec:
                continue
            items.append(
                report_summary(item, spec, linked.get(item.name, ""))
            )
    items.sort(key=lambda entry: entry.get("created_at", ""), reverse=True)
    return {"reports": items}


@router.get("/api/reports/{report_id}")
async def get_report(report_id: str) -> dict:
    target_dir = resolve_report_dir(report_id)
    spec = read_json(target_dir / "spec.json")
    if not spec:
        raise HTTPException(404, "报告不存在")
    data = report_summary(target_dir, spec)
    data["spec"] = spec
    result = read_json(target_dir / "report.json")
    if result:
        data["result"] = {
            "generated_at": result.get("generated_at"),
            "word_count": result.get("word_count"),
            "chapters": [
                {
                    "index": chapter.get("index"),
                    "title": chapter.get("title"),
                    "words": chapter.get("words"),
                    "html": chapter.get("html", ""),
                }
                for chapter in result.get("chapters", [])
            ],
            "charts": result.get("charts", []),
        }
    reply_path = target_dir / "agent_reply.md"
    if reply_path.exists():
        data["agent_reply"] = clean_reply(
            reply_path.read_text(encoding="utf-8")
        )[:4000]
    return data


@router.get("/api/reports/{report_id}/live")
async def live_report(report_id: str) -> dict:
    target_dir = resolve_report_dir(report_id)
    spec = read_json(target_dir / "spec.json")
    if not spec:
        raise HTTPException(404, "报告不存在")
    status = read_status(target_dir)
    prog = progress(target_dir, spec)
    state = status.get("status") or ""
    active = state in ("queued", "running")
    chapters = live_chapters(target_dir, spec)
    return {
        "id": report_id,
        "status": state,
        "stage": status.get("stage") or prog["stage"],
        "active": active,
        "percent": prog["percent"],
        "elapsed_s": live_elapsed(status),
        "thoughts": live_thoughts(prog, active, spec),
        "tasks": live_tasks(target_dir, prog, spec, active, chapters),
        "chapters": chapters,
        "draft": live_draft(target_dir, spec, active, len(chapters)),
    }


@router.delete("/api/reports/{report_id}")
async def delete_report(report_id: str) -> dict:
    target_dir = resolve_report_dir(report_id)
    if read_status(target_dir).get("status") in ("queued", "running"):
        raise HTTPException(409, "报告还在生成中，完成后再删除")

    candidates = [session_id_for(report_id), linked_sessions().get(report_id, "")]
    session_id = ""
    session_removed = False
    for candidate in candidates:
        if not candidate:
            continue
        target_session_dir = (CHAT_ROOT / candidate).resolve()
        if (
            target_session_dir.parent != CHAT_ROOT.resolve()
            or not target_session_dir.is_dir()
        ):
            continue
        if read_link(target_session_dir).get("report_id") != report_id:
            continue
        shutil.rmtree(target_session_dir, ignore_errors=True)
        session_id = candidate
        session_removed = True
        break
    shutil.rmtree(target_dir, ignore_errors=True)
    CHAT_LOCKS.pop(report_id, None)
    if session_id:
        GENERAL_LOCKS.pop(session_id, None)
    return {
        "deleted": report_id,
        "session_id": session_id,
        "session_removed": session_removed,
    }


@router.get("/api/reports/{report_id}/chat")
async def get_chat(report_id: str) -> dict:
    target_dir = resolve_report_dir(report_id)
    return {"messages": read_chat(target_dir)}


@router.get("/api/reports/{report_id}/preview")
async def preview(report_id: str) -> RedirectResponse:
    resolve_report_dir(report_id)
    return RedirectResponse(f"/files/{report_id}/preview.html")


@router.get("/api/reports/{report_id}/docx")
async def download_docx(report_id: str) -> FileResponse:
    target_dir = resolve_report_dir(report_id)
    path = pick_deliverable(target_dir, "report.docx")
    if path is None:
        raise HTTPException(404, "Word 报告尚未生成")
    spec = read_json(target_dir / "spec.json")
    return FileResponse(
        path,
        media_type=(
            "application/vnd.openxmlformats-officedocument"
            ".wordprocessingml.document"
        ),
        filename=safe_filename(spec.get("title", report_id), ".docx"),
        headers={"Cache-Control": "no-store"},
    )


@router.get("/api/reports/{report_id}/pdf")
async def download_pdf(report_id: str) -> FileResponse:
    target_dir = resolve_report_dir(report_id)
    path = pick_deliverable(target_dir, "report.pdf")
    if path is None:
        raise HTTPException(404, "PDF 报告尚未生成")
    spec = read_json(target_dir / "spec.json")
    return FileResponse(
        path,
        media_type="application/pdf",
        filename=safe_filename(spec.get("title", report_id), ".pdf"),
        headers={"Cache-Control": "no-store"},
    )


@router.get("/files/{report_id}/{file_path:path}")
async def report_file(report_id: str, file_path: str) -> FileResponse:
    target_dir = resolve_report_dir(report_id)
    target = (target_dir / file_path).resolve()
    if not target.is_file() and file_path.replace("\\", "/") == "preview.html":
        # 登记时 report.html 可能还没落盘，取预览时再补一次，避免面板空白
        ensure_platform_files(target_dir)
    if not target.is_relative_to(target_dir) or not target.is_file():
        raise HTTPException(404, "文件不存在")
    return FileResponse(target, headers={"Cache-Control": "no-store"})
