# -*- coding: utf-8 -*-
"""空气质量合成数据（确定性）。

同一 (城市, 站点, 指标, 日期, 小时) 永远得到同一个浓度值，方便反复验证
「MCP 取数 -> 落盘 -> 统计 -> 报告」整条链路。数据形态对齐国控站常规六参数：
PM2.5 / PM10 / O3 / NO2 / SO2 / CO。
"""
from __future__ import annotations

import random
from datetime import date, timedelta

MIN_DATE = date(2024, 1, 1)
MAX_DATE = date(2026, 12, 31)

CITIES: dict[str, list[tuple[str, str]]] = {
    "长沙市": [
        ("CS01", "火车新站"),
        ("CS02", "雨花区环保局"),
        ("CS03", "湖南师范大学"),
        ("CS04", "经开区环保局"),
        ("CS05", "马坡岭"),
        ("CS06", "高开区环保局"),
        ("CS07", "天心区环保局"),
        ("CS08", "湖南中医药大学"),
        ("CS09", "伍家岭"),
    ],
    "株洲市": [
        ("ZZ01", "天元区"),
        ("ZZ02", "荷塘区"),
        ("ZZ03", "芦淞区"),
        ("ZZ04", "石峰区"),
        ("ZZ05", "渌口区"),
        ("ZZ06", "醴陵市"),
    ],
    "湘潭市": [
        ("XT01", "雨湖区"),
        ("XT02", "岳塘区"),
        ("XT03", "湘潭县"),
        ("XT04", "湘乡市"),
        ("XT05", "韶山市"),
        ("XT06", "九华经开区"),
    ],
}

PARAMS = [
    {"code": "pm25", "name": "PM2.5", "unit": "μg/m³", "limit": 75,
     "stat": "24小时均值", "digits": 0, "base": 38.0},
    {"code": "pm10", "name": "PM10", "unit": "μg/m³", "limit": 150,
     "stat": "24小时均值", "digits": 0, "base": 68.0},
    {"code": "o3", "name": "O3", "unit": "μg/m³", "limit": 160,
     "stat": "日最大8小时滑动均值", "digits": 0, "base": 92.0},
    {"code": "no2", "name": "NO2", "unit": "μg/m³", "limit": 80,
     "stat": "24小时均值", "digits": 0, "base": 34.0},
    {"code": "so2", "name": "SO2", "unit": "μg/m³", "limit": 150,
     "stat": "24小时均值", "digits": 0, "base": 9.0},
    {"code": "co", "name": "CO", "unit": "mg/m³", "limit": 4,
     "stat": "24小时均值", "digits": 2, "base": 0.75},
]

PARAM_BY_CODE = {p["code"]: p for p in PARAMS}

# 逐小时形态（均值约 1.0）：早晚高峰 / 午后臭氧 / 夜间边界层抬升
_PROFILE = {
    "pm25": [1.18, 1.15, 1.10, 1.05, 1.00, 0.95, 0.90, 0.88, 1.02, 1.12,
             1.10, 1.02, 0.92, 0.85, 0.80, 0.82, 0.88, 0.98, 1.08, 1.15,
             1.20, 1.22, 1.18, 1.12],
    "pm10": [1.14, 1.11, 1.07, 1.03, 0.99, 0.95, 0.92, 0.91, 1.00, 1.08,
             1.10, 1.06, 0.98, 0.91, 0.86, 0.86, 0.90, 0.98, 1.05, 1.10,
             1.15, 1.17, 1.14, 1.10],
    "o3": [0.45, 0.40, 0.38, 0.36, 0.38, 0.45, 0.55, 0.70, 0.85, 1.00,
           1.15, 1.30, 1.45, 1.55, 1.60, 1.55, 1.45, 1.30, 1.10, 0.85,
           0.70, 0.60, 0.52, 0.48],
    "no2": [1.25, 1.20, 1.15, 1.10, 1.08, 1.12, 1.25, 1.35, 1.30, 1.18,
            1.05, 0.98, 0.92, 0.88, 0.85, 0.88, 0.95, 1.10, 1.25, 1.35,
            1.32, 1.28, 1.26, 1.24],
    "so2": [1.10, 1.08, 1.06, 1.04, 1.02, 1.00, 0.98, 0.97, 1.00, 1.03,
            1.05, 1.03, 1.00, 0.97, 0.95, 0.95, 0.97, 1.00, 1.03, 1.05,
            1.07, 1.08, 1.08, 1.09],
    "co": [1.20, 1.16, 1.12, 1.08, 1.05, 1.08, 1.18, 1.28, 1.26, 1.16,
           1.05, 0.98, 0.92, 0.88, 0.86, 0.88, 0.94, 1.06, 1.18, 1.26,
           1.25, 1.23, 1.22, 1.21],
}

