#!/usr/bin/env python3
"""检查当前状态文档中的相对 Markdown 链接是否指向存在的文件。

历史归档（docs/finish.md、docs/01-finished、docs/02-plan）允许指向已删除的
旧文件，不在本门禁范围；当前设计文档、ADR 与根/编译器 README 必须可导航。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_FILES = [
    ROOT / "README.md",
    ROOT / "AGENTS.md",
    ROOT / "compiler" / "README.md",
]
for folder in ("docs/03-design", "docs/adr"):
    path = ROOT / folder
    if path.is_dir():
        DEFAULT_FILES.extend(sorted(path.rglob("*.md")))

LINK_RE = re.compile(r"\[[^\]]*\]\(([^)#]+)(?:#[^)]*)?\)")


def broken_links(files: list[Path]) -> list[tuple[str, str]]:
    """返回 (文件, 失效链接) 列表；跳过 http/mailto/纯锚点。"""
    bad = []
    for path in files:
        text = path.read_text(encoding="utf-8")
        for match in LINK_RE.finditer(text):
            link = match.group(1).strip()
            if link.startswith(("http://", "https://", "mailto:", "#")):
                continue
            if not (path.parent / link).resolve().exists():
                bad.append((str(path.relative_to(ROOT)), link))
    return sorted(bad)


def main() -> int:
    """CLI：默认检查当前文档集合；--check 失败退出 1。"""
    parser = argparse.ArgumentParser(description="当前状态文档 Markdown 链接检查")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    bad = broken_links(DEFAULT_FILES)
    for path, link in bad:
        print(f"FAIL {path}: {link}")
    if bad:
        return 1
    print(f"PASS 文档链接：{len(DEFAULT_FILES)} 个当前文档全部可达")
    return 0


if __name__ == "__main__":
    sys.exit(main())
