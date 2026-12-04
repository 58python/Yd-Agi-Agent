# -*- coding: utf-8 -*-
"""给报告目录打一份版本快照（纯标准库，不依赖任何宿主框架）。

一个报告只有一个目录，修订不新开目录：改之前先快照，快照放 `<报告目录>/versions/`。

用法：
    python scripts/snapshot.py <报告目录>

行为：
1. 把 `<报告目录>` 除 `versions/`、`chat.jsonl`、`agent.log`、`status.json`、`mcp_raw/`
   之外的全部内容复制到 `<报告目录>/versions/<YYYYMMDD-HHMMSS-xxxx>/`；
2. 快照目录内写 `snapshot.json`（snapshot_of / created_at / 文件数），用于溯源；
3. stdout 最后一行是快照目录路径，供后续命令拼接。

只认目录和文件本身，不认识 spec/status/preview 之类的宿主约定，可以整目录搬到任意
智能体框架里使用。
"""
from __future__ import annotations

import argparse
import json
import secrets
import shutil
import sys
from datetime import datetime
from pathlib import Path

SNAPSHOT_DIR = "versions"
SKIP_FILES = ("chat.jsonl", "agent.log", "status.json")
SKIP_DIRS = ("mcp_raw",)


def snapshot_name() -> str:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return f"{stamp}-{secrets.token_hex(2)}"


def count_files(path: Path) -> int:
    return sum(1 for item in path.rglob("*") if item.is_file())


def make_snapshot(report_dir: Path) -> Path:
    base = report_dir / SNAPSHOT_DIR
    base.mkdir(parents=True, exist_ok=True)
    target = base / snapshot_name()
    while target.exists():
        target = base / snapshot_name()
    shutil.copytree(
        report_dir,
        target,
        ignore=shutil.ignore_patterns(SNAPSHOT_DIR, *SKIP_FILES, *SKIP_DIRS),
    )
    return target


def write_meta(target: Path, report_dir: Path) -> None:
    (target / "snapshot.json").write_text(
        json.dumps(
            {
                "snapshot_of": report_dir.name,
                "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "files": count_files(target),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="给报告目录打版本快照（快照存该目录下的 versions/）"
    )
    parser.add_argument("report", help="报告目录，如 output/reports/20261123-092411-ab12")
    args = parser.parse_args()

    report_dir = Path(args.report).expanduser().resolve()
    if not report_dir.is_dir():
        print(f"[snapshot] 报告目录不存在：{report_dir}", file=sys.stderr)
        return 2

    try:
        target = make_snapshot(report_dir)
    except OSError as exc:
        print(f"[snapshot] 快照失败：{exc}", file=sys.stderr)
        return 1

    write_meta(target, report_dir)
    print(f"[snapshot] 来源 {report_dir.name}")
    print(f"[snapshot] 快照 {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
