# mcp_dump_demo

验证一条链路：**MCP 工具返回的数据 → 自动原样落盘 → 智能体用命令行 + python 统计**。
数据本体不进入对话上下文，模型只看到一条「MCP 档案回执」。

自带 MCP 服务端（合成数据，不依赖平台），可离线跑通全流程。
默认**Docker 沙箱模式**；本机没有 Docker 时可 `--mode local` 退回宿主机直跑
（Linux 用 Bash / Windows 用 PowerShell，免额外环境）。

在落盘链路之上还带一个**智能报表 Web**（见「智能报表（Web）」）：前端提交报告模板后
跳到智能体问答页，实时展示执行步骤，并每章写出后立刻在「生成内容」卡里显示正文与表格；
智能体按 `air-quality-report` 技能通过 MCP 取数、逐章撰写、导出 Word，产物可在右侧
面板展开预览、章节和图表。报告生成完成后，还能像 DeepSeek 一样在底部输入框继续追问
报告内容，多轮对话会落盘并在刷新后回放。

```
模型 ──调用──► mcp__demo-mcp__query_station_quality
                      │
                      ▼
               MCPDumpMiddleware（宿主机 Python）
                      ├─ 全量原文写入 work/mcp_raw/xxx.json
                      ├─ index.jsonl 记账（一次调用一行）
                      └─ 回执（路径/条数/字段/预览）──► 模型上下文（约 300 token）
                                                        │
              模型 ──Bash / PowerShell──► python 分析 work/mcp_raw/xxx.json
                                                        │
                                                   只回聚合结果
```

## 目录

```
mcp_dump_demo/
├── main.py                  # ★ 智能体入口：build_model / build_mcps / build_agent
├── app.py                   # 报表 Web 服务入口（FastAPI + uvicorn，10249）
├── check_dump.py            # ★ 不接模型的自检（落盘 + 容器内可见性 + 脚本可跑）
├── utils/
│   ├── mcp_dump.py          # ★ 落盘中间件 + DumpingMCPClient
│   └── sandbox.py           # ★ Docker 沙箱会话（复用 agentscope-ws-base 镜像）
├── mcp_server/
│   ├── server.py            # FastMCP 服务端（SSE，10248），含空气质量工具
│   ├── dataset.py           # 海洋合成数据
│   └── air_dataset.py       # 空气质量合成数据（城市/站点/六参数/AQI）
├── report_service/          # ★ 报表编排与 Web 后端
│   ├── app.py               # FastAPI 装配：中间件 / 静态资源 / 路由注册
│   ├── config.py            # 路径、超时与全局常量
│   ├── prompts.py           # 报告问答 / 通用对话系统提示词
│   ├── storage.py           # JSON 读写、报告/会话目录、聊天记录与关联
│   ├── text.py              # 中文行识别、报告意图判断、回复清洗
│   ├── markdown.py          # Markdown -> HTML 预览兜底渲染
│   ├── adoption.py          # 模型手工出稿时的报告归属登记
│   ├── reports.py           # 报告创建 / 快照 / 修订 / 汇总 / 成品定位
│   ├── agents.py            # 报告问答与小合通用对话智能体装配
│   ├── sse.py               # SSE 事件流封装
│   ├── runner.py            # 后台报告任务编排
│   ├── spec.py              # 报告任务单构建与模板
│   ├── live.py              # 生成过程的实时快照
│   ├── live_stream.py       # 章节流式落盘
│   ├── agent_stream.py      # 智能体事件流
│   └── routes/              # HTTP 路由
│       ├── pages.py         # 工作台 / 新建报告 / 报告会话页
│       ├── reports.py       # /api/reports*、/files/*
│       └── chat.py          # /api/chat*、报告追问
├── skills/
│   ├── ocean-data-analysis/ # 取数 → 读回执 → 统计分析
│   ├── mcp-data-report/     # 自由报告：取数 → 统计 → 图表 → 章节 → 导出
│   └── pptx/                # PPT 生成技能
├── tools/
│   └── mcp-data-report-scripts/  # 早期独立脚本（技能已不依赖，可单独运行）
├── web/                     # 前端：工作台首页 / 新建报告页 / 智能体问答页
├── output/                  # 报表 / 会话产物（gitignore）
├── work/                    # 中间产物（gitignore）
├── logs/                    # 服务日志（gitignore）
├── runtime/                 # 沙箱会话目录（gitignore）
├── deploy/workspace-base.Dockerfile   # 可选：与 general_agents_as 同一份基础镜像
├── requirements.txt
├── .env / .env.example
├── setup_venv.sh            # 建 .venv 并装依赖
├── run_mcp_server.sh
├── run_report_web.sh        # 起报表 Web（10249）
└── run_demo.sh
```

分层与 `general_agents_as` 对齐：入口在根 `main.py`，「落盘/沙箱」这类可复用能力在
`utils/`，技能在 `skills/`，报表后端在 `report_service/`（按配置、存储、业务、路由分层），
部署件在 `deploy/`。搬到正式项目时 `utils/mcp_dump.py` 整文件复制即可，不用改 import。

## 端口占用（先确认这两个）

| 端口 | 用途 | 谁监听 |
| --- | --- | --- |
| **10248** | demo MCP 服务端（SSE `/sse`） | `mcp_server/server.py` |
| **10249** | 智能报表 Web（页面 + API） | `app.py` |

服务器上先查一下有没有人用：

```bash
ss -tlnp | grep -E ':(10248|10249)\b'      # 没输出=两个都空着
# 或者
lsof -iTCP:10248 -sTCP:LISTEN; lsof -iTCP:10249 -sTCP:LISTEN
# 或者
curl -s -m 2 http://127.0.0.1:10248 >/dev/null && echo "10248 被占用" || echo "10248 空闲"
```

被占用就把 `.env` 里的 `MCP_PORT` 和 `MCP_URL` 一起改（比如 10250），
报表 Web 用 `REPORT_PORT` 单独改，不用动代码。

## 快速开始（Docker 沙箱模式）

### 0. 建虚拟环境（不用 conda）

项目自带 `.venv` 约定，所有脚本会自动优先用它，**不需要 activate**。

```bash
# Linux / macOS
bash setup_venv.sh
#   国内网络加速：
#   PIP_INDEX=https://pypi.tuna.tsinghua.edu.cn/simple bash setup_venv.sh
```

```powershell
# Windows PowerShell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
```

装的是 `requirements.txt` 里锁定的版本：`agentscope==2.0.7`、`mcp==1.29.1`（与
`general_agents_as` 一致，已验证可用）。

### 1. 配置 + 启动

```bash
cp .env.example .env                # 填 OPENAI_API_KEY / OPENAI_BASE_URL

# 0) 确认基础镜像（轻量路线只要拉官方 python，见下一节）
docker pull python:3.11-slim

# 终端 1：起 MCP 服务端（10248），宿主机进程，不进容器
bash run_mcp_server.sh

# 终端 2：先跑自检（不需要模型，会起一个沙箱容器）
bash run_demo.sh --list-tools                    # 或者直接：
.venv/bin/python check_dump.py                   # Windows: .venv\Scripts\python check_dump.py
                                                 # 应输出 结果: 21 通过 / 0 失败

# 再跑智能体
bash run_demo.sh --ask "2026年夏季全国海水水质监测数据，按海域统计记录数和点位数量"
```

> Windows 上没有 bash 时，把 `bash run_xxx.sh` 换成
> `.\.venv\Scripts\python -m mcp_server.server` 和 `.\.venv\Scripts\python main.py ...`。

