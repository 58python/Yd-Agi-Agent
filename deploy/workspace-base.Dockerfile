# 沙箱基础镜像（与 general_agents_as/deploy/workspace-base.Dockerfile 完全一致）
#
# 服务器上通常已经有 agentscope-ws-base:latest，直接复用即可，不必重建：
#   docker images | grep agentscope-ws-base
# 需要重建时（在项目根目录执行）：
#   docker build -t agentscope-ws-base:latest -f deploy/workspace-base.Dockerfile deploy/
#
# AgentScope 的 DockerWorkspace 会在这层之上按需叠加 gateway + extra_pip，
# 用内容哈希打标签缓存；本 demo 的 DEMO_EXTRA_PIP 默认与 general_agents_as 一致，
# 因此能命中已有镜像，不会重建。
FROM python:3.11-slim

# pandoc: 文档转换备用; fonts-noto-cjk: 容器内生成 PDF/图片时中文不乱码
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      pandoc fonts-noto-cjk curl ca-certificates \
 && rm -rf /var/lib/apt/lists/*

# node 22 + 全局 docx/pptx npm 包（本 demo 不用，但与 general_agents_as 共用同一镜像）
RUN curl -fsSL https://deb.nodesource.com/setup_22.x | bash - \
 && apt-get install -y --no-install-recommends nodejs \
 && rm -rf /var/lib/apt/lists/* \
 && npm install -g docx pptxgenjs react-icons react react-dom sharp \
 && rm -rf /root/.npm

# playwright 浏览器内核（本 demo 不用，保持与 general_agents_as 同镜像）
ENV PLAYWRIGHT_DOWNLOAD_HOST=https://cdn.npmmirror.com/binaries/playwright
RUN pip install --no-cache-dir playwright \
 && python -m playwright install --with-deps chromium \
 && rm -rf /root/.cache/pip
