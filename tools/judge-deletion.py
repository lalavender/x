#!/usr/bin/env python3
"""judge-deletion：删除候选的只读审计。

删除必须先是证据问题，不是行数配额。本工具只收集证据，不自动删：

- 三种大小分开：源码 LOC、目标文件、发布二进制（大部分是静态 LLVM）；
- `.fir` / `.fchk` 实际数量：判断函数 IR 缓存是否还有命中；
- 逐个候选检查是否真有消费者，避免把 live 配置当死代码；
- 结论只给 hold / candidate / user-decision，不代替产品取舍。

用法：
    python3 tools/judge-deletion.py
    python3 tools/judge-deletion.py --json
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def git_files(*patterns: str) -> list[Path]:
    """列出 git 跟踪的文件；删除审计只认已入库源码。"""
    output = subprocess.check_output(
        ["git", "ls-files", *patterns], cwd=ROOT, text=True)
    return [ROOT / line for line in output.splitlines() if line]


def source_size() -> dict:
    """源码 LOC 按 compiler/libs 分开，避免和二进制大小混算。"""
    result = {}
    for label, pattern in (("compiler", "compiler/**/*.yh"),
                           ("libs", "libs/**/*.yh")):
        files = set(git_files(pattern))
        lines = 0
        for path in files:
            try:
                lines += len(path.read_text(encoding="utf-8", errors="ignore").splitlines())
            except OSError:
                pass
        result[label] = {"files": len(files), "lines": lines}
    return result


def object_size() -> dict:
    """目标文件总大小；只统计当前编译器的生产缓存。"""
    obj_dir = ROOT / "compiler" / ".build"
    objects = list(obj_dir.rglob("*.o")) if obj_dir.is_dir() else []
    total = sum(path.stat().st_size for path in objects)
    return {"files": len(objects), "bytes": total}


def binary_size() -> dict:
    """发布二进制大小；静态 LLVM 让它与源码 LOC 没有线性关系。"""
    path = ROOT / "yh"
    return {"path": "yh", "bytes": path.stat().st_size if path.is_file() else 0}


def cache_counts() -> dict:
    """统计 .fir/.fchk：IR 缓存是否真的被写入。"""
    roots = [ROOT / "compiler" / ".build"]
    roots += list((ROOT / "tmp" / "judge" / "builds").glob("*/**/cache"))
    counts = {"fir": 0, "fchk": 0, "roots": []}
    seen = set()
    for root in roots:
        if not root.is_dir() or root in seen:
            continue
        seen.add(root)
        fir = len(list(root.rglob("*.fir")))
        fchk = len(list(root.rglob("*.fchk")))
        counts["fir"] += fir
        counts["fchk"] += fchk
        counts["roots"].append({"root": str(root.relative_to(ROOT)),
                                "fir": fir, "fchk": fchk})
    return counts


def consumers(needle: str) -> list[str]:
    """在源码/工具里找消费者；忽略文档，避免把描述当实现。"""
    hits = []
    for path in git_files("compiler/**", "libs/**", "tools/**", "tests/**"):
        if path.suffix not in {".yh", ".c", ".cpp", ".h", ".py", ".sh"}:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if needle in text:
            hits.append(str(path.relative_to(ROOT)))
    return sorted(hits)


def build_report() -> dict:
    """汇总所有只读证据。"""
    counts = cache_counts()
    manifest_consumers = consumers("YH_LINK_MANIFEST_ONLY")
    candidates = [
        {
            "id": "function-ir-cache",
            "claim": "函数级 IR 缓存（.fir）半边已于 2026-12-09 删除。",
            "evidence": {
                "fir_files": counts["fir"],
                "fchk_files": counts["fchk"],
                "prior_ab": "docs/archive/yh-编译速度与安全-100倍复核-2026-12-09.md：镜像 A/B 删 firc 后 4.55→4.36 s（噪音内）",
            },
            "verdict": "removed",
            "next": "保留检查：生产构建不应再写 .fir；check 切片缓存仍在。",
        },
        {
            "id": "YH_LINK_MANIFEST_ONLY",
            "claim": "100× 复核文档称该环境变量无消费者。",
            "evidence": {"consumers": manifest_consumers},
            "verdict": "not-dead" if manifest_consumers else "candidate",
            "next": "有 C++ 桥消费者；不要按文档直接删。",
        },
    ]
    return {
        "sizes": {
            "source": source_size(),
            "objects": object_size(),
            "binary": binary_size(),
        },
        "cache": counts,
        "candidates": candidates,
        "note": "本工具不删除代码；candidate 也需要删除前后 oracle 与 A/B 才能落地。",
    }


def markdown(report: dict) -> str:
    """人类可读摘要。"""
    sizes = report["sizes"]
    lines = [
        "# 删除候选审计",
        "",
        "## 三种大小（不要互相替代）",
        "",
        f"- 源码：compiler {sizes['source']['compiler']['lines']} 行 / "
        f"{sizes['source']['compiler']['files']} 文件；"
        f"libs {sizes['source']['libs']['lines']} 行 / "
        f"{sizes['source']['libs']['files']} 文件",
        f"- 目标文件：{sizes['objects']['files']} 个，"
        f"{sizes['objects']['bytes'] / 1024 / 1024:.1f} MiB",
        f"- 发布二进制：{sizes['binary']['bytes'] / 1024 / 1024:.1f} MiB"
        "（大部分是静态 LLVM，不等于可删源码）",
        "",
        "## 缓存实际写入",
        "",
        f"- `.fchk`：{report['cache']['fchk']}；`.fir`：{report['cache']['fir']}",
        "",
        "## 候选",
        "",
        "| 候选 | 结论 | 证据 | 下一步 |",
        "| --- | --- | --- | --- |",
    ]
    for item in report["candidates"]:
        evidence = json.dumps(item["evidence"], ensure_ascii=False)
        lines.append(f"| `{item['id']}` | {item['verdict']} | "
                     f"{evidence[:240]} | {item['next']} |")
    lines += ["", report["note"]]
    return "\n".join(lines) + "\n"


def main() -> int:
    """输出审计；--json 供 CI/后续脚本消费。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    report = build_report()
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(markdown(report), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