`check_dump.py --mode docker` 比本地模式多验证 4 项：容器里能看到同一批档案、
容器内 `index.jsonl` 行数与宿主机一致、容器内能跑 `analyze.py`、统计结果有分组值。

> 只想先确认落盘链路、不想碰 Docker 时：`python check_dump.py --mode local`（17 项）。

实测输出（本地模式跑通的一次，docker 模式只是把 python 命令换到容器里执行）：

```
根据 2026年夏季渤海无机氮监测数据档案（work/mcp_raw/query_station_quality_157d2a9e.json，
入参条件：year=2026、航次=夏、海域=渤海、指标=无机氮；回执显示未截断，共 40 条）：

| 记录条数 | 40 条 |
| 点位数量（按 mn 去重） | 40 个 |
| 无机氮平均值 | 0.6293 |
| 最大值 | 0.935 |
| 最小值 | 0.119 |
```

## Docker 沙箱（默认模式）

基础镜像有两种选法，**本 demo 只需要 python，不需要 node/pandoc/playwright**：

**A. 轻量路线（默认，推荐）** —— 直接拉官方 python 镜像，什么都不用构建：

```bash
docker pull python:3.11-slim                 # ~120 MB
# .env 里保持：
#   WORKSPACE_BASE_IMAGE=python:3.11-slim
#   DEMO_EXTRA_PIP=pandas
```

`DockerWorkspace` 会自己在这个镜像上叠一层：装 `uv`、建 gateway venv
（`mcp / uvicorn / fastapi / httpx`）、装 `DEMO_EXTRA_PIP`、复制 gateway 脚本，
按内容哈希打标签（`agentscope-workspace:<hash>`）。首次构建 1~2 分钟，之后命中缓存秒起。

**B. 与生产同构（可选）** —— 复用/构建 `general_agents_as` 那套带 node、pandoc、
playwright 的镜像（~1.5–2 GB，构建 5–15 分钟，要能访问 nodejs.org / npmmirror / pypi）：

```bash
docker images | grep agentscope-ws-base      # 老服务器上已有，可 save/load 搬过来
docker build -t agentscope-ws-base:latest \
  -f deploy/workspace-base.Dockerfile deploy/
```

然后再改 `.env`：

```bash
WORKSPACE_BASE_IMAGE=agentscope-ws-base:latest
DEMO_EXTRA_PIP=                              # 留空 = 与 general_agents_as 的 EXTRA_PIP 逐项一致，
                                             # 这样已有的 agentscope-workspace:<hash> 能被直接命中，不重建
```

> 注意 `DEMO_EXTRA_PIP` 参与镜像哈希：**改了就会触发一次新构建**。
> 新服务器上首次跑无论如何都要构建一次，所以选 A 最省事。

每个会话一个容器，目录映射：

```
runtime/workspaces/<session_id>/   ⇄   /workspace（容器）
├── work/mcp_raw/*.json            落盘档案：中间件在宿主机写，容器里立即可读
├── skills/ocean-data-analysis/    技能：<dir> 自动改写成 /workspace/skills/...
├── sessions/ data/                 AgentScope 自己的 offload 目录
└── ...
```

相关环境变量：

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `WORKSPACE_MODE` | `docker` | `docker` / `local` |
| `WORKSPACE_BASE_IMAGE` | `python:3.11-slim` | 基础镜像名（要同构生产就换 `agentscope-ws-base:latest`） |
| `DEMO_EXTRA_PIP` | `pandas` | 逗号分隔；**参与镜像哈希，改了会重建**；留空=生产同款清单 |

常用命令：

```bash
bash run_demo.sh --session demo01        # 复用同名会话目录（容器重建、档案还在）
bash run_demo.sh --mode local --ask "..."  # 临时退回宿主机直跑（无沙箱）
docker ps | grep agentscope              # 看当前会话容器
# 不用脚本时：.venv/bin/python main.py ...（Windows: .venv\Scripts\python main.py ...）
```

> Linux 上跑 docker 的账号要有权限：`groups | grep docker`；没有就 `sudo usermod -aG docker $USER`
> 后重新登录。没权限时 `open_sandbox()` 会抛 Docker 连接错误。

## 端口怎么安排（10248 能不能和别的服务共用）

**不能同一个端口同时监听两个进程。** 端口是进程级独占资源，`10248` 如果已经被别的
服务占着，MCP 服务端再绑就会 `Address already in use`（本 demo 启动时会先探测，
给出明确提示而不是丢一个 uvicorn 栈）。

本 demo 有两个常驻监听：MCP 服务端（`10248`）和报表 Web（`10249`）；
命令行智能体是控制台进程，不占端口。三种安排：

| 方案 | 做法 | 适合 |
| --- | --- | --- |
| A 各占一个端口（推荐） | MCP 用 `10248`，报表 Web 用 `10249`；MCP 被占用时换 `10250` | 最省事，互不影响 |
| B 挂到现有服务的端口下 | 把 MCP 挂成 Web 服务的一个子路径 | 只想对外暴露一个端口 |
| C 分机器 / 分容器 | 两边各自 `10248` | 微服务部署，天然不冲突 |

方案 B 的做法（在智能体的 FastAPI 里挂载，共用一个端口）：

```python
from mcp_server.server import mcp

# 子路径必须以 /sse 结尾，AgentScope 客户端按路径判断 SSE
app.mount("/mcp-api", mcp.sse_app())
```

客户端对应改成 `MCP_URL=http://<host>:<web端口>/mcp-api/sse`。

方案 B 的三条代价：

1. **长连接耦合**：SSE 是长连接，Web 服务一重启，MCP 会话全断（客户端要重连）。
2. **生命周期**：`Mount` 不会执行子应用的 lifespan，只能用 `sse_app()`（无状态），
   `streamable_http_app()` 那种需要 session manager 的跑不起来。
3. **一个进程干两件事**：MCP 取数占线程/内存，和对话请求互相影响；生产上不建议。

## 自检覆盖的场景

| 场景 | 触发方式 | 期望回执 |
| --- | --- | --- |
| 极小 JSON | `list_datasets` | 识别 JSON，全文回显（省一轮 Bash） |
| 大 JSON + 服务端上限 | `query_station_quality(year=2026, voyage=夏)` | `条数校验: 可能被截断...` |
| 同参数重复调用 | 再调一次 | 落到同一个档案，索引 `reused=true` |
| 小范围查询 | `sea_area=渤海, param_codes=[无机氮]` | `条数校验: 未截断` |
| 非 JSON | `get_area_summary(2026)` | `格式: 纯文本（非 JSON）`，落 `.txt` |
| 0 条 | `year=1999` | `状态: EMPTY`（不误导模型去 debug） |
| 服务端报错 | `voyage=第五季` | `状态: ERROR` |
| **容器可见性**（docker） | `ls /workspace/work/mcp_raw` | 宿主机与容器 index 行数一致 |
| **容器内分析**（docker） | `python3 skills/.../analyze.py ...` | 输出记录数/点位数/均值 |

## 关键设计

**1. 为什么不让模型自己 `Write` 落盘**
`Write` 的 `content` 是模型生成的参数，数据要先全量进上下文、再由模型逐字复述。
几十万字符既超出输出上限，也会把历史挤爆。所以落盘放在**中间件**里做：
中间件拿到 `ToolChunk` 后写文件，再把内容替换成回执。

**2. 落盘无条件**
不论大小、格式、成功失败都写档案（异常另存 `.error.txt`）。唯一"分级"的是回执：
小结果全文回显，大结果只给 20 行预览。

