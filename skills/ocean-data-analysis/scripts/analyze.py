#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""通用档案统计脚本：只输出聚合结果，绝不打印原始记录。

用法：
    python3 analyze.py work/mcp_raw/xxx.json
    python3 analyze.py <档案...> --group-by province --param 无机氮 --top 5
    python3 analyze.py <档案> --format json

档案结构：MCP 工具返回的 JSON（列表，或含 records/data/items/rows 列表的对象）。
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

ROW_KEYS = ("records", "data", "items", "rows", "list")


def load_rows(paths: list[str]) -> tuple[list[dict], list[str]]:
    rows: list[dict] = []
    loaded: list[str] = []
    for raw in paths:
        path = Path(raw)
        if not path.exists():
            raise SystemExit(f"档案不存在: {path}")
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            part = data
        elif isinstance(data, dict):
            part = next(
                (data[k] for k in ROW_KEYS if isinstance(data.get(k), list)),
                None,
            )
            if part is None:
                raise SystemExit(
                    f"{path.name} 里没有列表字段（顶层 keys={list(data)}）"
                )
        else:
            raise SystemExit(f"{path.name} 既不是列表也不是对象")
        part = [r for r in part if isinstance(r, dict)]
        rows.extend(part)
        loaded.append(f"{path.name}({len(part)}条)")
    return rows, loaded


def fmt(value: float, digits: int = 3) -> str:
    return f"{value:.{digits}f}"


def main() -> int:
    parser = argparse.ArgumentParser(description="MCP 档案统计分析")
    parser.add_argument("files", nargs="+", help="档案路径（可多个）")
    parser.add_argument("--group-by", default="sea_area",
                        help="分组字段，默认 sea_area")
    parser.add_argument("--param", default="",
                        help="只看某个指标（编码或中文名）的均值/最小/最大")
    parser.add_argument("--top", type=int, default=10, help="最多显示前 N 组")
    parser.add_argument("--format", choices=["text", "json"], default="text")
    args = parser.parse_args()

    rows, loaded = load_rows(args.files)
    if not rows:
        print("档案里没有任何记录（0 条）")
        return 0

    mns = {r.get("mn") for r in rows if r.get("mn")}
    years = sorted({r.get("year") for r in rows if r.get("year")})
    voyages = sorted({r.get("voyage") for r in rows if r.get("voyage")})
    areas = sorted({r.get("sea_area") for r in rows if r.get("sea_area")})
    params = sorted({r.get("param_name") for r in rows if r.get("param_name")})

    groups: dict[str, dict] = defaultdict(
        lambda: {"rows": 0, "mns": set(), "params": set(), "values": []}
    )
    key = args.group_by
    for row in rows:
        g = groups[str(row.get(key, "(空)"))]
        g["rows"] += 1
        if row.get("mn"):
            g["mns"].add(row["mn"])
        if row.get("param_name"):
            g["params"].add(row["param_name"])
        if args.param and args.param in (
            str(row.get("param_name")), str(row.get("param_code"))
        ):
            try:
                g["values"].append(float(row.get("value")))
            except (TypeError, ValueError):
                pass

    ordered = sorted(groups.items(), key=lambda kv: -kv[1]["rows"])[: args.top]

    if args.format == "json":
        payload = {
            "files": loaded,
            "rows": len(rows),
            "points": len(mns),
            "coverage": {"years": years, "voyages": voyages, "areas": areas,
                         "params": params},
            "group_by": args.group_by,
            "groups": [
                {
                    "group": name,
                    "rows": stat["rows"],
                    "points": len(stat["mns"]),
                    "params": len(stat["params"]),
                    **(
                        {
                            "mean": round(sum(stat["values"]) / len(stat["values"]), 4),
                            "min": round(min(stat["values"]), 4),
                            "max": round(max(stat["values"]), 4),
                        }
                        if stat["values"]
                        else {}
                    ),
                }
                for name, stat in ordered
            ],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    print(f"档案: {', '.join(loaded)}")
    print(f"记录数: {len(rows)}    去重点位数: {len(mns)}    指标数: {len(params)}")
    print(
        "覆盖: 年份 "
        f"{years[0] if years else '-'}~{years[-1] if years else '-'}"
        f" | 航次 {'/'.join(voyages) or '-'}"
        f" | 海域 {'/'.join(areas) or '-'}"
    )
    print(f"分组字段: {args.group_by}（显示前 {args.top} 组，按记录数降序）")

    if args.param:
        print(f"\n指标: {args.param}")
        print(f"{'分组':<12}{'记录数':>8}{'点位':>8}{'均值':>12}{'最小':>10}{'最大':>10}")
        for name, stat in ordered:
            values = stat["values"]
            if not values:
                print(f"{name:<12}{stat['rows']:>8}{len(stat['mns']):>8}"
                      f"{'-':>12}{'-':>10}{'-':>10}")
                continue
            print(
                f"{name:<12}{stat['rows']:>8}{len(stat['mns']):>8}"
                f"{fmt(sum(values) / len(values)):>12}"
                f"{fmt(min(values)):>10}{fmt(max(values)):>10}"
            )
    else:
        print(f"\n{'分组':<12}{'记录数':>8}{'点位':>8}{'指标数':>8}")
        for name, stat in ordered:
            print(
                f"{name:<12}{stat['rows']:>8}{len(stat['mns']):>8}"
                f"{len(stat['params']):>8}"
            )
        print("\n提示: 加 --param 无机氮 可看该指标的均值/最小/最大")
    return 0


if __name__ == "__main__":
    sys.exit(main())
