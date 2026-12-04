# -*- coding: utf-8 -*-
"""把智能体执行过程转成前端可读事件（思考、工具调用、结果、回复文本增量）。

问答接口用 SSE 边跑边推，前端能看到模型实际执行了哪些动作
（读了哪个文件、搜了什么、跑了什么命令、结果几条），
而不是等整轮跑完只看到一句「正在思考」。

事件格式（都带 ``type``）：

- ``{"type": "thinking", "delta": "..."}`` / ``{"type": "thinking_end"}``
- ``{"type": "tool", "id": ..., "name": "Read", "kind": "read",
   "label": "读取", "icon": "◫", "summary": "路径"}``
- ``{"type": "tool_result", "id": ..., "ok": true, "result": "已读取 120 行",
   "rows": 120}``
- ``{"type": "text", "delta": "..."}``
- ``{"type": "text_reset"}``：开始调工具，先把已流出的旁白清掉
"""
from __future__ import annotations

import json

TOOL_LABELS = {
    "Bash": "命令",
    "PowerShell": "命令",
    "Read": "读取",
    "Write": "写入",
    "Edit": "修改",
    "Grep": "搜索",
    "Glob": "查找",
    "Skill": "技能",
}

TOOL_ICONS = {
    "Bash": ">_",
    "PowerShell": ">_",
    "Read": "◫",
    "Write": "✎",
    "Edit": "✎",
    "Grep": "⌕",
    "Glob": "⌕",
    "Skill": "✦",
}

MAX_SUMMARY = 220
MAX_RESULT_CHARS = 400_000
MAX_THINKING_CHARS = 6000
_ERROR_STATES = {"error", "failed", "failure", "timeout", "cancelled", "canceled"}


def parse_arguments(raw: str) -> dict:
    try:
        data = json.loads(raw or "")
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _first(data: dict, keys: tuple[str, ...]) -> str:
    for key in keys:
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def tool_kind(name: str) -> str:
    if name == "Read":
        return "read"
    if name in ("Grep", "Glob"):
        return "search"
    if name in ("Bash", "PowerShell"):
        return "command"
    if name in ("Write", "Edit"):
        return "write"
    if name == "Skill":
        return "skill"
    if name.startswith("mcp__"):
        return "mcp"
    return "other"


def tool_icon(name: str) -> str:
    if name in TOOL_ICONS:
        return TOOL_ICONS[name]
    return "◈" if name.startswith("mcp__") else "·"


def tool_label(name: str) -> str:
    if name in TOOL_LABELS:
        return TOOL_LABELS[name]
    if name.startswith("mcp__"):
        return "调用"
    return "工具"


def tool_summary(name: str, data: dict) -> str:
    """从工具参数里挑一行最能说明「它在干什么」的信息。"""
    if name in ("Bash", "PowerShell"):
        value = _first(data, ("command", "cmd", "script"))
    elif name in ("Read", "Write", "Edit"):
        value = _first(data, ("file_path", "path", "filePath"))
    elif name == "Grep":
        pattern = _first(data, ("pattern", "query"))
        scope = _first(data, ("path", "glob", "file_path"))
        value = f"{pattern}  {scope}".strip()
    elif name == "Glob":
        value = _first(data, ("pattern", "path", "glob"))
    elif name == "Skill":
        value = _first(data, ("name", "skill", "skill_name"))
    else:
        value = _first(
            data,
            ("command", "file_path", "path", "query", "pattern", "name", "text"),
        )
        if not value:
            # MCP 工具的参数是业务字段（city / start_date / param_codes…），
            # 挑前两个拼成一行，让人看得出"查了什么"。
            pairs = [
                f"{key}={item}"
                for key, item in data.items()
                if isinstance(item, (str, int, float)) and str(item)
            ][:2]
            value = " ".join(pairs)
    value = " ".join(value.split())
    if not value:
        return "（无参数）"
    return value if len(value) <= MAX_SUMMARY else value[:MAX_SUMMARY] + "…"


