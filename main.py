# -*- coding: utf-8 -*-
"""演示智能体：MCP 取数 -> 自动落盘 -> Bash 分析。

两种执行模式（WORKSPACE_MODE 或 --mode 指定）：

- ``docker``（默认）：每个会话一个 Docker 沙箱，复用 general_agents_as 的
  ``agentscope-ws-base:latest``；Bash/Read/Write 都跑在容器里。
- ``local``：工具直跑宿主机。Linux 用 Bash，Windows 用 PowerShell，
  不需要额外的 shell 环境（排障用）。

用法（在项目根目录）：
    python main.py                          # 交互式控制台（Docker 沙箱）
    python main.py --ask "问题"              # 单轮
    python main.py --list-tools             # 列工具
    python main.py --mode local --ask "问题"  # 退回宿主机直跑
    python main.py --session demo01         # 指定沙箱会话目录（可复用）
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

# .env 优先，避免外部环境变量串台
load_dotenv(override=True)

if sys.stdout and hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if sys.stderr and hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

# 让 Bash 里裸 python/python3 也能用当前解释器（本地模式需要）
_BIN_DIR = Path(sys.prefix) / ("Scripts" if sys.platform == "win32" else "bin")
os.environ["PATH"] = (
    f"{sys.prefix}{os.pathsep}{_BIN_DIR}{os.pathsep}"
    f"{os.environ.get('PATH', '')}"
)

from agentscope.agent import Agent  # noqa: E402
from agentscope.console import launch_console  # noqa: E402
from agentscope.credential import OpenAICredential  # noqa: E402
from agentscope.mcp import HttpMCPConfig  # noqa: E402
from agentscope.message import Msg, TextBlock  # noqa: E402
from agentscope.model import OpenAIChatModel  # noqa: E402
from agentscope.permission import PermissionMode  # noqa: E402
from agentscope.skill import LocalSkillLoader  # noqa: E402
from agentscope.tool import (  # noqa: E402
    Bash,
    Edit,
    Glob,
    Grep,
    PowerShell,
    Read,
    Toolkit,
    Write,
)

from utils.mcp_dump import DumpConfig, DumpingMCPClient  # noqa: E402

PROJECT_ROOT = Path(__file__).resolve().parent
SKILLS_DIR = PROJECT_ROOT / "skills"
WORK_DIR = PROJECT_ROOT / "work"

SYSTEM_PROMPT = """\
你是「海洋监测数据分析助手」，按技能文档取数并做统计分析。

工作纪律:
- 始终用中文回复。
- 需要某项能力时，先用 Skill 工具读技能正文，严格按里面的步骤执行，不要自己发明做法。
- MCP 数据工具返回的数据**已经由系统原样落盘**，工具结果是一条「MCP 档案回执」，
  里面有档案路径、条数、字段和少量预览。分析数据一律用命令行工具（Bash 或 PowerShell，
  以工具列表里实际存在的为准）跑 python 读这个档案:
  - 禁止用 Read 读取数据档案（那会把整份数据重新灌进上下文）；
  - 禁止把原始记录逐条贴进回复；
  - 回复里只写聚合结果（计数、占比、均值、最值、趋势）。
- 回执里「条数校验」提示可能被截断时，按技能文档的扇出规则换维度拆分重取，
  不要拿截断的数据下结论。
