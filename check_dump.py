# -*- coding: utf-8 -*-
"""不接模型的自检：直连 MCP -> 中间件落盘 -> 校验回执与索引。

它验证的就是「MCP 返回的数据能不能自动变成工作区文件」这件事，
不需要 LLM、不需要网关，适合在服务器上第一时间排障。

    python check_dump.py                    # 默认走 docker 沙箱（推荐）
    python check_dump.py --mode local       # 宿主机直跑（本机调试用）
    python check_dump.py --session demo01   # 指定会话目录
    python check_dump.py --keep             # 保留已有档案

docker 模式额外验证：容器里能看到同一批档案，并且能跑技能脚本做统计。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import sys
from pathlib import Path

if sys.stdout and hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from main import (  # noqa: E402
    PROJECT_ROOT,
    WORK_DIR,
    build_local_tools,
    dump_config,
    venv_hint,
)

PASS = 0
FAIL = 0

ANALYZE_REL = "skills/ocean-data-analysis/scripts/analyze.py"


def check(cond: bool, label: str, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  [PASS] {label}")
    else:
        FAIL += 1
        print(f"  [FAIL] {label}" + (f" -> {detail}" if detail else ""))


async def call(tool, **kwargs):
    """调用工具并取最终 chunk（ToolBase.__call__ 可能返回异步生成器）。"""
    result = await tool(**kwargs)
    if hasattr(result, "__aiter__"):
        last = None
        async for chunk in result:
            last = chunk
        return last
    return result


def receipt_text(chunk) -> str:
    parts = []
    for block in chunk.content or []:
        text = getattr(block, "text", None)
        if text:
            parts.append(text)
    return "\n".join(parts)


def index_lines(cfg) -> list[dict]:
    path = cfg.index_path()
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def show(title: str, receipt: str) -> None:
    print(f"\n----- {title} -----")
    lines = receipt.splitlines()
    for line in lines[:24]:
        print("  " + line)
    if len(lines) > 24:
        print(f"  ...（回执共 {len(lines)} 行）")


async def run_scenarios(cfg, bash, container_root: str | None) -> None:
    """跑全部场景。container_root 非空表示文件在容器里验证。"""
    from main import build_mcps

    clients = build_mcps(cfg)
    if not clients:
        print("MCP_URL 为空，跳过")
        return
    client = clients[0]

    tools = await client.list_tools()
    by_short = {t.name.rsplit("__", 1)[-1]: t for t in tools}
    print(f"\n发现 {len(tools)} 个 MCP 工具: {', '.join(sorted(by_short))}")

    # 1) 极小 JSON --------------------------------------------------------
    receipt = receipt_text(await call(by_short["list_datasets"]))
    show("场景1 极小结果 list_datasets", receipt)
    check("文件:" in receipt, "回执里给了文件路径")
    check("JSON" in receipt, "识别为 JSON")
    check("全文" in receipt, "小结果全文回显（省一轮 Bash）")

    # 2) 大结果 + 服务端上限 ----------------------------------------------
    receipt = receipt_text(await call(
        by_short["query_station_quality"], year=2026, voyage="夏", limit=50
    ))
    show("场景2 大结果 query_station_quality(limit=50 -> 改写)", receipt)
    check("入参改写" in receipt, "limit 被中间件改写")
    check("条数校验" in receipt, "回执带截断校验")
    check(
        "可能被截断" in receipt or "可能被服务端" in receipt,
        "检测到结果可能被截断",
    )
    big_row = index_lines(cfg)[-1]
    big_file = Path(cfg.host_dir) / big_row["file"]
    check(big_file.exists(), "大结果档案已落盘", str(big_file))
    on_disk = json.loads(big_file.read_text(encoding="utf-8"))
    check(
        isinstance(on_disk, dict) and "records" in on_disk,
        "档案是完整 JSON 对象（含 records）",
    )
    check(len(on_disk["records"]) == big_row["rows"], "档案条数与索引一致")

    # 3) 同参数重复调用 -> 复用同一档案 -----------------------------------
    receipt = receipt_text(await call(
        by_short["query_station_quality"], year=2026, voyage="夏", limit=50
    ))
    show("场景3 同参数重复调用（应复用档案）", receipt)
    lines = index_lines(cfg)
    check(lines[-1]["file"] == big_row["file"], "同参数落到同一个档案")
    check(lines[-1]["reused"] is True, "索引里标了 reused=True")

    # 4) 小范围查询（不截断） ---------------------------------------------
    receipt = receipt_text(await call(
        by_short["query_station_quality"],
        year=2026, voyage="夏", sea_area="渤海", param_codes=["无机氮"],
    ))
    show("场景4 单指标查询（不应截断）", receipt)
    check("未截断" in receipt, "小结果不误报截断")

    # 5) 非 JSON ---------------------------------------------------------
    receipt = receipt_text(await call(by_short["get_area_summary"], year=2026))
    show("场景5 非 JSON 返回 get_area_summary", receipt)
    check("纯文本" in receipt, "非 JSON 被识别并落成 .txt")
    check(len(list(Path(cfg.host_dir).glob("*.txt"))) >= 1, "存在 .txt 档案")

    # 6) 0 条 ------------------------------------------------------------
    receipt = receipt_text(await call(
        by_short["query_station_quality"], year=1999, voyage="夏"
    ))
    show("场景6 0 条结果", receipt)
    check("状态: EMPTY" in receipt, "空结果标 EMPTY，不误导模型")

    # 7) 服务端报错 -------------------------------------------------------
    receipt = receipt_text(await call(
        by_short["query_station_quality"], year=2026, voyage="第五季"
    ))
    show("场景7 参数非法（服务端返回错误）", receipt)
    check("状态: ERROR" in receipt, "错误标 ERROR")

    # 8) 索引汇总 ---------------------------------------------------------
    lines = index_lines(cfg)
    print(f"\n----- index.jsonl（共 {len(lines)} 行）-----")
    for line in lines:
        print(
            f"  {line['time']}  {line['state']:<6} {line['file']:<45} "
            f"{line['bytes']:>8}B  rows={line['rows']}"
        )
    check(len(lines) == 7, f"索引行数=调用次数(7)，实际 {len(lines)}")

    # 9) 沙箱专属：容器里能不能看到并分析这批档案 -------------------------
    if container_root and bash is not None:
        root = container_root.rstrip("/")
        out = receipt_text(await call(
            bash,
            command=f"ls -1 {root}/work/mcp_raw && echo '---' && "
                    f"cat {root}/work/mcp_raw/index.jsonl | wc -l",
            timeout=120000,
        ))
        show("场景9 容器内查看档案目录", out)
        check("index.jsonl" in out, "容器内能看到档案目录")
        check(_tail_int(out) == len(lines),
              "容器内 index 行数与宿主机一致", out.strip()[-80:])

        cmd = (
            f"cd {root} && python3 {ANALYZE_REL} "
            f"work/mcp_raw/{big_row['file']} --group-by sea_area --param 无机氮"
        )
        out = receipt_text(await call(bash, command=cmd, timeout=300000))
        show("场景10 容器内跑 analyze.py", out)
        check("记录数" in out and "去重点位" in out, "容器内统计脚本可运行")
        check("渤海" in out, "统计结果包含分组值")


def _tail_int(text: str) -> int | None:
    for line in reversed(text.strip().splitlines()):
        line = line.strip()
        if line.isdigit():
            return int(line)
    return None


async def run_all(args: argparse.Namespace) -> int:
    venv_hint()
    mode = args.mode
    print(f"执行模式: {mode}")

    if mode == "docker":
        from utils.sandbox import CONTAINER_WORKDIR, open_sandbox

        session = await open_sandbox(args.session)
        try:
            cfg = dump_config(session.dump_host_dir, session.dump_visible_root)
            if not args.keep and cfg.host_dir.exists():
                shutil.rmtree(cfg.host_dir, ignore_errors=True)
            print(f"MCP 落盘自检   会话: {session.session_id}")
            print(f"               宿主目录: {cfg.host_dir}")
            print(f"               容器路径: {cfg.visible_root}/<档案名>")
            bash = next((t for t in session.tools if t.name == "Bash"), None)
            await run_scenarios(cfg, bash, CONTAINER_WORKDIR)
        finally:
            await session.close()
    else:
        cfg = dump_config(WORK_DIR / "mcp_raw", "work/mcp_raw")
        if not args.keep and cfg.host_dir.exists():
            shutil.rmtree(cfg.host_dir, ignore_errors=True)
        print(f"MCP 落盘自检   落盘目录: {cfg.host_dir}")
        print(f"               回执路径: {cfg.visible_root}/<档案名>")
        bash = next((t for t in build_local_tools() if t.name == "Bash"), None)
        await run_scenarios(cfg, bash, None)

    print(f"\n结果: {PASS} 通过 / {FAIL} 失败")
    print(f"项目根: {PROJECT_ROOT}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="MCP 落盘自检")
    parser.add_argument(
        "--mode", choices=["docker", "local"],
        default=None, help="默认读 WORKSPACE_MODE（缺省 docker）",
    )
    parser.add_argument("--session", default=None, help="沙箱会话目录名")
    parser.add_argument("--keep", action="store_true", help="保留已有档案")
    _args = parser.parse_args()
    _args.mode = _args.mode or os.getenv("WORKSPACE_MODE", "docker")
    raise SystemExit(asyncio.run(run_all(_args)))