**3. 路径双轨（沙箱的关键）**
中间件跑在**宿主机**（MCP 工具不在容器里），所以写 `runtime/workspaces/<sid>/work/mcp_raw`；
回执里给模型看的是**容器路径** `/workspace/work/mcp_raw`。
宿主机 `session_dir` 整个 bind-mount 到容器 `/workspace`，两边是同一份文件——
写反了模型 `ls` 就会扑空。

**4. `limit` 只是"请求值"**
中间件会把入参 `limit` 统一改写成 `MCP_LIMIT`（默认 100000），但服务端若仍有硬上限，
回执的「条数校验」会明确标出来。能不能真拿全量，看第一次调用就知道。

## 想演示"取消 200 条上限"

```bash
# 终端 1 重启服务端，放开上限
MCP_MAX_LIMIT=100000 bash run_mcp_server.sh
# 终端 2 重跑自检
python check_dump.py
```

`条数校验` 会从「可能被服务端 200 条上限截断」变成「未截断」，档案条数从 200 变成 960
（4 海域 × 40 点位 × 6 指标）。

档案按「工具名 + 入参 hash」命名，所以放开上限后重跑会**覆盖**同名档案——刻意设计，
同一问题不攒重复大文件。

## 智能报表（Web）

前端提交「报告框架 + 格式要求 + 正文篇幅」，智能体按 `air-quality-report` 技能
自主完成取数、统计、画图、逐章撰写，最后产出 Word（可选 PDF）和 HTML 预览。
报告生成**在宿主机执行**（不经过 Docker 沙箱），这样才能直接读写 `output/reports/`；
日报第一章「空气质量总体情况」沿用旧 Java 日报报表接口的定稿内容——`paragraph1`（当日概况）、
`paragraph2`（累计与同比）两段正文加上表 1（六参数浓度及 AQI）、表 2（PM₂.₅ 浓度统计）两张表，
脚本只做字段映射，不重算数字。其余章节改为「原始数据 + 模型分析」：
六参数与 AQI 取 9 个国控站的逐小时数据，天气取长沙三个组分站的气象要素，
高值过程取内网 `http://10.0.3.131:8010/daily_report`，由模型自主组织分析。
内网服务除 token 外还要求 `api-key` 请求头，并挂了 9 个端点（日报、源识别、污染汇总、
逐时/风向偏差等），自由报告可以按问题换端点。
接口、站点、token 与 api-key 都在 `skills/air-quality-report/config.json` 里维护。

```
浏览器表单 ──POST /api/reports──► ReportRunner（asyncio 任务）
                                    │
                                    ├─ 读 spec.json → 调 Skill 工具加载技能
                                    ├─ fetch_daily_report.py → work/daily_report.json
                                    │    └─ 旧 Java 日报接口：paragraph1/paragraph2 + 表 1/表 2
                                    ├─ daily_template_stats.py → work/stats/daily_template.json
                                    │    └─ 第一章定稿段落 + 表 1/表 2 markdown（不重算）
                                    ├─ fetch_daily_data.py → work/daily_data.json
                                    │    └─ 国控站六参数 + 三个组分站气温/湿度/风速/风向
                                    ├─ fetch_high_value.py → work/high_value.json
                                    │    └─ 内网高值接口；不可达则中断并报错（不做降级）
                                    ├─ daily_stats.py → work/stats/daily_stats.json
                                    │    └─ 日均 / O₃-8H / AQI / 等级 / 首要污染物 / 天气概况 / 表 1
                                    ├─ render_daily_chapters.py → chapters/*.md（骨架 + 素材提示）
                                    ├─ 模型逐章撰写 → 第一章照定稿，其余自由分析（--check 自检）
                                    ├─ make_charts.py（模板模式跳过）→ charts/*.png
                                    └─ build_docx.py + build_preview.py
                                         └─ report.docx / preview.html / report.json
                                    export_format=pdf 时再跑 build_pdf.py
                                         └─ report.pdf
```

### 启动

```bash
# 终端 1：MCP 数据源（10248）
bash run_mcp_server.sh

# 终端 2：报表 Web（10249）
bash run_report_web.sh
# Windows: .venv\Scripts\python app.py

# 浏览器打开
# http://127.0.0.1:10249
```

页面入口如下，路径各管一件事：

| 路径 | 页面 | 作用 |
| --- | --- | --- |
| `/` | 工作台首页（`home.html`） | 深色工作台：左侧品牌/新建对话/智能报告/历史会话，主区 Banner + 报告模板卡片、我的收藏、历史报告抽屉 |
| `/chat` | 通用问答落地页（`chat.html`） | 大输入框直接聊天；报告生成是其中一个工具，城市芯片是报告快捷方式 |
| `/chat?c=<会话id>` | 通用问答会话（`chat.html`） | 普通问答的多轮会话；生成报告后同一会话里出现报告任务卡与右侧预览 |
| `/new?city=长沙市` | 新建报告页（`index.html`） | 表单（城市/日期/自定义框架）+ 生成流程说明两栏，点「生成报告」提交任务 |
| `/chat/<id>` | 完整报告页（`chat.html`） | 实时步骤 + 产物浏览，也是「历史会话」的落点 |

「新建对话」和「智能报告」是通的：

- 「新建对话」进入 `/chat` 落地页：「小合，随时开工」大输入框，直接输入任何问题
  （如「你好」「长沙今天空气质量怎么样」）就是普通问答：用户气泡 + 小合回答，
  底部继续多轮对话，URL 变为 `/chat?c=<会话id>`，刷新可恢复；
- 城市快捷芯片是报告的快捷方式：日报芯片把「请生成 XX 市 YYYY-MM-DD 的环境空气质量日报」
  作为一条普通消息发给小合，周报芯片把「请生成 XX 市 YYYY-MM-DD 至 YYYY-MM-DD 的
  空气质量周报」发出去；小合调用 `generate_air_quality_report` 工具启动后台报告，
  回复里给出完整报告链接，同时在当前会话里挂出报告任务卡，进度实时更新；
- 点模板卡片（或收藏卡片）弹出配置窗：日报模板显示城市 + 分析日期，周报模板
  显示城市 + 统计开始/结束日期（默认最近一个完整周）；大纲内容要求、报告格式要求
  默认由模板填充，可改语言风格、版式、篇幅，计数器实时更新；点「生成报告 →」先创建
  会话并跳转 `/chat?c=<会话id>`，这条需求随即通过通用问答接口 `/api/chat` 发给小合，
  小合调用 `generate_air_quality_report` 工具启动报告（报告类型、日期区间、大纲/格式/
  篇幅原样作为工具参数传入）；蓝色需求气泡展示报告要求，下方就是任务卡，
  与在对话里让小合生成完全一致；
- 模板区同时列出每个城市的「环境空气质量日报」和「环境空气质量周报」两张卡片，
  搜索框按模板标题过滤；收藏只作用于日报模板；
- 需要从零维护框架时，用「大纲写作」页的按钮进入 `/new`；
- 收藏存在 `localStorage`（`wb.favorites`），默认收藏前两个城市；
- 「历史会话」按钮展开侧栏最近 8 条，「我的报告」或 `/?history=1` 打开右侧抽屉列出
  全部报告（标题/日期/状态/字数/创建时间）；有会话记录的报告点击进入
  `/chat?c=<会话id>` 继续对话，早期没有会话的报告退回 `/chat/<id>` 报告页。

