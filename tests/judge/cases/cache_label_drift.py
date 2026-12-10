#!/usr/bin/env python3
"""cache_label_drift：函数检查切片按数据标签布局失效的红/绿判据。

缺陷：字符串/静态数据的标签是模块级绝对计数，函数检查切片按标签号引用。
同一模块只改一个字面量时，未变函数的旧切片仍被接受，旧标签会映射到新的
字面量。文档里的复现是编译器规模；小项目 2 个函数不触发。

判据刻意用编译器自身作负载：
  1. 用待测 builder 冷编编译器一次；
  2. 再热编一次，确保函数切片已写入；
  3. 在 lex/api.yh 的 reset 函数里插入一个新字面量，只改一个函数的 token；
  4. 第三次构建编译器；
  5. 断言 yh-lex.o 同时含 "struct" 与 "probe-label"，且新编译器能解析 struct。

父提交在第 5 步失败（对象丢 struct，编译器把 struct 当标识符）；
修复提交通过。退出码：0 = 绿，1 = 红/失败。
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

PROBE = """module main

struct Point {
    x int
    y int
}

fn main() int {
    let p Point = Point{x: 1, y: 2}
    return p.x + p.y - 3
}
"""


def run(command: list[str], cwd: Path, env: dict, timeout: int = 900):
    """执行命令并合并输出；超时视为失败。"""
    try:
        return subprocess.run(command, cwd=cwd, env=env, text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              timeout=timeout)
    except subprocess.TimeoutExpired as error:
        class Result:
            returncode = 124
            stdout = (error.stdout or "") + "\nTIMEOUT"
        return Result()


def builder_env(source: Path, workdir: Path) -> dict:
    """builder 的隔离环境：本地函数缓存可写，全局缓存关闭。"""
    env = dict(os.environ)
    env.update({
        "YH_CACHE": "off",
        "YH_STDLIB": str(source / "libs"),
        "YH_BUILD_CACHE": str(workdir / "cache"),
        "PYTHONUTF8": "1",
    })
    return env


def build(builder: Path, source: Path, workdir: Path, index: int):
    """用待测 builder 构建一次编译器，输出到 workdir/yh<index>。"""
    output = workdir / f"yh{index}"
    result = run([str(builder), "build", "-o", str(output)],
                 cwd=source / "compiler", env=builder_env(source, workdir))
    return result, output


def syntax_ok(compiler: Path, probe: Path, env: dict) -> bool:
    """只做语法检查，避免把链接/SDK 差异混进判据。"""
    result = run([str(compiler), "--syntax-check", str(probe)],
                 cwd=probe.parent, env=env, timeout=120)
    return result.returncode == 0


def inject_label(source: Path) -> bool:
    """在 reset 函数里插入一个字面量，制造模块内标签漂移。

    只改 reset 的 token，不增删符号；其他函数（尤其 lexer.yh 里引用
    "struct" 的函数）的检查切片键不变，才会复用到旧标签。
    """
    path = source / "compiler" / "lex" / "api.yh"
    text = path.read_text(encoding="utf-8")
    old = """pub fn reset() void {
    g_lex.line = 1
    g_lex.lstart = 0
}"""
    new = """pub fn reset() void {
    g_lex.line = 1
    g_lex.lstart = 0
    if ("probe-label"[0] == 'p') { g_lex.lstart = 0 }
}"""
    if old not in text:
        return False
    path.write_text(text.replace(old, new, 1), encoding="utf-8")
    return True


def lex_object(workdir: Path) -> Path | None:
    """找到 lex 模块对象；不同缓存布局都按文件名收口。"""
    found = sorted((workdir / "cache").rglob("yh-lex.o"))
    return found[0] if found else None


def main() -> int:
    """跑完整序列并打印 RED/GREEN 依据。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", required=True, help="待测 builder 二进制")
    parser.add_argument("--workdir", required=True, help="隔离运行目录")
    parser.add_argument("--source", required=True, help="父提交源码副本")
    args = parser.parse_args()
    builder = Path(args.compiler).resolve()
    workdir = Path(args.workdir).resolve()
    source = Path(args.source).resolve()
    workdir.mkdir(parents=True, exist_ok=True)
    env = builder_env(source, workdir)
    probe = workdir / "struct_probe.yh"
    probe.write_text(PROBE, encoding="utf-8")

    first, yh1 = build(builder, source, workdir, 1)
    if first.returncode != 0 or not yh1.is_file():
        print("BUILD-ERROR 冷编失败")
        print(first.stdout[-2000:])
        return 1
    second, yh2 = build(builder, source, workdir, 2)
    if second.returncode != 0 or not yh2.is_file():
        print("BUILD-ERROR 热编失败")
        print(second.stdout[-2000:])
        return 1
    if not syntax_ok(yh2, probe, env):
        print("BUILD-ERROR 未注入标签前 yh2 已不能解析 struct")
        return 1
    if not inject_label(source):
        print("BUILD-ERROR 未找到 reset 函数插入点")
        return 1

    third, yh3 = build(builder, source, workdir, 3)
    if third.returncode != 0 or not yh3.is_file():
        print("RED 第三次构建失败")
        print(third.stdout[-2000:])
        return 1
    obj = lex_object(workdir)
    if obj is None:
        print("RED 找不到 yh-lex.o")
        return 1
    data = obj.read_bytes()
    has_struct = b"struct\x00" in data
    has_probe = b"probe-label\x00" in data
    parses = syntax_ok(yh3, probe, env)
    print(f"object={obj.relative_to(workdir)} struct={has_struct} "
          f"probe-label={has_probe} yh3_parses_struct={parses}")
    if has_struct and has_probe and parses:
        print("GREEN 标签漂移后旧切片失效，struct 字面量与语义都保留")
        return 0
    print("RED 标签漂移后旧切片被错误复用")
    return 1


if __name__ == "__main__":
    sys.exit(main())
