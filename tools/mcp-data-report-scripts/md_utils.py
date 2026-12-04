# -*- coding: utf-8 -*-
"""章节 Markdown 的轻量解析：供 md / html / Word / PDF 四种导出共用。

只支持报告里真正会用到的语法：标题、段落、无序/有序列表、表格、图片、
引用、代码块、分割线、粗体、行内代码、链接。不追求完整 CommonMark。

解析结果是「块列表」，四种渲染器都只消费这个中间结构，保证同一份
Markdown 在四种格式里内容一致（只差版式）。
"""
from __future__ import annotations

import html
import re

_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_IMAGE = re.compile(r"^!\[([^\]]*)\]\(([^)]+)\)$")
_BULLET = re.compile(r"^[-*+]\s+(.*)$")
_NUMBER = re.compile(r"^\d+[.、]\s*(.*)$")
_FENCE = re.compile(r"^```([\w+#.-]*)\s*$")
_HR = re.compile(r"^(?:-{3,}|\*{3,}|_{3,})$")
_BLOCK_START = re.compile(
    r"^(#{1,6}\s|```|!\[|[-*+]\s|\d+[.、]\s*|\||>|-{3,}|\*{3,}|_{3,})"
)
_LINK = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")
_BOLD = re.compile(r"\*\*(.+?)\*\*")
_CODE = re.compile(r"`([^`]+)`")
_CAPTION = re.compile(r"^\*{0,2}(表|图)\s*\d+")


def _cjk(ch: str) -> bool:
    return "\u4e00" <= ch <= "\u9fff"


def join_lines(lines: list[str]) -> str:
    """中文行直接拼接，英文行之间补空格。"""
    text = ""
    for line in lines:
        line = line.strip()
        if not line:
            continue
        if not text:
            text = line
        elif _cjk(text[-1]) or _cjk(line[0]):
            text += line
        elif text[-1] in "，。；：、！？）》”" or line[0] in "，。；：、！？）》”":
            text += line
        else:
            text += " " + line
    return text


def _parse_table(lines: list[str]) -> dict | None:
    rows: list[list[str]] = []
    for line in lines:
        raw = line.strip().strip("|")
        cells = [cell.strip() for cell in raw.split("|")]
        if all(re.fullmatch(r":?-{2,}:?", cell) for cell in cells):
            continue
        rows.append(cells)
    if not rows:
        return None
    header, body = rows[0], rows[1:]
    width = max(1, len(header))
    body = [row + [""] * (width - len(row)) for row in body]
    return {"type": "table", "header": header, "rows": body}


def parse_blocks(markdown: str) -> list[dict]:
    lines = markdown.replace("\r\n", "\n").split("\n")
    blocks: list[dict] = []
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        if not line:
            i += 1
            continue

        match = _HEADING.match(line)
        if match:
            blocks.append({
                "type": "heading",
                "level": len(match.group(1)),
                "text": match.group(2).strip(),
            })
            i += 1
            continue

        match = _FENCE.match(line)
        if match:
            lang = match.group(1).strip()
            code: list[str] = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code.append(lines[i].rstrip("\n"))
                i += 1
            i += 1  # 跳过结束围栏
            blocks.append({
                "type": "code",
                "lang": lang,
                "text": "\n".join(code),
            })
            continue

        if _HR.match(line):
            blocks.append({"type": "hr"})
            i += 1
            continue

        match = _IMAGE.match(line)
        if match:
            blocks.append({
                "type": "image",
                "alt": match.group(1).strip(),
                "src": match.group(2).strip(),
            })
            i += 1
            continue

        if line.startswith("|"):
            table_lines: list[str] = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                table_lines.append(lines[i].strip())
                i += 1
            table = _parse_table(table_lines)
            if table:
                # 偶尔会把表题写成单列表格（| 表 1 ... |），按题注处理。
                header = table["header"]
                if (
                    len(header) == 1
                    and not table["rows"]
                    and _CAPTION.match(header[0])
                ):
                    blocks.append({"type": "paragraph", "text": header[0]})
                else:
                    blocks.append(table)
            continue

        match = _BULLET.match(line)
        if match:
            items: list[str] = []
            while i < len(lines):
                item = _BULLET.match(lines[i].strip())
                if not item:
                    break
                items.append(item.group(1).strip())
                i += 1
            blocks.append({"type": "bullets", "items": items})
            continue

        match = _NUMBER.match(line)
        if match:
            items = []
            while i < len(lines):
                item = _NUMBER.match(lines[i].strip())
                if not item:
                    break
                items.append(item.group(1).strip())
                i += 1
            blocks.append({"type": "numbers", "items": items})
            continue

        if line.startswith(">"):
            quote: list[str] = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                quote.append(lines[i].strip().lstrip(">").strip())
                i += 1
            blocks.append({"type": "quote", "text": join_lines(quote)})
            continue

        para = [line]
        i += 1
        while i < len(lines):
            nxt = lines[i].strip()
            if not nxt or _BLOCK_START.match(nxt):
                break
            para.append(nxt)
            i += 1
        blocks.append({"type": "paragraph", "text": join_lines(para)})

    return blocks


