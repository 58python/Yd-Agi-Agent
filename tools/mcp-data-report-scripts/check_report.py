#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""交付前自检：图片、数字出处、表题表注、统计周期、章节篇幅。

只做机械校验，不改文件、不写报告。模型和人都能跑：

    python <skill>/scripts/check_report.py --report-dir <report>
    python <skill>/scripts/check_report.py --report-dir <report> --min-words 500

检查项：

1. 必需产物：report.docx 或 report.pdf、report.html、preview.html、
   spec.json、status.json、report.json；
2. 图片：章节里 ``![](charts/x.png)`` 引用的文件必须存在（外部 URL 跳过）；
3. 数字出处：正文小数、以及「约 48」这类凑整写法，必须能在
   ``work/stats/summary.json`` 里找到同值（一位小数容差）；
4. 表题表注：每个表格前有「表 N …」，后跟「注：…」；
5. 统计周期：封面标题里的日期区间与正文「统计期」一致；
6. 篇幅：每章正文（去表格/图片/标题）不少于 ``--min-words`` 字。

退出码：0 = 通过（可带警告），1 = 有错误，不许当作交付完成。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

_IMAGE = re.compile(r"!\[[^\]]*\]\(([^)]+)\)")
_DECIMAL = re.compile(r"(?<![\d.A-Za-z])(\d+\.\d+)(?![\d.])")
_APPROX = re.compile(r"约\s*(\d+(?:\.\d+)?)")
_RANGE = re.compile(
    r"(\d{4})-(\d{2})-(\d{2})\s*(?:至|~|—|–|-)\s*(\d{4})-(\d{2})-(\d{2})"
)
_TITLE_RANGE = re.compile(
    r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日?\s*(?:—|–|~|至|-)\s*(\d{1,2})\s*日"
)
_TABLE_CAPTION = re.compile(r"^\*{0,2}表\s*\d+")
_NOTE = re.compile(r"^\*{0,2}注\s*[：:]")
_EXTERNAL = ("http://", "https://", "data:", "//")

REQUIRED = ("preview.html", "spec.json", "status.json", "report.json")


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _chapter_texts(report_dir: Path) -> list[tuple[str, str]]:
    folder = report_dir / "chapters"
    files = sorted(folder.glob("*.md")) if folder.is_dir() else []
    if not files:
        single = report_dir / "report.md"
        if single.exists():
            return [("report.md", single.read_text(encoding="utf-8"))]
    return [(path.name, path.read_text(encoding="utf-8")) for path in files]


def _collect_numbers(obj, out: set[float]) -> None:
    if isinstance(obj, dict):
        for value in obj.values():
            _collect_numbers(value, out)
    elif isinstance(obj, (list, tuple)):
        for item in obj:
            _collect_numbers(item, out)
    elif isinstance(obj, bool):
        return
    elif isinstance(obj, (int, float)):
        value = float(obj)
        out.update({value, round(value, 1), round(value), value * 100})


def _body_text(markdown: str) -> str:
    """去掉图片、表格、代码块与标题，只留叙述正文。"""
    lines = []
    for line in markdown.replace("\r\n", "\n").split("\n"):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("|") or stripped.startswith("```"):
            continue
        lines.append(_IMAGE.sub("", stripped))
    return "\n".join(lines)


def _images(markdown: str) -> list[str]:
    return [src.strip() for src in _IMAGE.findall(markdown)]


def _missing_images(report_dir: Path, chapters: list[tuple[str, str]]) -> list[str]:
    missing = []
    for name, text in chapters:
        for src in _images(text):
            if src.startswith(_EXTERNAL):
                continue
            path = Path(src)
            path = path if path.is_absolute() else (report_dir / path)
            if not path.exists():
                missing.append(f"{src}（{name}）")
    return missing


def _tables(markdown: str) -> list[dict]:
    """返回每个表格块：起始行号、前面最近的标题行、后面第一行非空。"""
    lines = markdown.replace("\r\n", "\n").split("\n")
    blocks = []
    index = 0
    while index < len(lines):
        if not lines[index].strip().startswith("|"):
            index += 1
            continue
        start = index
        while index < len(lines) and lines[index].strip().startswith("|"):
            index += 1
        before = ""
        for back in range(start - 1, -1, -1):
            if lines[back].strip():
                before = lines[back].strip()
                break
        after = ""
        for ahead in range(index, len(lines)):
            if lines[ahead].strip():
                after = lines[ahead].strip()
                break
        blocks.append({"line": start + 1, "before": before, "after": after})
    return blocks


