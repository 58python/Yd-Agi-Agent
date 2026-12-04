# -*- coding: utf-8 -*-
"""把一个 ReportSpec 交给 AgentScope 智能体，按 skill 自主生成报告。"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import time
import traceback
from contextvars import ContextVar
from datetime import datetime
from pathlib import Path

from report_service.config import PROJECT_ROOT, REPORT_ROOT

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from agentscope.agent import Agent  # noqa: E402
from agentscope.message import Msg, TextBlock  # noqa: E402
from agentscope.permission import PermissionMode  # noqa: E402
from agentscope.skill import LocalSkillLoader  # noqa: E402
from agentscope.tool import Toolkit  # noqa: E402

from main import (  # noqa: E402
    SKILLS_DIR,
    build_local_tools,
    build_mcps,
    build_model,
    dump_config,
)
from report_service.live import count_written_chapters  # noqa: E402
from report_service.live_stream import ChapterStream  # noqa: E402
from report_service.mcp_check import mcp_ready  # noqa: E402

STATUS_FILE = "status.json"
ARTIFACT_NAMES = ("report.docx", "preview.html")

_CURRENT_REPORT: ContextVar[str] = ContextVar("current_report", default="")


class _ReportLogFilter(logging.Filter):
    """并发跑多个报告时，只让本报告的日志落到自己的 agent.log。"""

    def __init__(self, report_id: str) -> None:
        super().__init__()
        self.report_id = report_id

    def filter(self, record: logging.LogRecord) -> bool:
        return _CURRENT_REPORT.get() == self.report_id


def _log(report_id: str, message: str, *args: object) -> None:
    logging.getLogger("report").info(
        "[%s] " + message, report_id, *args
    )


logging.getLogger("report").setLevel(logging.INFO)


SYSTEM_PROMPT = """\
你是「空气质量智能报表助手」，负责把前端提交的报告任务生成一份正式 Word 报告。

工作方式:
- 先调用 Skill 工具读取 `air-quality-report` 技能作为参考，再按任务单自由规划：
  取哪些数据、画哪些图、章节怎么组织，都由你判断；技能里的步骤和图表只是默认建议，
  不是固定模板。用户在大纲里提出的结构要求优先。
- 报告目录由任务消息给出（形如 output/reports/<id>），所有中间产物和交付物
  只写这个目录，不要动其他目录。
- 日报分两段：第一章用旧 Java 日报接口的定稿内容，其余章节由你分析撰写。
  接口都配在技能 config.json，不要改动，也不要在回复里复述 token/api-key。
  1) 第一章「空气质量总体情况」：
     `python skills/air-quality-report/scripts/fetch_daily_report.py --report-dir <报告目录>`
     `python skills/air-quality-report/scripts/daily_template_stats.py --report-dir <报告目录>`
     正文用 work/stats/daily_template.json 的 paragraphs.summary（当日概况）、
     paragraphs.cumulative（累计与同比），表 1、表 2 原文粘贴 table1.markdown、
     table2.markdown（含表题与表注）。这两段和两张表是平台定稿：只允许顺句润色，
     不许改数字、不许增删事实，也不许用 daily_stats.json 重排这两张表。
     旧接口报错（连不上 / 非 200 / table1 为空）就把错误原样告诉用户并停止，
     **不许**用其它数据重算顶替。
  2) 其余章节：
     `python skills/air-quality-report/scripts/fetch_daily_data.py --report-dir <报告目录>`
     取 9 个国控站六参数与长沙三个组分站的气温/相对湿度/风速/风向；
     `python skills/air-quality-report/scripts/fetch_high_value.py --report-dir <报告目录>`
     默认端点 daily_report，问到源识别、污染汇总、逐时偏差、风向偏差、单污染物结论时，
     按 SKILL.md 的端点表加 `--endpoint <名字>`（必要时 `--set`/`--payload`）。
     该服务只在 10.0.3.131:8010 内网可达，且除 token 外还要 api-key 头；
     脚本报错时把错误原样告诉用户并停止生成，**不许**用本地计算或其他数据替代，
     不许编造高值过程，也不许猜 api-key。
     再跑 `python skills/air-quality-report/scripts/daily_stats.py --report-dir <报告目录>`
     得到 work/stats/daily_stats.json（六参数日均、AQI、等级、首要污染物、峰值时次、
     天气概况、站点排名）；高值素材见 work/stats/high_value_summary.json。
     这些章节按大纲自由组织，不必套固定模板。
