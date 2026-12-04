# -*- coding: utf-8 -*-
"""页面路由：工作台、新建报告、报告会话页。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from report_service.config import CHAT_HTML, HOME_HTML, INDEX_HTML
from report_service.storage import report_dir as resolve_report_dir

router = APIRouter()


@router.get("/")
async def home() -> FileResponse:
    if not HOME_HTML.exists():
        raise HTTPException(500, "缺少 web/home.html")
    return FileResponse(HOME_HTML)


@router.get("/new")
async def new_report() -> FileResponse:
    if not INDEX_HTML.exists():
        raise HTTPException(500, "缺少 web/index.html")
    return FileResponse(INDEX_HTML)


@router.get("/chat")
@router.get("/chat/{report_id}")
async def chat(report_id: str | None = None) -> FileResponse:
    if report_id:
        resolve_report_dir(report_id)
    if not CHAT_HTML.exists():
        raise HTTPException(500, "缺少 web/chat.html")
    return FileResponse(CHAT_HTML)
