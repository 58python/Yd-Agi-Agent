# -*- coding: utf-8 -*-
"""SSE 响应封装：把「边跑边 emit」的协程包装成事件流。"""
from __future__ import annotations

import asyncio
import json

from fastapi.responses import StreamingResponse


def sse_pack(payload: dict) -> str:
    return "data: " + json.dumps(payload, ensure_ascii=False) + "\n\n"


def sse_response(job):
    """把「一边跑一边 emit 事件」的任务包成 SSE 响应，结束时补一条 done。"""

    async def generator():
        queue: asyncio.Queue = asyncio.Queue()

        async def emit(event: dict) -> None:
            await queue.put(event)

        task = asyncio.create_task(job(emit))
        try:
            while True:
                getter = asyncio.ensure_future(queue.get())
                done, _ = await asyncio.wait(
                    {getter, task}, return_when=asyncio.FIRST_COMPLETED
                )
                if getter in done:
                    yield sse_pack(getter.result())
                    continue
                getter.cancel()
                if task.cancelled():
                    break
                error = task.exception()
                if error is not None:
                    detail = getattr(error, "detail", None) or (
                        f"{type(error).__name__}: {error}"
                    )
                    yield sse_pack({"type": "error", "message": str(detail)})
                else:
                    yield sse_pack({"type": "done", "payload": task.result()})
                break
        finally:
            if not task.done():
                task.cancel()

    return StreamingResponse(
        generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
