# -*- coding: utf-8 -*-
"""Docker 沙箱会话：复用 general_agents_as 的 agentscope-ws-base 镜像。

关键点（与 general_agents_as 的 build_sandbox_agent 保持一致）：

1. ``host_workdir = runtime/workspaces/<session_id>`` 整个目录 bind-mount 到容器
   ``/workspace``，所以落盘中间件在宿主机写进去的文件，容器里立刻可见。
2. 落盘目录用「宿主 work/mcp_raw」+「容器 /workspace/work/mcp_raw」双轨，
   回执给模型看容器路径，Bash 才找得到。
3. 技能整目录复制进会话工作区，``<dir>`` 由 loader 改写成容器路径。
"""
from __future__ import annotations

import os
import shutil
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from agentscope.skill import LocalSkillLoader

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SKILLS_DIR = PROJECT_ROOT / "skills"
WORKSPACES_ROOT = PROJECT_ROOT / "runtime" / "workspaces"

CONTAINER_WORKDIR = "/workspace"
DEFAULT_BASE_IMAGE = "agentscope-ws-base:latest"

# 与 general_agents_as/main.py 的 EXTRA_PIP 完全一致：
# DockerWorkspace 按内容哈希给派生镜像打标签，列表相同就能直接命中服务器上
# 已经构建好的 agentscope-ws-* 镜像，不会因为多一个包触发重建。
DEFAULT_EXTRA_PIP = [
    "numpy==1.26.4", "pandas==1.5.3", "openpyxl", "xlrd",
    "PyMuPDF", "python-pptx", "python-docx", "playwright",
    "markitdown[pptx]", "matplotlib", "seaborn", "plotly", "jupyter",
]

# docx/pptx 的 npm 包装在基础镜像的全局 node_modules 里
DEFAULT_ENV = {"NODE_PATH": "/usr/local/lib/node_modules"}


class ContainerPathSkillLoader(LocalSkillLoader):
    """LocalSkillLoader，但把技能 ``<dir>`` 换算成容器内路径。

    SKILL.md 正文仍在宿主机读取（Skill viewer 用），但注入系统提示词的
    ``<dir>`` 是宿主机绝对路径，容器里不存在——不换算模型照着跑命令会扑空。
    """

    def __init__(self, directory: str, host_root: Path) -> None:
        super().__init__(directory=directory, scan_subdir=True)
        # 必须统一成绝对路径再比：loader 给出的 skill.dir 是绝对路径，
        # 传相对 host_root 会匹配不上，技能 <dir> 就还是宿主机路径。
        self._host_root = (
            str(Path(host_root).resolve()).replace("\\", "/").rstrip("/")
        )

    async def _load_single_skill(self, skill_root):
        skill = await super()._load_single_skill(skill_root)
        if skill is None:
            return None
        skill_dir = str(Path(skill.dir).resolve()).replace("\\", "/")
        if skill_dir.startswith(self._host_root):
            suffix = skill_dir[len(self._host_root):]
            skill = replace(skill, dir=f"{CONTAINER_WORKDIR}{suffix}")
        return skill


@dataclass
class SandboxSession:
    """一个会话对应的沙箱容器。"""

    session_id: str
    session_dir: Path
    workspace: Any
    tools: list[Any]
    skill_loader: ContainerPathSkillLoader

    @property
    def dump_host_dir(self) -> Path:
        """中间件真正写入的宿主机目录。"""
        return self.session_dir / "work" / "mcp_raw"

    @property
    def dump_visible_root(self) -> str:
        """回执里给模型看的容器路径。"""
        return f"{CONTAINER_WORKDIR}/work/mcp_raw"

    async def close(self) -> None:
        try:
            await self.workspace.close()
        except Exception as exc:  # noqa: BLE001  关闭失败不该影响退出
            print(f"[sandbox] 关闭会话 {self.session_id} 失败（忽略）: {exc}")


def new_session_id() -> str:
    return time.strftime("%Y%m%d_%H%M%S")


def _extra_pip() -> list[str]:
    raw = (os.getenv("DEMO_EXTRA_PIP") or "").strip()
    if not raw:
        return list(DEFAULT_EXTRA_PIP)
    return [item.strip() for item in raw.split(",") if item.strip()]


async def open_sandbox(session_id: str | None = None) -> SandboxSession:
    """创建（或复用）会话沙箱并等它就绪。"""
    # aiodocker 是可选依赖，懒加载避免本地没装时 import 就炸
    from agentscope.workspace import DockerWorkspace

    sid = session_id or new_session_id()
    session_dir = WORKSPACES_ROOT / sid
    session_dir.mkdir(parents=True, exist_ok=True)

    # 技能整目录复制进工作区：容器内 /workspace/skills/<name>
    skills_dst = session_dir / "skills"
    skills_dst.mkdir(parents=True, exist_ok=True)
    shutil.copytree(SKILLS_DIR, skills_dst, dirs_exist_ok=True)

    base_image = os.getenv("WORKSPACE_BASE_IMAGE", DEFAULT_BASE_IMAGE)
    extra_pip = _extra_pip()
    print(
        f"[sandbox] 初始化会话 {sid}\n"
        f"          镜像 {base_image}（extra_pip {len(extra_pip)} 个）\n"
        f"          宿主 {session_dir} ⇄ 容器 {CONTAINER_WORKDIR}"
    )
    started = time.perf_counter()

    workspace = DockerWorkspace(
        base_image=base_image,
        host_workdir=str(session_dir),
        extra_pip=extra_pip,
        env=dict(DEFAULT_ENV),
    )
    await workspace.initialize()
    print(f"[sandbox] 就绪 耗时 {time.perf_counter() - started:.1f}s")

    tools = await workspace.list_tools()
    # 纯文本模型：Read 不能把图片/PDF 页作为图像块塞进上下文
    for tool in tools:
        if type(tool).__name__ == "Read":
            tool.model_input_types = ["text/plain"]

    loader = ContainerPathSkillLoader(
        directory=str(skills_dst), host_root=session_dir
    )
    return SandboxSession(
        session_id=sid,
        session_dir=session_dir,
        workspace=workspace,
        tools=tools,
        skill_loader=loader,
    )
