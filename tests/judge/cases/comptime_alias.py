#!/usr/bin/env python3
"""comptime_alias：跨模块编译期 alias.Type 解析的历史判据。

从修复提交取出 `tests/modules/projects/comptimecross` 夹具，用待测 compiler
构建 host 并运行。父提交在 `math/src/base/base.yh` 报未声明名字；修复提交
构建并运行成功。

退出码：0 = 夹具构建且运行成功（绿）；1 = 构建/运行失败（红）。
"""

from __future__ import annotations

import argparse
import io
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
FIXTURE = "tests/modules/projects/comptimecross"


def extract(commit: str, work: Path) -> Path:
    """从 git 提交取出夹具目录，返回仓库内相对路径的落地目录。"""
    blob = subprocess.check_output(
        ["git", "archive", commit, "--", FIXTURE], cwd=ROOT)
    with tarfile.open(fileobj=io.BytesIO(blob)) as archive:
        archive.extractall(work)
    return work / FIXTURE


def main() -> int:
    """构建并运行 host 子项目。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", required=True)
    parser.add_argument("--workdir", required=True)
    parser.add_argument("--commit", default="6374509")
    args = parser.parse_args()
    compiler = Path(args.compiler).resolve()
    work = Path(args.workdir).resolve()
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    fixture = extract(args.commit, work)
    host = fixture / "host"
    env = dict(os.environ)
    env.update({
        "YH_CACHE": "off",
        "YH_BUILD_CACHE": str(work / "cache"),
    })
    built = subprocess.run([str(compiler), "build"], cwd=host, env=env,
                           text=True, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, timeout=600)
    program = host / ".build" / "comptimecross_host"
    if built.returncode != 0 or not program.is_file():
        print("RED 夹具构建失败")
        print(built.stdout[-2000:])
        return 1
    executed = subprocess.run([str(program)], cwd=host, env=env,
                              text=True, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=120)
    print(f"build=0 run={executed.returncode} output={executed.stdout[-200:]!r}")
    if executed.returncode == 0:
        print("GREEN 跨模块编译期 alias 解析通过")
        return 0
    print("RED 运行失败")
    return 1


if __name__ == "__main__":
    sys.exit(main())