def first_heading(markdown: str) -> str:
    for block in parse_blocks(markdown):
        if block["type"] == "heading":
            return block["text"]
        if block["type"] in ("paragraph", "table", "image"):
            break
    return ""


def strip_first_heading(markdown: str) -> str:
    """章节正文去掉第一行标题（标题由渲染器统一输出）。"""
    lines = markdown.replace("\r\n", "\n").split("\n")
    for index, line in enumerate(lines):
        if not line.strip():
            continue
        if _HEADING.match(line.strip()):
            return "\n".join(lines[index + 1:])
        return markdown
    return markdown


def plain(text: str) -> str:
    """去掉内联标记，得到纯文本（Word / PDF 用）。"""
    text = _LINK.sub(r"\1", text)
    text = _BOLD.sub(r"\1", text)
    text = _CODE.sub(r"\1", text)
    return text


def inline_runs(text: str) -> list[tuple[str, bool]]:
    """返回 [(文本, 是否粗体)]，只处理 **粗体**。"""
    runs: list[tuple[str, bool]] = []
    parts = str(text or "").split("**")
    for index, part in enumerate(parts):
        if not part:
            continue
        runs.append((plain(part), index % 2 == 1))
    return runs or [(plain(text or ""), False)]


def inline_html(text: str) -> str:
    escaped = html.escape(str(text or ""), quote=False)
    escaped = _BOLD.sub(r"<strong>\1</strong>", escaped)
    escaped = _CODE.sub(r"<code>\1</code>", escaped)
    escaped = _LINK.sub(
        lambda m: f'<a href="{html.escape(m.group(2), quote=True)}">'
        f"{m.group(1)}</a>",
        escaped,
    )
    return escaped


def is_caption(text: str) -> bool:
    return bool(_CAPTION.match(str(text or "").strip()))


def count_words(markdown: str) -> int:
    """粗略字数：中文按字、英文按词。"""
    text = plain(markdown)
    cjk = len(re.findall(r"[\u4e00-\u9fff]", text))
    latin = len(re.findall(r"[A-Za-z0-9]+(?:[.\-%][A-Za-z0-9]+)*", text))
    return cjk + latin


def to_html(markdown: str, table_renderer=None) -> str:
    """独立 HTML 片段（章节预览用，不含 <html> 外壳）。"""
    out: list[str] = []
    for block in parse_blocks(markdown):
        kind = block["type"]
        if kind == "heading":
            level = min(6, max(2, block["level"] + 1))
            out.append(f"<h{level}>{inline_html(block['text'])}</h{level}>")
        elif kind == "paragraph":
            text = block["text"]
            css = ' class="caption"' if is_caption(text) else ""
            if text.startswith("注："):
                css = ' class="note"'
            out.append(f"<p{css}>{inline_html(text)}</p>")
        elif kind == "bullets":
            items = "".join(
                f"<li>{inline_html(item)}</li>" for item in block["items"]
            )
            out.append(f"<ul>{items}</ul>")
        elif kind == "numbers":
            items = "".join(
                f"<li>{inline_html(item)}</li>" for item in block["items"]
            )
            out.append(f"<ol>{items}</ol>")
        elif kind == "quote":
            out.append(f"<blockquote>{inline_html(block['text'])}</blockquote>")
        elif kind == "code":
            lang = html.escape(block.get("lang") or "", quote=True)
            out.append(
                f'<pre><code data-lang="{lang}">'
                f"{html.escape(block['text'])}</code></pre>"
            )
        elif kind == "hr":
            out.append("<hr>")
        elif kind == "table":
            if table_renderer is not None:
                out.append(table_renderer(block))
                continue
            head = "".join(f"<th>{inline_html(c)}</th>" for c in block["header"])
            body = "".join(
                "<tr>"
                + "".join(f"<td>{inline_html(c)}</td>" for c in row)
                + "</tr>"
                for row in block["rows"]
            )
            out.append(
                f"<table><thead><tr>{head}</tr></thead>"
                f"<tbody>{body}</tbody></table>"
            )
        elif kind == "image":
            src = html.escape(block["src"], quote=True)
            alt = html.escape(block["alt"], quote=False)
            caption = f"<figcaption>{alt}</figcaption>" if alt else ""
            out.append(
                f'<figure><img src="{src}" alt="{alt}">{caption}</figure>'
            )
    return "\n".join(out)
