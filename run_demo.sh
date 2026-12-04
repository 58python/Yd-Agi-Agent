#!/usr/bin/env bash
# 启动演示智能体（默认 docker 沙箱模式）
#   bash run_demo.sh                                  # 交互式
#   bash run_demo.sh --ask "2026年夏季各海域统计"      # 单轮
#   bash run_demo.sh --list-tools                     # 只列工具（会先起沙箱）
#   bash run_demo.sh --mode local --ask "..."         # 退回宿主机直跑（排障）
#   bash run_demo.sh --session demo01                 # 复用会话目录
# 有 .venv 就自动用 .venv 里的解释器，不用先 activate。
set -euo pipefail
cd "$(dirname "$0")"
PY=python
if [ -x .venv/bin/python ]; then
    PY=.venv/bin/python
elif [ -x .venv/Scripts/python.exe ]; then
    PY=.venv/Scripts/python.exe
fi
exec "$PY" main.py "$@"
