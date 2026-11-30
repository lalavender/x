#!/usr/bin/env python3
"""标准库（libs/）的规模、依赖与目录守卫。

只扫描 `libs/<module>/` 下的生产源码（跳过 tmp/.build/test 子目录），
模块身份以文件头 `module NAME` 为准。`--check` 检查：无依赖环、模块目录
与模块名一致、无超过 1000 行的文件。输出 Markdown 或 JSON；不依赖编译器。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIBS = ROOT / "libs"
SKIP_PARTS = {"tmp", ".build", "test"}
MODULE_RE = re.compile(r"^\s*module\s+([A-Za-z_]\w*)\s*;?\s*$", re.M)
IMPORT_RE = re.compile(r"^import\s+([A-Za-z_][\w.]*)", re.M)
PUB_RE = re.compile(r"^pub\s+(fn|struct|union|enum|type|const)\s+([A-Za-z_]\w*)", re.M)
GLOBAL_RE = re.compile(r"^let\s", re.M)


def files_of(module_dir: Path) -> list[Path]:
    """返回模块目录下的生产 .yh（跳过 test/tmp/.build 子目录）。"""
    result = []
    for path in sorted(module_dir.rglob("*.yh")):
        rel = path.relative_to(module_dir)
        if any(part in SKIP_PARTS for part in rel.parts[:-1]):
            continue
        result.append(path)
    return result


def import_target(path: str) -> str:
    """libs.x 取 x，其余取最后一段。"""
    parts = path.split(".")
    return parts[-1]


def find_cycles(edges: dict[str, set[str]]) -> list[list[str]]:
    """DFS 找有向环（返回每个环的节点表）。"""
    visiting, done, stack, cycles = set(), set(), [], []

    def visit(node: str) -> None:
        if node in done:
            return
        if node in visiting:
            start = stack.index(node)
            cycles.append(sorted(stack[start:]))
            return
        visiting.add(node)
        stack.append(node)
        for nxt in sorted(edges.get(node, ())):
            visit(nxt)
        stack.pop()
        visiting.discard(node)
        done.add(node)

    for node in sorted(edges):
        visit(node)
    return sorted(cycles)


def collect(libs: Path = LIBS) -> dict:
    """扫描 libs/，返回模块事实。"""
    modules: dict[str, dict] = {}
    edges: dict[str, set[str]] = defaultdict(set)
    dir_mismatch: list[tuple[str, str]] = []
    unknown: list[tuple[str, str]] = []
    large: list[tuple[str, int]] = []
    for module_dir in sorted(p for p in libs.iterdir() if p.is_dir()):
        if module_dir.name in SKIP_PARTS or module_dir.name.startswith("."):
            continue
        for path in files_of(module_dir):
            text = path.read_text(encoding="utf-8", errors="replace")
            m = MODULE_RE.search(text)
            rel = path.relative_to(libs).as_posix()
            if not m:
                unknown.append((rel, "<no module>"))
                continue
            name = m.group(1)
            info = modules.setdefault(name, {"files": [], "lines": 0,
                                             "pub": 0, "globals": 0, "imports": set()})
            if module_dir.name != name:
                dir_mismatch.append((rel, module_dir.name))
            info["files"].append(rel)
            lines = len(text.splitlines())
            info["lines"] += lines
            info["pub"] += len(PUB_RE.findall(text))
            info["globals"] += len(GLOBAL_RE.findall(text))
            for raw in IMPORT_RE.findall(text):
                target = import_target(raw)
                info["imports"].add(target)
                edges[name].add(target)
            if lines > 1000:
                large.append((rel, lines))
    names = set(modules)
    unknown.extend((src, dst) for src, dsts in edges.items()
                   for dst in dsts if dst not in names and dst not in names)
    return {"modules": modules, "edges": edges, "dir_mismatch": dir_mismatch,
            "large": large,
            "unknown": [(s, d) for s, d in unknown if d not in names]}


def check(facts: dict) -> list[str]:
    """返回失败原因。"""
    failures = []
    cycles = find_cycles(facts["edges"])
    if cycles:
        failures.append(f"依赖环：{cycles}")
    if facts["dir_mismatch"]:
        failures.append(f"目录与模块名不一致：{facts['dir_mismatch']}")
    if facts["large"]:
        failures.append(f"超过 1000 行的文件：{facts['large']}")
    if facts["unknown"]:
        failures.append(f"未知导入：{facts['unknown']}")
    return failures


def render(facts: dict) -> str:
    """Markdown 报告。"""
    modules = facts["modules"]
    lines = ["# 标准库架构度量", "",
             "> 由 `tools/libs-audit.py` 生成。", "",
             f"- 模块：{len(modules)}",
             f"- 文件：{sum(len(m['files']) for m in modules.values())}",
             f"- 行数：{sum(m['lines'] for m in modules.values()):,}",
             f"- 依赖环：{len(find_cycles(facts['edges']))}",
             f"- 超过 1000 行文件：{len(facts['large'])}", "",
             "| 模块 | 文件 | 行 | pub | let | 出度 |", "| --- | ---: | ---: | ---: | ---: | ---: |"]
    for name in sorted(modules):
        m = modules[name]
        lines.append(f"| {name} | {len(m['files'])} | {m['lines']:,} | {m['pub']} | {m['globals']} | {len(m['imports'])} |")
    lines += ["", "## 依赖边", ""]
    for src in sorted(facts["edges"]):
        for dst in sorted(facts["edges"][src]):
            lines.append(f"- `{src}` → `{dst}`")
    lines += ["", "## 守卫", ""]
    failures = check(facts)
    lines.extend(f"- FAIL：{f}" for f in failures)
    if not failures:
        lines.append("- PASS：无环、目录一致、无超大文件")
    return "\n".join(lines) + "\n"


def main() -> int:
    """CLI：默认 Markdown；--json；--check。"""
    ap = argparse.ArgumentParser(description="标准库架构度量")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--write", metavar="PATH")
    ap.add_argument("--libs", default=str(LIBS), help="标准库根（测试用）")
    args = ap.parse_args()
    facts = collect(Path(args.libs))
    if args.json:
        data = {
            "modules": {
                name: {
                    "files": m["files"],
                    "lines": m["lines"],
                    "pub": m["pub"],
                    "globals": m["globals"],
                    "imports": sorted(m["imports"]),
                }
                for name, m in facts["modules"].items()
            },
            "edges": {src: sorted(dsts) for src, dsts in facts["edges"].items()},
            "dir_mismatch": facts["dir_mismatch"],
            "large": facts["large"],
            "unknown": facts["unknown"],
        }
        print(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    failures = check(facts)
    if args.check:
        for f in failures:
            print("FAIL " + f)
        if failures:
            return 1
        print("PASS 标准库守卫：无环、目录一致、无超大文件")
        return 0
    text = render(facts)
    if args.write:
        Path(args.write).write_text(text, encoding="utf-8")
        print("写入 " + args.write)
    else:
        print(text)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