通用问答（`/chat?c=<会话id>`）的智能体带三类能力：本地 shell / 文件读取、MCP 数据工具、
`generate_air_quality_report` 报告工具。提问空气质量数据时它会调 MCP 取数、用 python
聚合落盘档案后只回结论；要求生成报告时它启动后台报告并回链接。会话记录写入
`output/chats/<会话id>/chat.jsonl`，同一个会话内串行回答；生成过报告的会话会记录
`link.json`，后续追问自动读取该报告的统计与章节作答。

报告任务卡在会话里每 1.2 秒轮询 `/api/reports/{id}`：

- 需求气泡原样展示报告名称、大纲内容要求和格式要求（从模板配置窗发起时）；
- 任务卡顶部是「● 正在处理 / 已完成」和实时耗时（`耗时 X 分 Y 秒`），
  卡内先列思考要点（读取技能、取数、统计、撰写、排版），当前动作高亮；
  下面按实际执行列出任务项：数据取数（日报/周报接口调用，补充分析时聚合 MCP
  调用）、统计汇总、逐章撰写、文档排版各一条。任务项可展开查看
  调用与耗时；进行中的任务黄色「正在执行」，完成后变「已完成」，
  标题旁计数为 `X / N 已完成`，全部完成后卡片自动收起；
- 「生成内容」卡跟随生成过程更新：每写出一章就渲染该章正文、表格、表注，
  标注「已写 N 章」和当前阶段；多章后可点「第 N 章」切换查看，写完后自动收起，
  点标题可重新展开。模型用 Write/Edit 写章节时，后端会把工具参数里的正文落到
  `work/live_stream.json`（`Edit` 按 old→new 预演整章），章节文件落盘前前端就能
  看到草稿逐字显示，活跃时约 350ms 刷新、内容按新增字数渐进展开；文件写完后自动
  切换为正式章节。表格与 Word/预览同一套模板样式（全网格黑线、白底表头、无填色）；
- 完成后出现产物卡片（报告文档、下载 Word、下载 PDF（导出格式为 pdf 时）、
  报告章节、统计图表），右侧「报告文档」面板直接渲染 Word 版式预览，章节和图表
  可切换；面板可收起/展开；章节面板里的表格同样按日报模板样式渲染；
- 会话底部的追问输入框（类似 DeepSeek）在报告完成后继续可用：Enter 发送、
  Shift + Enter 换行，先出现「正在思考」气泡，回答写入会话 `chat.jsonl`，
  刷新页面后按时间顺序恢复；报告生成中提交会提示稍后再问；
- 卡片底部「查看完整报告 →」进入 `/chat/<id>` 独立报告页（报告页有独立追问记录）；
- 页头有「返回工作台」和「历史会话」两个链接，问答会话即历史会话。

### 日报模板：两章两表

默认模板对齐《长沙市环境空气质量日报》的 Word 版式：红色标题、居中期号（按当年
第几天）、右对齐加粗日期、红色通栏分隔线，正文两章，第一章两张表，文末落款。两张表
统一为官方表格样式：全网格黑色边框、白底表头、数值居中、无 AQI/变化幅度填色；
表 2 两层表头合并；表题加粗居中、表注黑色；两张表都带「全市」汇总行。中文用
宋体/仿宋/黑体，英文和数字统一 Times New Roman。配置窗的
大纲每章只给一句话方向，具体分段是技能内部按模板展开的默认写法：

| 章节 | 大纲默认的一行 | 技能默认展开 |
| --- | --- | --- |
| 一、空气质量总体情况 | 概述当日天气形势、AQI 等级与首要污染物、六参数浓度与站点差异，附六参数表 | 天气形势（三个组分站气温/湿度/风速/静稳站时/主导风向，由模型概况）；AQI、等级、首要污染物；六参数日均、站点差异、超标项与占标率；日内变化与峰值时刻；表 1 六参数浓度及 AQI + 表注 |
| 二、高值分析 | 分析高值站点、时段、持续时间和峰值，结合气象条件判断成因 | 基于内网高值接口（原样落盘 + 自动摘要）：过程演变、扩散条件、组分与二次转化、主控因素与证据缺口，350~600 字 |

日报数据全部来自原始监测接口：`fetch_daily_data.py` 取 9 个国控站六参数和
三个组分站的气象要素，`fetch_high_value.py` 取内网 `http://10.0.3.131:8010/daily_report`，
`daily_stats.py` 算出日均、O₃-8H、AQI、等级、首要污染物、峰值时次与天气概况，
并直接给出表 1 的 Markdown。这只是基础口径：用户问到比值、同比、超标天数、风向频率、
任意时段对比这类指标时，模型复制 `custom_analysis_example.py` 自己写脚本，
用 `analysis_kit` 的统一口径算，结果落 `work/stats/<名字>.json`，图和表都由这份结果生成。章节骨架由 `render_daily_chapters.py` 按 `spec.json`
的 outline 生成，**正文全部由模型撰写**，写完用 `--check` 复核表 1、落款和
「待撰写」占位。高值接口只在 `10.0.3.131` 内网可达，连不上时脚本直接报错、
流程中断，不用本地数据降级，也不生成替代的高值结论。
本期数据不含上年同期与全年累计，同比表（原表 2）不生成。
日报默认只写文字和表 1，不配图；需要图时在对话里明确说「画一张……」。
换接口、站点或 token 只改 `skills/air-quality-report/config.json`；
非日报的自定义分析仍可用 `scripts/air_source.py` 读 `work/mcp_raw/` 档案。

### 周报模板：六章三表

`skills/air-quality-weekly-report/` 是独立的周报技能，请求
`weeklyReport/getWeeklyReportData`（参数 `areaId`、`startTime`、`endTime`），
按下列固定大纲出稿：

| 章节 | 数据来源 | 展开内容 |
| --- | --- | --- |
| 一、空气质量总体情况 | 周报接口 `paragraph1`、`paragraph2`、`table1` | 优良天数/优良率 + 主要污染物周均 + 表 1（7 天 + 周均值） |
| 二、气象条件及站点空气质量排名情况 | 气象：三个组分站逐小时气象（自研出图与正文，替代接口 `paragraph3`）；排名：周报接口 `paragraph4`、`paragraph5`、`table2` | 气象条件 + 图 1（三站气象要素）、站点排名、分项高值站点 + 表 2（9 站 + 全市） |
| 三、组分分析（所有组分站） | 3.1 平台组分重构接口（八类逐小时 + 周均）；3.2 两个组分站 VOCs 分类（自研）+ 周报接口 `paragraph6`、`paragraph8`（O₃ 概述） | 引言 + `3.1 颗粒物组分分析`（图 2）+ `3.2 光化学组分分析`（图 3，VOCs 分类浓度与 O₃） |
| 四、高值溯源分析 | 内网 `daily_report`：`conclusion`、`weekly_table` | 模型基于过程素材撰写正文 + 表 3（站点 × 源类 × 7 天） |
| 五、污染成因综合研判 | 内网 `daily_report`：`cause_analysis` | 去掉自带章标题后按行成段 |
| 六、下周重点工作建议 | 内网 `daily_report`：`next_week_suggestions` | 去掉自带章标题，`6.1`~`6.4` 作三级标题 |

Word/PDF/预览都按周报模板排版：红头标题、期号（默认 ISO 周）、右对齐日期区间、
红色分隔线、六章三表。第一章、第二章站点排名与 3.2 的 O₃ 概述用周报接口的
定稿文本，技能不做改写或重算。

