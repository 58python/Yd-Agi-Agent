# -*- coding: utf-8 -*-
"""本地存储：JSON 读写、报告/会话目录、聊天记录与关联文件。"""
from __future__ import annotations

import json
import os
import secrets
from datetime import datetime
from pathlib import Path

from fastapi import HTTPException

from report_service.config import CHAT_ROOT, ID_RE, REPORT_ROOT


def write_json(path: Path, data: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    os.replace(tmp, path)


def read_json(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def new_id(prefix: str = "") -> str:
    return (
        prefix
        + datetime.now().strftime("%Y%m%d-%H%M%S")
        + "-"
        + secrets.token_hex(2)
    )


def report_dir(report_id: str) -> Path:
    if not ID_RE.match(report_id or ""):
        raise HTTPException(404, "报告不存在")
    path = (REPORT_ROOT / report_id).resolve()
    if path.parent != REPORT_ROOT.resolve() or not path.is_dir():
        raise HTTPException(404, "报告不存在")
    return path


def model_ready() -> tuple[bool, str]:
    if not (os.getenv("OPENAI_API_KEY") or "").strip():
        return False, "缺少 OPENAI_API_KEY：请先在 .env 里配置模型网关"
    return True, ""


def chat_path(target_dir: Path) -> Path:
    return target_dir / "chat.jsonl"


def read_chat(target_dir: Path) -> list[dict]:
    path = chat_path(target_dir)
    if not path.exists():
        return []
    messages: list[dict] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict) and item.get("role") in ("user", "assistant"):
            message = {
                "role": item["role"],
                "content": str(item.get("content", "")),
                "time": str(item.get("time", "")),
            }
            kind = str(item.get("kind") or "")
            if kind:
                message["kind"] = kind
            messages.append(message)
    return messages


def append_chat(
    target_dir: Path, role: str, content: str, kind: str = ""
) -> None:
    item = {
        "role": role,
        "content": content,
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    if kind:
        item["kind"] = kind
    with chat_path(target_dir).open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(item, ensure_ascii=False) + "\n")


def session_dir(session_id: str, create: bool = False) -> Path:
    if not ID_RE.match(session_id or ""):
        raise HTTPException(404, "会话不存在")
    path = (CHAT_ROOT / session_id).resolve()
    if path.parent != CHAT_ROOT.resolve():
        raise HTTPException(404, "会话不存在")
    if create:
        (path / "mcp_raw").mkdir(parents=True, exist_ok=True)
    elif not path.is_dir():
        raise HTTPException(404, "会话不存在")
    return path


def read_link(target_session_dir: Path) -> dict:
    data = read_json(target_session_dir / "link.json")
    report_id = str(data.get("report_id") or "")
    if not ID_RE.match(report_id):
        return {}
    return {
        "report_id": report_id,
        "created_at": str(data.get("created_at") or ""),
    }


def write_link(target_session_dir: Path, report_id: str) -> dict:
    link = {
        "report_id": report_id,
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    write_json(target_session_dir / "link.json", link)
    return link


def session_id_for(report_id: str) -> str:
    session_id = str(
        read_json(REPORT_ROOT / report_id / "session.json").get("session_id") or ""
    )
    return session_id if ID_RE.match(session_id) else ""


def linked_sessions() -> dict[str, str]:
    """报告 ID -> 会话 ID 的映射（同一报告只认最早关联的会话）。"""
    mapping: dict[str, str] = {}
    if not CHAT_ROOT.exists():
        return mapping
    for item in CHAT_ROOT.iterdir():
        if not item.is_dir():
            continue
        link = read_link(item)
        if link:
            mapping.setdefault(link["report_id"], item.name)
    return mapping
