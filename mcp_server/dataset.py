# -*- coding: utf-8 -*-
"""演示用合成数据（确定性）。

不依赖网络 / 数据库：同一组筛选条件永远返回同一份数据，
方便反复验证「MCP 落盘 -> Bash 统计」这条链路。
"""
from __future__ import annotations

import random

VOYAGES = ["春", "夏", "秋", "冬"]
SEA_AREAS = ["渤海", "黄海", "东海", "南海"]

# 数据覆盖年份：超出范围返回 0 条（演示 EMPTY 分支）
MIN_YEAR = 2018
MAX_YEAR = 2026

# 每个海域的点位数：40 点位 × 6 指标 = 240 条 > 200，
# 正好用来演示「服务端 limit 上限把结果截断」。
STATIONS_PER_AREA = 40

PARAMS = [
    {"code": "w01009", "name": "溶解氧", "unit": "mg/L",
     "lo": 5.0, "hi": 9.0, "digits": 2},
    {"code": "w01018", "name": "化学需氧量", "unit": "mg/L",
     "lo": 0.6, "hi": 2.4, "digits": 2},
    {"code": "w21002", "name": "无机氮", "unit": "mg/L",
     "lo": 0.05, "hi": 0.85, "digits": 3},
    {"code": "w91014", "name": "活性磷酸盐", "unit": "mg/L",
     "lo": 0.005, "hi": 0.06, "digits": 4},
    {"code": "w01001", "name": "pH", "unit": "",
     "lo": 7.8, "hi": 8.4, "digits": 2},
    {"code": "w22001", "name": "石油类", "unit": "mg/L",
     "lo": 0.002, "hi": 0.05, "digits": 4},
]

PROVINCES = {
    "渤海": ["辽宁省", "河北省", "天津市", "山东省"],
    "黄海": ["辽宁省", "山东省", "江苏省"],
    "东海": ["江苏省", "上海市", "浙江省", "福建省"],
    "南海": ["福建省", "广东省", "广西壮族自治区", "海南省"],
}

_MN_PREFIX = {"渤海": "BH", "黄海": "HH", "东海": "DH", "南海": "NH"}

# 航次对浓度的影响（夏季普遍偏高，冬季偏低）
_SEASON_FACTOR = {"春": 1.05, "夏": 1.18, "秋": 1.0, "冬": 0.9}


def station_mns(sea_area: str) -> list[str]:
    """该海域的点位编号列表（演示用，非真实点位）。"""
    prefix = _MN_PREFIX[sea_area]
    return [f"{prefix}{i:03d}" for i in range(1, STATIONS_PER_AREA + 1)]


def _province_of(sea_area: str, index: int) -> str:
    provs = PROVINCES[sea_area]
    return provs[index % len(provs)]


def _value(year: int, voyage: str, sea_area: str, mn: str, param: dict) -> float:
    """确定性取值：同一 (年, 航次, 海域, 点位, 指标) 永远得到同一个数。"""
    rnd = random.Random(f"{param['code']}|{year}|{voyage}|{sea_area}|{mn}")
    base = param["lo"] + (param["hi"] - param["lo"]) * rnd.random()
    # 年际轻微波动：越靠后年份略高（让趋势分析有信号）
    year_factor = 1.0 + (year - 2018) * 0.012
    # 点位差异：每 5 个点位出现一个高值区
    station_factor = 1.35 if int(mn[-3:]) % 5 == 0 else 1.0
    val = min(param["hi"] * 1.1, base * _SEASON_FACTOR[voyage]
              * year_factor * station_factor)
    return round(val, param["digits"])


def records(
    year: int,
    voyage: str,
    sea_area: str = "",
    province: str = "",
    param_codes: list[str] | None = None,
) -> list[dict]:
    """生成 [海域 × 点位 × 指标] 的监测记录。"""
    if year < MIN_YEAR or year > MAX_YEAR:
        return []
    areas = [sea_area] if sea_area else SEA_AREAS
    params = PARAMS
    if param_codes:
        wanted = {str(c) for c in param_codes}
        params = [
            p for p in PARAMS
            if p["code"] in wanted or p["name"] in wanted
        ]
        if not params:
            return []

    rows: list[dict] = []
    for area in areas:
        for idx, mn in enumerate(station_mns(area), start=1):
            prov = _province_of(area, idx)
            if province and prov != province:
                continue
            for p in params:
                rows.append({
                    "mn": mn,
                    "year": year,
                    "voyage": voyage,
                    "sea_area": area,
                    "province": prov,
                    "param_code": p["code"],
                    "param_name": p["name"],
                    "value": _value(year, voyage, area, mn, p),
                    "unit": p["unit"],
                })
    return rows


def summary_markdown(year: int) -> str:
    """按海域汇总一份「报告式」文本（演示非 JSON 返回）。"""
    lines = [
        f"# {year} 年夏季各海域水质评价摘要（演示数据）",
        "",
        "> 口径：无机氮 < 0.30 mg/L 且 溶解氧 > 6.0 mg/L 计为优良；",
        "> 无机氮 > 0.60 mg/L 或 溶解氧 < 4.5 mg/L 计为劣四类。",
        "",
        "| 海域 | 点位数 | 优良比例 | 劣四类比例 | 主要超标指标 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for area in SEA_AREAS:
        rows = records(year, "夏", area)
        mns = sorted({r["mn"] for r in rows})
        good = bad = 0
        over: dict[str, int] = {}
        for mn in mns:
            vals = {
                r["param_name"]: r["value"]
                for r in rows if r["mn"] == mn
            }
            din, do = vals.get("无机氮", 0.0), vals.get("溶解氧", 0.0)
            if din < 0.30 and do > 6.0:
                good += 1
            if din > 0.60 or do < 4.5:
                bad += 1
            for name, limit in (("无机氮", 0.60), ("活性磷酸盐", 0.045),
                                ("化学需氧量", 2.0)):
                if vals.get(name, 0.0) > limit:
                    over[name] = over.get(name, 0) + 1
        total = len(mns) or 1
        main_over = "、".join(
            f"{k}({v}个)" for k, v in
            sorted(over.items(), key=lambda kv: -kv[1])[:2]
        ) or "无"
        lines.append(
            f"| {area} | {len(mns)} | {good / total:.1%} | "
            f"{bad / total:.1%} | {main_over} |"
        )
    lines += [
        "",
        f"数据来源：{year} 年夏季海水水质监测（演示合成数据）。",
    ]
    return "\n".join(lines)
