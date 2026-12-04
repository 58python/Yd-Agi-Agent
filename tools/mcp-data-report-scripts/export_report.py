#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把一份「章节 Markdown 报告」导出成 md / html / docx / pdf 四种格式。

设计原则：**内容只写一次**。报告正文全部是 chapters/*.md，本脚本只负责版式，
不做任何数据加工——所以同一份 Markdown 在四种格式里文字完全一致。

用法：
    python export_report.py --report-dir output/reports/<id>
    python export_report.py --report-dir work/demo --formats html,md
    python export_report.py --report-dir work/demo --no-toc --no-embed-images

输入（都在 --report-dir 下）：
    meta.json            可选，标题/副标题/日期/作者/是否带目录/默认导出格式
    chapters/*.md        推荐：一章一个文件，文件名排序即章节顺序
    report.md            单文件报告的兜底来源
    charts/*.png         图片，章节里用相对路径引用（如 ![](charts/a.png)）

产出（都在 --report-dir 下）：
    report.md            合并后的完整 Markdown（含标题、目录）
    report.html          单文件 HTML，图片默认内嵌，可直接发给别人
    report.docx          Word：标题页、目录域、章节标题、网格表格、图片、页码
    report.pdf           PDF：A4、中文字体、目录页码、页码
    report.json          章节 HTML 等元信息，供网页端预览使用
    preview.html         report.html 的副本（网页端「在线预览」固定读这个名字）
    spec.json            报告元信息（标题/日期/章节大纲），网页端据此列出报告
    status.json          生成状态，网页端据此显示「已完成」
    —— 后三个是报表平台的识别依赖，缺一个报告页就会显示失败，已存在时不会覆盖。

脚本只是默认版式。要改版式可以直接改这里，或让智能体另写构建脚本——
报告自由度优先，不要求套模板。
"""
from __future__ import annotations

import argparse
import base64
import html
import json
import mimetypes
import re
import sys
import textwrap
from datetime import date, datetime
from pathlib import Path

if sys.stdout and hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from md_utils import (  # noqa: E402
    count_words,
    first_heading,
    inline_html,
    inline_runs,
    is_caption,
    parse_blocks,
    plain,
    strip_first_heading,
)

FORMATS = ("md", "html", "docx", "pdf")
FORMAT_ALIASES = {"word": "docx", "doc": "docx", "htm": "html",
                  "markdown": "md", "all": "all"}
CHART_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp"}
MAX_EMBED_BYTES = 8 * 1024 * 1024


# ------------------------------------------------------------------ 输入
def load_json(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def load_chapters(report_dir: Path, source: str = "auto") -> tuple[list[dict], str]:
    """读章节。返回 (章节列表, 来源说明)。"""
    files = sorted((report_dir / "chapters").glob("*.md"))
    single = report_dir / "report.md"
    use_single = source == "single" or (
        source == "auto" and not files and single.exists()
    )
    if use_single:
        if not single.exists():
            raise SystemExit(f"找不到 {single}")
        text = single.read_text(encoding="utf-8")
        chapter = _chapter(1, single, text, single.stem, shift=False)
        # 单文件报告：首行标题已经是文档标题，不再重复当章标题
        chapter["doc_title"] = chapter["title"]
        chapter["title"] = ""
        return ([chapter], "report.md")
    if not files:
        raise SystemExit(
            f"缺少章节：{report_dir / 'chapters'} 下没有 *.md，"
            f"也没有 {single.name}"
        )
    return (
        [_chapter(i, path, path.read_text(encoding="utf-8"), f"第{i}章")
         for i, path in enumerate(files, start=1)],
        "chapters/*.md",
    )


def _chapter(index: int, path: Path, markdown: str, fallback: str,
             shift: bool = True) -> dict:
    title = first_heading(markdown) or path.stem or fallback
    body = strip_first_heading(markdown)
    blocks = parse_blocks(body)
    # 章节内部标题统一成「章下一级」起：h2/h3/h4 → 2/3/4
    if shift:
        levels = [b["level"] for b in blocks if b["type"] == "heading"]
        base = min(levels) if levels else 2
        for block in blocks:
            if block["type"] == "heading":
                block["level"] = max(2, min(5, block["level"] - base + 2))
    return {
        "index": index,
        "title": title,
        "file": path.name,
        "markdown": markdown,
        "blocks": blocks,
        "words": count_words(markdown),
        "chars": len(plain(markdown)),
    }


def build_meta(report_dir: Path, args: argparse.Namespace,
               chapters: list[dict]) -> dict:
    spec = load_json(report_dir / "spec.json")
    meta = load_json(report_dir / "meta.json")
    merged = dict(spec)
    merged.update({k: v for k, v in meta.items() if v not in (None, "")})

    title = (args.title or merged.get("title") or "").strip()
    if not title:
        title = next(
            (
                chapter.get("doc_title") or chapter.get("title") or ""
                for chapter in chapters
            ),
            "",
        ).strip() or "数据报告"

    subtitle = (args.subtitle or merged.get("subtitle") or "").strip()
    if not subtitle:
        parts = [
            str(merged.get("city") or "").strip(),
            str(merged.get("date") or "").strip(),
        ]
        subtitle = " · ".join(part for part in parts if part)

    toc = merged.get("toc", True)
    if args.toc is not None:
        toc = args.toc
    embed = True if args.embed_images is None else args.embed_images
    if args.embed_images is None and merged.get("embed_images") is not None:
        embed = bool(merged["embed_images"])

    return {
        "title": title,
        "subtitle": subtitle,
        "date": (args.date or merged.get("date") or "").strip(),
        "author": (args.author or merged.get("author") or "").strip(),
        "organization": str(merged.get("organization") or "").strip(),
        "keywords": merged.get("keywords") or [],
        "toc": bool(toc),
        "embed_images": embed,
        "formats": merged.get("formats") or [],
    }


def parse_formats(text: str, fallback: list[str]) -> list[str]:
    raw = (text or "").strip().lower()
    if not raw or raw == "all":
        wanted = list(FORMATS)
    else:
        wanted = []
        for item in re.split(r"[,，\s]+", raw):
            item = FORMAT_ALIASES.get(item, item)
            if item in FORMATS and item not in wanted:
                wanted.append(item)
        if not wanted:
            raise SystemExit(f"无法识别的导出格式：{text}")
    if raw in ("", "all"):
        # 只有没显式指定格式时才用 meta.json 里的 formats
        for item in fallback:
            name = FORMAT_ALIASES.get(str(item).lower(), str(item).lower())
            if name in FORMATS and name not in wanted:
                wanted.append(name)
    return [item for item in FORMATS if item in wanted]


# ------------------------------------------------------------------ Markdown
def markdown_document(meta: dict, chapters: list[dict]) -> str:
    lines = [f"# {meta['title']}"]
    if meta["subtitle"]:
        lines.append(f"> {meta['subtitle']}")
    stamp = " · ".join(
        part for part in (meta["date"], meta["organization"],
                          meta["author"]) if part
    )
    if stamp:
        lines.append(f"*{stamp}*")
    if meta["toc"] and any(chapter["title"] for chapter in chapters):
        lines += ["", "## 目录", ""]
        for chapter in chapters:
            if chapter["title"]:
                lines.append(f"{chapter['index']}. {chapter['title']}")
    lines += ["", "---"]
    for chapter in chapters:
        if chapter["title"]:
            lines += ["", f"## {chapter['title']}", ""]
        else:
            lines.append("")
        lines.append(
            _blocks_to_markdown(
                chapter["blocks"], shift=1 if chapter["title"] else 0
            ).strip()
        )
    return "\n".join(lines).strip() + "\n"


def _blocks_to_markdown(blocks: list[dict], shift: int = 1) -> str:
    out: list[str] = []
    for block in blocks:
        kind = block["type"]
        if kind == "heading":
            # 章节标题占 ##，章内标题顺延一级，保持层级不倒挂
            level = min(6, block["level"] + shift)
            out.append(f"{'#' * level} {block['text']}")
        elif kind == "paragraph":
            out.append(block["text"])
        elif kind == "bullets":
            out += [f"- {item}" for item in block["items"]]
        elif kind == "numbers":
            out += [f"{i}. {item}" for i, item in enumerate(block["items"], 1)]
        elif kind == "quote":
            out.append(f"> {block['text']}")
        elif kind == "code":
            out.append(f"```{block.get('lang') or ''}\n{block['text']}\n```")
        elif kind == "hr":
            out.append("---")
        elif kind == "table":
            header = block["header"]
            out.append("| " + " | ".join(header) + " |")
            out.append("| " + " | ".join("---" for _ in header) + " |")
            for row in block["rows"]:
                out.append("| " + " | ".join(row) + " |")
        elif kind == "image":
            out.append(f"![{block['alt']}]({block['src']})")
        out.append("")
    return "\n".join(out)


# ------------------------------------------------------------------ HTML
CSS = """
:root {
  --ink: #1f2328; --muted: #6b7280; --line: #d0d7de;
  --soft: #f6f7f9; --accent: #0b5fff;
}
* { box-sizing: border-box; }
body {
  margin: 0; background: var(--soft); color: var(--ink);
  font: 16px/1.85 "Noto Serif CJK SC", "Source Han Serif SC",
        "Songti SC", SimSun, serif;
  -webkit-font-smoothing: antialiased;
}
.paper {
  max-width: 900px; margin: 32px auto; padding: 56px 64px 72px;
  background: #fff; box-shadow: 0 1px 4px rgba(16, 24, 40, .08);
  border-radius: 4px;
}
.cover { text-align: center; padding-bottom: 8px; }
.cover h1 {
  margin: 0 0 12px; font-size: 30px; line-height: 1.4; font-weight: 700;
  font-family: "Noto Sans CJK SC", "Source Han Sans SC", "PingFang SC",
               "Microsoft YaHei", sans-serif;
}
.cover .subtitle { margin: 0; color: var(--muted); font-size: 15px; }
.cover .meta { margin: 10px 0 0; color: var(--muted); font-size: 13px; }
.rule { height: 2px; background: var(--ink); margin: 24px 0 8px; }
nav.toc { margin: 26px 0 8px; padding: 16px 22px; background: var(--soft);
          border-left: 3px solid var(--accent); border-radius: 2px; }
nav.toc h2 { margin: 0 0 8px; font-size: 15px; letter-spacing: .08em;
             color: var(--muted); font-weight: 600; }
nav.toc ol { margin: 0; padding-left: 22px; font-size: 14px; }
nav.toc a { color: var(--ink); text-decoration: none; }
nav.toc a:hover { color: var(--accent); }
section.chapter { margin: 34px 0 0; }
section.chapter > h2 {
  margin: 0 0 14px; padding-bottom: 8px; border-bottom: 1px solid var(--line);
  font-size: 21px; line-height: 1.5;
  font-family: "Noto Sans CJK SC", "Source Han Sans SC", "PingFang SC",
               "Microsoft YaHei", sans-serif;
}
h3 { font-size: 17px; margin: 22px 0 8px; }
h4 { font-size: 15px; margin: 18px 0 6px; }
h5, h6 { font-size: 14px; margin: 16px 0 6px; color: var(--muted); }
p { margin: 10px 0; text-align: justify; }
p.caption { text-align: center; font-size: 13px; color: var(--muted);
            margin: 14px 0 6px; font-weight: 600; }
p.note { font-size: 12.5px; color: var(--muted); margin: 6px 0 14px; }
ul, ol { margin: 8px 0 12px; padding-left: 26px; }
li { margin: 4px 0; }
blockquote {
  margin: 14px 0; padding: 10px 16px; color: #374151;
  background: var(--soft); border-left: 3px solid var(--line);
}
table { width: 100%; border-collapse: collapse; margin: 14px 0 18px;
        font-size: 13.5px; font-variant-numeric: tabular-nums; }
th, td { border: 1px solid #333; padding: 6px 9px; text-align: center;
         vertical-align: middle; }
th { background: #f2f3f5; font-weight: 600; }
figure { margin: 18px 0; text-align: center; }
figure img { max-width: 100%; height: auto; }
figcaption { margin-top: 6px; font-size: 13px; color: var(--muted); }
pre { background: var(--soft); border: 1px solid var(--line); border-radius: 4px;
      padding: 12px 14px; overflow-x: auto;
      font: 13px/1.6 ui-monospace, SFMono-Regular, Consolas, monospace; }
code { font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
       font-size: .92em; background: rgba(15, 23, 42, .06);
       padding: 1px 5px; border-radius: 3px; }
pre code { background: none; padding: 0; }
hr { border: 0; border-top: 1px solid var(--line); margin: 24px 0; }
.missing { color: #b42318; font-size: 13px; }
@media print {
  body { background: #fff; }
  .paper { max-width: none; margin: 0; padding: 0; box-shadow: none;
           border-radius: 0; }
  nav.toc { background: none; border-left: 0; padding: 0; }
  section.chapter { break-inside: auto; }
  h2, h3 { break-after: avoid; }
  table, figure { break-inside: avoid; }
}
@page { size: A4; margin: 20mm 18mm; }
"""


def _image_src(report_dir: Path, src: str, embed: bool) -> tuple[str, str]:
    """返回 (src, 错误信息)。图片不存在时给出占位文本。"""
    if re.match(r"^[a-z]+://", src or "", re.I) or src.startswith("data:"):
        return src, ""
    raw = Path(src)
    path = raw if raw.is_absolute() else (report_dir / raw)
    if not path.exists():
        return "", src
    if not embed:
        return src, ""
    if path.suffix.lower() not in CHART_EXTS:
        return src, ""
    if path.stat().st_size > MAX_EMBED_BYTES:
        return src, ""
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    data = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{data}", ""


def html_blocks(report_dir: Path, blocks: list[dict],
                embed: bool) -> str:
    out: list[str] = []
    for block in blocks:
        kind = block["type"]
        if kind == "heading":
            level = min(6, block["level"] + 1)
            out.append(f"<h{level}>{inline_html(block['text'])}</h{level}>")
        elif kind == "paragraph":
            text = block["text"]
            if is_caption(text):
                out.append(f'<p class="caption">{inline_html(text)}</p>')
            elif text.startswith("注："):
                out.append(f'<p class="note">{inline_html(text)}</p>')
            else:
                out.append(f"<p>{inline_html(text)}</p>")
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
            head = "".join(
                f"<th>{inline_html(cell)}</th>" for cell in block["header"]
            )
            body = "".join(
                "<tr>"
                + "".join(f"<td>{inline_html(cell)}</td>" for cell in row)
                + "</tr>"
                for row in block["rows"]
            )
            out.append(
                "<table><thead><tr>"
                f"{head}</tr></thead><tbody>{body}</tbody></table>"
            )
        elif kind == "image":
            src, missing = _image_src(report_dir, block["src"], embed)
            alt = html.escape(block["alt"], quote=False)
            if missing:
                out.append(
                    f'<p class="missing">[图片缺失：{html.escape(missing)}]</p>'
                )
                continue
            caption = f"<figcaption>{alt}</figcaption>" if alt else ""
            out.append(
                f'<figure><img src="{html.escape(src, quote=True)}" '
                f'alt="{alt}">{caption}</figure>'
            )
    return "\n".join(out)


def html_document(report_dir: Path, meta: dict, chapters: list[dict]) -> str:
    blocks_html: list[str] = []
    nav: list[str] = []
    for chapter in chapters:
        anchor = f"ch{chapter['index']}"
        body = html_blocks(report_dir, chapter["blocks"], meta["embed_images"])
        heading = (
            f"<h2>{inline_html(chapter['title'])}</h2>\n"
            if chapter["title"] else ""
        )
        blocks_html.append(
            f'<section class="chapter" id="{anchor}">\n{heading}{body}\n</section>'
        )
        if chapter["title"]:
            nav.append(
                f'<li><a href="#{anchor}">{inline_html(chapter["title"])}'
                "</a></li>"
            )

    cover_meta = " · ".join(
        part for part in (meta["date"], meta["organization"], meta["author"])
        if part
    )
    toc = ""
    if meta["toc"] and nav:
        toc = (
            '<nav class="toc"><h2>目 录</h2><ol>'
            + "".join(nav)
            + "</ol></nav>"
        )
    subtitle = (
        f'<p class="subtitle">{inline_html(meta["subtitle"])}</p>'
        if meta["subtitle"] else ""
    )
    meta_line = (
        f'<p class="meta">{inline_html(cover_meta)}</p>' if cover_meta else ""
    )
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(meta['title'])}</title>
<meta name="generator" content="mcp-data-report">
<style>{CSS}</style>
</head>
<body>
<main class="paper">
<header class="cover">
<h1>{inline_html(meta['title'])}</h1>
{subtitle}
{meta_line}
</header>
<div class="rule"></div>
{toc}
{''.join(blocks_html)}
</main>
</body>
</html>
"""


# ------------------------------------------------------------------ Word
def _docx():
    from docx import Document  # noqa: F401
    return Document


def _set_run_font(run, name: str, size: float, bold: bool = False,
                  color=None, italic: bool = False,
                  ascii_name: str = "Times New Roman") -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt

    run.font.name = name
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.italic = italic
    if color is not None:
        run.font.color.rgb = color
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), name)
    rfonts.set(qn("w:ascii"), ascii_name)
    rfonts.set(qn("w:hAnsi"), ascii_name)


def _docx_field(paragraph, instr: str, placeholder: str = "") -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    run = paragraph.add_run()
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    code = OxmlElement("w:instrText")
    code.set(qn("xml:space"), "preserve")
    code.text = instr
    sep = OxmlElement("w:fldChar")
    sep.set(qn("w:fldCharType"), "separate")
    run._r.append(begin)
    run._r.append(code)
    run._r.append(sep)
    if placeholder:
        text = OxmlElement("w:t")
        text.text = placeholder
        run._r.append(text)
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run._r.append(end)


def _docx_shade(cell, fill: str) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    tc_pr.append(shd)


def _docx_rule(doc, color: str = "1F2328", size: int = 8) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    paragraph = doc.add_paragraph()
    ppr = paragraph._p.get_or_add_pPr()
    borders = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), str(size))
    bottom.set(qn("w:space"), "1")
    bottom.set(qn("w:color"), color)
    borders.append(bottom)
    ppr.append(borders)


def _docx_prepare(doc) -> None:
    from docx.enum.style import WD_STYLE_TYPE
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt

    normal = doc.styles["Normal"]
    normal.font.name = "宋体"
    normal.font.size = Pt(12)
    rpr = normal.element.get_or_add_rPr()
    fonts = rpr.find(qn("w:rFonts"))
    if fonts is None:
        fonts = OxmlElement("w:rFonts")
        rpr.append(fonts)
    fonts.set(qn("w:eastAsia"), "宋体")
    fonts.set(qn("w:ascii"), "Times New Roman")
    fonts.set(qn("w:hAnsi"), "Times New Roman")

    for level, size, font in ((1, 16, "黑体"), (2, 14, "黑体"),
                              (3, 12.5, "宋体"), (4, 12, "宋体")):
        name = f"Heading {level}"
        style = doc.styles[name] if name in [s.name for s in doc.styles] else (
            doc.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
        )
        style.font.name = font
        style.font.size = Pt(size)
        style.font.bold = True
        style.font.italic = False
        from docx.shared import RGBColor
        style.font.color.rgb = RGBColor(0x1A, 0x1A, 0x1A)
        style_rpr = style.element.get_or_add_rPr()
        style_rpr_fonts = style_rpr.find(qn("w:rFonts"))
        if style_rpr_fonts is None:
            style_rpr_fonts = OxmlElement("w:rFonts")
            style_rpr.append(style_rpr_fonts)
        style_rpr_fonts.set(qn("w:eastAsia"), font)
        style_rpr_fonts.set(qn("w:ascii"), "Times New Roman")
        style_rpr_fonts.set(qn("w:hAnsi"), "Times New Roman")
        style_rpr_fonts.set(qn("w:cs"), "Times New Roman")


def _docx_page_numbers(section) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt

    paragraph = section.footer.paragraphs[0]
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = paragraph.add_run("第 ")
    _set_run_font(run, "宋体", 9)
    _docx_field(paragraph, "PAGE", "1")
    run = paragraph.add_run(" 页 / 共 ")
    _set_run_font(run, "宋体", 9)
    _docx_field(paragraph, "NUMPAGES", "1")
    run = paragraph.add_run(" 页")
    _set_run_font(run, "宋体", 9)
    for run in paragraph.runs:
        run.font.size = Pt(9)
        run.font.color.rgb = _docx_gray()


def _docx_gray():
    from docx.shared import RGBColor
    return RGBColor(0x66, 0x66, 0x66)


def _docx_add_toc(doc) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    heading = doc.add_paragraph()
    heading.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = heading.add_run("目　录")
    _set_run_font(run, "黑体", 15, bold=True)

    paragraph = doc.add_paragraph()
    _docx_field(
        paragraph,
        r'TOC \o "1-3" \h \z \u',
        "目录占位：在 Word 中右键选「更新域」即可生成页码",
    )
    for run in paragraph.runs:
        _set_run_font(run, "宋体", 10.5)

    settings = doc.settings.element
    for existing in settings.findall(qn("w:updateFields")):
        settings.remove(existing)
    update = OxmlElement("w:updateFields")
    update.set(qn("w:val"), "true")
    settings.append(update)


def _docx_image(doc, report_dir: Path, src: str, alt: str) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Cm
    from docx.text.run import Run

    path = Path(src)
    path = path if path.is_absolute() else (report_dir / path)
    paragraph = doc.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    if not path.exists():
        run = paragraph.add_run(f"[图片缺失：{src}]")
        _set_run_font(run, "宋体", 10.5, color=_docx_red())
        return
    try:
        from docx.image.image import Image as DocxImage
        native = DocxImage.from_file(str(path)).width.cm
        width = max(6.0, min(15.5, native))
        shape = paragraph.add_run().add_picture(str(path), width=Cm(width))
        if alt:
            shape._inline.docPr.set("descr", alt)
    except Exception:  # noqa: BLE001
        run = paragraph.add_run(f"[图片无法读取：{src}]")
        _set_run_font(run, "宋体", 10.5, color=_docx_red())
        return
    if alt:
        caption = doc.add_paragraph()
        caption.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = caption.add_run(alt)
        _set_run_font(run, "宋体", 9.5, color=_docx_gray())


def _docx_red():
    from docx.shared import RGBColor
    return RGBColor(0xB4, 0x23, 0x18)


def _docx_table(doc, header: list[str], rows: list[list[str]]) -> None:
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt

    cols = max(1, len(header))
    table = doc.add_table(rows=1, cols=cols)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    size = 9 if cols >= 7 else 10.5
    for index, text in enumerate(header):
        cell = table.rows[0].cells[index]
        cell.text = ""
        _docx_shade(cell, "F2F3F5")
        paragraph = cell.paragraphs[0]
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        paragraph.paragraph_format.space_before = Pt(0)
        paragraph.paragraph_format.space_after = Pt(0)
        for chunk, _ in inline_runs(text):
            run = paragraph.add_run(chunk)
            _set_run_font(run, "宋体", size, bold=True)
    for row in rows:
        cells = table.add_row().cells
        for index in range(cols):
            text = row[index] if index < len(row) else ""
            cells[index].text = ""
            paragraph = cells[index].paragraphs[0]
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            paragraph.paragraph_format.space_before = Pt(0)
            paragraph.paragraph_format.space_after = Pt(0)
            for chunk, bold in inline_runs(text):
                run = paragraph.add_run(chunk)
                _set_run_font(run, "宋体", size, bold=bold)
    spacer = doc.add_paragraph()
    spacer.paragraph_format.space_after = Pt(2)


def _docx_paragraph(doc, text: str, *, indent: bool = True,
                    size: float = 12, align=None,
                    color=None, space_after: float = 6,
                    bold: bool = False) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt

    paragraph = doc.add_paragraph()
    paragraph.alignment = align or WD_ALIGN_PARAGRAPH.JUSTIFY
    fmt = paragraph.paragraph_format
    fmt.line_spacing = 1.5
    fmt.space_after = Pt(space_after)
    if indent:
        fmt.first_line_indent = Pt(size * 2)
    for chunk, is_bold in inline_runs(text):
        run = paragraph.add_run(chunk)
        _set_run_font(run, "宋体", size, bold=bold or is_bold, color=color)


def _docx_code(doc, text: str) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt

    paragraph = doc.add_paragraph()
    paragraph.paragraph_format.space_before = Pt(4)
    paragraph.paragraph_format.space_after = Pt(8)
    paragraph.paragraph_format.left_indent = Pt(8)
    ppr = paragraph._p.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), "F6F8FA")
    ppr.append(shd)
    lines = text.split("\n")
    for index, line in enumerate(lines):
        run = paragraph.add_run(line)
        _set_run_font(run, "等线", 9, ascii_name="Consolas")
        if index < len(lines) - 1:
            run.add_break()


def _docx_build(report_dir: Path, meta: dict, chapters: list[dict],
                out_path: Path) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Cm, Pt

    Document = _docx()
    doc = Document()
    _docx_prepare(doc)
    section = doc.sections[0]
    section.top_margin = Cm(2.5)
    section.bottom_margin = Cm(2.3)
    section.left_margin = Cm(2.6)
    section.right_margin = Cm(2.6)
    _docx_page_numbers(section)

    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title.paragraph_format.space_before = Pt(18)
    title.paragraph_format.space_after = Pt(4)
    run = title.add_run(meta["title"])
    _set_run_font(run, "黑体", 24, bold=True)

    if meta["subtitle"]:
        paragraph = doc.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        paragraph.paragraph_format.space_after = Pt(2)
        run = paragraph.add_run(meta["subtitle"])
        _set_run_font(run, "宋体", 12, color=_docx_gray())

    stamp = " · ".join(
        part for part in (meta["date"], meta["organization"], meta["author"])
        if part
    )
    if stamp:
        paragraph = doc.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        paragraph.paragraph_format.space_after = Pt(2)
        run = paragraph.add_run(stamp)
        _set_run_font(run, "宋体", 10.5, color=_docx_gray())

    _docx_rule(doc)

    if meta["toc"]:
        spacer = doc.add_paragraph()
        spacer.paragraph_format.space_after = Pt(4)
        _docx_add_toc(doc)
        doc.add_page_break()
    else:
        spacer = doc.add_paragraph()
        spacer.paragraph_format.space_after = Pt(4)

    for chapter in chapters:
        if chapter["title"]:
            heading = doc.add_paragraph(style="Heading 1")
            heading.paragraph_format.space_before = Pt(16)
            heading.paragraph_format.space_after = Pt(8)
            heading.paragraph_format.keep_with_next = True
            run = heading.add_run(chapter["title"])
            _set_run_font(run, "黑体", 16, bold=True)

        for block in chapter["blocks"]:
            kind = block["type"]
            if kind == "heading":
                level = min(4, max(2, block["level"]))
                sub = doc.add_paragraph(style=f"Heading {level}")
                sub.paragraph_format.space_before = Pt(12 if level == 2 else 8)
                sub.paragraph_format.space_after = Pt(4)
                sub.paragraph_format.keep_with_next = True
                run = sub.add_run(block["text"])
                _set_run_font(
                    run, "黑体" if level <= 3 else "宋体",
                    14 if level == 2 else (12.5 if level == 3 else 12),
                    bold=True,
                )
            elif kind == "paragraph":
                text = block["text"].strip()
                if is_caption(text):
                    _docx_paragraph(
                        doc, text, indent=False, size=10.5, bold=True,
                        align=WD_ALIGN_PARAGRAPH.CENTER,
                        color=_docx_gray(), space_after=4,
                    )
                elif text.startswith("注："):
                    _docx_paragraph(
                        doc, text, indent=False, size=9.5,
                        color=_docx_gray(), space_after=8,
                    )
                else:
                    _docx_paragraph(doc, text)
            elif kind in ("bullets", "numbers"):
                for number, item in enumerate(block["items"], start=1):
                    prefix = "• " if kind == "bullets" else f"{number}. "
                    paragraph = doc.add_paragraph()
                    fmt = paragraph.paragraph_format
                    fmt.left_indent = Cm(0.9)
                    fmt.first_line_indent = Cm(-0.5)
                    fmt.line_spacing = 1.5
                    fmt.space_after = Pt(2)
                    run = paragraph.add_run(prefix)
                    _set_run_font(run, "宋体", 12)
                    for chunk, bold in inline_runs(item):
                        run = paragraph.add_run(chunk)
                        _set_run_font(run, "宋体", 12, bold=bold)
            elif kind == "quote":
                _docx_paragraph(
                    doc, block["text"], indent=False, size=10.5,
                    color=_docx_gray(), space_after=6,
                )
            elif kind == "code":
                _docx_code(doc, block["text"])
            elif kind == "hr":
                _docx_rule(doc, color="D0D7DE", size=6)
            elif kind == "table":
                _docx_table(doc, block["header"], block["rows"])
            elif kind == "image":
                _docx_image(doc, report_dir, block["src"], block["alt"])

    doc.core_properties.title = meta["title"]
    doc.core_properties.author = meta["author"] or "mcp-data-report"
    doc.core_properties.comments = "由 mcp-data-report 技能导出"
    doc.save(str(out_path))


# ------------------------------------------------------------------ PDF
def _pdf_fonts():
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont

    name = "STSong-Light"
    if name not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(UnicodeCIDFont(name))
    return name


def _pdf_build(report_dir: Path, meta: dict, chapters: list[dict],
               out_path: Path) -> None:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.lib.utils import ImageReader
    from reportlab.platypus import (
        BaseDocTemplate,
        CondPageBreak,
        Frame,
        HRFlowable,
        Image,
        PageBreak,
        PageTemplate,
        Preformatted,
        Spacer,
        Table,
        TableStyle,
        Paragraph,
    )
    from reportlab.platypus.tableofcontents import TableOfContents
    from xml.sax.saxutils import escape

    font = _pdf_fonts()
    latin = "Times-Roman"
    page_w, page_h = A4
    margin_x = 2.0 * cm
    content_w = page_w - 2 * margin_x
    gray = colors.HexColor("#666666")
    ink = colors.HexColor("#1A1A1A")
    line = colors.HexColor("#333333")
    soft = colors.HexColor("#F2F3F5")
    ascii_run = re.compile(r"([\x00-\x7f]+)")

    def rich(text: str) -> str:
        parts: list[str] = []
        for chunk in ascii_run.split(plain(str(text or ""))):
            if not chunk:
                continue
            escaped = escape(chunk)
            if chunk[0].isascii():
                parts.append(f'<font name="{latin}">{escaped}</font>')
            else:
                parts.append(escaped)
        return "".join(parts)

    def style(name: str, size: float, leading: float, align=TA_JUSTIFY,
              color=ink, indent: float = 0, space_after: float = 6,
              left: float = 0):
        return ParagraphStyle(
            name=name, fontName=font, fontSize=size, leading=leading,
            alignment=align, textColor=color, firstLineIndent=indent,
            leftIndent=left, spaceAfter=space_after, wordWrap="CJK",
        )

    title_style = style("r-title", 22, 32, TA_CENTER, ink, space_after=8)
    subtitle_style = style("r-sub", 11.5, 20, TA_CENTER, gray,
                           space_after=4)
    meta_style = style("r-meta", 9.5, 16, TA_CENTER, gray, space_after=10)
    chapter_style = style("r-chapter", 15, 26, TA_LEFT, ink,
                          space_after=8)
    sub_style = style("r-sub2", 13, 22, TA_LEFT, ink, space_after=6)
    sub2_style = style("r-sub3", 11.5, 20, TA_LEFT, ink, space_after=4)
    body_style = style("r-body", 10.5, 19.5, TA_JUSTIFY, ink,
                       indent=21, space_after=5)
    caption_style = style("r-cap", 9.5, 16, TA_CENTER, gray,
                          space_after=6)
    note_style = style("r-note", 9, 15, TA_LEFT, gray, space_after=6)
    list_style = style("r-list", 10.5, 18, TA_JUSTIFY, ink,
                       space_after=2, left=14)
    code_style = style("r-code", 8.5, 12.5, TA_LEFT, ink, space_after=8,
                       left=8)
    toc_head = style("r-toc-head", 15, 26, TA_LEFT, ink, space_after=10)

    def cell_style(size: float):
        return ParagraphStyle(
            name=f"r-cell-{size}", fontName=font, fontSize=size,
            leading=size + 2.5, alignment=TA_CENTER, textColor=ink,
            wordWrap="CJK",
        )

    def table_flow(header: list[str], rows: list[list[str]]):
        cols = max(1, len(header))
        size = 7 if cols >= 10 else (7.5 if cols >= 8 else (
            9 if cols <= 4 else 8))
        widths = [content_w / cols] * cols
        data = [[Paragraph(rich(cell), cell_style(size)) for cell in header]]
        for row in rows:
            data.append([
                Paragraph(rich(row[i] if i < len(row) else ""),
                          cell_style(size))
                for i in range(cols)
            ])
        table = Table(data, colWidths=widths, repeatRows=1, hAlign="CENTER")
        table.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 0.5, line),
            ("BACKGROUND", (0, 0), (-1, 0), soft),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ALIGN", (0, 0), (-1, -1), "CENTER"),
            ("LEFTPADDING", (0, 0), (-1, -1), 3),
            ("RIGHTPADDING", (0, 0), (-1, -1), 3),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]))
        return table

    def image_flow(src: str):
        path = Path(src)
        path = path if path.is_absolute() else (report_dir / path)
        if not path.exists():
            return Paragraph(
                f'<font color="#B42318">[图片缺失：{escape(src)}]</font>',
                note_style,
            )
        try:
            width, height = ImageReader(str(path)).getSize()
        except Exception:  # noqa: BLE001
            return Paragraph(
                f'<font color="#B42318">[图片无法读取：{escape(src)}]</font>',
                note_style,
            )
        draw_w = min(15.5 * cm, content_w)
        draw_h = draw_w * height / max(width, 1)
        max_h = 20 * cm
        if draw_h > max_h:
            draw_w *= max_h / draw_h
            draw_h = max_h
        flow = Image(str(path), width=draw_w, height=draw_h)
        flow.hAlign = "CENTER"
        return flow

    def code_flow(text: str):
        lines: list[str] = []
        for raw in text.split("\n"):
            wrapped = textwrap.wrap(raw, width=86) or [""]
            lines.extend(wrapped)
        return Preformatted("\n".join(lines), code_style)

    def tag(flow, level: int, text: str):
        flow._toc_entry = (level, plain(text), level)
        return flow

    story: list = []
    story.append(Paragraph(rich(meta["title"]), title_style))
    if meta["subtitle"]:
        story.append(Paragraph(rich(meta["subtitle"]), subtitle_style))
    stamp = " · ".join(
        part for part in (meta["date"], meta["organization"], meta["author"])
        if part
    )
    if stamp:
        story.append(Paragraph(rich(stamp), meta_style))
    story.append(HRFlowable(width="100%", thickness=1.2, color=ink,
                            spaceBefore=2, spaceAfter=10))

    toc = None
    if meta["toc"] and len([c for c in chapters if c["title"]]) > 1:
        story.append(Paragraph("目　录", toc_head))
        toc = TableOfContents()
        toc.dotsMinLevel = 0
        toc.levelStyles = [
            style("r-toc0", 11, 22, TA_LEFT, ink, space_after=2),
            style("r-toc1", 10, 19, TA_LEFT, ink, space_after=1, left=16),
            style("r-toc2", 9.5, 17, TA_LEFT, gray, space_after=1, left=32),
        ]
        story.append(toc)
        story.append(PageBreak())

    for chapter in chapters:
        # 标题与后文若被分页切开很难看：剩余高度不足时先换页
        story.append(CondPageBreak(5 * cm))
        if chapter["title"]:
            story.append(tag(Paragraph(rich(chapter["title"]), chapter_style),
                             0, chapter["title"]))
        for block in chapter["blocks"]:
            kind = block["type"]
            if kind == "heading":
                level = block["level"]
                story.append(CondPageBreak(4 * cm))
                if level <= 2:
                    story.append(tag(
                        Paragraph(rich(block["text"]), sub_style),
                        1, block["text"],
                    ))
                else:
                    story.append(tag(
                        Paragraph(rich(block["text"]), sub2_style),
                        2, block["text"],
                    ))
            elif kind == "paragraph":
                text = block["text"].strip()
                if is_caption(text):
                    story.append(Paragraph(rich(text), caption_style))
                elif text.startswith("注："):
                    story.append(Paragraph(rich(text), note_style))
                else:
                    story.append(Paragraph(rich(text), body_style))
            elif kind in ("bullets", "numbers"):
                for number, item in enumerate(block["items"], start=1):
                    prefix = "• " if kind == "bullets" else f"{number}. "
                    story.append(Paragraph(rich(prefix + item), list_style))
            elif kind == "quote":
                story.append(Paragraph(rich(block["text"]), note_style))
            elif kind == "code":
                story.append(code_flow(block["text"]))
            elif kind == "hr":
                story.append(HRFlowable(width="100%", thickness=0.6,
                                       color=colors.HexColor("#D0D7DE"),
                                       spaceBefore=4, spaceAfter=8))
            elif kind == "table":
                story.append(table_flow(block["header"], block["rows"]))
                story.append(Spacer(1, 8))
            elif kind == "image":
                story.append(image_flow(block["src"]))
                if block["alt"]:
                    story.append(Paragraph(rich(block["alt"]),
                                           caption_style))

    class ReportDoc(BaseDocTemplate):
        def __init__(self, target: str):
            super().__init__(
                target, pagesize=A4, leftMargin=margin_x,
                rightMargin=margin_x, topMargin=2.2 * cm,
                bottomMargin=2.0 * cm, title=meta["title"],
                author=meta["author"] or "mcp-data-report",
            )
            frame = Frame(
                self.leftMargin, self.bottomMargin, self.width, self.height,
                id="body", leftPadding=0, rightPadding=0,
                topPadding=0, bottomPadding=0,
            )
            self.addPageTemplates([
                PageTemplate(id="main", frames=[frame], onPage=self._decorate)
            ])

        def _decorate(self, canvas, doc):
            canvas.saveState()
            canvas.setFont(font, 8.5)
            canvas.setFillColor(gray)
            if doc.page > 1:
                canvas.drawRightString(
                    page_w - margin_x, page_h - 1.4 * cm,
                    plain(meta["title"])[:40],
                )
            canvas.drawCentredString(page_w / 2, 1.3 * cm,
                                     f"第 {doc.page} 页")
            canvas.restoreState()

        def afterFlowable(self, flowable):
            entry = getattr(flowable, "_toc_entry", None)
            if entry and toc is not None:
                self.notify("TOCEntry", (entry[0], plain(entry[1]),
                                         self.page))

    doc = ReportDoc(str(out_path))
    if toc is not None:
        doc.multiBuild(story)
    else:
        doc.build(story)


# ------------------------------------------------------------------ 汇总
def _verify_docx(path: Path) -> str:
    try:
        Document = _docx()
        doc = Document(str(path))
        return (f"{len(doc.paragraphs)} 段 / {len(doc.tables)} 表 / "
                f"{len(doc.inline_shapes)} 图")
    except Exception as exc:  # noqa: BLE001
        return f"[校验失败] {type(exc).__name__}: {exc}"


def _verify_pdf(path: Path) -> str:
    try:
        head = path.read_bytes()[:5]
        return "PDF 头正常" if head.startswith(b"%PDF") else "[校验失败] 非 PDF"
    except OSError as exc:
        return f"[校验失败] {exc}"


def _rel(path: Path, root: Path) -> str:
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


def _write_platform_files(report_dir: Path, meta: dict, chapters: list[dict],
                          formats: list[str], started: datetime) -> list[str]:
    """补报表平台识别所需的 preview.html / spec.json / status.json。

    平台按 spec.json 判定报告存在、预览固定读 preview.html；自由报告默认只产出
    report.*，缺这三个文件时前端会打不开，这里按导出结果补齐。
    """
    written: list[str] = []

    html_path = report_dir / "report.html"
    preview = report_dir / "preview.html"
    if not preview.exists():
        try:
            content = (
                html_path.read_text(encoding="utf-8")
                if html_path.exists()
                else html_document(report_dir, meta, chapters)
            )
            preview.write_text(content, encoding="utf-8")
            written.append("preview.html")
        except OSError:
            pass

    spec_path = report_dir / "spec.json"
    if not spec_path.exists():
        raw_meta = load_json(report_dir / "meta.json")
        spec = {
            "id": report_dir.name,
            "report_type": "custom",
            "title": meta.get("title", ""),
            "object_type": "custom",
            "city": str(raw_meta.get("city") or ""),
            "date": meta.get("date", "") or str(raw_meta.get("date") or ""),
            "framework_text": "",
            "outline": [
                {"title": chapter.get("title", ""), "instruction": "", "index": i + 1}
                for i, chapter in enumerate(chapters)
            ],
            "format_requirements": "",
            "word_limit": None,
            "export_format": "pdf" if "pdf" in formats else "word",
            "created_at": started.strftime("%Y-%m-%d %H:%M:%S"),
            "generator": "mcp-data-report",
        }
        spec_path.write_text(
            json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        written.append("spec.json")

    status_path = report_dir / "status.json"
    if not status_path.exists():
        finished = datetime.now()
        status = {
            "id": report_dir.name,
            "status": "succeeded",
            "stage": "已完成",
            "message": "报告生成成功",
            "error": "",
            "created_at": started.strftime("%Y-%m-%d %H:%M:%S"),
            "started_at": started.strftime("%Y-%m-%d %H:%M:%S"),
            "finished_at": finished.strftime("%Y-%m-%d %H:%M:%S"),
            "duration_s": round((finished - started).total_seconds(), 1),
        }
        status_path.write_text(
            json.dumps(status, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        written.append("status.json")
    return written


def _missing_images(report_dir: Path, chapters: list[dict]) -> list[str]:
    """章节里引用了但不存在的图片（外部 URL 不算）。"""
    missing: list[str] = []
    for chapter in chapters:
        for src in re.findall(
            r"!\[[^\]]*\]\(([^)]+)\)", chapter.get("markdown") or ""
        ):
            src = src.strip()
            if src.startswith(("http://", "https://", "data:", "//")):
                continue
            path = Path(src)
            path = path if path.is_absolute() else report_dir / path
            if not path.exists():
                missing.append(f"{src}（{chapter.get('file') or chapter.get('title')}）")
    return missing


def main() -> int:
    parser = argparse.ArgumentParser(
        description="把 chapters/*.md 导出为 md/html/docx/pdf 报告"
    )
    parser.add_argument("--report-dir", default=".",
                        help="报告目录（含 chapters/、meta.json），默认当前目录")
    parser.add_argument("--formats", default="all",
                        help="导出格式，逗号分隔：md,html,docx,pdf；默认全部")
    parser.add_argument("--source", choices=["auto", "chapters", "single"],
                        default="auto", help="章节来源，默认自动判断")
    parser.add_argument("--strict", action="store_true",
                        help="章节引用了不存在的图片时直接失败，不生成缺图文档")
    parser.add_argument("--title", default="")
    parser.add_argument("--subtitle", default="")
    parser.add_argument("--author", default="")
    parser.add_argument("--date", default="")
    parser.add_argument("--toc", dest="toc", action="store_true",
                        default=None, help="强制生成目录")
    parser.add_argument("--no-toc", dest="toc", action="store_false",
                        help="不生成目录")
    parser.add_argument("--embed-images", dest="embed_images",
                        action="store_true", default=None,
                        help="HTML 内嵌图片（默认内嵌）")
    parser.add_argument("--no-embed-images", dest="embed_images",
                        action="store_false",
                        help="HTML 用相对路径引用图片")
    args = parser.parse_args()
    started = datetime.now()

    report_dir = Path(args.report_dir).resolve()
    if not report_dir.exists():
        raise SystemExit(f"报告目录不存在：{report_dir}")

    chapters, source = load_chapters(report_dir, args.source)
    meta = build_meta(report_dir, args, chapters)
    formats = parse_formats(args.formats, meta.get("formats") or [])

    print(f"目录   : {report_dir}")
    print(f"来源   : {source}（{len(chapters)} 章）")
    print(f"标题   : {meta['title']}")
    print(f"格式   : {', '.join(formats)}")

    missing = _missing_images(report_dir, chapters)
    if missing:
        for item in missing:
            print(f"[缺失] 图片引用不存在：{item}")
        if args.strict:
            print("[strict] 有图片缺失，已停止导出；补齐 charts/ 后重跑")
            return 1

    produced: list[str] = []

    if "md" in formats:
        target = report_dir / "report.md"
        if (report_dir / "report.md").exists() and source == "report.md":
            print("[md] 来源就是 report.md，跳过合并覆盖")
        else:
            target.write_text(markdown_document(meta, chapters),
                              encoding="utf-8")
            produced.append("md")

    if "html" in formats:
        target = report_dir / "report.html"
        target.write_text(html_document(report_dir, meta, chapters),
                          encoding="utf-8")
        produced.append("html")

    if "docx" in formats:
        target = report_dir / "report.docx"
        _docx_build(report_dir, meta, chapters, target)
        produced.append("docx")

    if "pdf" in formats:
        target = report_dir / "report.pdf"
        _pdf_build(report_dir, meta, chapters, target)
        produced.append("pdf")

    payload = {
        "id": report_dir.name,
        "title": meta["title"],
        "subtitle": meta["subtitle"],
        "date": meta["date"],
        "author": meta["author"],
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source": source,
        "formats": produced,
        "words": sum(chapter["words"] for chapter in chapters),
        "chapters": [
            {
                "index": chapter["index"],
                "title": chapter["title"],
                "file": chapter["file"],
                "markdown": chapter["markdown"],
                "html": html_blocks(report_dir, chapter["blocks"], False),
                "words": chapter["words"],
            }
            for chapter in chapters
        ],
        "charts": [
            _rel(path, report_dir)
            for path in sorted((report_dir / "charts").glob("*"))
            if path.suffix.lower() in CHART_EXTS
        ],
    }
    (report_dir / "report.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    platform_files = _write_platform_files(
        report_dir, meta, chapters, formats, started
    )

    print()
    for name in produced:
        path = report_dir / f"report.{name}"
        size = path.stat().st_size / 1024
        extra = ""
        if name == "docx":
            extra = "  " + _verify_docx(path)
        elif name == "pdf":
            extra = "  " + _verify_pdf(path)
        print(f"[{name:4}] {path.name:12} {size:8.1f} KB{extra}")
    print(f"[json] report.json    {len(chapters)} 章 / "
          f"{payload['words']} 字")
    if platform_files:
        print(f"[平台] {' / '.join(platform_files)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