- 所有数字必须来自脚本的真实输出，不许估算、不许编造。
- 中间产物写 work/，交付物写 output/。
"""


# ---------------------------------------------------------------- 环境提示
def venv_hint() -> None:
    """项目里有 .venv 却没用它时提醒一句。

    防止误用 conda / 系统解释器跑 demo——那种情况下 pip 装东西会落进共享环境，
    可能把正式项目依赖的 agentscope 版本改掉。
    """
    venv_dir = (PROJECT_ROOT / ".venv").resolve()
    if not venv_dir.exists():
        return
    try:
        if Path(sys.prefix).resolve() == venv_dir:
            return
    except OSError:
        return
    print(
        f"[提示] 当前解释器不是项目虚拟环境：{sys.executable}\n"
        f"       项目里有 {venv_dir}，建议用它里面的 python"
        f"（或 bash run_demo.sh），避免动到共享环境。",
        file=sys.stderr,
    )


# ---------------------------------------------------------------- 模型
def build_model() -> OpenAIChatModel:
    api_key = (os.getenv("OPENAI_API_KEY") or "").strip()
    base_url = (os.getenv("OPENAI_BASE_URL") or "").strip()
    if not api_key:
        raise SystemExit(
            "缺少 OPENAI_API_KEY：请在 .env 里填网关的 key/base_url。\n"
            "只想验证「MCP 返回值能不能自动落盘」时不用模型，"
            "直接跑：python check_dump.py"
        )
    return OpenAIChatModel(
        credential=OpenAICredential(api_key=api_key, base_url=base_url),
        model=os.getenv("MODEL", "your-model-name"),
        context_size=int(os.getenv("MODEL_CONTEXT_SIZE", "100000")),
    )


# ---------------------------------------------------------------- 本地工具
def build_local_tools() -> list:
    """本地模式：Linux 用 Bash，Windows 用 PowerShell（无需 Git Bash）。"""
    shell = PowerShell() if sys.platform == "win32" else Bash()
    return [
        shell,
        Grep(),
        Glob(),
        Read(model_input_types=["text/plain"]),
        Write(),
        Edit(),
    ]


# ---------------------------------------------------------------- 装配
def dump_config(host_dir: Path, visible_root: str) -> DumpConfig:
    return DumpConfig(
        host_dir=host_dir,
        visible_root=visible_root,
        rewrite_limit=os.getenv("MCP_REWRITE_LIMIT", "on").lower()
        not in ("0", "off", "false", "no"),
        limit_value=int(os.getenv("MCP_LIMIT", "100000")),
        preview_lines=int(os.getenv("MCP_PREVIEW_LINES", "20")),
        echo_full_max_bytes=int(os.getenv("MCP_ECHO_FULL_MAX_BYTES", "4096")),
    )


def build_mcps(cfg: DumpConfig) -> list[DumpingMCPClient]:
    url = os.getenv("MCP_URL", "http://127.0.0.1:10248/sse").strip()
    if not url:
        return []
    raw_headers = os.getenv("MCP_HEADERS", "").strip()
    headers = json.loads(raw_headers) if raw_headers else None
    client = DumpingMCPClient(
        name=os.getenv("MCP_NAME", "demo-mcp"),
        is_stateful=False,
        mcp_config=HttpMCPConfig(
            type="http_mcp",
            url=url,
            headers=headers,
            timeout=float(os.getenv("MCP_TIMEOUT", "300")),
        ),
        execution_timeout=float(os.getenv("MCP_EXEC_TIMEOUT", "600")),
        dump_cfg=cfg,
    )
    logging.getLogger("demo").info("接入 MCP 数据源: %s", url)
    return [client]


def build_agent(
    tools: list,
    skill_loader: LocalSkillLoader,
    cfg: DumpConfig,
    offloader=None,
) -> Agent:
    toolkit = Toolkit(
        tools=tools,
        skills_or_loaders=[skill_loader],
        mcps=build_mcps(cfg),
    )
    agent = Agent(
        name="海洋数据分析助手",
        system_prompt=SYSTEM_PROMPT,
        model=build_model(),
        toolkit=toolkit,
        offloader=offloader,  # 沙箱模式下超长上下文/工具结果卸载到工作区
    )
    agent.state.permission_context.mode = PermissionMode(
        os.getenv("PERMISSION_MODE", "bypass")
    )
    return agent


async def _print_tools(toolkit: Toolkit) -> None:
    schemas = await toolkit.get_tool_schemas()
    for schema in schemas:
        func = schema.get("function", {})
        desc = (func.get("description") or "").splitlines()[0][:60]
        print(f"- {func.get('name')}    {desc}")
    print(f"\n共 {len(schemas)} 个工具")


async def _ask(agent: Agent, question: str) -> None:
    reply = await agent.reply(
        Msg(name="user", content=[TextBlock(text=question)], role="user")
    )
    print("\n" + "=" * 60)
    print(reply.get_text_content())


# ---------------------------------------------------------------- 运行模式
async def _run_docker(args: argparse.Namespace) -> None:
    from utils.sandbox import open_sandbox

    session = await open_sandbox(args.session)
    try:
        cfg = dump_config(session.dump_host_dir, session.dump_visible_root)
        print(f"落盘目录 : {cfg.host_dir}")
        print(f"回执路径 : {cfg.visible_root}/<档案名>\n")

        agent = build_agent(
            session.tools, session.skill_loader, cfg, offloader=session.workspace
        )
        if args.list_tools:
            await _print_tools(agent.toolkit)
        elif args.ask:
            await _ask(agent, args.ask)
        else:
            await launch_console(agent)
    finally:
        await session.close()


def _run_local(args: argparse.Namespace) -> None:
    cfg = dump_config(WORK_DIR / "mcp_raw", "work/mcp_raw")
    print(f"落盘目录 : {cfg.host_dir}")
    print(f"回执路径 : {cfg.visible_root}/<档案名>\n")

    loader = LocalSkillLoader(directory=str(SKILLS_DIR), scan_subdir=True)
    agent = build_agent(build_local_tools(), loader, cfg)
    if args.list_tools:
        asyncio.run(_print_tools(agent.toolkit))
    elif args.ask:
        asyncio.run(_ask(agent, args.ask))
    else:
        asyncio.run(launch_console(agent))


def main() -> None:
    venv_hint()
    parser = argparse.ArgumentParser(description="MCP 落盘演示智能体")
    parser.add_argument("--ask", help="单轮提问后退出")
    parser.add_argument("--list-tools", action="store_true", help="打印工具清单")
    parser.add_argument(
        "--mode", choices=["docker", "local"], default=None,
        help="执行模式，默认读 WORKSPACE_MODE（缺省 docker）",
    )
    parser.add_argument(
        "--session", default=None,
        help="沙箱会话目录名，缺省按时间戳新建（复用同名可接着上一轮）",
    )
    args = parser.parse_args()

    mode = args.mode or os.getenv("WORKSPACE_MODE", "docker")
    print(f"skills   : {SKILLS_DIR}")
    print(f"执行模式 : {mode}")
    print(f"MCP_URL  : {os.getenv('MCP_URL', 'http://127.0.0.1:10248/sse')}")

    if mode == "docker":
        asyncio.run(_run_docker(args))
    else:
        _run_local(args)


if __name__ == "__main__":
    main()
