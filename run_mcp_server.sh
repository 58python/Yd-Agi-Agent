#!/usr/bin/env bash
# 启动 demo MCP 服务端（SSE，默认 10248）
#   bash run_mcp_server.sh
#   MCP_PORT=10250 bash run_mcp_server.sh          # 10248 已被别的服务占用时
#   MCP_MAX_LIMIT=100000 bash run_mcp_server.sh    # 放开单次返回条数上限
# 有 .venv 就自动用 .venv 里的解释器，不用先 activate。
set -euo pipefail
cd "$(dirname "$0")"
PY=python
if [ -x .venv/bin/python ]; then
    PY=.venv/bin/python
elif [ -x .venv/Scripts/python.exe ]; then
    PY=.venv/Scripts/python.exe
fi
exec "$PY" -m mcp_server.server
