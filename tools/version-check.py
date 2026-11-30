#!/usr/bin/env python3
"""检查版本号三处手写来源一致：project.toml、YH_VERSION_TEXT、README。"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT / "compiler" / "project.toml"
API = ROOT / "compiler" / "cmd" / "yh" / "api.yh"
README = ROOT / "README.md"


def read_versions() -> dict[str, str]:
    """读取三处版本号；缺失视为空串。"""
    project = re.search(r'^version\s*=\s*"([^"]+)"', PROJECT.read_text(encoding="utf-8"), re.M)
    api = re.search(r'YH_VERSION_TEXT\s*\*char\s*=\s*"yh\s+([^"]+)"', API.read_text(encoding="utf-8"))
    readme = re.search(r'当前版本：`([^`]+)`', README.read_text(encoding="utf-8"))
    return {
        "compiler/project.toml": project.group(1) if project else "",
        "compiler/cmd/yh/api.yh": api.group(1) if api else "",
        "README.md": readme.group(1) if readme else "",
    }


def main() -> int:
    """CLI：三处一致返回 0，否则打印差异返回 1。"""
    versions = read_versions()
    values = set(versions.values())
    if "" in values:
        for path, value in versions.items():
            if value == "":
                print(f"FAIL 缺少版本号：{path}")
        return 1
    if len(values) != 1:
        for path, value in versions.items():
            print(f"FAIL {path} = {value}")
        return 1
    print(f"PASS 版本一致：{next(iter(values))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
