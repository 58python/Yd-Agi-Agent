# -*- coding: utf-8 -*-
"""报表 Web 服务入口。

用法（项目根目录）：
    python app.py
    REPORT_PORT=10249 python app.py

浏览器打开 http://127.0.0.1:10249
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent
os.chdir(PROJECT_ROOT)
load_dotenv(PROJECT_ROOT / ".env", override=True)
sys.path.insert(0, str(PROJECT_ROOT))

if sys.stdout and hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if sys.stderr and hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

# 让智能体在 PowerShell 里敲 python 时命中项目 .venv
_BIN_DIR = Path(sys.prefix) / ("Scripts" if sys.platform == "win32" else "bin")
os.environ["PATH"] = (
    f"{sys.prefix}{os.pathsep}{_BIN_DIR}{os.pathsep}"
    f"{os.environ.get('PATH', '')}"
)

import uvicorn  # noqa: E402

from report_service.app import app  # noqa: E402


def main() -> None:
    host = os.getenv("REPORT_HOST", "127.0.0.1")
    port = int(os.getenv("REPORT_PORT", "10249"))
    print(f"报表服务: http://{host}:{port}")
    print(f"MCP 数据源: {os.getenv('MCP_URL', 'http://127.0.0.1:10248/sse')}")
    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()
