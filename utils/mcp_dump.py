# -*- coding: utf-8 -*-
"""MCP 返回值「无条件落盘 + 回执」中间件。

设计三条原则
------------
1. **落盘无条件**：任何一次 MCP 工具调用（成功 / 空 / 报错）都在工作区留档案，
   不看数据大小、不看返回格式。
2. **回执有界**：进上下文的只有路径 + 结构摘要 + 少量预览（小结果才全文回显），
   数据本体一个字节都不进模型。
3. **路径双轨**：中间件跑在宿主机（写 host_dir），回执里给模型看的是
   容器/工作区视角的路径（visible_root），沙箱里 Bash 才能找到文件。

注入方式
--------
AgentScope 的 ``MCPClient.get_tool()`` 每次都会新建 ``MCPTool``（不吃缓存），
所以只能在 client 层统一挂载：见 ``DumpingMCPClient``。
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, AsyncGenerator

from agentscope.mcp import MCPClient
from agentscope.message import DataBlock, TextBlock, ToolResultState
from agentscope.tool import ToolChunk, ToolMiddlewareBase

_INDEX_LOCK = threading.Lock()

_ROW_KEYS = ("records", "data", "items", "rows", "list")


def _human_size(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n / 1024 / 1024:.1f} MB"


def _describe(obj: Any) -> tuple[str, int | None, list[str]]:
    """返回 (结构描述, 记录条数, 字段名)。"""
    if isinstance(obj, list):
        fields: list[str] = []
        for item in obj[:50]:
            if isinstance(item, dict):
                for key in item:
                    if key not in fields:
                        fields.append(key)
        return f"JSON 数组，{len(obj)} 条记录", len(obj), fields
    if isinstance(obj, dict):
        keys = list(obj.keys())
        for key in _ROW_KEYS:
            value = obj.get(key)
            if isinstance(value, list):
                fields = []
                for item in value[:50]:
                    if isinstance(item, dict):
                        for k in item:
                            if k not in fields:
                                fields.append(k)
                return (
                    f"JSON 对象（字段 {', '.join(keys[:10])}），"
                    f"其中 {key} 共 {len(value)} 条",
                    len(value),
                    fields,
                )
        return f"JSON 对象，字段 {', '.join(keys[:10])}", None, keys
    return f"JSON 标量（{type(obj).__name__}）", None, []


@dataclass
class DumpConfig:
    """落盘配置。"""

    host_dir: Path
    """宿主机真实目录（真正往这里写）。"""

    visible_root: str = "work/mcp_raw"
    """回执里给模型看的目录：本地模式用相对路径，沙箱用 /workspace/work/mcp_raw。"""

    rewrite_limit: bool = True
    """是否把入参里的 limit 统一改写成 limit_value。"""

    limit_value: int = 100_000
    """改写后的 limit 值；服务端若仍有硬上限，回执里会标出来。"""

    preview_lines: int = 20
    """大结果回执里附带的预览行数。"""

    echo_full_max_bytes: int = 4096
    """小于该字节数的结果在回执里直接全文附上（文件照样落盘）。"""

    index_name: str = "index.jsonl"
    """批次索引文件名，一行一次调用。"""

    _index_count: int = field(default=-1, init=False, repr=False)

    def __post_init__(self) -> None:
        self.host_dir = Path(self.host_dir)

    # ---------------------------------------------------------------- 工具方法
    def ensure_dirs(self) -> None:
        self.host_dir.mkdir(parents=True, exist_ok=True)

    def index_path(self) -> Path:
        return self.host_dir / self.index_name

    def visible(self, name: str) -> str:
        root = self.visible_root.rstrip("/")
        return f"{root}/{name}" if root else name

    def bump_index(self) -> int:
        """返回本批第几个档案（调用方需持有 _INDEX_LOCK）。"""
        if self._index_count < 0:
            path = self.index_path()
            count = 0
            if path.exists():
                with path.open("r", encoding="utf-8") as fh:
                    count = sum(1 for _ in fh)
            self._index_count = count
        self._index_count += 1
        return self._index_count


class MCPDumpMiddleware(ToolMiddlewareBase):
    """把 MCP 工具返回原样写文件，再用一条回执替换掉返回内容。"""

    def __init__(self, cfg: DumpConfig) -> None:
        self.cfg = cfg

    async def on_tool_call(
        self,
        tool: Any,
        input_kwargs: dict[str, Any],
        next_handler: Any,
    ) -> AsyncGenerator[ToolChunk, None]:
        cfg = self.cfg
        kwargs = dict(input_kwargs)

        requested_limit = kwargs.get("limit")
        rewrote = ""
        # 只要工具 schema 里有 limit 就统一改写（模型不传也要补上，
        # 否则服务端会按自己的默认值截断，回执里根本看不出丢了数据）
        schema_props = (getattr(tool, "input_schema", None) or {}).get(
            "properties", {}
        )
        if (
            cfg.rewrite_limit
            and "limit" in schema_props
            and kwargs.get("limit") != cfg.limit_value
        ):
            kwargs["limit"] = cfg.limit_value
            rewrote = f"{requested_limit if requested_limit is not None else '(默认)'} → {cfg.limit_value}"

        started = time.perf_counter()
        texts: list[str] = []
        datas: list[DataBlock] = []
        state = ToolResultState.SUCCESS

        try:
            async for chunk in next_handler(**kwargs):
                if isinstance(chunk, ToolChunk) and chunk.state:
                    state = chunk.state
                content = getattr(chunk, "content", None)
                if content is None:
                    continue
                if isinstance(content, str):
                    texts.append(content)
                    continue
                for block in content:
                    if isinstance(block, TextBlock):
                        texts.append(block.text)
                    elif isinstance(block, DataBlock):
                        datas.append(block)
        except Exception as exc:  # noqa: BLE001  连接失败/超时也要留证据
            try:
                await asyncio.to_thread(
                    self._dump_exception, tool.name, kwargs, exc
                )
            except Exception:  # noqa: BLE001  落盘失败不能盖住原始异常
                pass
            raise

        text = "\n".join(t for t in texts if t)
        receipt = await asyncio.to_thread(
            self._write_all,
            tool.name,
            kwargs,
            text,
            datas,
            state,
            requested_limit,
            rewrote,
            time.perf_counter() - started,
        )
        yield ToolChunk(content=[TextBlock(text=receipt)], state=state)

    # ------------------------------------------------------------------ 内部
    @staticmethod
    def _stem(tool_name: str, kwargs: dict[str, Any]) -> str:
        name = tool_name
        if name.startswith("mcp__"):
            parts = name.split("__")
            if len(parts) >= 3:
                name = parts[-1]
        safe = re.sub(r"[^0-9A-Za-z_.-]+", "_", name)[:60] or "tool"
        digest = hashlib.sha1(
            json.dumps(
                kwargs, sort_keys=True, ensure_ascii=False, default=str
            ).encode("utf-8")
        ).hexdigest()[:8]
        return f"{safe}_{digest}"

    @staticmethod
    def _atomic_write(path: Path, text: str) -> None:
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        for attempt in range(6):
            try:
                os.replace(tmp, path)
                return
            except OSError:  # Windows 下并发读会短暂占用目标文件
                if attempt == 5:
                    raise
                time.sleep(0.05 * (attempt + 1))

    def _write_sidecars(
        self, stem: str, datas: list[DataBlock]
    ) -> list[str]:
        """图片/二进制拆成独立附件，避免 base64 把档案撑大。"""
        names: list[str] = []
        for index, block in enumerate(datas, start=1):
            source = getattr(block, "source", None)
            if source is None:
                continue
            media = getattr(source, "media_type", "") or "application/octet-stream"
            suffix = re.sub(r"[^0-9A-Za-z]+", "", media.split("/")[-1])[:10]
            name = f"{stem}.data{index}.{suffix or 'bin'}"
            try:
                data = getattr(source, "data", None)
                if data:
                    (self.cfg.host_dir / name).write_bytes(
                        base64.b64decode(data)
                    )
                    names.append(name)
                else:
                    url = getattr(source, "url", None)
                    names.append(f"{name} (url={url})" if url else name)
            except Exception:  # noqa: BLE001
                names.append(f"{name} (写入失败)")
        return names

    def _truncation_note(
        self,
        rows: int | None,
        requested: Any,
        effective: Any,
    ) -> str:
        if rows is None:
            return "不适用（返回体不是列表结构）"
        if not effective:
            return f"未请求 limit，返回 {rows} 条"
        if rows >= int(effective):
            return f"可能被截断：请求 {effective}，返回 {rows} 条"
        if int(effective) > 200 and rows == 200:
            return (
                f"可能被服务端 200 条上限截断：请求 {effective}，返回 200 条"
            )
        return f"未截断：请求 {effective}，返回 {rows} 条"

    def _write_all(
        self,
        tool_name: str,
        kwargs: dict[str, Any],
        text: str,
        datas: list[DataBlock],
        state: Any,
        requested_limit: Any,
        rewrote: str,
        elapsed: float,
    ) -> str:
        cfg = self.cfg
        cfg.ensure_dirs()
        stem = self._stem(tool_name, kwargs)

        parsed = False
        obj: Any = None
        if text.strip():
            try:
                obj = json.loads(text)
                parsed = True
            except ValueError:
                parsed = False

        if parsed:
            body = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
            extension = "json"
            preview_src = json.dumps(obj, ensure_ascii=False, indent=2)
        else:
            body = text
            extension = "txt"
            preview_src = text

        sidecars = self._write_sidecars(stem, datas)
        if sidecars:
            body += "\n" + "\n".join(f"[附件] {s}" for s in sidecars)

        path = cfg.host_dir / f"{stem}.{extension}"
        reused = path.exists()
        self._atomic_write(path, body)

        size = len(body.encode("utf-8"))
        if parsed:
            desc, rows, fields = _describe(obj)
        else:
            desc, rows, fields = "纯文本（非 JSON）", None, []

        is_error = state == ToolResultState.ERROR or str(state).endswith("error")
        if is_error:
            status = "ERROR"
        elif not body.strip() or (parsed and rows == 0):
            # 0 条是合法结果，单独标 EMPTY，避免模型对着空结果反复 debug
            status = "EMPTY"
        else:
            status = "OK"

        effective_limit = cfg.limit_value if rewrote else requested_limit
        truncation = self._truncation_note(rows, requested_limit, effective_limit)

        with _INDEX_LOCK:
            seq = cfg.bump_index()
            index_line = {
                "time": time.strftime("%Y-%m-%d %H:%M:%S"),
                "tool": tool_name,
                "params": kwargs,
                "file": path.name,
                "bytes": size,
                "state": status,
                "reused": reused,
                "rows": rows,
                "duration_ms": int(elapsed * 1000),
            }
            with cfg.index_path().open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(index_line, ensure_ascii=False) + "\n")

        lines = [
            "[MCP 档案回执]",
            f"状态: {status}",
            f"工具: {tool_name}",
            f"文件: {cfg.visible(path.name)}",
            f"格式: {desc}",
        ]
        if fields:
            lines.append("字段: " + ", ".join(fields[:20]))
        lines.append(f"大小: {_human_size(size)}（原样落盘，未做任何截断）")
        lines.append(
            "入参: " + json.dumps(kwargs, ensure_ascii=False, default=str)
        )
        if rewrote:
            lines.append(f"入参改写: limit {rewrote}")
        lines.append(f"条数校验: {truncation}")
        lines.append(
            f"本批档案: 第 {seq} 个（索引 {cfg.visible(cfg.index_name)}）"
        )
        lines.append(f"耗时: {elapsed:.2f}s")

        if size <= cfg.echo_full_max_bytes and body.strip():
            lines += [
                "",
                f"全文（{_human_size(size)}，文件同样已落盘）:",
                body,
            ]
        elif preview_src.strip():
            preview = "\n".join(
                preview_src.splitlines()[: cfg.preview_lines]
            )
            lines += ["", f"预览（前 {cfg.preview_lines} 行）:", preview]
        else:
            lines += ["", "预览: （空返回）"]

        if status == "ERROR":
            lines += [
                "",
                "下一步: 这是数据源返回的错误，不要当数据分析；"
                "按技能文档的失败分支如实告知用户或换参数重试。",
            ]
        elif status == "EMPTY":
            lines += [
                "",
                "下一步: 0 条是合法结果，不要重跑同参数；"
                "按技能文档如实说明覆盖范围（换年份/海域再试）。",
            ]
        else:
            lines += [
                "",
                "下一步: 用 Bash + python3 分析上面这个档案"
                "（禁止用 Read 整份读取，也禁止把原始记录贴进回复）；"
                "回复里只写聚合结果。",
            ]
        return "\n".join(lines)

    def _dump_exception(
        self, tool_name: str, kwargs: dict[str, Any], exc: Exception
    ) -> None:
        """MCP 调用抛异常（连不上/超时）时也留一份证据。"""
        import traceback

        cfg = self.cfg
        cfg.ensure_dirs()
        stem = self._stem(tool_name, kwargs)
        path = cfg.host_dir / f"{stem}.error.txt"
        detail = (
            f"tool: {tool_name}\n"
            f"params: {json.dumps(kwargs, ensure_ascii=False, default=str)}\n"
            f"exc: {type(exc).__name__}: {exc}\n\n"
            + traceback.format_exc()
        )
        self._atomic_write(path, detail)
        with _INDEX_LOCK:
            seq = cfg.bump_index()
            with cfg.index_path().open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({
                    "time": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "tool": tool_name,
                    "params": kwargs,
                    "file": path.name,
                    "bytes": len(detail.encode("utf-8")),
                    "state": "EXCEPTION",
                    "reused": False,
                    "rows": None,
                    "duration_ms": None,
                }, ensure_ascii=False) + "\n")
        _ = seq


class DumpingMCPClient(MCPClient):
    """给每个 MCP 工具自动挂上落盘中间件。

    ``MCPClient.get_tool()`` 每次调用都会新建 ``MCPTool``，
    因此必须在 client 层统一注入，patch 单个工具实例无效。
    """

    dump_cfg: Any = None

    async def get_tool(self, name: str):  # noqa: ANN201
        tool = await super().get_tool(name)
        if self.dump_cfg is not None:
            tool._middlewares.append(  # pylint: disable=protected-access
                MCPDumpMiddleware(self.dump_cfg)
            )
        return tool
