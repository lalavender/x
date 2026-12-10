#!/usr/bin/env python3
"""temp_symlink：缓存临时文件不跟随符号链接的历史判据。

用待测 compiler 构建一个小项目，删掉模块对象与 manifest，再在模块 worker
的 `<obj>.tmp.<pid>` 位置放指向 victim 的符号链接。修复提交会先 unlink
链接再独占创建，victim 保持不变；父提交会跟随链接覆盖 victim。

退出码：0 = victim 未变且对象已发布（绿）；1 = 被覆盖或构建失败（红）。
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

PROJECT = '''[project]
os = "host"
arch = "host"
name = "temp_symlink"
source = "."
'''

SOURCE = '''module main

fn main() int {
    return 0
}
'''


def run_build(compiler: Path, project: Path, cache: Path) -> subprocess.CompletedProcess:
    """同步构建一次，隔离本地缓存与全局缓存。"""
    env = dict(os.environ)
    env.update({
        "YH_BUILD_CACHE": str(cache),
        "YH_BUILD_STAMP": "0",
        "YH_CACHE": "off",
    })
    return subprocess.run([str(compiler), "build"], cwd=project, env=env,
                          text=True, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, timeout=300)


def main() -> int:
    """跑冷编、制造 symlink、重编并检查 victim。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", required=True)
    parser.add_argument("--workdir", required=True)
    args = parser.parse_args()
    compiler = Path(args.compiler).resolve()
    work = Path(args.workdir).resolve()
    project = work / "project"
    cache = work / "cache"
    if work.exists():
        shutil.rmtree(work)
    project.mkdir(parents=True)
    (project / "project.toml").write_text(PROJECT, encoding="utf-8")
    (project / "main.yh").write_text(SOURCE, encoding="utf-8")
    first = run_build(compiler, project, cache)
    if first.returncode != 0:
        print("BUILD-ERROR 冷编失败")
        print(first.stdout[-2000:])
        return 1
    objects = sorted(cache.rglob("*.o"))
    manifests = sorted(p for p in cache.rglob("manifest/*.manifest")
                       if not p.name.startswith("link."))
    if not objects or not manifests:
        print("BUILD-ERROR 没有模块对象或 manifest")
        return 1
    obj = objects[0]
    manifest = manifests[0]
    obj.unlink()
    manifest.unlink()
    victim = work / "victim"
    victim.write_text("VICTIM", encoding="utf-8")

    env = dict(os.environ)
    env.update({
        "YH_BUILD_CACHE": str(cache),
        "YH_BUILD_STAMP": "0",
        "YH_CACHE": "off",
    })
    proc = subprocess.Popen([str(compiler), "build"], cwd=project, env=env,
                            text=True, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE)
    links = []
    for offset in range(0, 512):
        link = Path(str(manifest) + ".tmp." + str(proc.pid + offset))
        try:
            os.symlink(victim, link)
            links.append(link)
        except FileExistsError:
            links.append(link)
        except OSError as error:
            proc.kill()
            proc.communicate()
            print(f"SYMLINK-ERROR {error}")
            return 1
    out, err = proc.communicate(timeout=300)
    used = any(not link.is_symlink() for link in links)
    victim_ok = victim.read_text(encoding="utf-8") == "VICTIM"
    for link in links:
        if link.is_symlink():
            link.unlink(missing_ok=True)
    print(f"rc={proc.returncode} used={used} obj={obj.exists()} "
          f"manifest={manifest.exists()} victim_ok={victim_ok}")
    if proc.returncode == 0 and used and obj.exists() and manifest.exists() and victim_ok:
        print("GREEN 临时文件未跟随符号链接")
        return 0
    print("RED 临时文件跟随符号链接或构建失败")
    print((out + err)[-1000:])
    return 1


if __name__ == "__main__":
    sys.exit(main())
