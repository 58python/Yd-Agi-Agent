# -*- coding: utf-8 -*-
"""把模型写章节时的工具参数增量落成前端可读的草稿。

智能体用 Write / Edit 修改 chapters/*.md，模型返回的参数 JSON 里带着新正文，
这里解析出 file_path 和内容（Edit 会用 old_string→new_string 预演整章），
写到 work/live_stream.json，前端轮询即可在文件落盘前看到正文逐步出现。
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
from pathlib import Path

STREAM_FILE = "live_stream.json"
WRITE_TOOLS = {"Write", "Edit"}
FLUSH_INTERVAL = 0.12
MAX_CONTENT = 40000

_ESCAPES = {
    "n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f",
    '"': '"', "\\": "\\", "/": "/",
}


def partial_json_string(buf: str, key: str) -> str | None:
    """从尚未闭合的工具参数 JSON 里取出某个字符串字段的已收到部分。"""
    match = re.search(r'"%s"\s*:\s*"' % re.escape(key), buf)
    if not match:
        return None
    out: list[str] = []
    index = match.end()
    while index < len(buf):
        char = buf[index]
        if char == "\\":
            if index + 1 >= len(buf):
                break
            nxt = buf[index + 1]
            if nxt == "u":
                if index + 6 > len(buf):
                    break
                try:
                    out.append(chr(int(buf[index + 2:index + 6], 16)))
                except ValueError:
                    pass
                index += 6
                continue
            out.append(_ESCAPES.get(nxt, nxt))
            index += 2
            continue
        if char == '"':
            break
        out.append(char)
        index += 1
    return "".join(out)


def _chapter_file(raw_path: str) -> str:
    path = raw_path.replace("\\", "/").strip()
    if not path.endswith(".md"):
        return ""
    if "/chapters/" not in path and not path.startswith("chapters/"):
        return ""
    return path.rsplit("/", 1)[-1]


class ChapterStream:
    """跟踪一次报告生成里所有 Write 调用，只保留章节文件的最新草稿。"""

    def __init__(self, report_dir: Path) -> None:
        self.report_dir = report_dir
        self.path = report_dir / "work" / STREAM_FILE
        self._calls: dict[str, str] = {}
        self._last_flush = 0.0
        self._last_payload = ""

    def reset(self) -> None:
        self._calls.clear()
        self._last_payload = ""
        try:
            self.path.unlink()
        except OSError:
            pass

    def handle(self, event) -> None:
        name = type(event).__name__
        if name == "ToolCallStartEvent":
            tool_name = getattr(event, "tool_call_name", "")
            logging.getLogger("report").info("工具调用：%s", tool_name)
            if tool_name in WRITE_TOOLS:
                self._calls[event.tool_call_id] = ""
            return
        if name == "ToolCallDeltaEvent":
            if event.tool_call_id not in self._calls:
                return
            self._calls[event.tool_call_id] += event.delta or ""
            self._flush(final=False)
            return
        if name == "ToolCallEndEvent":
            if event.tool_call_id not in self._calls:
                return
            self._flush(final=True)
            self._calls.pop(event.tool_call_id, None)
            return

    def _draft(self) -> dict | None:
        draft = None
        for buf in self._calls.values():
            file_name = _chapter_file(partial_json_string(buf, "file_path") or "")
            if not file_name:
                continue
            content = partial_json_string(buf, "content")
            if content is None:
                content = self._edit_preview(file_name, buf)
            if not content or len(content.strip()) < 8:
                continue
            draft = {
                "file_name": file_name,
                "content": content[-MAX_CONTENT:],
                "updated_ms": int(time.time() * 1000),
            }
        return draft

    def _edit_preview(self, file_name: str, buf: str) -> str | None:
        old = partial_json_string(buf, "old_string")
        new = partial_json_string(buf, "new_string")
        if not old or new is None:
            return None
        path = self.report_dir / "chapters" / file_name
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            return None
        if text.count(old) != 1:
            return None
        return text.replace(old, new, 1)

    def _flush(self, final: bool) -> None:
        now = time.monotonic()
        if not final and now - self._last_flush < FLUSH_INTERVAL:
            return
        self._last_flush = now
        draft = self._draft()
        if not draft:
            if final:
                try:
                    self.path.unlink()
                except OSError:
                    pass
            return
        payload = json.dumps(draft, ensure_ascii=False)
        if payload == self._last_payload:
            return
        self._last_payload = payload
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(STREAM_FILE + ".tmp")
            tmp.write_text(payload, encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError:
            pass