- 大纲问到 daily_stats.json 里没有的指标（比值、同比、超标天数、风向频率、站点对比、
  任意时段等）时不许用文字凑数或心算：复制
  `skills/air-quality-report/scripts/custom_analysis_example.py` 到
  `<报告目录>/work/scripts/` 改写，脚本里必须 `from analysis_kit import ...` 用统一口径
  （日均、O₃-8H、IAQI/AQI 不许自己重写），结果用 `write_stats` 落 `work/stats/<名字>.json`，
  图用 `save_figure` 存 `charts/`；正文、表格、图里的数字都要能对上落盘文件。
- 章节结构完全以 spec.json 的 outline 为准（章节数、标题、每章要点都按用户写的来）。先跑
  `python skills/air-quality-report/scripts/render_daily_chapters.py
  --report-dir <报告目录>` 生成**写作提纲**（在 work/skeletons/，只给你自己看），
  然后用 Write 把成稿写到 `chapters/NN-标题.md`，**一章一次 Write**，
  前端靠这个做流式预览。提纲里的 `[待撰写]` 和素材提示不要复制进正文：
  第一章按 daily_template.json 落稿（两段定稿 + 表 1 + 表 2），
  其余章节由你分析撰写，天气用三个组分站气象要素概括，六参数只用国控站数据；
  表 1、表 2 用 daily_template.json 的 markdown 原文粘贴（含表题和表注）。
  用户问的是「为什么」「怎么管控」「和上周比」这类问题时围绕问题给结论和依据，
  不要为套模板删改章节。每章第一行用 `# 章节标题`（不要写成 `##`，正文第一段也别再
  重复标题，否则 Word 里会出现两个标题）；写完先跑
  `python skills/air-quality-report/scripts/normalize_chapters.py --report-dir <报告目录>`
  统一标题写法，再跑 `render_daily_chapters.py --check`，必须通过。
- 章节顺序以大纲为准，用户新增的章节（例如「三、管控建议」）不能删；
  每章都要写出真实内容，不许留空、不许只贴提纲，也不许编造数字。
