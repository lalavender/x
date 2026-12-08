#!/usr/bin/env python3
"""yh 源码声明的注释预算守卫。

规则：`fn` / `struct` / `union` / `enum` 声明上方必须有一行注释（`//` 或
`/* ... */` 结束行；允许中间隔属性行）。存量欠账记录在
`tools/doc-comment-baseline.json`，按文件计数；只允许持平或下降。

用法：
  python3 tools/doc-comment-check.py                 # 对照基线
  python3 tools/doc-comment-check.py --write-baseline # 重写基线（只在还债后）
  python3 tools/doc-comment-check.py --report         # 打印逐文件欠账
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "tools" / "doc-comment-baseline.json"
DECL_RE = re.compile(r"^\s*(?:pub\s+|extern\s+)*(fn|struct|union|enum)\s+[A-Za-z_]\w*")
SKIP_DIRS = {"tmp", ".build"}


def sources() -> list[Path]:
    """参与统计的 yh 源码：compiler/ 与 libs/。"""
    files = []
    for base in (ROOT / "compiler", ROOT / "libs"):
        files.extend(p for p in base.rglob("*.yh")
                     if not any(part in SKIP_DIRS for part in p.relative_to(ROOT).parts))
    return sorted(files)


def documented(lines: list[str], index: int) -> bool:
    """声明上方（跳过属性与空行）是否紧邻注释。"""
    i = index - 1
    while i >= 0 and (not lines[i].strip() or lines[i].lstrip().startswith("@[")):
        i -= 1
    if i < 0:
        return False
    text = lines[i].lstrip()
    return text.startswith("//") or text.startswith("*/") or text.startswith("/*")


def debt() -> dict[str, int]:
    """逐文件统计没有注释的声明数，只返回非零项。"""
    result = {}
    for path in sources():
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
        count = sum(1 for i, line in enumerate(lines)
                    if DECL_RE.match(line) and not documented(lines, i))
        if count:
            result[path.relative_to(ROOT).as_posix()] = count
    return result


def main() -> int:
    """CLI：对照基线或重写基线。"""
    parser = argparse.ArgumentParser(description="yh 声明注释预算守卫")
    parser.add_argument("--write-baseline", action="store_true")
    parser.add_argument("--report", action="store_true")
    args = parser.parse_args()
    current = debt()
    if args.write_baseline:
        BASELINE.write_text(json.dumps(current, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                            encoding="utf-8")
        print(f"已写入基线：{len(current)} 个文件，{sum(current.values())} 处欠账")
        return 0
    if args.report:
        for path, count in sorted(current.items(), key=lambda item: (-item[1], item[0])):
            print(f"{count}\t{path}")
        print(f"合计 {sum(current.values())} 处")
        return 0
    baseline = json.loads(BASELINE.read_text(encoding="utf-8")) if BASELINE.exists() else {}
    failed = False
    for path, count in sorted(current.items()):
        allowed = baseline.get(path, 0)
        if count > allowed:
            print(f"FAIL {path}：{count} > 基线 {allowed}；给新增声明补注释")
            failed = True
    if failed:
        return 1
    print(f"PASS 声明注释：{sum(current.values())} 处存量欠账，未超过基线")
    return 0


if __name__ == "__main__":
    sys.exit(main())
