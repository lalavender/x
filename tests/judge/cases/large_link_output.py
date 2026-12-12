#!/usr/bin/env python3
"""大链接产物回归：超过 64 MiB 的程序仍要通过架构校验。

父提交把整个链接产物交给 read_source_at，产物大于源文件上限时误报
“源文件过大”；修复只读文件前缀并用文件大小校验签名范围。
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path


def run(args: list[str], cwd: Path, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(args, cwd=cwd, env=env, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler", required=True)
    parser.add_argument("--workdir", required=True)
    args = parser.parse_args()
    compiler = Path(args.compiler).resolve()
    work = Path(args.workdir)
    work.mkdir(parents=True, exist_ok=True)
    project = work / "large-link-output"
    if project.exists():
        shutil.rmtree(project)
    (project / "src").mkdir(parents=True)
    (project / "vendor").mkdir()
    (project / "src" / "main.yh").write_text(
        "module main\n"
        "@[extern] fn big_address() u64\n"
        "fn main() int {\n"
        "    if (big_address() == 0) { return 1 }\n"
        "    return 0\n"
        "}\n", encoding="utf-8")
    (project / "vendor" / "big.c").write_text(
        "#include <stdint.h>\n"
        "char big_data[70000000] = {1};\n"
        "uintptr_t big_address(void) { return (uintptr_t)big_data; }\n",
        encoding="utf-8")
    (project / "project.toml").write_text(
        '[project]\nos = "host"\narch = "host"\n'
        'name = "largeout"\nsource = "src"\n\n'
        '[c]\nobjects = ["vendor/big.o"]\n', encoding="utf-8")
    cc = os.environ.get("CC") or shutil.which("cc") or shutil.which("clang")
    if not cc:
        print("没有 C 编译器", file=sys.stderr)
        return 1
    built = run([cc, "-c", "vendor/big.c", "-o", "vendor/big.o"], project)
    if built.returncode != 0:
        print(built.stdout, file=sys.stderr)
        return 1
    env = {**os.environ, "YH_CACHE": "off"}
    built = run([str(compiler), "build"], project, env)
    if built.returncode != 0:
        print(built.stdout, file=sys.stderr)
        return 1
    candidates = [path for path in (project / ".build").glob("largeout*")
                  if path.is_file()]
    if not candidates:
        print("没有找到构建产物", file=sys.stderr)
        return 1
    output = candidates[0]
    if output.stat().st_size <= 64 * 1024 * 1024:
        print(f"产物未超过 64 MiB：{output.stat().st_size}", file=sys.stderr)
        return 1
    ran = run([str(output)], project, env)
    if ran.returncode != 0:
        print(ran.stdout, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
