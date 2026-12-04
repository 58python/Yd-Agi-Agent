# -*- coding: utf-8 -*-
"""前端报告模板 -> 后端规范化的 ReportSpec。"""
from __future__ import annotations

import os
import re
from datetime import date, datetime, timedelta

from mcp_server import air_dataset

DAILY = "daily"
WEEKLY = "weekly"
REPORT_TYPES = (DAILY, WEEKLY)

DEFAULT_FORMAT_REQUIREMENTS = (
    "按日报模板排版，语言专业、简洁；数值与统计档案一致，推断注明依据。"
)

WEEKLY_FORMAT_REQUIREMENTS = (
    "按周报模板排版，语言专业、简洁；第一~三章与表 1、表 2 使用接口定稿内容，"
    "不改写、不重算；3.1 组分分析与第四章高值溯源按技能脚本重构结果写作，"
    "不编造数字。"
)

DEFAULT_FRAMEWORK = """# {title}

## 一、空气质量总体情况
概述当日天气形势、AQI 等级与首要污染物、六参数浓度和站点差异，并附六参数浓度及 AQI 表。

## 二、高值分析
分析高值站点、时段、持续时间和峰值，结合气象条件判断成因。
"""

WEEKLY_FRAMEWORK = """# {title}

## 一、空气质量总体情况
概述本周空气质量总体情况、优良天数与优良率、主要污染物周均浓度，并给出表 1（逐日六参数）。

## 二、气象条件及站点空气质量排名情况
介绍本周气象条件、站点空气质量排名和分项污染物高值站点，并给出表 2（站点周均）。

## 三、组分分析（所有组分站）
分析颗粒物组分和光化学组分，分 3.1 颗粒物组分分析、3.2 光化学组分分析两节。

## 四、高值溯源分析
基于内网高值接口的逐条过程与源类识别结果，分析过程次数、点位与时段分布、
典型过程演变与峰值、已判定源类与证据边界，并给出表 3 和管控指向。

## 五、污染成因综合研判
综合空气质量、站点排名、气象条件、组分特征和高值识别结果，研判本周污染成因。

## 六、下周重点工作建议
围绕重点站点、重点时段、重点源类和闭环处置，提出下周重点工作建议。
"""

_HEADING = re.compile(r"^(#{1,6})\s+(.+)$")
_CN_CHAPTER = re.compile(r"^[一二三四五六七八九十百]+、\s*\S+")
_ARABIC_CHAPTER = re.compile(r"^\d+[.、]\s*\S+")
_WEEKLY_ALIASES = {"weekly", "week", "周报", "周"}
_DAILY_ALIASES = {"daily", "day", "日报", "日"}


class SpecError(ValueError):
    """前端提交的报告模板不合法。"""


def normalize_report_type(value: object) -> str:
    text = str(value or "").strip().lower()
    if text in _WEEKLY_ALIASES:
        return WEEKLY
    if text in _DAILY_ALIASES:
        return DAILY
    return DAILY


def default_framework(city: str, report_type: str = DAILY) -> str:
    if report_type == WEEKLY:
        return WEEKLY_FRAMEWORK.format(title=f"{city}环境空气质量周报")
    return DEFAULT_FRAMEWORK.format(title=f"{city}环境空气质量日报")


def _is_chapter_title(text: str, level: int) -> bool:
    text = text.strip()
    if _CN_CHAPTER.match(text) or _ARABIC_CHAPTER.match(text):
        return True
    return level >= 2


def parse_outline(framework_text: str) -> list[dict]:
    """从「报告框架」文本里拆章节：标题行 + 该章提示词。"""
    chapters: list[dict] = []
    current: dict | None = None
    for raw in framework_text.splitlines():
        line = raw.strip()
        if not line:
            continue
        match = _HEADING.match(line)
        if match:
            level = len(match.group(1))
            text = match.group(2).strip()
            if _is_chapter_title(text, level):
                current = {"title": text, "instruction": ""}
                chapters.append(current)
            continue
        if (
            _CN_CHAPTER.match(line)
            or (_ARABIC_CHAPTER.match(line) and len(line) <= 40)
        ):
            current = {"title": line, "instruction": ""}
            chapters.append(current)
            continue
        if current is not None:
            current["instruction"] = (
                f"{current['instruction']}\n{line}".strip()
            )

    if not chapters:
        chapters = [{
            "title": "一、报告正文",
            "instruction": framework_text.strip() or "按报告框架撰写正文。",
        }]
    for index, chapter in enumerate(chapters, start=1):
        chapter["index"] = index
        chapter["title"] = chapter["title"].strip()
    return chapters


def _parse_date(value: object, field: str) -> date:
    text = str(value or "").strip().replace("/", "-")
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise SpecError(
            f"{field}格式应为 YYYY-MM-DD，收到 {text}"
        ) from exc


def _check_range(target: date, text: str) -> None:
    if not (air_dataset.MIN_DATE <= target <= air_dataset.MAX_DATE):
        raise SpecError(
            f"模拟数据覆盖 {air_dataset.MIN_DATE} ~ {air_dataset.MAX_DATE}，"
            f"收到 {text}"
        )


