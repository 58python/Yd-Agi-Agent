# -*- coding: utf-8 -*-
"""报表 Web 服务装配：中间件、静态资源与路由注册。"""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from report_service.config import CHAT_ROOT, REPORT_ROOT, WEB_DIR
from report_service.routes import api_router
from report_service.runner import runner


@asynccontextmanager
async def lifespan(_: FastAPI):
    REPORT_ROOT.mkdir(parents=True, exist_ok=True)
    CHAT_ROOT.mkdir(parents=True, exist_ok=True)
    runner.reconcile()
    yield


app = FastAPI(title="智能数据报表", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def revalidate_assets(request, call_next):
    response = await call_next(request)
    path = request.url.path
    is_page = path in ("/", "/new") or path == "/chat" or path.startswith("/chat/")
    if path.startswith("/static/") or is_page:
        response.headers["Cache-Control"] = "no-cache, must-revalidate"
    return response


if WEB_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")

app.include_router(api_router)
