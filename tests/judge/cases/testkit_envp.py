#!/usr/bin/env python3
"""testkit_envp：非 compiler 项目的 `yh test` 不应无条件导入 proj。

父提交生成的测试入口无条件 `import proj`，普通项目报「模块不存在: proj」；
修复提交只在项目提供 proj 模块时接线 envp。退出码 0 = yh test 全过。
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
name = "tkproj"
source = "."
'''

SOURCE = '''module app

test "t" {
    $assert(1 == 1, "ok")
}
'''


def main() -> int:
    """写最小测试项目并运行 yh test。"""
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
    (work / "app.yh").write_text(SOURCE, encoding="utf-8")
    env = dict(os.environ)
    env.update({"YH_CACHE": "off", "YH_BUILD_CACHE": str(work / "cache")})
    result = subprocess.run([str(compiler), "test", "--timeout", "60"],
                            cwd=work, env=env, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            timeout=600)
    print(result.stdout[-1000:])
    if result.returncode == 0 and "1 passed; 0 skipped; 0 failed" in result.stdout:
        print("GREEN 普通项目 yh test 通过")
        return 0
    print("RED 普通项目 yh test 失败")
    return 1


if __name__ == "__main__":
    sys.exit(main())