# 给报告演示准备一次高值过程：长沙 2026-10-30 ~ 11-01 PM 持续抬升
_EPISODE = {
    ("长沙市", "2026-10-28"): {"o3": 1.45},
    ("长沙市", "2026-10-29"): {"pm25": 1.20, "pm10": 1.10},
    ("长沙市", "2026-10-30"): {"pm25": 1.80, "pm10": 1.45, "no2": 1.15},
    ("长沙市", "2026-10-31"): {"pm25": 2.40, "pm10": 1.80, "no2": 1.25},
    ("长沙市", "2026-11-01"): {"pm25": 2.10, "pm10": 1.60},
}

# 站点类型差异：城区交通站 NO2/CO 高，工业片区 SO2/PM 高
_STATION_FACTOR = {
    "pm25": [1.10, 0.94, 1.02, 1.06, 1.12, 0.88, 0.92, 0.96, 1.00],
    "pm10": [1.08, 0.95, 1.01, 1.04, 1.10, 0.90, 0.94, 0.97, 1.00],
    "o3": [1.02, 0.96, 1.00, 1.04, 0.98, 1.08, 1.06, 1.02, 1.00],
    "no2": [1.08, 0.95, 1.00, 1.06, 1.18, 0.86, 0.90, 0.94, 1.00],
    "so2": [1.00, 0.96, 1.00, 1.00, 1.02, 0.94, 1.06, 1.10, 0.98],
    "co": [1.05, 0.95, 1.00, 1.04, 1.12, 0.90, 0.92, 0.96, 1.00],
}


def _station_factor(param_code: str, index: int) -> float:
    factors = _STATION_FACTOR[param_code]
    return factors[index % len(factors)]


def _day_factor(city: str, day: date, param_code: str) -> float:
    key = (city, day.isoformat())
    if key in _EPISODE and param_code in _EPISODE[key]:
        return _EPISODE[key][param_code]
    rnd = random.Random(f"{city}|{day.isoformat()}|{param_code}")
    return 0.82 + rnd.random() * 0.42


def _hourly_value(
    city: str, station_code: str, param_code: str, day: date, hour: int
) -> float:
    param = PARAM_BY_CODE[param_code]
    idx = next(
        i for i, (code, _) in enumerate(CITIES[city]) if code == station_code
    )
    rnd = random.Random(f"{city}|{station_code}|{param_code}|{day}|{hour}")
    noise = 0.90 + rnd.random() * 0.20
    value = (
        param["base"]
        * _PROFILE[param_code][hour]
        * _day_factor(city, day, param_code)
        * _station_factor(param_code, idx)
        * noise
    )
    return round(value, param["digits"])


def _dates(start: date, end: date) -> list[date]:
    days: list[date] = []
    cursor = start
    while cursor <= end:
        days.append(cursor)
        cursor += timedelta(days=1)
    return days


def _want_params(param_codes: list[str] | None) -> list[dict]:
    if not param_codes:
        return PARAMS
    wanted = {str(c) for c in param_codes}
    return [
        p for p in PARAMS
        if p["code"] in wanted or p["name"] in wanted
    ]


def _want_stations(
    city: str, station_codes: list[str] | None
) -> list[tuple[str, str]]:
    stations = CITIES[city]
    if not station_codes:
        return stations
    wanted = {str(c) for c in station_codes}
    picked = [
        (code, name) for code, name in stations
        if code in wanted or name in wanted
    ]
    return picked or stations


def hourly_records(
    city: str,
    start: date,
    end: date,
    param_codes: list[str] | None = None,
    station_codes: list[str] | None = None,
) -> list[dict]:
    params = _want_params(param_codes)
    stations = _want_stations(city, station_codes)
    rows: list[dict] = []
    for day in _dates(start, end):
        for code, name in stations:
            for param in params:
                for hour in range(24):
                    rows.append({
                        "city": city,
                        "station_code": code,
                        "station_name": name,
                        "date": day.isoformat(),
                        "hour": hour,
                        "param_code": param["code"],
                        "param_name": param["name"],
                        "value": _hourly_value(
                            city, code, param["code"], day, hour
                        ),
                        "unit": param["unit"],
                    })
    return rows


def _max_rolling_8h(values: list[float]) -> float:
    if not values:
        return 0.0
    if len(values) < 8:
        return sum(values) / len(values)
    window = sum(values[:8])
    best = window / 8
    for i in range(8, len(values)):
        window += values[i] - values[i - 8]
        best = max(best, window / 8)
    return best