第二章气象条件：不再用接口 `paragraph3`（气温字段常缺、风向未知），改为
`fetch_meteo_data.py` 取三个组分站逐小时气温/湿度/风速/风向/气压/降水量
（`work/meteo/*.json`，降水编码 `a06001`），`make_meteo_charts.py` 出
`charts/meteo_components.png`（每站一幅：温湿曲线 + 风速浅灰面积 +
降水量红柱 + 气压线，图 1），`meteo_analysis.py` 用同一份数据
生成正文（`work/stats/meteo.json`），固定四段：三站天气概况、逐站差异、
与 PM₂.₅ 高值小时的对应、扩散条件总体评价（含周累计降水）。三步都要在
`render_weekly_chapters.py` 之前跑完，正文与图上数字逐位一致。
图号由脚本按出现顺序自动生成：图 1 气象、图 2 组分重构、图 3 烃类占比，
后续新增图从图 4 顺延，不要手工改图号。

3.1 颗粒物组分分析：接口的 `paragraph7` 不再进报告。八类组分直接取平台
「组分重构」接口（`component_api`，`PMGroupControl/componentReconstruction`）：
`fetch_component_recon.py` 落 `work/component_recon/*.json`（`chart1` 逐小时浓度、
`chart3` 周均浓度、`PM25` 实测折线），与平台重构图、官方周报完全同口径；
`fetch_component_data.py` 同时取三个组分站原始离子/OC-EC/无机元素，供无机元素
占比与铁锰突增识别用。`make_component_charts.py` 出
`charts/component_reconstruct.png`（图 2，每站一行：逐小时堆叠柱 + PM₂.₅ 实测折线、
周均占比饼图），`component_analysis.py` 用同一份数据生成 3.1 正文
（`work/stats/component_pm.json`），所以正文里的占比、浓度与图上饼图、堆叠柱
逐位一致。重构接口不可用时退回 `config.json` 里 `reconstruct` 的系数本地重构
（占比可能差 1~3 个百分点，回复里要注明兜底口径）。正文固定两段，写法对齐官方周报的分析角度：
第一段按「全市八类组分平均占比排序（硝酸盐/有机物/铵盐……）→ 有机物占比最高的
站点及其领先幅度、其余站点首要组分、硫酸盐与铵盐的站间差异 → 无机元素中硫、钾、
铁及硅、钠的构成 → 有机物与 SNA 合计、城区 OC/EC 区间」；
第二段识别周内最明显的一次浓度抬升过程（峰值日、起止时刻、前一日基准），给出
全市重构浓度增幅与抬升量、增长最快的组分及抬升最大的站点，据此判定二次型传输，
再补元素碳异常增长（移动源一次排放）与铁、锰元素短时突增（工业源特征）两类证据。
没有合格过程时（峰值出现在统计期首日、增幅不足 30% 或时长不足 6 小时）退化为
周均/峰值趋势描述。所有数字都由数据算出，不调模型。

3.2 光化学组分分析：接口只保留 O₃ 概述（`paragraph8`），接口里讲 VOCs 分类的
段落不进报告（那是高新区天瑞那一套口径，站点也不是这两个）。VOCs 改由两个
组分站自研：`fetch_voc_data.py` 取高开区环保局、开福区方舱站逐小时分类浓度与
56 个 GC 物种（`work/voc/*.json`；请求里带 GC 物种编码后，`getDataPage` 会直接附带
烷烃/芳香烃/烯烃/炔烃/OVOCs/甲醛 的汇总值，站点没有设备时返回 `-`），
`make_voc_charts.py` 出 `charts/voc_components.png`（图 3，两站各一幅：
分类堆叠柱 + O₃ 右轴红线），`voc_analysis.py` 生成 3.2 正文
（`work/stats/voc.json`），固定三段，写法对齐官方周报：①全市 VOCs 与 OFP 平均浓度、
五类烃类占比排序（甲醛并入 OVOCs，与官方口径一致）；②两个高值时段的 VOCs/OFP
增幅、分类别增长量与增幅、两阶段 OFP 主导类别对比；③物种排名（浓度口径与
OFP 口径）与来源研判（移动源、溶剂使用类工业源）。OFP = 物种浓度 × MIR，
物种与系数维护在 `voc_mir.json`，不写死在脚本里。三步同样在
`render_weekly_chapters.py` 之前跑完。

第四~六章改取内网分析服务 `http://10.0.3.131:8010/daily_report`（整周区间，
`stations` + `start_date`/`end_date` + `access_token`，另需 `api-key` 头）：
`fetch_high_value.py` 原样落盘响应，`high_value_stats.py` 整理出逐条高值过程、
聚合素材、表 3 行（`work/stats/high_value.json`）以及第五、六章正文。
第四章正文由模型基于这些素材撰写（3~5 段，覆盖总量与构成、点位与时段、
典型过程演变、源类判定与证据边界、与气象/组分/站点排名的印证、管控指向），
脚本只负责表 3 和写作提示；接口不通时流程中断，不退回周报接口的旧高值口径。

表 3 名为「表 3 …长沙市高值过程统计表」，源类列里颗粒物那一组行写作 `颗粒物`。
版式由「颗粒物高值」是否带源类分解自动判定：带分解（既有组分站又有国控站）用两层——
`颗粒物` 在源类列纵向合并、其下七类源逐行、总计纵向合并；没有分解（只有国控站）
只保留「臭氧」和「颗粒物」两行，源类横跨两栏。表下注明：总计是过程次数，
未判定源类型的过程计入总计、不计入各源类行。需要旧模板那种「七类源全铺」的
九行版式时，把 `config.json` 的 `table3.flat_keep_sources` 置为 `true`（默认 `false`）。
首页模板区有独立的「{城市}环境空气质量周报」卡片，配置窗按统计开始/结束日期
选周（默认最近一个完整周），对话落地页也有周报快捷芯片。周报生成时 `spec.json`
带 `report_type: "weekly"`、`start_date`、`end_date`，报告页头显示日期区间，
追问与修订沿用同一套周报技能。
周报技能的 `config.json` 自带 url、token 和 areaId，不读取日报技能或其他外部配置，
整个目录可以直接搬到另一个智能体使用。

### 预测预警技能（air-prediction-warning）

`skills/air-prediction-warning/` 是独立的预测预警技能：**不调用内网 daily_report /
air_prediction 服务**，而是直接请求平台原始监测数据分页接口取六参数逐小时值，
在本技能内重写两套逻辑：

- 预警识别（对照 `/daily_report`）：高值过程（PM2.5>60、O₃>160）、三因子预警状态机
  （触发带/趋势带/上升量/结束线/解除线）、预警卡片（high/tracking/none/no_data、
  峰值、next_value）、站点过程叙述；
- 下一小时预测（对照 `/air_prediction`）：近 7 天同一整点 + 最近 3 小时趋势、
  斜率限幅衰减、历史可用时向均值回归、区间半宽取 std/斜率/10% 最大值、
  按阈值判 warn/watch/ok/no_data，支持逐站与区域均值两种口径。

四步脚本（`fetch_hours` → `predict_engine` → `warning_engine` → `build_context`）
可一条 `run_all.py` 跑完，产出 `warning_context.md` / `.json`（总体态势、分因子预警态势、
过程明细、下一小时预测、规则研判建议、数据完整度），由模型据此在对话里作答。
全部按规则计算，不调用大模型，也不生成 Word/PDF 文档；接口、token、站点、阈值、
预警规则、预测参数都在技能自己的 `config.json`。

### 自由报告技能（mcp-data-report）

`skills/mcp-data-report/` 是「数据 → 报告」的通用技能，不绑定业务和固定模板：
MCP 取数（系统自动落盘）→ 智能体自己写 python 聚合档案 → 自己写章节、图表与导出代码。

