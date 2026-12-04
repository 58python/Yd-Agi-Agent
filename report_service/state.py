# -*- coding: utf-8 -*-
"""进程内共享的并发锁与请求上下文。"""
from __future__ import annotations

import asyncio
from contextvars import ContextVar
from pathlib import Path

# 同一份报告 / 会话同时只允许一轮问答，避免并发写坏 chat.jsonl
CHAT_LOCKS: dict[str, asyncio.Lock] = {}
GENERAL_LOCKS: dict[str, asyncio.Lock] = {}

# 生成报告工具需要知道当前会话目录，用于建立会话与报告的关联
CURRENT_CHAT_DIR: ContextVar[Path | None] = ContextVar(
    "current_chat_dir", default=None
)
