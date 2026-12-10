#!/usr/bin/env python3
"""智能体文本盘点与根指令守卫。

盘点仓库里会进入智能体上下文或被指令指向的文本，输出逐文件字节数、
链接引用数、类别与是否当前状态；`--check` 把“指令必须仍然成立”变成门禁：

1. AGENTS.md 不超过预算（防止再次膨胀成长篇手册）；
2. 仓库根只允许 AGENTS.md / README.md 两份 Markdown；
3. `.seed/` 不再作为第二份系统提示词或提示词模板目录存在；
4. 当前文档里提到的 `just <目标>` 必须真实存在；
5. 当前文档里的仓库路径必须真实存在；
6. docs/03-design/ 的每份设计文档都必须由索引或入口 README 链接。

设计约束：只用标准库；输出排序固定；扫描跳过 tmp/、.git/、.build/。
历史流水 docs/finish.md 与 release 说明属于账本，不参与当前文档断言。

用法：
    python3 tools/agent-text-audit.py
    python3 tools/agent-text-audit.py --check
    python3 tools/agent-text-audit.py --json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP = {"tmp", ".git", ".build", "node_modules"}
ROOT_MD = {"AGENTS.md", "README.md"}
AGENTS_BUDGET = 1024
AGENTS_MAX_LINES = 12
LINK_RE = re.compile(r"\]\(([^)#]+?\.md)(?:#[^)]*)?\)")
JUST_RE = re.compile(r"`just\s+([a-z][a-z0-9-]*)")
PATH_RE = re.compile(r"`((?:docs|tests|tools|compiler|libs|bin|\.github)/[\w./-]+)`")
DESIGN_INDEX = ROOT / "docs" / "03-design" / "README.md"
ENTRY_DOCS = (ROOT / "README.md", ROOT / "compiler" / "README.md", DESIGN_INDEX)


def kind(rel: Path) -> str:
    """按路径给文档分类；injected 是真正自动进入上下文的文件。"""
    text = rel.as_posix()
    if text == "AGENTS.md":
        return "injected"
    if text == "README.md" or text.endswith("/README.md"):
        return "entry"
    if text.startswith("docs/03-design/"):
        if any(marker in text for marker in ("2026-", "首版")):
            return "ledger"
        return "spec"
    if text.startswith("docs/adr/"):
        return "adr"
    if text == "docs/finish.md" or text.startswith("docs/release-"):
        return "ledger"
    if text.startswith(".seed/"):
        return "prompt"
    return "other"


def active(rel: Path) -> bool:
    """当前状态文档参与断言；历史账本只盘点不加门。"""
    return kind(rel) in {"injected", "entry", "spec", "adr", "prompt"}


def markdown_files() -> list[Path]:
    """仓库内全部 Markdown（跳过 tmp 等；不跟随目录符号链接）。"""
    paths = []
    for base, dirs, files in os.walk(ROOT, onerror=lambda _error: None):
        dirs[:] = [name for name in dirs if name not in SKIP]
        for name in files:
            if name.endswith(".md"):
                paths.append(Path(base) / name)
    return sorted(paths)


def inbound_counts(files: list[Path]) -> dict[str, int]:
    """统计每个文件名被多少份文档用相对链接引用。"""
    counts = {p.name: 0 for p in files}
    for path in files:
        text = path.read_text(encoding="utf-8", errors="ignore")
        for target in LINK_RE.findall(text):
            name = Path(target).name
            if name in counts:
                counts[name] += 1
    return counts


def inventory() -> list[dict[str, object]]:
    """逐文件产出盘点行。"""
    files = markdown_files()
    inbound = inbound_counts(files)
    rows = []
    for path in files:
        rel = path.relative_to(ROOT)
        text = path.read_text(encoding="utf-8", errors="ignore")
        rows.append({
            "path": rel.as_posix(),
            "kind": kind(rel),
            "active": active(rel),
            "bytes": len(text.encode("utf-8")),
            "lines": text.count("\n") + (0 if text.endswith("\n") or not text else 1),
            "code_fences": text.count("```") // 2,
            "inbound": inbound.get(path.name, 0),
            "links": len(LINK_RE.findall(text)),
        })
    rows.sort(key=lambda row: (-int(row["bytes"]), str(row["path"])))
    return rows


def just_targets() -> set[str]:
    """justfile 里声明的目标名。"""
    targets = set()
    for line in (ROOT / "justfile").read_text(encoding="utf-8").splitlines():
        match = re.match(r"^([a-z][a-z0-9-]*)(?:\s+[^:]*)?:", line)
        if match and not line.startswith(" "):
            targets.add(match.group(1))
    return targets


def active_docs() -> list[Path]:
    """当前状态文档列表。"""
    return [path for path in markdown_files() if active(path.relative_to(ROOT))]


def design_orphans() -> list[str]:
    """docs/03-design 下未被索引/入口 README 链接的设计文档。"""
    linked = set()
    for path in ENTRY_DOCS:
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        linked.update(Path(target).name for target in LINK_RE.findall(text))
    orphans = []
    for path in sorted((ROOT / "docs" / "03-design").glob("*.md")):
        if path.name == "README.md":
            continue
        rel = path.relative_to(ROOT)
        if kind(rel) != "spec":
            continue
        if path.name not in linked:
            orphans.append(rel.as_posix())
    return orphans


def instruction_errors() -> list[str]:
    """检查当前文档里可机器验证的断言。"""
    errors = []
    agents = ROOT / "AGENTS.md"
    text = agents.read_text(encoding="utf-8")
    if len(text.encode("utf-8")) > AGENTS_BUDGET:
        errors.append(f"AGENTS.md {len(text.encode('utf-8'))} > {AGENTS_BUDGET} 字节")
    nonempty = [line for line in text.splitlines() if line.strip()]
    if len(nonempty) > AGENTS_MAX_LINES:
        errors.append(f"AGENTS.md {len(nonempty)} 行 > {AGENTS_MAX_LINES} 行")
    for path in sorted(ROOT.glob("*.md")):
        if path.name not in ROOT_MD:
            errors.append(f"根目录多余 Markdown：{path.name}")
    if (ROOT / ".seed").exists():
        errors.append(".seed/ 仍在：提示词模板只允许按需外部加载，不入库")
    targets = just_targets()
    for path in active_docs():
        rel = path.relative_to(ROOT).as_posix()
        body = path.read_text(encoding="utf-8", errors="ignore")
        for name in sorted(set(JUST_RE.findall(body))):
            if name not in targets:
                errors.append(f"{rel} 引用了不存在的 just 目标：{name}")
        if path in ENTRY_DOCS or path.name == "AGENTS.md":
            for ref in sorted(set(PATH_RE.findall(body))):
                if any(ch in ref for ch in "<>*"):
                    continue
                if not (ROOT / ref).exists():
                    errors.append(f"{rel} 引用了不存在的路径：{ref}")
    for path in design_orphans():
        errors.append(f"设计文档未入索引：{path}")
    return errors


def main() -> int:
    """CLI：--check 跑断言；默认打印盘点；--json 输出结构化盘点。"""
    parser = argparse.ArgumentParser(description="智能体文本盘点与根指令守卫")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    rows = inventory()
    if args.check:
        errors = instruction_errors()
        for error in errors:
            print(f"FAIL {error}")
        if errors:
            return 1
        total = sum(int(row["bytes"]) for row in rows)
        injected = sum(int(row["bytes"]) for row in rows if row["kind"] == "injected")
        current = sum(int(row["bytes"]) for row in rows if row["active"])
        print(f"PASS 智能体文本：{len(rows)} 份 {total} 字节；"
              f"注入 {injected} 字节；当前状态 {current} 字节；"
              f"AGENTS ≤ {AGENTS_BUDGET} 字节")
        return 0
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
        return 0
    total = sum(int(row["bytes"]) for row in rows)
    print(f"共 {len(rows)} 份，{total} 字节")
    print("字节\t行\t入链\t类别\t状态\t路径")
    for row in rows:
        state = "当前" if row["active"] else "账本"
        print(f"{row['bytes']}\t{row['lines']}\t{row['inbound']}\t"
              f"{row['kind']}\t{state}\t{row['path']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
