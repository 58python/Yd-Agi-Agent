# -*- coding: utf-8 -*-
"""演示用 MCP 服务端（FastMCP，SSE 传输）。

启动：
    python -m mcp_server.server

环境变量：
    MCP_HOST       监听地址，默认 127.0.0.1（要给其它机器用就设 0.0.0.0）
    MCP_PORT       端口，默认 10248（被占用时改 10250）
    MCP_MAX_LIMIT  单次返回条数上限，默认 200
                   —— 演示「服务端限制」时把它改掉，就能看到回执里的截断标记变化

三个工具分别覆盖落盘中间件的三类分支：
    query_station_quality  -> 大 JSON（可能触发 limit 截断）/ 空结果 / 报错
    get_area_summary       -> 非 JSON 的 Markdown 文本
    list_datasets          -> 极小 JSON
"""
from __future__ import annotations

import json
import os
import sys
from datetime import date

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError

from . import air_dataset, dataset

MAX_LIMIT = int(os.getenv("MCP_MAX_LIMIT", "200"))

MCP_HOST = os.getenv("MCP_HOST", "127.0.0.1")
MCP_PORT = int(os.getenv("MCP_PORT", "10248"))

mcp = FastMCP(
    "demo-mcp",
    host=MCP_HOST,
    port=MCP_PORT,
    sse_path="/sse",
    streamable_http_path="/mcp",
)


@mcp.tool()
def query_station_quality(
    year: int,
    voyage: str = "夏",
    sea_area: str = "",
    province: str = "",
    param_codes: list[str] | None = None,
    limit: int = 50,
) -> str:
    """查询海水水质监测原始记录（演示用合成数据）。

    返回 JSON 字符串：{"query":{...}, "total": 命中总数, "returned": 本次返回条数,
    "server_limit": 服务端上限, "records": [{mn, year, voyage, sea_area,
    province, param_code, param_name, value, unit}, ...]}。

    参数：
    - year：必填，4 位年份，如 2026
    - voyage：航次，可选 春/夏/秋/冬，默认 夏
    - sea_area：海域，可选 渤海/黄海/东海/南海，不传=全国
    - province：行政区域（省名），不传=不限
    - param_codes：指标编码或中文名列表，如 ["w21002"] 或 ["无机氮"]
    - limit：本次最多返回多少条（服务端还会再按 MCP_MAX_LIMIT 截断）
    """
    if voyage not in dataset.VOYAGES:
        raise ToolError(
            f"voyage 只支持 {'/'.join(dataset.VOYAGES)}，收到 '{voyage}'"
        )
    if sea_area and sea_area not in dataset.SEA_AREAS:
        raise ToolError(
            f"sea_area 只支持 {'/'.join(dataset.SEA_AREAS)} 或留空，"
            f"收到 '{sea_area}'"
        )

    rows = dataset.records(year, voyage, sea_area, province, param_codes)
    total = len(rows)
    effective = max(1, min(int(limit), MAX_LIMIT))
    payload = {
        "query": {
            "year": year,
            "voyage": voyage,
            "sea_area": sea_area or "全部",
            "province": province or "全部",
            "param_codes": param_codes or "全部",
        },
        "total": total,
        "returned": min(total, effective),
        "server_limit": MAX_LIMIT,
        "records": rows[:effective],
    }
    return json.dumps(payload, ensure_ascii=False)


@mcp.tool()
def get_area_summary(year: int) -> str:
    """按海域汇总某年夏季水质评价结果（返回 Markdown 报告文本，不是 JSON）。

    参数：
    - year：必填，4 位年份
    """
    return dataset.summary_markdown(year)


@mcp.tool()
def list_air_cities() -> str:
    """列出空气质量数据覆盖的城市、站点、六参数与日期范围（极小 JSON）。

    报告生成前先调这个工具确认城市名和站点编码，不要凭猜测传参。
    """
    return json.dumps(air_dataset.meta(), ensure_ascii=False)


