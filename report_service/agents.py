# -*- coding: utf-8 -*-
"""问答智能体装配：报告问答与小合通用对话。"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

from report_service.agent_stream import stream_reply
from report_service.config import CHAT_HISTORY, TEMPLATE_SKILLS
from report_service.prompts import CHAT_SYSTEM_PROMPT, GENERAL_SYSTEM_PROMPT
from report_service.mcp_check import mcp_ready
from report_service.reports import generate_report_tool, report_edit_tool
from report_service.state import CURRENT_CHAT_DIR
from report_service.storage import read_json, read_link


def skill_loader(directory, deny: tuple[str, ...] = ()):
    """技能加载器：按名单剔除不需要在这个智能体里出现的技能。"""
    from agentscope.skill import LocalSkillLoader, SkillLoaderBase

    blocked = set(deny)

    class _Filtered(SkillLoaderBase):
        def __init__(self) -> None:
            self._inner = LocalSkillLoader(
                directory=str(directory), scan_subdir=True
            )

        async def list_skills(self):
            skills = await self._inner.list_skills()
            return [item for item in skills if item.name not in blocked]

    return _Filtered()


async def answer_report(
    report_dir: Path,
    spec: dict,
    history: list[dict],
    question: str,
    revision: dict | None = None,
    emit=None,
) -> str:
    from agentscope.agent import Agent
    from agentscope.message import Msg, TextBlock
    from agentscope.permission import PermissionMode
    from agentscope.skill import LocalSkillLoader
    from agentscope.tool import (
        Bash,
        Edit,
        Glob,
        Grep,
        PowerShell,
        Read,
        Toolkit,
        Write,
    )

    from main import SKILLS_DIR, build_mcps, build_model, dump_config

    mcps = []
    if mcp_ready()[0]:
        raw_dir = report_dir / "work" / "mcp_raw"
        raw_dir.mkdir(parents=True, exist_ok=True)
        mcps = build_mcps(dump_config(
            raw_dir,
            f"output/reports/{report_dir.name}/work/mcp_raw",
        ))

    shell = PowerShell() if sys.platform == "win32" else Bash()
    tools = [
        shell,
        Glob(),
        Grep(),
        Read(model_input_types=["text/plain"]),
        Write(),
        Edit(),
    ]
    if revision is not None:
        tools.append(report_edit_tool(report_dir, spec, revision))
    toolkit = Toolkit(
        tools=tools,
        skills_or_loaders=[
            LocalSkillLoader(directory=str(SKILLS_DIR), scan_subdir=True)
        ],
        mcps=mcps,
    )
    agent = Agent(
        name="报告问答助手",
        system_prompt=CHAT_SYSTEM_PROMPT,
        model=build_model(),
        toolkit=toolkit,
    )
    agent.state.permission_context.mode = PermissionMode("bypass")

    weekly = spec.get("report_type") == "weekly"
    period = (
        f"{spec.get('start_date')} ~ {spec.get('end_date')}"
        if weekly
        else spec.get("date", "")
    )
    parts = [
        f"[报告] {spec.get('title', '')}  {spec.get('city', '')} {period}",
        f"[报告类型] {'周报' if weekly else '日报'}",
        f"[报告目录] {report_dir}",
    ]
    if history:
        parts.append("")
        parts.append("[此前的对话]")
        for msg in history[-CHAT_HISTORY:]:
            who = "用户" if msg["role"] == "user" else "助手"
            parts.append(f"{who}：{msg['content']}")
    parts.extend(["", "[用户新问题]", question])

    reply = await agent.reply(Msg(
        name="user",
        content=[TextBlock(text="\n".join(parts))],
        role="user",
    ))
    return reply.get_text_content() or ""


async def answer_general(
    session_dir: Path,
    session_id: str,
    history: list[dict],
    message: str,
    revision: dict | None = None,
    emit=None,
) -> str:
    from agentscope.agent import Agent
    from agentscope.message import Msg, TextBlock
    from agentscope.permission import PermissionMode
    from agentscope.skill import LocalSkillLoader
    from agentscope.tool import (
        Bash,
        Edit,
        FunctionTool,
        Glob,
        Grep,
        PowerShell,
        Read,
        Toolkit,
        Write,
    )

    from main import SKILLS_DIR, build_mcps, build_model, dump_config
    from report_service.config import REPORT_ROOT

    link = read_link(session_dir)
    if link:
        raw_dir = REPORT_ROOT / link["report_id"] / "work" / "mcp_raw"
        visible_root = f"output/reports/{link['report_id']}/work/mcp_raw"
    else:
        raw_dir = session_dir / "mcp_raw"
        visible_root = f"output/chats/{session_id}/mcp_raw"
    raw_dir.mkdir(parents=True, exist_ok=True)

    mcps = []
    if mcp_ready()[0]:
        mcps = build_mcps(dump_config(raw_dir, visible_root))

    shell = PowerShell() if sys.platform == "win32" else Bash()
    tools = [
        shell,
        Glob(),
        Grep(),
        Read(model_input_types=["text/plain"]),
        Write(),
        Edit(),
        FunctionTool(
            generate_report_tool,
            name="generate_air_quality_report",
            is_concurrency_safe=False,
            is_read_only=False,
        ),
    ]
    if revision is not None and link:
        linked_report_dir = REPORT_ROOT / link["report_id"]
        tools.append(report_edit_tool(
            linked_report_dir,
            read_json(linked_report_dir / "spec.json"),
            revision,
        ))
    toolkit = Toolkit(
        tools=tools,
        skills_or_loaders=[
            skill_loader(SKILLS_DIR, deny=TEMPLATE_SKILLS)
        ],
        mcps=mcps,
    )
    agent = Agent(
        name="小合",
        system_prompt=GENERAL_SYSTEM_PROMPT.format(
            today=datetime.now().date().isoformat()
        ),
        model=build_model(),
        toolkit=toolkit,
    )
    agent.state.permission_context.mode = PermissionMode("bypass")

    parts = [
        f"[当前日期] {datetime.now().date().isoformat()}",
        f"[会话目录] {session_dir}",
    ]
    link = read_link(session_dir)
    if link:
        linked_report_dir = REPORT_ROOT / link["report_id"]
        linked_spec = read_json(linked_report_dir / "spec.json")
        weekly = linked_spec.get("report_type") == "weekly"
        period = (
            f"{linked_spec.get('start_date')} ~ {linked_spec.get('end_date')}"
            if weekly
            else linked_spec.get("date", "")
        )
        parts.extend([
            f"[关联报告] {link['report_id']}  类型 "
            f"{'周报' if weekly else '日报'}  {period}  目录 {linked_report_dir}",
            "[关联报告说明] 本会话已生成这份报告。回答与报告相关的问题时，"
            "先读取 spec.json、work/stats/summary.json、report.json、"
            "chapters/*.md 再作答；禁止读取 work/mcp_raw/ 原始档案；"
            "数字必须与报告一致，报告没覆盖的内容要直说。"
            "用户要求增删章节或改内容时，先调用修订工具建立版本（自由报告用 "
            "start_report_snapshot，日报周报用 start_report_revision），再按技能的"
            "修订流程修改并重建成品。",
        ])
    if history:
        parts.extend(["", "[此前的对话]"])
        for msg in history[-CHAT_HISTORY:]:
            who = "用户" if msg["role"] == "user" else "小合"
            parts.append(f"{who}：{msg['content']}")
    parts.extend(["", "[用户消息]", message])

    user_msg = Msg(
        name="user",
        content=[TextBlock(text="\n".join(parts))],
        role="user",
    )
    token = CURRENT_CHAT_DIR.set(session_dir)
    try:
        if emit is None:
            reply = await agent.reply(user_msg)
            return reply.get_text_content() or ""
        return await stream_reply(agent, user_msg, emit)
    finally:
        CURRENT_CHAT_DIR.reset(token)
