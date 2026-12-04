# -*- coding: utf-8 -*-
"""文本处理：中文行识别、报告意图判断、模型回复清洗。"""
from __future__ import annotations

import re

_REPORT_ASK = re.compile(
    r"(生成|出|做|写|来|制作)\s*(一[份个篇])?\s*[^\n。；]{0,24}(日报|周报|报告)"
)

_REPORT_LINK_LINE = re.compile(r"报告链接[^\n]*[:：]\s*(?=\n|$)", re.M)


def is_chinese_line(line: str) -> bool:
    cjk = len(re.findall(r"[\u4e00-\u9fff]", line))
    return cjk >= 2 and cjk / max(len(line), 1) >= 0.2


def looks_like_report_request(message: str, kind: str = "") -> bool:
    """判断这条用户消息是不是在要一份报告（前端 kind=report 或正文命中）。"""
    if kind == "report":
        return True
    return bool(_REPORT_ASK.search(message))


def clean_reply(text: str) -> str:
    """去掉模型回复开头的英文思考行，保留中文摘要。"""
    lines = text.splitlines()
    start = next(
        (i for i, line in enumerate(lines) if is_chinese_line(line)),
        0,
    )
    return "\n".join(lines[start:]).strip()


def attach_report_link(text: str, report_id: str) -> str:
    """手工出稿的会话：补一条能点的报告路径，去掉模型自己编的空链接行。"""
    path = f"output/reports/{report_id}"
    if report_id in text:
        return text
    cleaned = _REPORT_LINK_LINE.sub("", text).rstrip()
    return f"{cleaned}\n\n报告文件：{path}"
