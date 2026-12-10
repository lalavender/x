#!/usr/bin/env python3
"""yh 源码的机器可判定排版检查。

只检查能无歧义判定的规则，避免把风格判断伪装成 lint：

1. compiler/、libs/、examples/ 不允许 tab；
2. 同一范围不允许行尾空白与 CRLF；
3. 同一范围必须以换行结束。

命名、注释、文件拆分等需要读者判断的规则不在这里。tests/ 不检查，
因为词法/诊断用例故意包含 tab、CRLF 与缺尾换行。

用法：
    python3 tools/yh-style-check.py
    python3 tools/yh-style-check.py --check
    python3 tools/yh-style-check.py --root /tmp/fixture --check
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NO_TAB_PREFIXES = ("compiler/", "libs/", "examples/")
SKIP = {"tmp", ".git", ".build", "node_modules"}


def sources(root: Path) -> list[Path]:
    """列出 root 下全部 .yh 源文件，跳过构建、临时目录与目录符号链接。"""
    paths = []
    for base, dirs, files in os.walk(root, onerror=lambda _error: None):
        dirs[:] = [name for name in dirs if name not in SKIP]
        for name in files:
            if name.endswith(".yh"):
                paths.append(Path(base) / name)
    return sorted(paths)


def check_file(root: Path, path: Path) -> list[str]:
    """返回单个文件的违规描述。"""
    rel = path.relative_to(root).as_posix()
    if not any(rel.startswith(prefix) for prefix in NO_TAB_PREFIXES):
        return []
    data = path.read_bytes()
    errors: list[str] = []
    if b"\r\n" in data:
        errors.append(f"{rel}: 含 CRLF")
    if data and not data.endswith(b"\n"):
        errors.append(f"{rel}: 文件未以换行结束")
    text = data.decode("utf-8", errors="replace")
    for number, line in enumerate(text.splitlines(), 1):
        if line.rstrip() != line:
            errors.append(f"{rel}:{number}: 行尾空白")
        if "\t" in line:
            errors.append(f"{rel}:{number}: 含 tab")
    return errors


def run(root: Path) -> list[str]:
    """检查整个源码树。"""
    errors: list[str] = []
    for path in sources(root):
        errors.extend(check_file(root, path))
    return errors


def main() -> int:
    """CLI：默认打印结果；--check 有违规时退出 1。"""
    parser = argparse.ArgumentParser(description="yh 源码排版检查")
    parser.add_argument("--root", type=Path, default=ROOT,
                        help="源码根目录（自测用）")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    root = args.root.resolve()
    errors = run(root)
    for error in errors:
        print(f"FAIL {error}")
    if errors:
        return 1
    count = len(sources(root))
    print(f"PASS yh 排版：{count} 个 .yh 文件，tab/行尾空白/CRLF/缺尾换行均为 0")
    return 0


if __name__ == "__main__":
    sys.exit(main())