def build_spec(payload: dict, report_id: str) -> dict:
    city = str(payload.get("city") or "长沙市").strip()
    if city not in air_dataset.CITIES:
        raise SpecError(
            f"暂不支持城市「{city}」，可选：{'、'.join(air_dataset.CITIES)}"
        )

    report_type = normalize_report_type(
        payload.get("report_type") or payload.get("type")
    )
    if report_type == WEEKLY:
        end_text = str(
            payload.get("end_date")
            or payload.get("date")
            or date.today().isoformat()
        ).strip()
        end = _parse_date(end_text, "统计结束日期")
        if payload.get("start_date"):
            start_text = str(payload["start_date"]).strip()
            start = _parse_date(start_text, "统计开始日期")
        else:
            start = end - timedelta(days=6)
            start_text = start.isoformat()
        _check_range(start, start_text)
        _check_range(end, end_text)
        if start > end:
            raise SpecError(f"统计开始日期不能晚于结束日期：{start_text} ~ {end_text}")
        target = end
        date_text = end_text
    else:
        date_text = str(payload.get("date") or date.today().isoformat())
        date_text = date_text.replace("/", "-")
        target = _parse_date(date_text, "分析日期")
        _check_range(target, date_text)

    framework_text = str(
        payload.get("framework_text") or default_framework(city, report_type)
    ).strip()
    title = str(payload.get("title") or "").strip()
    if not title:
        first_heading = next(
            (
                _HEADING.match(line.strip()).group(2).strip()
                for line in framework_text.splitlines()
                if _HEADING.match(line.strip())
            ),
            "",
        )
        fallback = (
            f"{city}环境空气质量周报"
            if report_type == WEEKLY
            else f"{city}环境空气质量日报"
        )
        title = first_heading or fallback

    outline = payload.get("outline")
    if isinstance(outline, list) and outline:
        normalized = []
        for index, item in enumerate(outline, start=1):
            if not isinstance(item, dict):
                continue
            chapter_title = str(item.get("title") or "").strip()
            if not chapter_title:
                continue
            normalized.append({
                "index": index,
                "title": chapter_title,
                "instruction": str(item.get("instruction") or "").strip(),
            })
        outline = normalized or parse_outline(framework_text)
    else:
        outline = parse_outline(framework_text)

    try:
        word_limit = int(
            payload.get("word_limit")
            or (3000 if report_type == WEEKLY else 1500)
        )
    except (TypeError, ValueError) as exc:
        raise SpecError("正文篇幅必须是整数") from exc
    word_limit = max(300, min(8000, word_limit))

    export_format = str(payload.get("export_format") or "word").lower()
    if export_format not in ("word", "docx", "pdf"):
        raise SpecError("导出格式只支持 Word（word）或 PDF（pdf）")
    if export_format == "docx":
        export_format = "word"

    default_requirements = (
        WEEKLY_FORMAT_REQUIREMENTS
        if report_type == WEEKLY
        else DEFAULT_FORMAT_REQUIREMENTS
    )
    spec = {
        "id": report_id,
        "report_type": report_type,
        "title": title,
        "object_type": "city",
        "city": city,
        "date": target.isoformat(),
        "framework_text": framework_text,
        "outline": outline,
        "format_requirements": str(
            payload.get("format_requirements") or default_requirements
        ).strip(),
        "word_limit": word_limit,
        "export_format": export_format,
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    if report_type == WEEKLY:
        spec["start_date"] = start.isoformat()
        spec["end_date"] = end.isoformat()
    return spec


def report_cities() -> list[str]:
    """前端可选的模板城市，默认只保留长沙市。

    数据集仍然支持其他城市，需要放开时在 .env 里配置
    REPORT_CITIES=长沙市,株洲市,湘潭市。
    """
    raw = os.getenv("REPORT_CITIES", "")
    wanted = [item.strip() for item in raw.split(",") if item.strip()]
    if not wanted:
        wanted = ["长沙市"]
    cities = [city for city in air_dataset.CITIES if city in wanted]
    return cities or list(air_dataset.CITIES)


def template_payload(city: str = "长沙市",
                     report_type: str = DAILY) -> dict:
    if city not in air_dataset.CITIES:
        city = "长沙市"
    report_type = normalize_report_type(report_type)
    weekly = report_type == WEEKLY
    framework = default_framework(city, report_type)
    payload = {
        "report_type": report_type,
        "cities": report_cities(),
        "params": [
            {
                "code": p["code"],
                "name": p["name"],
                "unit": p["unit"],
                "limit": p["limit"],
            }
            for p in air_dataset.PARAMS
        ],
        "date_range": [
            air_dataset.MIN_DATE.isoformat(),
            air_dataset.MAX_DATE.isoformat(),
        ],
        "title": (
            f"{city}环境空气质量周报"
            if weekly
            else f"{city}环境空气质量日报"
        ),
        "framework_text": framework,
        "outline": parse_outline(framework),
        "format_requirements": (
            WEEKLY_FORMAT_REQUIREMENTS
            if weekly
            else DEFAULT_FORMAT_REQUIREMENTS
        ),
        "word_limit": 3000 if weekly else 1500,
        "export_formats": ["word", "pdf"],
    }
    if weekly:
        today = date.today()
        end = today - timedelta(days=(today.weekday() + 1) % 7)
        payload["default_period"] = [
            (end - timedelta(days=6)).isoformat(),
            end.isoformat(),
        ]
    return payload