技能目录只有 `SKILL.md` 和 `requirements.txt`，**不含任何脚本**：分析、画图、Word/PDF
导出都由模型按当次数据自己写代码。`SKILL.md` 只规定质量线——图表要专业（尺寸/DPI/
坐标轴/配色/标注/图注）、排版要清晰（封面/目录/表题表注/行距/页码），以及平台需要的
`preview.html` / `spec.json` / `status.json`。

早期版本的工具已移到 `tools/mcp-data-report-scripts/`（`inspect_dump.py` 看档案结构、
`export_report.py` 默认排版、`check_report.py` 交付自检），仍可单独运行，但技能不再依赖。

对话里说「用这批数据出一份分析报告，Word 和 PDF 都要」即可触发；标准日报/周报
仍走 `air-quality-report` / `air-quality-weekly-report` 的定稿模板。

### 技能可独立搬到其他智能体的沙箱

`skills/air-quality-report/` 是自包含单元，只依赖 Python + 文件系统 + 日报接口，
不 import `mcp_server`、`report_service` 或前端代码（`air_source.py` 只读报告目录下的
`work/mcp_raw/*.json`）。搬到别的智能体时：

1. 整个目录拷进对方的 skills 目录，`pip install -r requirements.txt`；
2. 改 `config.json` 的 `url` / `token` / `areaId`；
3. 脚本都只认 `--report-dir`，报告目录可以是沙箱里的任意可写路径，
   `output/reports/<id>` 只是本仓库的约定。

周报技能 `skills/air-quality-weekly-report/` 同样自包含：配置、token、模板脚本都在
自己目录内，不读取日报配置，也不 import 宿主代码，可以单独拷走运行。

宿主自己的 `start_report_revision`、`query_air_quality` 属于可选增强：
没有前者时按 SKILL.md 用 `cp -r` 复制新版本目录；日报取数完全不依赖后者。

### 报告是模型自主执行的，也能在对话里改

生成报告不是固定流水线：智能体带 Bash / Write / Edit 和 MCP 工具，按 `spec.json`
和用户要求自行决定取哪些数据、画哪些图、章节怎么组织；技能里的默认取数组合和
4 张图只是建议。数据纪律保持不变：原始档案由系统落盘，只能通过 python 聚合后使用，
禁止直接读 `work/mcp_raw/`。

报告生成完成后，可以直接在同一个会话里要求修改，例如：

- 「再增加一章，写站点差异和传输影响」：智能体先按新章节需要的时间窗通过 MCP
  补取数据、重跑统计，再新建 `chapters/NN-*.md`，同步 `spec.json` 的 `outline`，
  重跑 `build_docx.py` / `build_preview.py`；
- 「把第三章的图换成 O3 午后过程」：写自定义 matplotlib 脚本生成 PNG 到 `charts/`，
  替换章节里的引用后重新构建；
- 「删掉核查建议这一章」：删除章节文件、重排序号并重建 Word 与预览。

修改会直接落到原报告目录；接口在检测到产物变化时返回 `updated: true`，
前端自动刷新任务卡、章节/图表清单和预览。只提问不改文件时 `updated` 为 `false`。

智能体拥有命令与写文件能力，部署到服务器时请放在独立沙箱/容器里运行，
只挂载项目和 `output/` 目录，限制网络与系统权限，避免 `.env` 等凭证被读取。
本轮对话里的智能体仍会遵守「只改当前报告目录」的提示约束，但沙箱是最终边界。

### API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/` | 工作台首页（模板 / 收藏 / 历史会话） |
| GET | `/chat` | 通用问答落地页（不带会话时进入大输入框） |
| GET | `/chat?c=<会话id>` | 通用问答会话页（刷新恢复历史） |
| GET | `/new` | 新建报告页面（支持 `?city=` 预选城市） |
| GET | `/chat/{id}` | 智能体问答页（步骤 / 产物 / 右侧内容面板） |
| GET | `/api/chat/{session_id}` | 读取通用问答会话（`chat.jsonl`）与关联的 `report_id` |
| POST | `/api/chat` | 通用问答（`{"session_id"?: "...", "message": "...", "kind"?: "report"}`），返回 `session_id` / `reply` / `report_id` / `updated` |
| POST | `/api/chat/sessions` | 创建空会话，返回 `session_id` / `url`；模板配置窗用它先跳转再发消息 |
| GET | `/api/health` | 数据源 / 模型是否就绪 |
| GET | `/api/template?city=长沙市&report_type=weekly` | 城市列表、日期范围、默认框架；`report_type` 取 `daily`（默认）或 `weekly`，周报额外返回 `default_period` |
| POST | `/api/reports` | 提交报告任务，立即返回 `id` |
| GET | `/api/reports` | 历史报告摘要列表 |
| GET | `/api/reports/{id}` | 状态、进度、结果、产物路径 |
| GET | `/api/reports/{id}/live` | 生成中的实时快照：状态、耗时、思考要点、任务项（含每次 MCP 调用的入参/条数/耗时）、已写章节的模板 HTML，以及正在写入的 `draft` 草稿 |
| DELETE | `/api/reports/{id}` | 删除报告；有关联会话时连同 `output/chats/<会话id>` 一起删除，生成中的报告拒绝删除 |
| GET | `/api/reports/{id}/chat` | 读取追问历史（`chat.jsonl`） |
| POST | `/api/reports/{id}/chat` | 提交追问或修订（`{"message": "..."}`），返回回答与 `updated`（产物是否变化） |
| GET | `/api/reports/{id}/preview` | 跳转到 `preview.html` |
| GET | `/api/reports/{id}/docx` | 下载 `report.docx` |
| GET | `/api/reports/{id}/pdf` | 下载 `report.pdf`（`export_format=pdf`） |
| GET | `/files/{id}/<path>` | 报告目录内的静态文件（图表等） |

提交示例：

```bash
curl -X POST http://127.0.0.1:10249/api/reports \
  -H 'Content-Type: application/json' \
  -d '{
    "city": "长沙市",
    "date": "2026-11-01",
    "framework_text": "# 长沙市环境空气质量日报\n\n## 一、空气质量总体情况\n...",
    "format_requirements": "语言专业、简洁。先结论，后分析。",
    "word_limit": 1500,
    "export_format": "word"
  }'
```

`framework_text` 里以 `##` / `一、` / `1.` 开头的短行会被解析成章节（`outline`），
每章下面的普通段落作为该章提示词；标题行（`#`）只用于封面标题。

周报把 `report_type` 设为 `weekly`，用 `start_date` / `end_date` 指定统计周；
省略 `start_date` 时按结束日期往前推 6 天，`date` 自动等于结束日期：

```bash
curl -X POST http://127.0.0.1:10249/api/reports \
  -H 'Content-Type: application/json' \
  -d '{
    "city": "长沙市",
    "report_type": "weekly",
    "start_date": "2026-10-26",
    "end_date": "2026-11-01",
    "export_format": "word"
  }'
```

不传 `framework_text` 时使用周报的六章默认大纲（空气质量总体情况、气象条件及站点
排名、组分分析、高值溯源、污染成因综合研判、下周重点工作建议）。

报告生成完成后可以追问：

```bash
curl -X POST http://127.0.0.1:10249/api/reports/<id>/chat \
  -H 'Content-Type: application/json' \
  -d '{"message": "PM2.5 峰值出现在几点？浓度是多少？"}'
```

同一报告内的追问串行执行（per-report 锁），回答基于报告文件，不直接读原始档案；
要求增删章节/补图时会先调用 `start_report_revision` 复制出新版本报告目录，只在
新目录里修改并重跑构建，原报告目录保持不动；返回里的 `updated` 表示产物是否变化，
`report_id` / `url` 指向新版本（会话会自动切换到新版本）。`GET` 同一个路径可读取完整历史。

