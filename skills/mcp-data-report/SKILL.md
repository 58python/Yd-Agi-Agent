---
name: mcp-data-report
display_name: MCP 数据自由报告（md / html / Word / PDF）
description: "把任意 MCP 数据集（空气质量、海洋水质等）变成一份分析报告：自己调 MCP 工具取数（原始数据由平台落盘、不进上下文），自己写 python 统计出 summary.json，自己画图、写章节，自己写代码导出 Markdown / HTML / Word / PDF。典型触发：用户说「生成报告」「出一份分析报告 / 数据报告 / 专项报告」「照这个大纲写报告」「按我给的章节框架写」「Word 和 PDF 都要」「数据量大要全量统计」，以及只给一段大纲、没指定任何模板的情形。章节结构用户给了就严格照做，没给就自己设计；指标口径与图表形式自由。不适用：只问一个数值或一句结论；标准空气质量日报 / 周报成品（固定章节 + 表 1 六参数及 AQI + 表 2 PM₂.₅ 浓度统计，走对应业务线专用技能）。正文数字全部来自自己统计的 summary.json，不依赖任何定稿接口。"
---

# MCP 数据自由报告

三步：**找数据 → 分析 → 出报告**；用户在此基础上要增删章节、改内容时走第 4 步修订。
没有预置的分析与导出脚本，这部分代码都由你写；唯一的预置脚本是
`scripts/snapshot.py`，只做版本快照，供修订前备份使用。

```
MCP 工具取数 ──自动落盘──► 系统档案（路径见回执，数据不进上下文）
        │
        ▼
自己写 python 分析 ──► work/stats/summary.json（只存聚合结果）
        │
        ▼
自己写章节与图表 ──► 自己写导出代码 ──► md / html / docx / pdf
```

下文 `<report>` 指报告目录，固定放在工作区：`output/reports/<YYYYMMDD-HHMMSS-xxxx>/`，
每次任务新建一个，不要建在 `output/chats/` 或其它位置。目录名只能是这一种形式
（如 `20261123-140427-a1b2`）：不许加 `-data-report`、`-final` 之类后缀，也不许建完再
`Rename-Item` 改名。解释器用 `python`；Windows 走 PowerShell（路径 `\`，多行用 `;`），
Linux/容器走 Bash。
可用库：`python-docx`、`reportlab`、`matplotlib`（见 requirements.txt）。

## 第 1 步：找数据源

- 工具列表里的 `mcp__<服务名>__<工具名>` 就是数据源，按用户问题选工具、只传业务筛选条件。
- 返回「MCP 档案回执」，**原始数据已落盘、不进上下文**：

| 字段 | 含义 |
| --- | --- |
| `状态` | `OK` / `EMPTY`（0 条）/ `ERROR` |
| `文件` | 档案路径，唯一的数据来源 |
| `格式` `字段` | 结构说明，决定 python 怎么读 |
| `条数校验` | 是否可能被服务端上限截断 |

- `EMPTY` 换条件再试；`ERROR` 按提示改参数；提示可能截断就按维度（区域/指标/时段）扇出重取。
- **不要用 Read 打开档案**（几十万字符会挤爆上下文），也不要用 Write 保存数据。

## 第 2 步：分析档案

先写几行代码看结构，不要整份读：

```python
import json
d = json.load(open(r"<档案>", encoding="utf-8"))
print(list(d)[:20] if isinstance(d, dict) else type(d))
recs = d.get("records") or d.get("data") or []
print(len(recs), recs[0] if recs else None)
```

看清字段后，在 `<report>/work/scripts/` 写分析脚本，算你需要的水平/对比/分布/异常/比值，
全部写进 `<report>/work/stats/summary.json`。

- 数据量大就分主题写多个脚本，每个只 print 聚合结果，不打印原始记录。
- **正文里每个数字都要能在 summary.json 找到同值**；心算的比值先算进脚本。
- 不要取前 N 条糊弄：该扇出就扇出，该全量就全量。

## 第 3 步：写章节、画图、导出

### 章节

- 一章一个文件：`chapters/01-总体情况.md`，文件名排序即章节顺序，第一行 `# 一、标题`。
- 用 Write 写（网页端能边写边看）；表格、列表、粗体、代码块都支持。
- 结构上先给结论，再给数据支撑，最后给判断或建议；用户给了框架就严格照做。

