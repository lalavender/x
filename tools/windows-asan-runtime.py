#!/usr/bin/env python3
"""把当前 clang 的 ASan 运行库复制到测试目录。

Windows 加载器不会搜索 clang 的 runtime 目录；测试 exe 需要同目录的
clang_rt.asan_dynamic-x86_64.dll。支持多候选目录，复制所有 asan DLL。
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dest", required=True)
    args = parser.parse_args()
    dest = Path(args.dest)
    dest.mkdir(parents=True, exist_ok=True)
    clang = shutil.which("clang")
    if not clang:
        fallback = Path(r"C:\Program Files\LLVM\bin\clang.exe")
        if not fallback.is_file():
            raise SystemExit("找不到 clang")
        clang = str(fallback)
    candidates = [Path(clang).parent]
    try:
        runtime = subprocess.check_output(
            [clang, "--print-runtime-dir"], text=True).strip()
        if runtime:
            candidates.append(Path(runtime))
    except (OSError, subprocess.CalledProcessError):
        pass
    copied = 0
    for directory in candidates:
        for dll in directory.glob("clang_rt.asan*.dll"):
            shutil.copy2(dll, dest / dll.name)
            copied += 1
        if copied:
            break
    if copied == 0:
        raise SystemExit(f"没有找到 ASan DLL：{candidates}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
