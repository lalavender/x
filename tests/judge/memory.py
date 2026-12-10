#!/usr/bin/env python3
"""judge-memory：3000/6000 函数语料的峰值 RSS 回归门。

用最新的编译器测合成语料，轮询 /bin/ps 的 RSS。阈值是当前已达成基线，
不是 64/128 MB 的最终目标；先锁住 3 倍改善，后续优化再下调。
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / "tmp" / "judge-memory"
LIMITS_MB = {3000: 64, 6000: 128}


def corpus(path: Path, count: int) -> None:
    """生成 count 个平凡 pub 函数。"""
    lines = ["module main", ""]
    for i in range(count):
        lines.append(f"pub fn g{i}() int {{ return {i % 7} }}")
    expected = ((count - 1) % 7)
    lines += ["", "fn main() int {",
              f"    if (g0() + g{count - 1}() != {expected}) {{ return 1 }}",
              "    return 0", "}", ""]
    path.write_text("\n".join(lines), encoding="utf-8")


def peak_rss(compiler: Path, source: Path, output: Path) -> tuple[int, int]:
    """编译一次，返回 (退出码, 峰值 MB)。"""
    env = dict(os.environ)
    env.pop("YH_BUILD_CACHE", None)
    env["YH_CACHE"] = "off"
    proc = subprocess.Popen([str(compiler), "-O2", str(source), "-o", str(output)],
                            env=env, stdout=subprocess.DEVNULL,
                            stderr=subprocess.PIPE, text=True)
    peak = 0
    while proc.poll() is None:
        try:
            text = subprocess.check_output(
                ["/bin/ps", "-o", "rss=", "-p", str(proc.pid)],
                text=True, stderr=subprocess.DEVNULL).strip()
            peak = max(peak, int(text or 0))
        except (OSError, ValueError):
            pass
        time.sleep(0.005)
    _, err = proc.communicate()
    if proc.returncode != 0:
        print(err[-1200:])
    return proc.returncode, peak // 1024


def main() -> int:
    """跑两个规模并核对阈值。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", default=str(ROOT / "yh"))
    parser.add_argument("--no-prepare", action="store_true",
                        help="直接测传入编译器，不再用自举一代生成测量用二进制")
    args = parser.parse_args()
    compiler = Path(args.compiler).resolve()
    WORK.mkdir(parents=True, exist_ok=True)
    if not args.no_prepare:
        # dev 的 ./yh 由旧种子构建，自身 runtime 仍是旧实现；先用它自编一代，
        # 测到的才是当前源码生成的编译器。
        prepared = WORK / "yh-source"
        env = dict(os.environ)
        env.update({"YH_CACHE": "off", "YH_BUILD_STAMP": "0",
                    "YH_BUILD_CACHE": str(WORK / "build-cache"),
                    "YH_STDLIB": str(ROOT / "libs")})
        built = subprocess.run([str(compiler), "build", "-o", str(prepared)],
                               cwd=ROOT / "compiler", env=env, text=True,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               timeout=1200)
        if built.returncode != 0 or not prepared.is_file():
            print("FAIL 内存门准备失败：当前源码无法自编")
            print(built.stdout[-1500:])
            return 1
        compiler = prepared
    failed = 0
    for count, limit in LIMITS_MB.items():
        source = WORK / f"gen{count}.yh"
        output = WORK / f"gen{count}.out"
        corpus(source, count)
        rc, rss = peak_rss(compiler, source, output)
        ran = subprocess.run([str(output)], capture_output=True)             if output.is_file() else None
        ok = (rc == 0 and output.is_file() and rss <= limit
              and ran is not None and ran.returncode == 0)
        print(f"{'PASS' if ok else 'FAIL'} memory {count}: "
              f"{rss} MB (limit {limit} MB) rc={rc} "
              f"run={None if ran is None else ran.returncode}")
        if not ok:
            failed += 1
    if failed:
        print(f"总计：失败 {failed}")
        return 1
    print("总计：全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
