# -*- coding: utf-8 -*-
"""对话 API：报告追问与小合通用对话（含 SSE 流式）。"""
from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from fastapi import APIRouter, Body, HTTPException

from report_service.adoption import (
    adopt_chat_report,
    adopt_manual_report,
    adopt_referenced_report,
)
from report_service.agents import answer_general, answer_report
from report_service.config import (
    CHAT_MAX_MESSAGE,
    CHAT_TIMEOUT,
    GENERAL_TIMEOUT,
    REPORT_ROOT,
)
from report_service.reports import artifact_stamp, finalize_revision
from report_service.runner import read_status
from report_service.sse import sse_response
from report_service.state import CHAT_LOCKS, GENERAL_LOCKS
from report_service.storage import (
    append_chat,
    model_ready,
    new_id,
    read_chat,
    read_json,
    read_link,
    report_dir as resolve_report_dir,
    session_dir as resolve_session_dir,
    write_link,
)
from report_service.text import (
    attach_report_link,
    clean_reply,
    looks_like_report_request,
)

router = APIRouter()


def report_chat_input(report_id: str, payload: dict) -> tuple[Path, str, dict]:
    target_dir = resolve_report_dir(report_id)
    message = str(payload.get("message") or "").strip()
    if not message:
        raise HTTPException(400, "请输入问题")
    if len(message) > CHAT_MAX_MESSAGE:
        raise HTTPException(400, f"问题过长，请控制在 {CHAT_MAX_MESSAGE} 字以内")

    if read_status(target_dir).get("status") in ("queued", "running"):
        raise HTTPException(409, "报告还在生成中，完成后再追问")
    model_ok, model_error = model_ready()
    if not model_ok:
        raise HTTPException(400, model_error)
    spec = read_json(target_dir / "spec.json")
    if not spec:
        raise HTTPException(404, "报告不存在")
    return target_dir, message, spec


async def run_report_chat(
    report_id: str,
    target_dir: Path,
    spec: dict,
    message: str,
    emit=None,
) -> dict:
    stamp = artifact_stamp(target_dir)
    lock = CHAT_LOCKS.setdefault(report_id, asyncio.Lock())
    async with lock:
        history = read_chat(target_dir)
        revision: dict = {}
        try:
            text = await asyncio.wait_for(
                answer_report(target_dir, spec, history, message, revision, emit=emit),
                timeout=CHAT_TIMEOUT,
            )
        except asyncio.TimeoutError as exc:
            raise HTTPException(504, "回答超时，请稍后重试") from exc
        except HTTPException:
            raise
        except Exception as exc:  # noqa: BLE001
            logging.getLogger("report").exception(
                "报告 %s 问答失败", report_id
            )
            raise HTTPException(
                502, f"智能体回答失败：{type(exc).__name__}: {exc}"
            ) from exc

        text = clean_reply(text)[:4000]
        if not text:
            raise HTTPException(502, "智能体没有返回内容，请重试")
        append_chat(target_dir, "user", message)
        append_chat(target_dir, "assistant", text)
        if revision.get("id"):
            finalize_revision(revision)
            if revision.get("mode") == "revision":
                new_dir = REPORT_ROOT / revision["id"]
                append_chat(new_dir, "user", message)
                append_chat(new_dir, "assistant", text)
        updated = bool(revision.get("id")) or (
            artifact_stamp(target_dir) != stamp
        )

    return {
        "reply": text,
        "messages": read_chat(target_dir),
        "updated": updated,
        "report_id": revision.get("id", ""),
        "url": revision.get("url", ""),
    }


@router.post("/api/reports/{report_id}/chat")
async def post_chat(report_id: str, payload: dict = Body(...)) -> dict:
    target_dir, message, spec = report_chat_input(report_id, payload)
    return await run_report_chat(report_id, target_dir, spec, message)


@router.post("/api/reports/{report_id}/chat/stream")
async def post_chat_stream(report_id: str, payload: dict = Body(...)):
    target_dir, message, spec = report_chat_input(report_id, payload)
    return sse_response(
        lambda emit: run_report_chat(report_id, target_dir, spec, message, emit)
    )


@router.get("/api/chat/{session_id}")
async def get_general_chat(session_id: str) -> dict:
    target_session_dir = resolve_session_dir(session_id)
    link = read_link(target_session_dir)
    if not link:
        adopted = adopt_chat_report(target_session_dir, session_id)
        if adopted:
            link = {"report_id": adopted}
    return {
        "session_id": session_id,
        "report_id": link.get("report_id", ""),
        "messages": read_chat(target_session_dir),
    }


