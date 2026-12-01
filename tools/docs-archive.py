#!/usr/bin/env python3
"""计划/完成文档归档守卫。

规则：
- `docs/02-plan/` 只保留「被当前入口引用」的计划文档；其余应移动到
  `docs/01-finished/archive/plan/`（git 历史保留）。
- `docs/01-finished/` 是交付证据，不删除；历史计划归档到 archive/plan。
- 当前入口 = docs/todo.md、docs/03-design、docs/adr、README、AGENTS、
  docs/02-plan/README.md。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "docs" / "02-plan"
ARCHIVED_PLAN = ROOT / "docs" / "01-finished" / "archive" / "plan"
FINISHED = ROOT / "docs" / "01-finished"
ENTRY_ROOTS = [
    ROOT / "docs" / "todo.md",
    ROOT / "docs" / "03-design",
    ROOT / "docs" / "adr",
    ROOT / "README.md",
    ROOT / "AGENTS.md",
    PLAN / "README.md",
]
FINISHED_FLAT_MAX = 200
LINK_RE = re.compile(r"\[[^\]]*\]\(([^)#]+\.md)(?:#[^)]*)?\)")


def referenced_plans() -> set[str]:
    """收集当前入口文档直接引用的 02-plan 文件名。"""
    refs = set()
    for root in ENTRY_ROOTS:
        files = [root] if root.is_file() else list(root.rglob("*.md"))
        for path in files:
            text = path.read_text(encoding="utf-8")
            for link in LINK_RE.findall(text):
                target = (path.parent / link).resolve()
                if target.parent == PLAN.resolve() and target.name != "README.md":
                    refs.add(target.name)
    return refs


def inventory() -> dict[str, int]:
    """统计计划/完成/归档文档数量。"""
    plans = {p.name for p in PLAN.glob("*.md") if p.name != "README.md"}
    refs = referenced_plans()
    archived = {p.name for p in ARCHIVED_PLAN.glob("*.md")} if ARCHIVED_PLAN.is_dir() else set()
    finished = list(FINISHED.glob("*.md"))
    return {
        "plans": len(plans),
        "referenced": len(plans & refs),
        "unreferenced": len(plans - refs),
        "archived_plans": len(archived),
        "finished_flat": len(finished),
        "finished_archive": sum(1 for _ in FINISHED.rglob("*.md")) - len(finished),
    }


def main() -> int:
    """CLI：--check 只允许 0 个未引用计划；默认打印 inventory。"""
    parser = argparse.ArgumentParser(description="计划/完成文档归档守卫")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    inv = inventory()
    if args.check and inv["unreferenced"] != 0:
        refs = referenced_plans()
        stray = sorted(p.name for p in PLAN.glob("*.md")
                       if p.name != "README.md" and p.name not in refs)
        for name in stray:
            print(f"FAIL 未引用计划：docs/02-plan/{name}")
        print("提示：移到 docs/01-finished/archive/plan/ 或登记到 docs/todo.md")
        return 1
    if args.check and inv["finished_flat"] > FINISHED_FLAT_MAX:
        print(f"FAIL 完成文档平铺 {inv['finished_flat']} > {FINISHED_FLAT_MAX}；"
              "请按 archive/<YYYY-MM>/ 归档")
        return 1
    print("PASS 文档归档：" + " ".join(f"{k}={v}" for k, v in inv.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
