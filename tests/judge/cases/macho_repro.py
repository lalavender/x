#!/usr/bin/env python3
"""macho_repro：Darwin 同源两次链接必须位级可复现。

父提交的 Mach-O 暂存路径被 ELF 方案覆盖，identifier 带 pid，两次产物哈希不同。
修复提交恢复 `<dir>/.yh-tmp.<pid>/<basename>` 暂存，哈希一致。
退出码：0 = 两次哈希相同（绿）；1 = 不同或构建失败（红）。
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

PROJECT = '''[project]
os = "host"
arch = "host"
name = "repproj"
source = "."
'''

SOURCE = '''module main

fn main() int {
    printf("hello\\n")
    return 0
}
'''


def digest(path: Path) -> str:
    """计算产物 SHA-256。"""
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


def main() -> int:
    """构建两次并比较产物哈希。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", required=True)
    parser.add_argument("--workdir", required=True)
    args = parser.parse_args()
    compiler = Path(args.compiler).resolve()
    work = Path(args.workdir).resolve()
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    (work / "project.toml").write_text(PROJECT, encoding="utf-8")
    (work / "main.yh").write_text(SOURCE, encoding="utf-8")
    env = dict(os.environ)
    env.update({"YH_CACHE": "off", "YH_BUILD_STAMP": "0"})
    hashes = []
    for index in range(2):
        shutil.rmtree(work / ".build", ignore_errors=True)
        result = subprocess.run([str(compiler), "build"], cwd=work, env=env,
                                text=True, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=600)
        binary = work / ".build" / "repproj"
        if result.returncode != 0 or not binary.is_file():
            print(f"RED 第 {index + 1} 次构建失败")
            print(result.stdout[-1200:])
            return 1
        hashes.append(digest(binary))
    print(f"hashes={hashes[0][:16]}… {hashes[1][:16]}…")
    if hashes[0] == hashes[1]:
        print("GREEN 两次链接位级一致")
        return 0
    print("RED 两次链接哈希不同")
    return 1


if __name__ == "__main__":
    sys.exit(main())