通用问答：

```bash
curl -X POST http://127.0.0.1:10249/api/chat \
  -H 'Content-Type: application/json' \
  -d '{"message": "长沙今天空气质量怎么样？"}'
```

首次调用返回 `session_id`，继续追问把它带上即可复用上下文；同一会话串行回答。
要求生成报告时，智能体调用 `generate_air_quality_report` 工具启动后台报告，
返回里带 `/chat/<id>` 链接，当前会话则通过 `report_id` 挂出任务卡。

模板配置窗走的也是通用问答，只是先把需求当成一条普通消息发出去：

```bash
# 1) 创建空会话，拿到跳转地址
curl -X POST http://127.0.0.1:10249/api/chat/sessions

# 2) 在会话里发送模板需求，小合会调用 generate_air_quality_report 工具
curl -X POST http://127.0.0.1:10249/api/chat \
  -H 'Content-Type: application/json' \
  -d '{
    "session_id": "<会话id>",
    "kind": "report",
    "message": "请生成《株洲市环境空气质量日报》，城市：株洲市，日期：2026-11-10。\n\n【大纲内容要求】\n一、总体概况\n先给结论。\n\n【报告格式要求】\n语言专业、简洁。\n\n正文篇幅约 1500 字。"
  }'
```

返回里带 `report_id`，一个会话关联一份报告；后续追问由会话智能体读取该报告作答。

### 报告目录

```
output/reports/<YYYYMMDD-HHMMSS-xxxx>/
├── spec.json                 # 本次任务单（城市/日期/章节/字数/格式要求）
├── status.json               # 状态与进度（queued/running/succeeded/failed）
├── agent.log                 # 智能体日志（按报告隔离，含 AgentScope 日志）
├── agent_reply.md            # 智能体最终回复
├── chat.jsonl                # 追问记录（一问一答各一行，刷新后回放）
├── work/mcp_raw/             # MCP 原始档案 + index.jsonl（一次调用一行）
├── work/stats/summary.json   # 唯一统计口径（所有数字来源于此）
├── chapters/01-*.md ...      # 逐章 Markdown
├── charts/*.png              # 趋势/逐小时/站点排名/占标率
├── report.docx               # Word（表格 + 图片 + 页码）
├── report.pdf                # PDF（export_format=pdf 时生成）
├── preview.html              # 独立预览页
└── report.json               # 前端展示用元信息 + 章节 HTML/Markdown
```

通用问答会话目录：

```
output/chats/<YYYYMMDD-HHMMSS-xxxx>/
├── chat.jsonl                # 一问一答各一行（刷新后回放）
├── link.json                 # 关联报告（report_id），一个会话一份
└── mcp_raw/                  # 该会话里 MCP 工具调用的原始档案 + index.jsonl
```

### 报表相关环境变量

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `REPORT_HOST` | `127.0.0.1` | 监听地址；对外提供就改 `0.0.0.0` |
| `REPORT_PORT` | `10249` | 端口 |
| `REPORT_CONCURRENCY` | `2` | 同时生成几份报告 |
| `REPORT_TIMEOUT` | `1200` | 单份报告超时（秒） |
| `CHAT_TIMEOUT` | `300` | 报告内单次追问回答超时（秒），含修订章节与重跑排版 |
| `GENERAL_TIMEOUT` | `300` | 通用问答单次回答超时（秒），含取数与统计 |

### 报表验收

```bash
# 1) 任务成功、三个产物齐全
curl -s http://127.0.0.1:10249/api/reports/<id> | python -m json.tool

# 2) MCP 档案数 = 调用次数（默认 10）
wc -l output/reports/<id>/work/mcp_raw/index.jsonl

# 3) 统计口径只有一份
cat output/reports/<id>/work/stats/summary.json

# 4) Word 结构（表格/图片数量）
.venv/Scripts/python -c "from docx import Document; d=Document('output/reports/<id>/report.docx'); print(len(d.tables), len(d.inline_shapes))"
```

页面侧确认：

- [ ] `/` 是深色工作台（品牌「小合」）：左侧栏含新建对话、智能报告、历史会话，
      主区为「AI智能报告 你的得力助手」Banner，模板卡片与收藏可按城市过滤
- [ ] 点「新建对话」进入 `/chat` 落地页：「小合，随时开工」标题、大输入框、
      城市芯片 + 历史报告芯片，不出现城市/日期选择器
- [ ] 在 `/chat` 输入「你好」发送：进入普通问答，URL 变为 `/chat?c=<会话id>`，
      小合正常回答；继续追问能带上下文，刷新后对话按顺序恢复
- [ ] 问「长沙今天空气质量怎么样」：小合调用 MCP 取数并回聚合结论，不贴原始记录
- [ ] 点城市芯片：消息进入通用问答，小合启动报告并回链接；当前会话立刻挂出报告任务卡，
      步骤实时推进，完成后产物卡片与右侧面板可用
- [ ] 点模板卡片弹出配置窗：日报模板标题为「生成{城市}环境空气质量日报」，
      大纲/格式有默认值，输入时计数器跟着变，切换城市后模板内容同步刷新
- [ ] 首页模板区同时有日报和周报卡片；点周报卡片，配置窗只显示「统计开始 / 统计结束」
      两个日期（默认最近一个完整周的周一和周日），篇幅默认 3000 字，大纲为六章
- [ ] 周报生成后 `spec.json` 带 `report_type: "weekly"`、`start_date`、`end_date`；
      报告页头显示城市和日期区间，任务项第 1 步为「周报数据 1 次」；六章依次为
      空气质量总体情况、气象条件及站点排名、组分分析、高值溯源、污染成因综合研判、
      下周重点工作建议，三张表为周报模板样式
- [ ] 在周报对话里要求新增一章：复制出新版本周报，`report_type` 仍为 weekly，
      只在新目录改 `chapters/` 与 outline 并重建 Word/预览，原报告不变
- [ ] 大纲默认两章：空气质量总体情况 / 高值分析；每章下面只有一句话方向，
      不把分段和表格预先写死（详细分段由技能按模板展开）
- [ ] 日报取数产出 `work/daily_data.json`（9 个国控站 24 小时六参数 + 三个组分站
      气温/湿度/风速/风向）、`work/high_value.json`（内网高值接口原样响应）、
      `work/stats/daily_stats.json`（日均、AQI、等级、首要污染物、峰值、天气概况、表 1）
- [ ] 内网高值接口不可达时报告流程中断并如实报错，不生成用本地数据凑出来的高值结论
- [ ] 第二章由模型撰写：覆盖过程演变、扩散条件、组分与二次转化、主控因素，
      用研判语气、不编造数字，所有数字都能在 `work/stats/` 素材中追溯到
- [ ] 在大纲末尾加「三、管控建议 / 分析今日空气质量管控建议」再生成：报告出现
      第三章，内容依据当日超标项、站点排名、峰值时段、源判定和风向给出管控措施，
      数字与 `work/stats/daily_stats.json` 一致
- [ ] 生成后 Word 与预览版式对齐模板：红色标题、居中期号、右对齐加粗日期、红色通栏分隔线，
      第一章含表 1 及表注，文末只有一条落款；表 1 为全网格黑线、白底表头、
      数值居中，9 站 + 全市行，数值与 `work/stats/daily_stats.json` 完全一致