def general_chat_input(payload: dict) -> tuple[Path, str, str, str]:
    message = str(payload.get("message") or "").strip()
    if not message:
        raise HTTPException(400, "请输入消息")
    if len(message) > CHAT_MAX_MESSAGE:
        raise HTTPException(400, f"消息过长，请控制在 {CHAT_MAX_MESSAGE} 字以内")

    model_ok, model_error = model_ready()
    if not model_ok:
        raise HTTPException(400, model_error)

    kind = "report" if str(payload.get("kind") or "") == "report" else ""

    session_id = str(payload.get("session_id") or "").strip()
    if session_id:
        target_session_dir = resolve_session_dir(session_id)
    else:
        session_id = new_id()
        target_session_dir = resolve_session_dir(session_id, create=True)
    return target_session_dir, session_id, kind, message


async def run_general_chat(
    target_session_dir: Path,
    session_id: str,
    kind: str,
    message: str,
    emit=None,
) -> dict:
    link = read_link(target_session_dir)
    linked_dir = REPORT_ROOT / link["report_id"] if link else None
    stamp = artifact_stamp(linked_dir) if linked_dir else ()

    lock = GENERAL_LOCKS.setdefault(session_id, asyncio.Lock())
    async with lock:
        history = read_chat(target_session_dir)
        revision: dict = {}
        try:
            text = await asyncio.wait_for(
                answer_general(
                    target_session_dir, session_id, history, message, revision,
                    emit=emit,
                ),
                timeout=GENERAL_TIMEOUT,
            )
        except asyncio.TimeoutError as exc:
            raise HTTPException(504, "回答超时，请稍后重试") from exc
        except HTTPException:
            raise
        except Exception as exc:  # noqa: BLE001
            logging.getLogger("report").exception(
                "会话 %s 问答失败", session_id
            )
            raise HTTPException(
                502, f"智能体回答失败：{type(exc).__name__}: {exc}"
            ) from exc

        text = clean_reply(text)[:4000]
        if not text:
            raise HTTPException(502, "智能体没有返回内容，请重试")

        updated = bool(linked_dir) and artifact_stamp(linked_dir) != stamp
        if revision.get("id"):
            finalize_revision(revision)
            if revision.get("mode") == "revision":
                write_link(target_session_dir, revision["id"])
            updated = True
        elif not read_link(target_session_dir):
            adopted_id = (
                adopt_chat_report(target_session_dir, session_id)
                or adopt_manual_report(target_session_dir, session_id)
                or adopt_referenced_report(target_session_dir, session_id, text)
            )
            if adopted_id:
                text = attach_report_link(text, adopted_id)

        if (
            looks_like_report_request(message, kind)
            and not read_link(target_session_dir)
        ):
            logging.getLogger("report").warning(
                "会话 %s 要求生成报告，但模型没有调用生成工具", session_id
            )
            text = (
                "这次没有真正出稿：报告目录里没有成品文件"
                "（report.docx / report.md / report.html 都没落地）。"
                "可以再发一次需求，或直接指定要改的报告（例如「改一下 "
                "output/reports/<报告ID> 的样式」）。"
            )

        append_chat(target_session_dir, "user", message, kind=kind)
        append_chat(target_session_dir, "assistant", text)

    return {
        "session_id": session_id,
        "report_id": read_link(target_session_dir).get("report_id", ""),
        "reply": text,
        "messages": read_chat(target_session_dir),
        "updated": updated,
        "url": revision.get("url", ""),
    }


@router.post("/api/chat")
async def post_general_chat(payload: dict = Body(...)) -> dict:
    target_session_dir, session_id, kind, message = general_chat_input(payload)
    return await run_general_chat(target_session_dir, session_id, kind, message)


@router.post("/api/chat/stream")
async def post_general_chat_stream(payload: dict = Body(...)):
    target_session_dir, session_id, kind, message = general_chat_input(payload)
    return sse_response(
        lambda emit: run_general_chat(
            target_session_dir, session_id, kind, message, emit
        )
    )


@router.post("/api/chat/sessions")
async def create_general_session() -> dict:
    session_id = new_id()
    resolve_session_dir(session_id, create=True)
    return {"session_id": session_id, "url": f"/chat?c={session_id}"}
