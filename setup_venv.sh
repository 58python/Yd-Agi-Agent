#!/usr/bin/env bash
# 创建项目内的 .venv 并装依赖（Linux / macOS）
#   bash setup_venv.sh
#   PIP_INDEX=https://pypi.tuna.tsinghua.edu.cn/simple bash setup_venv.sh   # 国内加速
set -euo pipefail
cd "$(dirname "$0")"

PY=${PYTHON:-python3}
if ! command -v "$PY" >/dev/null 2>&1; then
    PY=python
fi
"$PY" -V

"$PY" -m venv .venv
PIP_ARGS=(--no-input --disable-pip-version-check --progress-bar off -r requirements.txt)
if [ -n "${PIP_INDEX:-}" ]; then
    PIP_ARGS+=(-i "$PIP_INDEX")
fi
.venv/bin/python -m pip install "${PIP_ARGS[@]}"

echo
echo "完成：.venv"
echo "启动：bash run_mcp_server.sh / bash run_demo.sh --ask \"...\"（脚本会自动用 .venv）"