- [ ] 点配置窗的「生成报告 →」进入 `/chat?c=<会话id>` 新对话界面：需求经 `/api/chat`
      交给小合并调用报告工具；蓝色需求气泡原样展示报告名称与大纲/格式要求，
      下方任务卡显示「正在处理 + 耗时」和 `X / N 已完成`，可折叠展开
- [ ] 任务项按 4 步出现：数据取数（日报接口调用，展示接口/次数）、
      统计汇总、逐章撰写、文档排版依次变为「已完成」，进行中的一项黄色
      「正在执行」；完成后任务卡自动收起，计数为 N/N
- [ ] 报告生成请求的助手回复与任务卡合并在同一个窗口：不再出现「已开始生成」
      独立气泡和任务卡两张卡；刷新会话后仍保持单卡
- [ ] 报告完成后在会话底部继续追问（Enter 发送、Shift + Enter 换行），先显示「正在思考」
      再替换为中文回答，数字与报告一致；刷新页面后对话与任务卡按原状态恢复
- [ ] 接着说「新增一章『管控意见』……」或「删除某一章」：小合先复制出新的版本报告，
      只在副本改 `chapters/` 与 `spec.json` 大纲（不重跑章节重建脚本），新增章节按
      该章要点用接口数据补写、删除后文件重新编号，重建 `report.docx` / `preview.html`，
      回复「报告已更新」；原报告目录和产物保持不变，会话/页面切到新版本
- [ ] 图表也按需生成：可以说「画一张逐小时 O3 曲线」或「去掉某张图」，
      不依赖固定模板或固定脚本
- [ ] 「历史会话」/「我的报告」列出历史报告；生成的报告点击后进入 `/chat?c=<会话id>`
      的问答界面（气泡 + 任务卡），没有会话的旧报告进入 `/chat/<id>`；`/?history=1` 直接展开
- [ ] 悬停「历史会话」条目或「我的报告」卡片右侧出现 ×，点击即删除报告与关联会话
      （无二次确认弹窗），列表立即更新；生成中的报告删除会提示稍后
- [ ] 任务卡顶部耗时每秒刷新（`耗时 X 分 Y 秒`），完成/中断后不再增长；
      思考要点当前动作高亮，历史动作置灰
- [ ] 生成过程中「生成内容」卡在首章写出后立即显示正文，随章节增加更新
      「已写 N 章」，可切换第 1..N 章；表格无边框、AQI 按等级填色、变化幅度绿底，
      与 Word 模板一致；生成完成后该卡自动收起
- [ ] 完成后出现产物卡片（Word 必选，导出格式为 pdf 时多一张「下载 PDF」）；
      点击「报告文档 / 报告章节 / 统计图表」右侧面板切换到对应内容，章节正文能
      显示表格和图片，章节表格样式与预览/Word 一致
- [ ] 导出格式选 PDF 时：任务完成后 `report.pdf` 存在，产物卡片可下载 PDF，
      正文与 Word 版一致（红头标题、两张表、落款）
- [ ] 追问「新增一章分析 O3 午后变化」时，智能体重新请求日报接口（或按需调
      `query_air_quality` 补逐小时数据），同步 `spec.json` 的 outline 并重建产物
- [ ] 右侧面板可收起/展开；「下载 Word」能拿到 `report.docx`
- [ ] 历史报告库能看到刚生成的报告，点击进入同一个问答页
- [ ] `agent.log` 非空，失败时能看到具体阶段和错误

## 接到自己的 MCP / 平台

只改 `.env`：

```bash
MCP_URL=https://<host>/datahubApi/datahubMcp/sse
MCP_NAME=oceanTools
MCP_HEADERS={"Authorization": "Bearer xxx"}
MCP_TIMEOUT=300
MCP_EXEC_TIMEOUT=600
```

工具名会变成 `mcp__oceanTools__<平台工具名>`。**两个技能里的工具名都要同步改**
（`skills/ocean-data-analysis/SKILL.md` 与 `skills/air-quality-report/SKILL.md` 第 0 步），
否则模型找不到工具。空气质量工具对应 `list_air_cities` / `query_air_quality`，
平台侧若用不同名字，只改技能文档，脚本不用动。

## 搬到正式项目（general_agents_as）

1. `utils/mcp_dump.py` 整文件复制进正式项目 `utils/`（不依赖本 demo 的任何模块）；
2. `main.py` 的 `build_mcps()` 里把 `MCPClient(...)` 换成
   `DumpingMCPClient(..., dump_cfg=DumpConfig(host_dir=..., visible_root=...))`，
   本地模式和沙箱模式共用这一处；
3. 沙箱模式：`host_dir = session_dir / "work" / "mcp_raw"`，
   `visible_root = "/workspace/work/mcp_raw"`（就是本 demo `utils/sandbox.py` 的写法，
   连同 `ContainerPathSkillLoader` 一起抄，技能 `<dir>` 才会换算成容器路径）；
4. 技能放进 `skills/`，把 `SKILL.md` 第 0 步的工具名换成平台侧的实际工具名。

## 验收清单

- [ ] `python check_dump.py` 全 PASS（含容器可见性、容器内 analyze.py 两项）
- [ ] `runtime/workspaces/<sid>/work/mcp_raw/index.jsonl` 行数 = 调用次数
- [ ] 打开任一 `.json` 档案，条数与回执里的「格式」一致（不是被截断的残片）
- [ ] 不传 `limit` 时，回执显示「入参改写: 50 → 100000」
- [ ] `MCP_MAX_LIMIT=100000` 重跑，回执从「可能被截断」变「未截断」
- [ ] 容器内 `ls /workspace/work/mcp_raw` 能看到同一批文件
- [ ] 智能体回答里没有任何原始记录罗列，只有聚合数字
- [ ] 让它算一次分组统计，检查是用 `analyze.py` 而不是 `Read` 档案

## 已知边界

- 首次启动要构建/拉取派生镜像，慢（几分钟）；之后命中哈希缓存即秒起。
- 容器每会话一个，空闲不退（demo 没有淘汰逻辑）；反复测试记得清理：
  `docker ps -a | grep agentscope` + 删 `runtime/workspaces/<sid>`。
- 合成数据只用于验证链路，数值没有业务含义。空气质量数据（`air_dataset.py`）同理，
  污染过程是刻意造的演示样本。
- 报表 Web 在宿主机跑，依赖 `.venv` 里的 `fastapi / python-docx / matplotlib / reportlab`；
  MCP 服务端仍要单独启动，否则任务会在取数阶段失败。
- `output/reports/` 不自动清理，历史报告库读的就是这个目录；删目录等于删历史。
- 正文篇幅只做提示：`build_preview.py` 统计正文（不含标题/表格/图注），
  超过 `word_limit` 会打印警告，但不会阻断生成。
- 图表中文依赖系统字体：Windows 用微软雅黑；Linux 容器/服务器缺中文字体时图上会出现方块。
- `agent.log` 按报告隔离（并发时日志不会串），包含 AgentScope 的取数/工具调用日志；
  失败时先看这里再看 `status.json`。
- 中间件拦不到"工具直接抛异常"之前的网络层日志；异常会另存 `.error.txt` 并照常抛给模型。
- 本地模式按平台选命令行工具：Linux/macOS 用 `Bash`（系统 bash），Windows 用内置 `PowerShell`
  （**不需要 Git Bash**，也避开了 `System32\bash.exe` 这个 WSL 空壳）。技能文档里两种写法都给了。
- `index.jsonl` / 档案都是 UTF-8。Windows 下用 `Get-Content -Encoding utf8` 看，
  直接 `Get-Content` 会按 GBK 解码出乱码。
