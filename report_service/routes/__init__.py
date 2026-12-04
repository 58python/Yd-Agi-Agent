# -*- coding: utf-8 -*-
"""FastAPI 路由模块：页面、报告 API、对话 API。"""
from __future__ import annotations

from fastapi import APIRouter

from report_service.routes import chat, pages, reports

api_router = APIRouter()
api_router.include_router(pages.router)
api_router.include_router(reports.router)
api_router.include_router(chat.router)

__all__ = ["api_router"]