def _iaqi(param_code: str, concentration: float) -> int:
    """HJ 633-2012 简化分段（演示用）。"""
    breakpoints = {
        "pm25": ([0, 35, 75, 115, 150, 250, 350, 500],
                 [0, 50, 100, 150, 200, 300, 400, 500]),
        "pm10": ([0, 50, 150, 250, 350, 420, 500, 600],
                 [0, 50, 100, 150, 200, 300, 400, 500]),
        "o3": ([0, 100, 160, 215, 265, 800],
               [0, 50, 100, 150, 200, 300]),
        "no2": ([0, 40, 80, 180, 280, 565, 750, 940],
                [0, 50, 100, 150, 200, 300, 400, 500]),
        "so2": ([0, 50, 150, 475, 800, 1600, 2100, 2620],
                [0, 50, 100, 150, 200, 300, 400, 500]),
        "co": ([0, 2, 4, 14, 24, 36, 48, 60],
               [0, 50, 100, 150, 200, 300, 400, 500]),
    }
    bp = breakpoints.get(param_code)
    if not bp:
        return 0
    concentrations, indexes = bp
    c = max(0.0, float(concentration))
    for i in range(1, len(concentrations)):
        if c <= concentrations[i]:
            lo_c, hi_c = concentrations[i - 1], concentrations[i]
            lo_i, hi_i = indexes[i - 1], indexes[i]
            if hi_c == lo_c:
                return hi_i
            return round(
                (hi_i - lo_i) / (hi_c - lo_c) * (c - lo_c) + lo_i
            )
    return indexes[-1]


def _aqi_level(aqi: int) -> str:
    if aqi <= 50:
        return "优"
    if aqi <= 100:
        return "良"
    if aqi <= 150:
        return "轻度污染"
    if aqi <= 200:
        return "中度污染"
    if aqi <= 300:
        return "重度污染"
    return "严重污染"


def daily_records(
    city: str,
    start: date,
    end: date,
    param_codes: list[str] | None = None,
    station_codes: list[str] | None = None,
) -> list[dict]:
    params = _want_params(param_codes)
    stations = _want_stations(city, station_codes)
    grouped: dict[tuple[str, str, str, str], list[float]] = {}
    for row in hourly_records(city, start, end, param_codes, station_codes):
        key = (
            row["station_code"], row["station_name"],
            row["date"], row["param_code"],
        )
        grouped.setdefault(key, []).append(float(row["value"]))

    rows: list[dict] = []
    for day in _dates(start, end):
        for code, name in stations:
            station_values = {
                p["code"]: grouped.get((code, name, day.isoformat(), p["code"]))
                for p in params
            }
            iaqis: dict[str, int] = {}
            stats: dict[str, tuple[float, float, float, float, int]] = {}
            for param in params:
                values = station_values.get(param["code"]) or []
                if not values:
                    continue
                mean = sum(values) / len(values)
                stat_value = (
                    _max_rolling_8h(values)
                    if param["code"] == "o3" else mean
                )
                iaqis[param["code"]] = _iaqi(param["code"], stat_value)
                stats[param["code"]] = (
                    mean, max(values), min(values), stat_value, len(values)
                )
            aqi: int | None = max(iaqis.values()) if iaqis else None
            primary = ""
            if aqi is not None and aqi > 50:
                primary = "、".join(
                    PARAM_BY_CODE[code]["name"]
                    for code, value in iaqis.items() if value == aqi
                )
            for param in params:
                stat = stats.get(param["code"])
                if stat is None:
                    continue
                mean, maximum, minimum, stat_value, valid_hours = stat
                rows.append({
                    "city": city,
                    "station_code": code,
                    "station_name": name,
                    "date": day.isoformat(),
                    "param_code": param["code"],
                    "param_name": param["name"],
                    "unit": param["unit"],
                    "mean": round(mean, param["digits"]),
                    "max": round(maximum, param["digits"]),
                    "min": round(minimum, param["digits"]),
                    "stat_value": round(stat_value, param["digits"]),
                    "stat": param["stat"],
                    "limit": param["limit"],
                    "exceed": stat_value > param["limit"],
                    "valid_hours": valid_hours,
                    "aqi": aqi,
                    "aqi_level": _aqi_level(aqi) if aqi is not None else "",
                    "primary_pollutant": primary,
                })
    return rows


def meta() -> dict:
    return {
        "cities": [
            {
                "name": city,
                "stations": [
                    {"code": code, "name": name}
                    for code, name in stations
                ],
            }
            for city, stations in CITIES.items()
        ],
        "params": [
            {
                "code": p["code"],
                "name": p["name"],
                "unit": p["unit"],
                "limit": p["limit"],
                "stat": p["stat"],
            }
            for p in PARAMS
        ],
        "date_range": [MIN_DATE.isoformat(), MAX_DATE.isoformat()],
        "granularity": ["daily", "hourly"],
    }