### 交付物

版式不用另立标准：**先看一眼工作区里最近一份报告的成品**——`chapters/` 怎么分章、
`charts/` 的图怎么画、导出的 HTML 什么风格——照着做，保持整套报告一致；
用户提了具体版式或图表要求就按用户的来。

产物按标准名写到 `<report>` 目录，不要自造目录结构；Agent 框架、平台或下游怎么接由它们自己适配：

| 文件 | 说明 |
| --- | --- |
| `report.docx` | 主交付文件，每次都要产出 |
| `report.md` / `report.html` | 合并全部章节，**每次都要产出**；HTML 自带目录、样式与图注，网页预览读的就是它 |
| `report.pdf` | 用户要 PDF 时再补一份 |

**收尾自查（缺一不许结束）**：

- `<report>/report.docx`、`<report>/report.html`、`<report>/report.md` 三个文件都在目录根上；
- `chapters/` 章节数 = 用户给的框架条数，文件名排序即章序、编号连续；
- 正文引用的每张图都能在 `charts/` 里找到；
- 最后一条命令必须是导出脚本的运行，不是对账、美化或 `Get-ChildItem` 这类检查命令——
  先把成品落到根目录，再谈打磨。写完最后一章就导出，不要留到"下一步"。

工作区里只留报告本身（章节、图、成品），不要塞平台专属文件——那些是宿主系统的约定，
不属于这份报告。

## 第 4 步：修订已有报告（增删章节、改内容、补图时）

一个报告只有一个目录，修订**不新开目录**：先把当前成果快照到 `versions/`，再原地改。
复制由技能自带脚本完成，不依赖任何宿主工具、平台接口或框架能力：

`python <技能目录>/scripts/snapshot.py <报告目录>`

脚本只用 Python 标准库，把除 `versions/`、`chat.jsonl`、`agent.log`、`status.json`、
`mcp_raw/` 之外的全部内容复制到 `<报告目录>/versions/<YYYYMMDD-HHMMSS-xxxx>/`，并在快照里
写 `snapshot.json`（来源目录、时间、文件数）；stdout 最后一行是快照路径。快照必须成功再
动手改，没有备份就不要改成品。

脚本跑不了时（没有 python 的极简环境），用 shell 复制整个目录到 `versions/<时间戳>/`，
同样跳过上面那些执行记录文件。

之后：

1. 原地改 `chapters/`：增删章节后**按顺序重编号**（文件名排序即章序），并同步框架文件里
   的章节列表；`report.docx` / `report.md` / `report.html` 保持固定名，不要改名。
2. 优先复用已有的 `work/stats/summary.json` 与 `work/scripts/`，只有需要新数字时才重新
   通过 MCP 取数、重跑分析——只改措辞、不引入新数字就不要重取。
3. 必须重建 `report.docx`、`report.html`、`report.md` 三个主成品；只改章节不重建成品，
   等于没交付。用户要特殊版式（红头、盖章模板等）时，可以另存
   `report_<用途>.docx`（如 `report_redheader.docx`）作为附加文件，但三个主成品必须
   同时存在、内容最新，**不许把主成品改名成变体**。
4. 回复末尾单独一行写「报告已更新」，说明改了哪几章、快照在哪个目录。

## 硬约束

1. 数据只能来自 MCP 落盘档案，不许编造；
2. 正文数字必须来自 `work/stats/summary.json`；
3. 引用的图片必须真实存在；
4. 用户给了章节框架就严格照做，没给就按数据自己组织；
5. 报告目录必须在工作区的 `output/reports/<YYYYMMDD-HHMMSS-xxxx>/` 下，`report.docx`
   写在目录根上；写进 `output/chats/` 或会话目录的产物不算交付。
6. 修订必须先快照到 `<报告目录>/versions/` 再原地改；报告目录与主成品名保持不变，
   不新开目录、不把版本号或用途写进主成品名。要多份版式就加 `report_<用途>.docx`
   作附加文件，主成品 `report.docx` / `report.html` / `report.md` 必须一并保留并重建。