def _hit(value: float, pool: set[float], tolerance: float = 0.051) -> bool:
    return any(abs(value - candidate) <= tolerance for candidate in pool)


def check(report_dir: Path, min_words: int) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []

    for name in REQUIRED:
        if not (report_dir / name).exists():
            errors.append(f"缺少平台产物：{name}")
    if not (report_dir / "report.docx").exists() and not (
        report_dir / "report.pdf"
    ).exists():
        errors.append("缺少交付文档：report.docx 与 report.pdf 都没有")

    chapters = _chapter_texts(report_dir)
    if not chapters:
        errors.append("没有章节文件：chapters/*.md 或 report.md 不存在")
        return errors, warnings

    for item in _missing_images(report_dir, chapters):
        errors.append(f"图片引用不存在：{item}")

    summary = _read_json(report_dir / "work" / "stats" / "summary.json")
    if not summary:
        warnings.append("找不到 work/stats/summary.json，跳过数字出处校验")
        pool: set[float] = set()
    else:
        pool = set()
        _collect_numbers(summary, pool)

    for name, text in chapters:
        body = _body_text(text)
        for value in _DECIMAL.findall(body):
            number = float(value)
            if not _hit(number, pool):
                errors.append(f"正文小数无出处：{value}（{name}）")
        for value in _APPROX.findall(body):
            number = float(value)
            if not _hit(number, pool):
                errors.append(f"「约 {value}」可能凑整且无出处（{name}）")

        for table in _tables(text):
            if not _TABLE_CAPTION.match(table["before"]):
                warnings.append(
                    f"表格缺少表题：{name} 第 {table['line']} 行"
                )
            if not _NOTE.match(table["after"]):
                warnings.append(
                    f"表格缺少表注：{name} 第 {table['line']} 行的表"
                )

        words = len(re.findall(r"[\u4e00-\u9fff]", body))
        if words < min_words:
            warnings.append(f"章节篇幅偏短：{name} 正文 {words} 字（建议 ≥{min_words}）")

    body_all = "\n".join(_body_text(text) for _name, text in chapters)
    range_match = _RANGE.search(body_all)
    if range_match:
        y1, m1, d1, y2, m2, d2 = range_match.groups()
        body_start = f"{y1}-{m1}-{d1}"
        body_end = f"{y2}-{m2}-{d2}"
        meta = _read_json(report_dir / "meta.json")
        title = str(meta.get("title") or "")
        match = _TITLE_RANGE.search(title)
        if match:
            year, month, day, end_day = match.groups()
            title_start = f"{int(year):04d}-{int(month):02d}-{int(day):02d}"
            title_end = f"{int(year):04d}-{int(month):02d}-{int(end_day):02d}"
            if (title_start, title_end) != (body_start, body_end):
                errors.append(
                    "标题日期区间与正文统计周期不一致："
                    f"标题 {title_start}~{title_end}，正文 {body_start}~{body_end}"
                )
        else:
            warnings.append(
                f"标题没写起止日期，建议在 meta.json 的 title 写明"
                f"（正文统计周期 {body_start}~{body_end}）"
            )

    return errors, warnings


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="报告交付前自检")
    parser.add_argument("--report-dir", required=True, help="报告目录")
    parser.add_argument("--min-words", type=int, default=400,
                        help="每章正文最少中文字数，默认 400")
    args = parser.parse_args()

    report_dir = Path(args.report_dir).resolve()
    if not report_dir.is_dir():
        print(f"报告目录不存在：{report_dir}")
        return 1

    errors, warnings = check(report_dir, args.min_words)
    print(f"[检查] {report_dir.name}")
    for item in errors:
        print(f"[错误] {item}")
    for item in warnings:
        print(f"[警告] {item}")
    if not errors and not warnings:
        print("[通过] 图片、数字出处、表题表注、统计周期、篇幅均无问题")
    else:
        print(f"\n结果：{len(errors)} 错误 / {len(warnings)} 警告")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