def is_ok(state) -> bool:
    if state is None:
        return True
    if isinstance(state, dict):
        flag = state.get("ok", state.get("success", state.get("status")))
        if isinstance(flag, bool):
            return flag
        if flag is None:
            return True
        return str(flag).lower() not in _ERROR_STATES
    return str(state).lower() not in _ERROR_STATES


def result_summary(name: str, text: str) -> tuple[str, int]:
    """把工具返回文本压成一行结果（条数 / 行数 / 是否空）。"""
    body = (text or "").strip()
    if "[MCP 档案回执]" in body:
        return "已落盘", 0
    if not body:
        return "无返回内容", 0
    lines = [line for line in body.splitlines() if line.strip()]
    lowered = body.lower()
    if name in ("Grep", "Glob"):
        if (
            "no matches" in lowered
            or "not found" in lowered
            or "0 matches" in lowered
            or "未找到" in body
        ):
            return "未找到结果", 0
        return f"找到 {len(lines)} 行", len(lines)
    if name == "Read":
        return f"已读取 {len(lines)} 行", len(lines)
    if name in ("Bash", "PowerShell"):
        return (f"输出 {len(lines)} 行" if lines else "无输出"), len(lines)
    if name in ("Write", "Edit"):
        return "已写入", 0
    return f"返回 {len(lines)} 行", len(lines)


async def stream_reply(agent, msg, emit) -> str:
    """跑一轮智能体，边跑边把思考、工具调用与文本增量交给 ``emit``。

    ``emit`` 是 async 可调用对象，接收上面那种事件字典。
    返回值是最终回复全文（与 ``agent.reply`` 一致）。
    """
    buffers: dict[str, str] = {}
    call_names: dict[str, str] = {}
    results: dict[str, str] = {}
    final_text = ""
    thinking_chars = 0

    from agentscope.message import Msg

    async for event in agent.reply_stream(msg, yield_final_msg=True):
        if isinstance(event, Msg):
            final_text = event.get_text_content() or ""
            continue
        kind = type(event).__name__
        if kind == "ToolCallStartEvent":
            # 模型调用工具前的旁白（"Let me ..."）不属于最终回答，
            # 这里让前端清掉，避免把过程话术留在回答气泡里。
            await emit({"type": "text_reset"})
            buffers[event.tool_call_id] = ""
            call_names[event.tool_call_id] = event.tool_call_name or ""
        elif kind == "ToolCallDeltaEvent":
            if event.tool_call_id in buffers:
                buffers[event.tool_call_id] += event.delta or ""
        elif kind == "ToolCallEndEvent":
            tool_id = event.tool_call_id
            name = call_names.get(tool_id, "") or ""
            raw = buffers.pop(tool_id, "")
            results[tool_id] = ""
            await emit({
                "type": "tool",
                "id": tool_id,
                "name": name,
                "kind": tool_kind(name),
                "label": tool_label(name),
                "icon": tool_icon(name),
                "summary": tool_summary(name, parse_arguments(raw)),
            })
        elif kind == "ToolResultTextDeltaEvent":
            tool_id = event.tool_call_id
            if tool_id in results:
                if len(results[tool_id]) < MAX_RESULT_CHARS:
                    results[tool_id] += event.delta or ""
        elif kind == "ToolResultEndEvent":
            tool_id = event.tool_call_id
            name = call_names.pop(tool_id, "") or ""
            text = results.pop(tool_id, "")
            summary_text, rows = result_summary(name, text)
            await emit({
                "type": "tool_result",
                "id": tool_id,
                "ok": is_ok(getattr(event, "state", None)),
                "result": summary_text,
                "rows": rows,
            })
        elif kind == "ThinkingBlockDeltaEvent":
            delta = event.delta or ""
            if delta and thinking_chars < MAX_THINKING_CHARS:
                thinking_chars += len(delta)
                await emit({"type": "thinking", "delta": delta})
        elif kind == "ThinkingBlockEndEvent":
            await emit({"type": "thinking_end"})
        elif kind == "TextBlockDeltaEvent":
            delta = event.delta or ""
            if delta:
                await emit({"type": "text", "delta": delta})
        elif kind == "ReplyEndEvent":
            error = getattr(event, "error", None)
            if error:
                raise RuntimeError(str(error))

    return final_text