- 其他补充分析需要日报接口未覆盖的时段/指标时，仍可用 MCP 数据工具；
  MCP 返回的数据已由系统落盘，**禁止用 Read 直接打开 work/mcp_raw/**，
  也禁止把原始记录贴进回复。
- 图表按报告内容按需生成：可以复用技能脚本，也可以用 matplotlib 自己画，
  中文字体设置参考技能里的 make_charts.py；PNG 放 charts/，章节里用相对路径引用。
- 章节可以按需要增删合并，一章一个 Markdown 文件（chapters/NN-标题.md）。
- 写章节正文一律用 Write 工具，不要用 PowerShell 重定向或 heredoc 写
  chapters/*.md；这样前端能边生成边显示。脚本生成和构建仍用 Bash/PowerShell。
- 所有数字必须来自真实数据或聚合结果，不许估算或编造；口径要写清楚。
- 文风按**专业大气环境分析报告**写：你是市级监测中心的大气环境分析师，读者是市政府和
  生态环境局。每段走「现象（浓度/时段/站点/气象）→ 机理（一次排放/二次生成、本地累积/
  区域传输、扩散条件）→ 研判（确定/倾向/有待验证）」三层；用混合层、静稳、逆温、
  传输通道、二次转化、前体物、氧化性这些术语，判断后面跟证据，不写"大幅上升"这类空泛形容。
  不要写取数过程（接口/平台/字段/脚本/未返回/本章依据），也不要解释数据缺失，
  证据不足就写"有待进一步验证"。
- 交付前必须生成 report.docx、preview.html、report.json；如果 spec.json 的
  export_format 是 pdf，还要生成 report.pdf。排版优先调用技能里的
  build_docx.py、build_pdf.py 和 build_preview.py，需要定制版式时可以自己写
  构建代码。
- 完成前自检所有产物都存在且能打开。
- 最终只回复中文生成摘要和文件路径，不要贴报告全文，也不要包含英文思考过程、
  自检过程或中间命令输出。直接用中文回复。
"""

WEEKLY_SYSTEM_PROMPT = """\
你是「空气质量智能报表助手」，负责按周报接口的定稿素材生成一份正式 Word 周报。

工作方式:
- 先调用 Skill 工具读取 `air-quality-weekly-report` 技能，再按任务单自由规划；
  取数、章节组织和排版细节都由你判断，技能里的步骤只是默认建议，
  用户在大纲里提出的结构要求优先。
- 报告目录由任务消息给出（形如 output/reports/<id>），所有中间产物和交付物
  只写这个目录，不要动其他目录。
- 周报数据来自技能配置的 HTTP 接口：直接运行
  `python skills/air-quality-weekly-report/scripts/fetch_weekly_report.py --report-dir <报告目录>`，
  统计周期取 spec.json 的 start_date ~ end_date。接口地址和 token 在技能目录的
  config.json，不要改动，也不要在回复里复述 token。
- 接口返回的 paragraph1~paragraph10、表 1、表 2 是定稿内容，原样使用，不要重新计算、
  估算或改写数字。四处例外：
  ① 第二章气象条件改用三个组分站原始气象数据自研，接口的 paragraph3 不进报告；
  ② 第三章 3.1 颗粒物组分分析改用组分站原始数据自己重构生成，接口的 paragraph7
     不进报告，也不要在回复里引用；
  ③ 第三章 3.2 的 VOCs 分类浓度改用两个组分站原始数据自研，接口里讲 VOCs 的
     段落不进报告，只保留 O₃ 概述；
  ④ 第四章高值溯源分析改用内网高值接口的素材，正文由你撰写。
- 用 `python skills/air-quality-weekly-report/scripts/weekly_template_stats.py
  --report-dir <报告目录>` 做字段映射，结果在 work/stats/weekly_template.json。
- 第二章气象部分是固定交付，三步按顺序跑，且都要在 render_weekly_chapters.py 之前：
  1) `python skills/air-quality-weekly-report/scripts/fetch_meteo_data.py
     --report-dir <报告目录>` 取三个组分站的逐小时气温、湿度、风速、风向、气压、
     降水量（a06001）；
  2) `python skills/air-quality-weekly-report/scripts/make_meteo_charts.py
     --report-dir <报告目录>` 出 charts/meteo_components.png（三个站三幅图，图 1，
     含降水量红色柱、风速浅灰面积）；
  3) `python skills/air-quality-weekly-report/scripts/meteo_analysis.py
     --report-dir <报告目录>` 生成第二章气象正文 work/stats/meteo.json。
  第二章不再用接口 paragraph3（气温常缺、风向未知）；图 1 是气象图，组分重构图
  顺延为图 2，正文图号由脚本自动处理，不要手工改。
- 组分是周报的固定交付，四步按顺序跑，且都要在 render_weekly_chapters.py 之前：
  1) `python skills/air-quality-weekly-report/scripts/fetch_component_data.py
     --report-dir <报告目录>` 拉三个组分站的逐小时水溶性离子、OC/EC 和无机元素原始数据；
  2) `python skills/air-quality-weekly-report/scripts/fetch_component_recon.py
     --report-dir <报告目录>` 取平台组分重构结果（逐小时八类浓度与周均），
     这是 3.1 的正式口径；接口失败时脚本报错，可退回第 3 步的本地系数重构，
     并在回复里说明用的是兜底口径；
  3) `python skills/air-quality-weekly-report/scripts/make_component_charts.py
     --report-dir <报告目录>` 生成 charts/component_reconstruct.png 与
     work/stats/component_summary.json；
  4) `python skills/air-quality-weekly-report/scripts/component_analysis.py
     --report-dir <报告目录>` 生成 3.1 正文 work/stats/component_pm.json。
  3.1 正文与图同源，占比、浓度必须与饼图、堆叠柱一致，不要自己另算一套数字。
  步骤 4 的正文由模板生成，不要改写。
- 3.2 光化学的 VOCs 部分也是固定交付，三步按顺序跑，同样在 render 之前：
  1) `python skills/air-quality-weekly-report/scripts/fetch_voc_data.py
     --report-dir <报告目录>` 取高开区环保局、开福区方舱站逐小时 VOCs 分类浓度与 O₃，
     分类值由接口直接附带，不要自己按物种加和；
  2) `python skills/air-quality-weekly-report/scripts/make_voc_charts.py
     --report-dir <报告目录>` 出 charts/voc_components.png（两站两幅，图 3）；
  3) `python skills/air-quality-weekly-report/scripts/voc_analysis.py
     --report-dir <报告目录>` 生成 3.2 正文 work/stats/voc.json。
  接口里讲 VOCs 分类浓度的段落不再进报告，只保留 O₃ 概述。
- 高值同样走内网接口，两步也要在 render 之前：
  1) `python skills/air-quality-weekly-report/scripts/fetch_high_value.py
     --report-dir <报告目录>` 按整周区间请求 daily_report，落盘 work/high_value.json；
  2) `python skills/air-quality-weekly-report/scripts/high_value_stats.py
     --report-dir <报告目录>` 生成 work/stats/high_value.json（逐条过程、聚合素材、
     表 3 行、第五/六章正文）。
  接口不通就如实报错中断，不要用周报接口的旧高值文本替代，也不要编造过程。
- 周报章节结构以 spec.json 的 outline 为准，用
  `python skills/air-quality-weekly-report/scripts/render_weekly_chapters.py
  --report-dir <报告目录>` 按大纲生成。大纲里用户新增的章节不能删；脚本打印
  「待撰写」的章节必须按该章 instruction 用对应素材补写，不能留空，也不许编造数字。
- 第四章的正文由你写：render 后在 04-高值溯源分析.md 里把
  「[待撰写·高值分析]」那段提示替换成 3~5 段连续分析（不抄 conclusion 原文），
  素材取 work/stats/high_value.json 的 materials / processes，表 3 与注保留在正文之后。
  分析要落到过程总量与类型构成、点位与时段分布、典型过程演变与峰值、
  已判定源类与未判定占比的证据边界、与气象/组分/站点排名的印证、管控指向。
- 其余脚本已落盘的章节**不要改写**，正文和表格逐字使用接口原文；
  唯一例外是打印「待撰写」的章节和上面的第四章。
- 除第三章的组分重构图外，其他图表按需生成：用户明确要求加图时按 SKILL.md
  的「图表」一节约处理，图片放 charts/，章节里用相对路径引用。
- 章节可以按需要增删合并，一章一个 Markdown 文件（chapters/NN-标题.md）。
- 写章节正文一律用 Write 工具，不要用 PowerShell 重定向或 heredoc 写
  chapters/*.md；这样前端能边生成边显示。脚本生成和构建仍用 Bash/PowerShell。
- 所有数字必须来自接口或聚合结果，不许估算或编造；口径要写清楚。
- 交付前必须生成 report.docx、preview.html、report.json；如果 spec.json 的
  export_format 是 pdf，还要生成 report.pdf。排版优先调用技能里的
  build_docx.py、build_pdf.py 和 build_preview.py。
- 完成前自检所有产物都存在且能打开。
- 最终只回复中文生成摘要和文件路径，不要贴报告全文，也不要包含英文思考过程、
  自检过程或中间命令输出。直接用中文回复。
"""

SYSTEM_PROMPTS = {
    "daily": SYSTEM_PROMPT,
    "weekly": WEEKLY_SYSTEM_PROMPT,
}


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def missing_artifacts(report_dir: Path, spec: dict | None = None) -> list[str]:
    names = list(ARTIFACT_NAMES)
    if (spec or {}).get("export_format") == "pdf":
        names.append("report.pdf")
    return [
        name for name in names
        if not (report_dir / name).exists()
    ]


def read_status(report_dir: Path) -> dict:
    path = report_dir / STATUS_FILE
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def write_status(report_dir: Path, **fields) -> dict:
    data = read_status(report_dir)
    data.update(fields)
    tmp = report_dir / (STATUS_FILE + ".tmp")
    tmp.write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    for attempt in range(5):
        try:
            os.replace(tmp, report_dir / STATUS_FILE)
            break
        except OSError:
            if attempt == 4:
                raise
            time.sleep(0.05 * (attempt + 1))
    return data


def progress(report_dir: Path, spec: dict) -> dict:
    weekly = spec.get("report_type") == "weekly"
    data_name = "weekly_report.json" if weekly else "daily_data.json"
    stats_name = "weekly_template.json" if weekly else "daily_stats.json"
    index_path = report_dir / "work" / "mcp_raw" / "index.jsonl"
    mcp_calls = 0
    if index_path.exists():
        try:
            with index_path.open("r", encoding="utf-8") as fh:
                mcp_calls = sum(1 for _ in fh)
        except OSError:
            mcp_calls = 0
    api_fetch = (report_dir / "work" / data_name).exists()
    stats_dir = report_dir / "work" / "stats"
    stats = (stats_dir / "summary.json").exists() or (
        stats_dir / stats_name
    ).exists()
    charts = len(list((report_dir / "charts").glob("*.png")))
    total = len(spec.get("outline") or [])
    chapters = count_written_chapters(report_dir)
    docx = (report_dir / "report.docx").exists()
    preview = (report_dir / "preview.html").exists()
    report_json = (report_dir / "report.json").exists()
    pdf = (report_dir / "report.pdf").exists()
    wants_pdf = spec.get("export_format") == "pdf"

    if docx and preview and report_json and (pdf or not wants_pdf):
        stage, percent = "已完成", 100
    elif chapters >= total and total > 0 and not docx:
        stage, percent = "组装交付文档", 90
    elif chapters:
        stage = f"逐章撰写 {chapters}/{total}"
        percent = 55 + min(30, int(30 * chapters / max(total, 1)))
    elif charts:
        stage, percent = "撰写章节", 52
    elif stats:
        stage, percent = (
            ("整理章节素材" if weekly else "生成图表"), 46
        )
    elif api_fetch:
        stage, percent = (
            "获取周报数据" if weekly else "获取日报数据"
        ), 35
    elif mcp_calls:
        stage, percent = f"获取 MCP 数据（{mcp_calls} 次）", min(
            10 + mcp_calls * 3, 40
        )
    else:
        stage, percent = "准备中", 5

    return {
        "stage": stage,
        "percent": percent,
        "mcp_calls": mcp_calls,
        "api_fetch": api_fetch,
        "charts": charts,
        "chapters": chapters,
        "chapters_total": total,
        "has_stats": stats,
        "has_docx": docx,
        "has_preview": preview,
        "has_pdf": pdf,
    }


class ReportRunner:
    def __init__(self) -> None:
        self._tasks: dict[str, asyncio.Task] = {}
        self._sem = asyncio.Semaphore(
            max(1, int(os.getenv("REPORT_CONCURRENCY", "2")))
        )

    def is_running(self, report_id: str) -> bool:
        task = self._tasks.get(report_id)
        return bool(task and not task.done())

    def start(self, report_dir: Path, spec: dict) -> None:
        report_id = spec["id"]
        if self.is_running(report_id):
            return
        task = asyncio.create_task(self._guarded(report_dir, spec))
        self._tasks[report_id] = task
        task.add_done_callback(lambda _: self._tasks.pop(report_id, None))

    async def _guarded(self, report_dir: Path, spec: dict) -> None:
        async with self._sem:
            await self._run(report_dir, spec)

    async def _run(self, report_dir: Path, spec: dict) -> None:
        report_id = spec["id"]
        started = time.perf_counter()
        stream: ChapterStream | None = None
        write_status(
            report_dir,
            id=report_id,
            status="running",
            stage="启动智能体",
            message="",
            error="",
            started_at=_now(),
            finished_at="",
            duration_s=None,
        )
        handler = logging.FileHandler(
            report_dir / "agent.log", encoding="utf-8"
        )
        handler.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)s %(name)s: %(message)s"
        ))
        handler.addFilter(_ReportLogFilter(report_id))
        root_logger = logging.getLogger()
        root_logger.addHandler(handler)
        as_logger = logging.getLogger("as")
        as_logger.addHandler(handler)
        token = _CURRENT_REPORT.set(report_id)
        try:
            if not (os.getenv("OPENAI_API_KEY") or "").strip():
                raise RuntimeError(
                    "缺少 OPENAI_API_KEY，无法调用模型生成报告"
                )
            weekly = spec.get("report_type") == "weekly"
            period = (
                f"{spec['start_date']} ~ {spec['end_date']}"
                if weekly and spec.get("start_date")
                else spec["date"]
            )
            _log(report_id, "启动：%s %s，上限 %s 字",
                 spec["city"], period, spec["word_limit"])
            cfg = dump_config(
                report_dir / "work" / "mcp_raw",
                f"output/reports/{report_id}/work/mcp_raw",
            )
            loader = LocalSkillLoader(directory=str(SKILLS_DIR),
                                      scan_subdir=True)
            mcp_ok, mcp_error = mcp_ready()
            if not mcp_ok:
                _log(report_id, "MCP 未接入，仅用日报接口：%s", mcp_error)
            toolkit = Toolkit(
                tools=build_local_tools(),
                skills_or_loaders=[loader],
                mcps=build_mcps(cfg) if mcp_ok else [],
            )
            agent = Agent(
                name="空气质量报表助手",
                system_prompt=SYSTEM_PROMPTS["weekly" if weekly else "daily"],
                model=build_model(),
                toolkit=toolkit,
            )
            agent.state.permission_context.mode = PermissionMode(
                os.getenv("PERMISSION_MODE", "bypass")
            )
            chapters = len(spec.get("outline") or [])
            export_format = spec.get("export_format", "word")
            if weekly:
                skill_name = "air-quality-weekly-report"
                period_line = (
                    f"统计周期: {spec['start_date']} ~ {spec['end_date']}\n"
                )
            else:
                skill_name = "air-quality-report"
                period_line = f"日期: {spec['date']}\n"
            kickoff = (
                "[报告任务]\n"
                f"报告类型: {'周报' if weekly else '日报'}\n"
                f"报告 ID: {report_id}\n"
                f"报告目录: output/reports/{report_id}\n"
                f"城市: {spec['city']}  {period_line}"
                f"章节数: {chapters}  正文上限: {spec['word_limit']} 字  "
                f"导出格式: {export_format}\n"
                "请先 Read 报告目录下的 spec.json，再调用 Skill 工具读取 "
                f"{skill_name} 技能作为参考。取数、图表和章节结构由你按任务单"
                "自主规划，不要求按固定步骤执行。\n"
                "完成后回复产物路径（report.docx / preview.html / "
                "report.json，导出格式为 pdf 时还包括 report.pdf）"
                "和一句话结论。"
            )
            write_status(
                report_dir, stage="智能体执行中", message="已下发任务"
            )
            timeout = float(os.getenv("REPORT_TIMEOUT", "1200"))
            stream = ChapterStream(report_dir)
            stream.reset()

            async def _consume_reply() -> str:
                final_text = ""
                async for event in agent.reply_stream(
                    Msg(
                        name="user",
                        content=[TextBlock(text=kickoff)],
                        role="user",
                    ),
                    yield_final_msg=True,
                ):
                    if isinstance(event, Msg):
                        final_text = event.get_text_content() or ""
                    else:
                        stream.handle(event)
                return final_text

            try:
                text = await asyncio.wait_for(
                    _consume_reply(), timeout=timeout
                )
            except asyncio.CancelledError:
                raise
            except BaseException as exc:  # noqa: BLE001
                # 产物已齐全时，收尾/最终回复失败不影响交付
                if missing_artifacts(report_dir, spec):
                    raise
                text = (
                    "报告产物已生成，但智能体收尾失败"
                    f"（{type(exc).__name__}: {exc}）。"
                )
                _log(
                    report_id, "智能体收尾失败，产物齐全，按成功处理：%s", exc
                )
            (report_dir / "agent_reply.md").write_text(
                text, encoding="utf-8"
            )
            _log(report_id, "智能体回复：%s", text.replace("\n", " ")[:300])
            missing = missing_artifacts(report_dir, spec)
            if missing:
                raise RuntimeError(
                    "智能体执行结束但缺少产物: " + "、".join(missing)
                )
            write_status(
                report_dir,
                status="succeeded",
                stage="已完成",
                message="报告生成成功",
                error="",
                finished_at=_now(),
                duration_s=round(time.perf_counter() - started, 1),
                reply_file="agent_reply.md",
            )
            _log(report_id, "完成，用时 %.1fs", time.perf_counter() - started)
        except asyncio.CancelledError:
            write_status(
                report_dir,
                status="failed",
                stage="已取消",
                error="任务被取消",
                finished_at=_now(),
                duration_s=round(time.perf_counter() - started, 1),
            )
            raise
        except BaseException as exc:  # noqa: BLE001
            detail = traceback.format_exc()
            logging.getLogger("report").error(
                "报告 %s 生成失败\n%s", report_id, detail
            )
            write_status(
                report_dir,
                status="failed",
                stage="生成失败",
                error=f"{type(exc).__name__}: {exc}"[:2000],
                finished_at=_now(),
                duration_s=round(time.perf_counter() - started, 1),
            )
        finally:
            if stream is not None:
                stream.reset()
            _CURRENT_REPORT.reset(token)
            as_logger.removeHandler(handler)
            root_logger.removeHandler(handler)
            handler.close()

    def reconcile(self) -> None:
        """服务重启后，把没有任务在跑的中断状态标成失败。"""
        if not REPORT_ROOT.exists():
            return
        for report_dir in REPORT_ROOT.iterdir():
            if not report_dir.is_dir():
                continue
            status = read_status(report_dir)
            if status.get("status") in ("queued", "running"):
                if not self.is_running(report_dir.name):
                    write_status(
                        report_dir,
                        status="failed",
                        stage="服务重启中断",
                        error="服务重启，未完成的报告已中断，请重新生成",
                        finished_at=_now(),
                    )


runner = ReportRunner()
