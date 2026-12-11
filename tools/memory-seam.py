#!/usr/bin/env python3
"""把生产代码的分配/释放统一到 memory 模块。

默认只检查：compiler/ 与 libs/ 中除 memory、rt_abi 之外的文件不得直接调用
rt_abi.alloc/release。--apply 执行迁移，可重复运行。

用法：
  python3 tools/memory-seam.py
  python3 tools/memory-seam.py --apply
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ROOTS = ("compiler", "libs")
ALLOWED = {
    Path("libs/memory"),
    Path("libs/rt_abi"),
}
SKIP_DIRS = {"tmp", "vendor", ".git", ".build"}

DIRECT = re.compile(r"\brt_abi\.(?:alloc|release)\s*\(")
RT_ABI_ANY = re.compile(r"\brt_abi\.")
RT_ABI_IMPORT = re.compile(
    r"^\s*import\s+(?:libs\.)?rt_abi(?:\s+as\s+\w+)?\s*;?\s*$"
)
MEMORY_IMPORT = re.compile(
    r"^\s*import\s+(?:libs\.)?memory(?:\s+as\s+(\w+))?\s*;?\s*$"
)
LOCAL_MEMORY = re.compile(r"\b(?:let|var)\s+memory\b|\bfn\s+\w+\s*\([^)]*\bmemory\s+\*")


def source_files():
    for root_name in ROOTS:
        root = ROOT / root_name
        for path in root.rglob("*.yh"):
            rel = path.relative_to(ROOT)
            if any(part in SKIP_DIRS for part in rel.parts):
                continue
            if rel in ALLOWED or any(rel == p or p in rel.parents for p in ALLOWED):
                continue
            yield path, rel


def existing_binding(text: str) -> str | None:
    for line in text.splitlines():
        match = MEMORY_IMPORT.match(line)
        if match:
            return match.group(1) or "memory"
    return None


def binding_for(text: str) -> str:
    return "memory_api" if LOCAL_MEMORY.search(text) else "memory"


def import_line(rel: Path, binding: str) -> str:
    module = "libs.memory" if rel.parts[0] == "compiler" else "memory"
    if binding == "memory":
        return f"import {module}"
    return f"import {module} as {binding}"


def insert_import(text: str, line: str) -> str:
    lines = text.splitlines(keepends=True)
    for index, current in enumerate(lines):
        if current.startswith("module "):
            if not current.endswith("\n"):
                current += "\n"
                lines[index] = current
            lines.insert(index + 1, line + "\n")
            return "".join(lines)
    raise ValueError("缺少 module 声明")


def remove_import(text: str, pattern: re.Pattern[str]) -> str:
    lines = text.splitlines(keepends=True)
    return "".join(line for line in lines if not pattern.match(line))


def migrate(path: Path, rel: Path) -> tuple[bool, bool]:
    text = path.read_text(encoding="utf-8")
    has_direct = bool(DIRECT.search(text))
    has_reading = "rt_abi.exit_now" in text or "rt_abi.rt_" in text
    if not has_direct:
        return False, has_reading

    binding = existing_binding(text) or binding_for(text)
    if existing_binding(text) is None:
        text = insert_import(text, import_line(rel, binding))

    text = re.sub(r"\brt_abi\.alloc\s*\(", f"{binding}.alloc(", text)
    text = re.sub(r"\brt_abi\.release\s*\(", f"{binding}.release(", text)

    if not RT_ABI_ANY.search(text):
        text = remove_import(text, RT_ABI_IMPORT)
    path.write_text(text, encoding="utf-8")
    return True, bool(RT_ABI_ANY.search(text))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="执行迁移")
    args = parser.parse_args()

    changed = 0
    remaining = []
    kept_import = []
    for path, rel in source_files():
        if args.apply:
            did_change, still_uses = migrate(path, rel)
            if did_change:
                changed += 1
                if still_uses:
                    kept_import.append(str(rel))
        else:
            text = path.read_text(encoding="utf-8")
            if DIRECT.search(text):
                remaining.append(str(rel))

    if args.apply:
        print(f"memory-seam: 迁移 {changed} 个文件")
        if kept_import:
            print("保留 rt_abi 导入（仍有 exit_now 等调用）：")
            for item in kept_import:
                print(f"  {item}")
        return 0

    if remaining:
        print("memory-seam: 仍有直接 rt_abi.alloc/release 调用")
        for item in remaining:
            print(f"  {item}")
        return 1
    print("memory-seam: 通过，生产代码只经 memory 分配/释放")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
