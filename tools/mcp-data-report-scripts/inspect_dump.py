#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""只看结构、不吐数据：探查 MCP 落盘档案长什么样。

用途：模型拿到「MCP 档案回执」后，先用它确认顶层结构、记录条数、字段名，
再决定怎么自己写分析代码。**它只打印结构信息和极少量截断样本**，
不会把整份数据灌进上下文。

用法：
    python inspect_dump.py <档案路径> [<档案> ...]
    python inspect_dump.py work/mcp_raw/query_xxx.json --samples 0
    python inspect_dump.py work/mcp_raw/index.jsonl --json

输出：每个档案一段，形如

    == query_station_quality_ab12.json (128.4 KB)
    顶层: dict  keys=['total', 'records']
    记录: records[]  条数=960
    字段(6): sea_area(960) province(960) ...
    样本[0]: {"sea_area": "渤海", "province": "山东省", ...}   (截断 300 字)

纪律：不要用 Read 打开数据档案本身；需要数值统计就写 python 脚本。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

if sys.stdout and hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

RECORD_KEYS = ("records", "data", "rows", "list", "items", "result", "results")
SAMPLE_LIMIT = 300


def _short(value: object, limit: int = SAMPLE_LIMIT) -> str:
    if isinstance(value, (dict, list)):
        text = json.dumps(value, ensure_ascii=False)
    else:
        text = str(value)
    text = text.replace("\n", " ")
    return text if len(text) <= limit else text[:limit] + "…"


def _records_of(data: object) -> tuple[str, list]:
    """找到「记录列表」并返回 (在结构里的位置, 列表)。"""
    if isinstance(data, list):
        return "顶层数组", data
    if isinstance(data, dict):
        for key in RECORD_KEYS:
            value = data.get(key)
            if isinstance(value, list):
                return f"{key}[]", value
            if isinstance(value, dict):
                for inner in RECORD_KEYS:
                    if isinstance(value.get(inner), list):
                        return f"{key}.{inner}[]", value[inner]
    return "", []


def _field_stats(records: list) -> tuple[list[str], dict[str, int]]:
    """字段出现次数（只看每条记录的顶层键，不做递归展开）。"""
    counter: dict[str, int] = {}
    order: list[str] = []
    for record in records:
        if not isinstance(record, dict):
            continue
        for key in record:
            if key not in counter:
                counter[key] = 0
                order.append(str(key))
            counter[key] += 1
    return order, counter


def inspect(path: Path, samples: int, limit: int) -> None:
    if not path.exists():
        print(f"== {path}\n[错误] 文件不存在")
        return
    size = path.stat().st_size
    print(f"== {path}  ({size / 1024:.1f} KB)")
    raw = path.read_text(encoding="utf-8", errors="replace")

    try:
        data = json.loads(raw)
    except ValueError:
        lines = [line for line in raw.splitlines() if line.strip()]
        print(f"格式: 非 JSON 文本  行数={len(lines)}")
        for line in lines[: min(5, limit)]:
            print("  " + _short(line))
        return

    if isinstance(data, dict):
        print(f"顶层: dict  keys={list(data)[:12]}")
    elif isinstance(data, list):
        print(f"顶层: list  长度={len(data)}")
    else:
        print(f"顶层: {type(data).__name__}  值={_short(data)}")
        return

    where, records = _records_of(data)
    if where:
        print(f"记录: {where}  条数={len(records)}")
    else:
        print("记录: 未识别出记录列表（按普通 JSON 处理）")
        if isinstance(data, dict):
            for key, value in list(data.items())[:limit]:
                kind = type(value).__name__
                extra = f" len={len(value)}" if isinstance(value, (list, dict)) else ""
                print(f"  - {key}: {kind}{extra}")
        return

    if not records:
        print("字段: —（0 条）")
        return

    fields, counter = _field_stats(records)
    total = len(records)
    if fields:
        preview = "  ".join(
            f"{name}({counter[name]})" for name in fields[:limit]
        )
        more = f"  …共 {len(fields)} 个字段" if len(fields) > limit else ""
        print(f"字段({min(len(fields), limit)}): {preview}{more}")
        if len(fields) > limit:
            print(f"其余字段: {fields[limit:limit + 20]}")
    else:
        print(f"字段: 记录不是对象，首条类型 {type(records[0]).__name__}")

    for index, record in enumerate(records[: max(0, samples)]):
        print(f"样本[{index}]: {_short(record)}")

    print("提示: 统计口径自己写脚本，脚本只 print 聚合结果，写 work/stats/*.json")


def main() -> int:
    parser = argparse.ArgumentParser(description="探查 MCP 档案结构")
    parser.add_argument("paths", nargs="+", help="档案路径，可多个")
    parser.add_argument("--samples", type=int, default=2,
                        help="每个档案打印几条截断样本，默认 2；0 = 不打印")
    parser.add_argument("--fields", type=int, default=20,
                        help="最多打印多少个字段，默认 20")
    args = parser.parse_args()
    for index, item in enumerate(args.paths):
        if index:
            print()
        inspect(Path(item), args.samples, args.fields)
    return 0


if __name__ == "__main__":
    sys.exit(main())