@mcp.tool()
def query_air_quality(
    city: str,
    start_date: str,
    end_date: str = "",
    granularity: str = "daily",
    param_codes: list[str] | None = None,
    station_codes: list[str] | None = None,
    limit: int = 50,
) -> str:
    """查询城市空气质量常规六参数（演示用合成数据）。

    granularity="daily"（默认）返回「站点 × 指标 × 日」的日均统计：
    {mean, max, min, stat_value, stat, limit, exceed, valid_hours, aqi,
    aqi_level, primary_pollutant}。O3 的 stat_value 是日最大 8 小时滑动均值，
    其余指标是 24 小时均值；AQI 按 HJ 633-2012 简化分段计算。

    granularity="hourly" 返回逐小时原始浓度，字段含 date/hour/value。

    参数：
    - city：必填，如 长沙市（支持城市见 list_air_cities）
    - start_date / end_date：YYYY-MM-DD；end_date 不传等于 start_date
    - param_codes：指标编码或中文名列表，如 ["pm25"] 或 ["PM2.5","O3"]
    - station_codes：站点编码或中文名列表，不传=全部站点
    - limit：本次最多返回多少条；服务端还会再按 MCP_MAX_LIMIT 截断

    条数参考（长沙 9 站）：daily 单参数 7 天=63 条（安全）；
    daily 全参数 7 天=378 条（会被 200 上限截断，按参数拆开取）；
    hourly 单参数 1 天=216 条（超过 200，需按站点拆成 5+4 两批）；
    hourly 全参数 1 天=1296 条（必须按参数和站点拆分）。
    """
    if city not in air_dataset.CITIES:
        raise ToolError(
            f"city 只支持 {'/'.join(air_dataset.CITIES)}，收到 '{city}'"
        )
    if granularity not in ("daily", "hourly"):
        raise ToolError(
            f"granularity 只支持 daily/hourly，收到 '{granularity}'"
        )
    try:
        start = date.fromisoformat(start_date)
        end = date.fromisoformat(end_date) if end_date else start
    except ValueError as exc:
        raise ToolError(
            f"日期格式应为 YYYY-MM-DD，收到 start='{start_date}' "
            f"end='{end_date}'"
        ) from exc
    if end < start:
        raise ToolError(f"end_date({end}) 不能早于 start_date({start})")

    codes = [p["code"] for p in air_dataset.PARAMS]
    if param_codes:
        wanted = {str(c) for c in param_codes}
        unknown = [
            c for c in wanted
            if not any(c in (p["code"], p["name"]) for p in air_dataset.PARAMS)
        ]
        if unknown:
            raise ToolError(
                f"未知指标 {unknown}，可用编码: {', '.join(codes)}"
            )

    if granularity == "daily":
        rows = air_dataset.daily_records(
            city, start, end, param_codes, station_codes
        )
    else:
        rows = air_dataset.hourly_records(
            city, start, end, param_codes, station_codes
        )

    total = len(rows)
    effective = max(1, min(int(limit), MAX_LIMIT))
    payload = {
        "query": {
            "city": city,
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "granularity": granularity,
            "param_codes": param_codes or "全部",
            "station_codes": station_codes or "全部",
        },
        "total": total,
        "returned": min(total, effective),
        "server_limit": MAX_LIMIT,
        "records": rows[:effective],
    }
    return json.dumps(payload, ensure_ascii=False)


@mcp.tool()
def list_datasets() -> str:
    """列出本服务当前可查询的数据集（返回极小的 JSON）。"""
    return json.dumps(
        {
            "datasets": [
                {
                    "name": "station_quality",
                    "tool": "query_station_quality",
                    "granularity": "点位×指标×航次",
                    "fields": ["mn", "year", "voyage", "sea_area",
                               "province", "param_code", "value"],
                    "years": "2018-2026",
                    "max_limit": MAX_LIMIT,
                },
                {
                    "name": "area_summary",
                    "tool": "get_area_summary",
                    "granularity": "海域×年",
                    "format": "markdown",
                },
                {
                    "name": "air_quality",
                    "tool": "query_air_quality",
                    "granularity": "城市×站点×指标×日/小时",
                    "format": "json",
                    "dates": "2024-01-01 ~ 2026-12-31",
                    "max_limit": MAX_LIMIT,
                },
                {
                    "name": "air_meta",
                    "tool": "list_air_cities",
                    "granularity": "城市×站点×指标",
                    "format": "json",
                },
            ],
        },
        ensure_ascii=False,
    )


def _port_in_use(host: str, port: int) -> bool:
    """端口是否已被别的进程监听（同端口只能有一个进程）。"""
    import socket

    probe_host = "127.0.0.1" if host in ("0.0.0.0", "") else host
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.3)
        return sock.connect_ex((probe_host, port)) == 0


if __name__ == "__main__":
    if _port_in_use(MCP_HOST, MCP_PORT):
        print(
            f"[mcp-server] 端口 {MCP_PORT} 已被占用：同一端口只能由一个进程监听。\n"
            f"  - 如果 {MCP_PORT} 是你的智能体 Web 服务，MCP 换一个端口启动：\n"
            f"      MCP_PORT=10250 bash run_mcp_server.sh\n"
            f"  - 如果确实想让 MCP 复用同一个端口，见 README「端口怎么安排」。",
            file=sys.stderr,
        )
        raise SystemExit(1)

    print(
        f"[mcp-server] demo-mcp 启动于 "
        f"http://{MCP_HOST}:{MCP_PORT}/sse "
        f"(单次返回上限 MCP_MAX_LIMIT={MAX_LIMIT})"
    )
    mcp.run(transport="sse")
