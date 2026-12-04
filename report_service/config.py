# -*- coding: utf-8 -*-
"""报表服务共享配置：路径、超时与全局常量。"""
from __future__ import annotations

import os
import re
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# 前端静态资源
WEB_DIR = PROJECT_ROOT / "web"
HOME_HTML = WEB_DIR / "home.html"
INDEX_HTML = WEB_DIR / "index.html"
CHAT_HTML = WEB_DIR / "chat.html"

# 运行产物
REPORT_ROOT = PROJECT_ROOT / "output" / "reports"
CHAT_ROOT = PROJECT_ROOT / "output" / "chats"

# 报告 / 会话 ID 只允许安全字符，避免路径穿越
ID_RE = re.compile(r"^[0-9A-Za-z_-]{4,64}$")

# 问答限制
CHAT_MAX_MESSAGE = 4000
CHAT_HISTORY = 12
CHAT_TIMEOUT = float(os.getenv("CHAT_TIMEOUT", "300"))
GENERAL_TIMEOUT = float(os.getenv("GENERAL_TIMEOUT", "300"))

# 修订快照目录
SNAPSHOT_DIR = "versions"

# 模板类报告技能依赖任务单与固定目录，只在报告问答（修订）里暴露；
# 通用对话要报告时走 mcp-data-report（自由报告）或 generate_air_quality_report 工具，
# 否则用户只给大纲说「生成报告」会被路由到模板技能，缺参数直接跑不动。
TEMPLATE_SKILLS = ("air-quality-report", "air-quality-weekly-report")
