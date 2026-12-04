#!/usr/bin/env bash
# 启动智能报表 Web 服务（默认 http://127.0.0.1:10249）
# 日报走技能配置的 HTTP 接口，不依赖 MCP；需要补充分析时再启动：bash run_mcp_server.sh
# 有 .venv 就自动用 .venv 里的解释器，不用先 activate。
set -euo pipefail
cd "$(dirname "$0")"
PY=python
if [ -x .venv/bin/python ]; then
    PY=.venv/bin/python
elif [ -x .venv/Scripts/python.exe ]; then
    PY=.venv/Scripts/python.exe
fi
exec "$PY" app.py "$@"
