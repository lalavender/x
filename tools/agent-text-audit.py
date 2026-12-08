#!/usr/bin/env python3
"""智能体文本盘点与根指令守卫。

盘点仓库里会进入智能体上下文或被指令指向的文本，输出逐文件字节数、
链接引用数与类别；`--check` 把“指令必须仍然成立”变成门禁：

1. AGENTS.md 不超过预算（防止再次膨胀成长篇手册）；
2. 仓库根只允许 AGENTS.md / CONTEXT.md / README.md 三份 Markdown；
3. AGENTS.md 提到的 `just <目标>` 必须真实存在；
4. AGENTS.md / README.md / CONTEXT.md 里的仓库路径必须真实存在；
5. `.seed/APPEND_SYSTEM.md` 不再作为第二份系统提示词存在。

设计约束：只用标准库；输出排序固定；扫描跳过 tmp/、.git/、.build/。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP = {"tmp", ".git", ".build", "node_modules"}
ROOT_MD = {"AGENTS.md", "CONTEXT.md", "README.md"}
AGENTS_BUDGET = 2048
LINK_RE = re.compile(r"\]\(([^)#]+?\.md)(?:#[^)]*)?\)")
JUST_RE = re.compile(r"`just\s+([a-z][a-z0-9-]*)")
PATH_RE = re.compile(r"`((?:docs|tests|tools|compiler|libs|bin|\.github)/[\w./-]+)`")
PREFIX_CATEGORY = (
    ("docs/03-design/", "design"),
    ("docs/adr/", "adr"),
    ("docs/", "ledger"),
    (".seed/", "seed"),
    (".qoder/", "generated"),
)


def category(rel: Path) -> str:
    """按路径给文档分类；根文件单独归类。"""
    text = rel.as_posix()
    if text in {"AGENTS.md", "CONTEXT.md", ".seed/APPEND_SYSTEM.md"}:
        return "injected"
    if text in {"README.md", "compiler/README.md", "compiler-ng/README.md",
                "docs/03-design/README.md"}:
        return "entry"
    for prefix, name in PREFIX_CATEGORY:
        if text.startswith(prefix):
            return name
    return "other"


def markdown_files() -> list[Path]:
    """仓库内全部 Markdown（跳过 tmp 等）。"""
    return sorted(p for p in ROOT.rglob("*.md")
                  if not any(part in SKIP for part in p.relative_to(ROOT).parts))


def inbound_counts(files: list[Path]) -> dict[str, int]:
    """统计每个文件名被多少份文档用相对链接引用。"""
    counts = {p.name: 0 for p in files}
    for path in files:
        for target in LINK_RE.findall(path.read_text(encoding="utf-8", errors="ignore")):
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
            "category": category(rel),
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


def instruction_errors() -> list[str]:
    """检查根指令里可机器验证的断言。"""
    errors = []
    agents = ROOT / "AGENTS.md"
    text = agents.read_text(encoding="utf-8")
    if len(text.encode("utf-8")) > AGENTS_BUDGET:
        errors.append(f"AGENTS.md {len(text.encode('utf-8'))} > {AGENTS_BUDGET} 字节")
    for path in sorted(ROOT.glob("*.md")):
        if path.name not in ROOT_MD:
            errors.append(f"根目录多余 Markdown：{path.name}")
    if (ROOT / ".seed" / "APPEND_SYSTEM.md").exists():
        errors.append(".seed/APPEND_SYSTEM.md 仍在：只允许 AGENTS.md 一份注入指令")
    targets = just_targets()
    for doc in ("AGENTS.md", "README.md", "CONTEXT.md"):
        path = ROOT / doc
        if not path.exists():
            continue
        body = path.read_text(encoding="utf-8")
        for name in sorted(set(JUST_RE.findall(body))):
            if name not in targets:
                errors.append(f"{doc} 引用了不存在的 just 目标：{name}")
        for ref in sorted(set(PATH_RE.findall(body))):
            if not (ROOT / ref).exists():
                errors.append(f"{doc} 引用了不存在的路径：{ref}")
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
        print(f"PASS 智能体文本：{len(rows)} 份 {total} 字节；根指令 ≤ {AGENTS_BUDGET} 字节")
        return 0
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
        return 0
    total = sum(int(row["bytes"]) for row in rows)
    print(f"共 {len(rows)} 份，{total} 字节")
    print("字节\t行\t入链\t类别\t路径")
    for row in rows:
        print(f"{row['bytes']}\t{row['lines']}\t{row['inbound']}\t{row['category']}\t{row['path']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
