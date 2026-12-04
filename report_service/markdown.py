# -*- coding: utf-8 -*-
"""轻量 Markdown -> HTML 渲染，用于报告预览兜底页。"""
from __future__ import annotations

import re
from html import escape
from pathlib import Path

_MD_TABLE_ROW = re.compile(r"^\s*\|(.+)\|\s*$")
_MD_TABLE_SEP = re.compile(r"^\s*\|?[\s:|-]+\|?\s*$")
_MD_IMAGE = re.compile(r"!\[([^\]]*)\]\(([^)]+)\)")
_MD_LINK = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")
_MD_BOLD = re.compile(r"\*\*([^*]+)\*\*")
_MD_CODE = re.compile(r"`([^`]+)`")
_MD_UL = re.compile(r"^[-*+]\s+(.*)$")
_MD_OL = re.compile(r"^\d+[.)]\s+(.*)$")


def md_inline(text: str) -> str:
    """行内标记：粗体、行内代码、链接；先转义再替换，避免 HTML 注入。"""
    safe = escape(text)
    safe = _MD_BOLD.sub(r"<strong>\1</strong>", safe)
    safe = _MD_CODE.sub(r"<code>\1</code>", safe)
    safe = _MD_LINK.sub(r'<a href="\2">\1</a>', safe)
    return safe


def md_image_src(src: str) -> str:
    """图片路径归一：preview.html 走 /files/<id>/，相对路径才解析得到。"""
    src = src.strip()
    if src.startswith(("http://", "https://", "/files/")):
        return src
    return src.lstrip("/")


def md_table_cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def md_is_table_sep(line: str) -> bool:
    cells = md_table_cells(line)
    if not cells:
        return False
    return all(re.fullmatch(r":?-{2,}:?", cell.replace(" ", "")) for cell in cells)


def md_blocks(body: str) -> list[str]:
    """把章节 Markdown 渲染成 HTML 块：标题、表格、图片、列表、引用、代码块。"""
    blocks: list[str] = []
    lines = body.splitlines()
    total = len(lines)
    index = 0
    while index < total:
        text = lines[index].strip()
        if not text:
            index += 1
            continue

        if text.startswith("```"):
            fence: list[str] = []
            index += 1
            while index < total and not lines[index].strip().startswith("```"):
                fence.append(lines[index])
                index += 1
            index += 1
            blocks.append(f"<pre><code>{escape(chr(10).join(fence))}</code></pre>")
            continue

        image = _MD_IMAGE.fullmatch(text)
        if image:
            blocks.append(
                f'<figure><img src="{escape(md_image_src(image.group(2)))}"'
                f' alt="{escape(image.group(1))}"></figure>'
            )
            index += 1
            continue

        if _MD_TABLE_ROW.match(text):
            header = md_table_cells(text)
            index += 1
            if index < total and md_is_table_sep(lines[index].strip()):
                index += 1
            rows: list[list[str]] = []
            while index < total and _MD_TABLE_ROW.match(lines[index].strip()):
                rows.append(md_table_cells(lines[index].strip()))
                index += 1
            head = "".join(f"<th>{md_inline(cell)}</th>" for cell in header)
            body_rows = "".join(
                "<tr>" + "".join(f"<td>{md_inline(c)}</td>" for c in row) + "</tr>"
                for row in rows
            )
            blocks.append(
                f"<table><thead><tr>{head}</tr></thead><tbody>{body_rows}</tbody></table>"
            )
            continue

        if text.startswith("### "):
            blocks.append(f"<h3>{md_inline(text[4:])}</h3>")
            index += 1
            continue
        if text.startswith("## "):
            blocks.append(f"<h2>{md_inline(text[3:])}</h2>")
            index += 1
            continue
        if text.startswith("# "):
            blocks.append(f"<h1>{md_inline(text[2:])}</h1>")
            index += 1
            continue

        if text.startswith(">"):
            quoted: list[str] = []
            while index < total and lines[index].strip().startswith(">"):
                quoted.append(lines[index].strip().lstrip(">").strip())
                index += 1
            blocks.append(f"<blockquote>{md_inline(' '.join(quoted))}</blockquote>")
            continue

        unordered = _MD_UL.match(text)
        ordered = _MD_OL.match(text)
        if unordered or ordered:
            pattern = _MD_UL if unordered else _MD_OL
            tag = "ul" if unordered else "ol"
            items: list[str] = []
            while index < total:
                current = lines[index].strip()
                matched = pattern.match(current)
                if not matched:
                    break
                items.append(f"<li>{md_inline(matched.group(1))}</li>")
                index += 1
            blocks.append(f"<{tag}>{''.join(items)}</{tag}>")
            continue

        blocks.append(f"<p>{md_inline(text)}</p>")
        index += 1
    return blocks


def fallback_preview(report_dir: Path) -> str:
    """没有 report.html 时用章节正文渲染预览页（含表格、图片、列表）。"""
    blocks: list[str] = []
    for chapter in sorted((report_dir / "chapters").glob("*.md")):
        try:
            body = chapter.read_text(encoding="utf-8")
        except OSError:
            continue
        blocks.extend(md_blocks(body))
    inner = "\n".join(blocks) or "<p>本报告没有可预览的正文，请直接下载 Word 查看。</p>"
    return (
        '<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">'
        f"<title>{escape(report_dir.name)}</title><style>"
        "body{font-family:-apple-system,'Microsoft YaHei',sans-serif;"
        "max-width:860px;margin:0 auto;padding:48px 32px 80px;"
        "line-height:1.85;color:#1f2328;background:#fff}"
        "h1{font-size:26px;margin:0 0 8px;padding-bottom:10px;"
        "border-bottom:2px solid #eaecef}"
        "h2{font-size:20px;margin:34px 0 12px;padding-left:10px;"
        "border-left:4px solid #2f6fed}"
        "h3{font-size:16px;margin:20px 0 8px}"
        "p{margin:10px 0}"
        "table{border-collapse:collapse;width:100%;margin:14px 0;font-size:14px}"
        "th,td{border:1px solid #dfe3e8;padding:8px 10px;text-align:left}"
        "th{background:#f5f7fa;font-weight:600}"
        "tr:nth-child(even) td{background:#fbfcfd}"
        "figure{margin:18px 0;text-align:center}"
        "img{max-width:100%;border:1px solid #eaecef;border-radius:6px;"
        "padding:8px;background:#fff}"
        "ul,ol{margin:10px 0 10px 22px}li{margin:4px 0}"
        "blockquote{margin:12px 0;padding:8px 14px;border-left:3px solid #d0d7de;"
        "color:#57606a;background:#f6f8fa}"
        "code{background:#f3f4f6;padding:2px 5px;border-radius:4px;font-size:13px}"
        "pre{background:#f6f8fa;padding:14px;border-radius:6px;overflow:auto}"
        "strong{font-weight:600}</style></head><body>"
        f"{inner}</body></html>"
    )
