#!/usr/bin/env python3
"""judge-invariants：把候选不变量按证据强度分级，并检查证据路径存在。

分级不是自评分数：`test` 表示有可执行回归/性质测试；`model` 表示有
可重跑的形式化模型；`gap` 表示还没有判据；`unknown` 表示连边界都没定。

用法：
    python3 tools/judge-invariants.py
    python3 tools/judge-invariants.py --check
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "tests" / "judge" / "invariants.json"
GRADES = {"test", "model", "test+model", "differential", "gap", "unknown"}


def load() -> dict:
    """读取并做最小结构校验。"""
    document = json.loads(SOURCE.read_text(encoding="utf-8"))
    allowed = set(document.get("grades", []))
    errors = []
    if allowed != GRADES:
        errors.append(f"grades 集合不符：{sorted(allowed)}")
    for item in document.get("invariants", []):
        if item.get("grade") not in allowed:
            errors.append(f"{item.get('id')}: 未知 grade {item.get('grade')}")
        if not item.get("evidence"):
            errors.append(f"{item.get('id')}: 缺 evidence")
        for path in item.get("evidence", []):
            if not (ROOT / path).exists():
                errors.append(f"{item.get('id')}: 证据不存在 {path}")
        if item.get("grade") in {"gap", "unknown"} and not item.get("note"):
            errors.append(f"{item.get('id')}: gap/unknown 必须写缺什么")
    document["_errors"] = errors
    return document


def markdown(document: dict) -> str:
    """输出可直接贴进交付记录的表格。"""
    counts = Counter(item["grade"] for item in document["invariants"])
    lines = [
        "# 不变量分级",
        "",
        f"- 来源：{document['source']}",
        f"- 总数：{len(document['invariants'])}；"
        + "，".join(f"{key}={counts.get(key, 0)}" for key in sorted(GRADES)),
        "",
        "| 不变量 | 分级 | 证据 | 说明 |",
        "| --- | --- | --- | --- |",
    ]
    for item in document["invariants"]:
        evidence = "<br>".join(f"`{path}`" for path in item["evidence"])
        note = item.get("note", "").replace("|", "\\|")
        lines.append(f"| `{item['id']}` | {item['grade']} | {evidence} | {note} |")
    return "\n".join(lines) + "\n"


def main() -> int:
    """打印分级；--check 时任一结构错误失败。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    document = load()
    if args.json:
        print(json.dumps(document, ensure_ascii=False, indent=2))
    else:
        print(markdown(document), end="")
    errors = document["_errors"]
    if errors:
        for error in errors:
            print("FAIL " + error, file=sys.stderr)
        return 1
    if args.check:
        print("PASS judge-invariants：证据路径与分级结构有效")
    return 0


if __name__ == "__main__":
    sys.exit(main())
