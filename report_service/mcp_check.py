# -*- coding: utf-8 -*-
"""MCP 数据源可达性检查。

日报已改为请求技能配置的 HTTP 接口，不再依赖 MCP；MCP 只用于补充分析，
所以不可达时不再拦截报告生成，只在运行时少接一组工具。
"""
from __future__ import annotations

import os
import socket
from urllib.parse import urlparse


def mcp_url() -> str:
    return os.getenv("MCP_URL", "http://127.0.0.1:10248/sse").strip()


def mcp_ready() -> tuple[bool, str]:
    url = mcp_url()
    parsed = urlparse(url)
    host = parsed.hostname
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    if not host:
        return False, f"MCP_URL 配置不合法: {url}"
    try:
        with socket.create_connection((host, port), timeout=1.2):
            pass
        return True, ""
    except OSError as exc:
        return False, (
            f"MCP 数据源不可达：{url}（{exc}）。"
            "日报生成不受影响；需要 MCP 补充分析时先启动：bash run_mcp_server.sh"
        )
