#!/usr/bin/env python3
"""对比默认 checked 与 YH_CHECKED=0 的生成代码运行期和体积。

只用于性能对照；生产默认仍是 checked。两侧交替运行，输出中位数和范围。
"""

from __future__ import annotations

import argparse
import os
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = b"""module main
fn main(argc int, argv **char) int {
    let a [1024]int
    let limit int = 1024 + getpid() - getpid()
    let i int = 0
    for i < limit {
        a[i] = i + argc
        i += 1
    }
    let total int = 0
    let round int = 0
    for round < 200000 {
        let j int = 0
        for j < limit {
            total = total + a[j]
            j += 1
        }
        round += 1
    }
    if (total == 0) { return 99 }
    return total & 127
}
"""


def run(cmd, env, timeout=120):
    return subprocess.run(cmd, env=env, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, timeout=timeout)


def measure_runs(path: Path, runs: int, env: dict[str, str]) -> tuple[list[float], int]:
    times = []
    codes = []
    for _ in range(runs):
        start = time.perf_counter()
        result = run([str(path)], env)
        times.append(time.perf_counter() - start)
        codes.append(result.returncode)
    return times, codes[0]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler", default=str(ROOT / "yh"))
    parser.add_argument("--runs", type=int, default=7)
    parser.add_argument("--checked-opt", choices=("0", "2"), default="2")
    parser.add_argument("--unchecked-opt", choices=("0", "2"), default="0")
    args = parser.parse_args()
    compiler = str(Path(args.compiler).resolve())
    work = Path(tempfile.mkdtemp(prefix="yh-checked-bench-"))
    source = work / "bench.yh"
    source.write_bytes(SOURCE)
    base_env = {**os.environ, "YH_CACHE": "off"}
    modes = [("checked", {**base_env}, args.checked_opt),
             ("unchecked", {**base_env, "YH_CHECKED": "0"}, args.unchecked_opt)]
    binaries = {}
    compile_times = {}
    for name, env, opt in modes:
        output = work / f"bench-{name}"
        start = time.perf_counter()
        result = run([compiler, "-O" + opt, str(source), "-o", str(output)], env)
        compile_times[name] = time.perf_counter() - start
        if result.returncode != 0:
            raise SystemExit(f"编译失败: {name}")
        binaries[name] = output
    print(f"checked=O{args.checked_opt} unchecked=O{args.unchecked_opt} runs={args.runs}")
    for name in binaries:
        print(f"{name}: compile={compile_times[name]:.3f}s size={binaries[name].stat().st_size} bytes")
    results = {}
    codes = {}
    for index in range(args.runs):
        order = modes if index % 2 == 0 else list(reversed(modes))
        for name, env, opt in order:
            times, code = measure_runs(binaries[name], 1, env)
            results.setdefault(name, []).extend(times)
            codes.setdefault(name, set()).add(code)
    for name, values in results.items():
        print(f"{name}: median={statistics.median(values):.6f}s "
              f"min={min(values):.6f}s max={max(values):.6f}s "
              f"codes={sorted(codes[name])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
