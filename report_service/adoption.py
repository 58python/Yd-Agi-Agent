# -*- coding: utf-8 -*-
"""报告归属登记：模型绕过平台工具直接出稿时，把成品目录挂靠到当前会话。"""
from __future__ import annotations

import logging
import re
import shutil
from datetime import datetime
from pathlib import Path

from report_service.config import REPORT_ROOT
from report_service.markdown import fallback_preview
from report_service.runner import write_status
from report_service.storage import (
    new_id,
    read_json,
    read_link,
    write_json,
    write_link,
)

_REPORT_PATH_RE = re.compile(
    r"reports[/\\]([0-9]{8}-[0-9]{6}-[0-9a-z]{4})", re.IGNORECASE
)


def register_report_copy(source: Path, session_id: str) -> str:
    """把一份已成型的报告目录复制成正式报告，并写 spec / session / status。"""
    report_id = new_id()
    target = REPORT_ROOT / report_id
    shutil.copytree(source, target, ignore=shutil.ignore_patterns("mcp_raw"))
    spec = read_json(source / "spec.json")
    result = read_json(source / "report.json")
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    created = str(result.get("generated_at") or now)
    spec["id"] = report_id
    spec["report_type"] = spec.get("report_type") or (
        "weekly" if spec.get("start_date") else "daily"
    )
    spec["created_at"] = spec.get("created_at") or created
    spec["adopted_from_session"] = session_id
    write_json(target / "spec.json", spec)
    write_json(target / "session.json", {"session_id": session_id})
    write_status(
        target,
        id=report_id,
        status="succeeded",
        stage="已完成",
        message="报告已在会话目录生成，已登记",
        error="",
        created_at=spec["created_at"],
        started_at=created,
        finished_at=created,
        duration_s=None,
    )
    return report_id


def adopt_chat_report(target_session_dir: Path, session_id: str) -> str:
    """兜底：模型绕过报告工具、直接在会话目录出稿时，把成品登记为正式报告。"""
    linked = read_link(target_session_dir)
    if linked:
        return linked["report_id"]
    spec_path = target_session_dir / "spec.json"
    if not (spec_path.exists() and (target_session_dir / "report.docx").exists()):
        return ""
    report_id = register_report_copy(target_session_dir, session_id)
    write_link(target_session_dir, report_id)
    return report_id


def adopt_manual_report(target_session_dir: Path, session_id: str) -> str:
    """兜底：模型用 shell 在 output/reports 下手工出稿时，登记为本会话的报告。

    只认本会话开始之后新出、且还没被其它会话登记的成品目录（report.docx / pdf /
    html / md 任一），直接写 session.json 标记归属，不复制目录。

    技能本身只产出报告文件，不认识本平台的 spec/status/preview 约定，
    这几个由 ``ensure_platform_files`` 在登记时补齐——平台适配留在平台侧。
    """
    linked = read_link(target_session_dir)
    if linked:
        return linked["report_id"]
    try:
        started = target_session_dir.stat().st_ctime
    except OSError:
        return ""
    candidates: list[tuple[float, Path]] = []
    if REPORT_ROOT.is_dir():
        for path in REPORT_ROOT.iterdir():
            if not path.is_dir():
                continue
            owner = read_json(path / "session.json")
            if owner.get("session_id"):
                continue
            deliverable = None
            for name in ("report.docx", "report.pdf", "report.html", "report.md"):
                item = path / name
                if item.exists():
                    deliverable = item
                    break
            if deliverable is None:
                continue
            try:
                changed = deliverable.stat().st_mtime
            except OSError:
                continue
            if changed + 120 < started:
                continue
            candidates.append((changed, path))
    if not candidates:
        return ""
    _changed, source = max(candidates)
    ensure_platform_files(source)
    write_json(source / "session.json", {"session_id": session_id})
    write_link(target_session_dir, source.name)
    logging.getLogger("report").warning(
        "会话 %s 手工出稿的目录 %s 已登记", session_id, source.name
    )
    return source.name


def adopt_referenced_report(
    target_session_dir: Path, session_id: str, text: str
) -> str:
    """回复里点名了某份已有报告时，把它登记为本会话的报告。

    用户说「改一下那份报告的样式」时，模型常常只在原目录里读写、不新建报告，
    这时按回复中出现的报告路径挂靠，避免误报「报告没有真正启动」。
    """
    linked = read_link(target_session_dir)
    if linked:
        return linked["report_id"]
    for report_id in _REPORT_PATH_RE.findall(text or ""):
        path = REPORT_ROOT / report_id
        if not path.is_dir():
            continue
        if not (
            (path / "report.docx").exists() or (path / "report.pdf").exists()
        ):
            continue
        ensure_platform_files(path)
        write_json(path / "session.json", {"session_id": session_id})
        write_link(target_session_dir, report_id)
        logging.getLogger("report").warning(
            "会话 %s 关联到回复中提到的报告 %s", session_id, report_id
        )
        return report_id
    return ""


def ensure_platform_files(report_dir: Path) -> None:
    """平台侧适配：给通用报告目录补齐本站点需要的 spec/status/preview。

    技能（mcp-data-report）只负责产出报告本身：chapters/、charts/、
    report.html / report.docx / report.pdf。spec.json / status.json /
    preview.html 是报表平台的约定，属于宿主系统，由平台自己补，
    这样技能可以原样搬到其他智能体框架，不用改文档。
    """
    spec_path = report_dir / "spec.json"
    if not spec_path.exists():
        meta = read_json(report_dir / "meta.json")
        outline: list[dict] = []
        chapters = sorted((report_dir / "chapters").glob("*.md"))
        for index, chapter in enumerate(chapters, start=1):
            title = ""
            try:
                for line in chapter.read_text(encoding="utf-8").splitlines():
                    if line.startswith("# "):
                        title = line[2:].strip()
                        break
            except OSError:
                title = ""
            outline.append({"title": title or chapter.stem, "index": index})
        now = datetime.now()
        write_json(spec_path, {
            "id": report_dir.name,
            "report_type": "custom",
            "title": str(meta.get("title") or report_dir.name),
            "object_type": "custom",
            "city": str(meta.get("city") or ""),
            "date": str(meta.get("date") or now.strftime("%Y-%m-%d")),
            "framework_text": "",
            "outline": outline,
            "format_requirements": "",
            "word_limit": None,
            "export_format": (
                "pdf" if (report_dir / "report.pdf").exists() else "docx"
            ),
            "created_at": now.strftime("%Y-%m-%d %H:%M:%S"),
            "generator": "report_service",
        })

    status_path = report_dir / "status.json"
    if not status_path.exists():
        now_text = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        write_json(status_path, {
            "id": report_dir.name,
            "status": "succeeded",
            "stage": "已完成",
            "message": "报告生成成功",
            "error": "",
            "created_at": now_text,
            "finished_at": now_text,
        })

    html = report_dir / "report.html"
    if not html.exists():
        # 技能没导出 HTML 时（被打断、只写了 md），平台补一份渲染好的成品，
        # 保证预览和下载都不是 Markdown 源码。
        try:
            html.write_text(fallback_preview(report_dir), encoding="utf-8")
        except OSError:
            pass

    preview = report_dir / "preview.html"
    if not preview.exists():
        copied = False
        if html.exists():
            try:
                preview.write_text(
                    html.read_text(encoding="utf-8"), encoding="utf-8"
                )
                copied = True
            except OSError:
                copied = False
        if not copied:
            preview.write_text(fallback_preview(report_dir), encoding="utf-8")
