#!/usr/bin/env python3
"""judge-perf：以整个编译器为主的性能测量。

两个 workload：

1. `no-change`：同一二进制、同一项目的完整构建 vs stamp 快路径，配对 A/B；
2. `cold`：每次用全新 `YH_BUILD_CACHE` + `YH_CACHE=off` 冷编整个 `compiler/`，
   测墙钟、产物 SHA-256 与 load1。

默认 `all`，因为用户已定 workload 以整个编译器为主。合成语料只作内存/
斜率旁证，不在这里冒充主指标。

协议：
- 同机、同源码、同一编译器；
- 预热后至少 3 轮，报告 median 与范围；
- 每轮校验产物 SHA-256，不一致则该批无效；
- 记录 load1；峰值 > 8 的批次只作参考；
- no-change 的配对样本做 1000 次 bootstrap 95% CI。

用法：
    python3 tools/judge-perf.py --workload all
    python3 tools/judge-perf.py --workload cold --rounds 5 --json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "tmp" / "judge" / "perf"


def sha256(path: Path) -> str:
    """流式哈希，避免把 60 MB 产物一次读进内存。"""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run_build(compiler: Path, project: Path, output: Path, full: bool,
              extra_env: dict | None = None) -> dict:
    """跑一次构建；full=True 时禁用 stamp 快路径。"""
    env = dict(os.environ)
    env.pop("YH_BUILD_STAMP", None)
    if full:
        env["YH_BUILD_STAMP"] = "0"
    if extra_env:
        env.update(extra_env)
    started = time.perf_counter()
    result = subprocess.run([str(compiler), "build", "-o", str(output)],
                            cwd=project, env=env, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            timeout=900)
    elapsed = time.perf_counter() - started
    return {"seconds": elapsed, "rc": result.returncode,
            "output": result.stdout[-500:]}


def load1() -> float:
    """取 1 分钟负载；Windows 没有 getloadavg 时返回 0。"""
    try:
        return os.getloadavg()[0]
    except (AttributeError, OSError):
        return 0.0


def bootstrap_ci(values: list[float], rounds: int = 1000) -> list[float]:
    """配对比值的中位数 bootstrap 95% CI。"""
    if not values:
        return [float("nan"), float("nan")]
    rng = random.Random(20261209)
    medians = []
    for _ in range(rounds):
        sample = [rng.choice(values) for _ in values]
        medians.append(statistics.median(sample))
    medians.sort()
    return [medians[int(0.025 * (len(medians) - 1))],
            medians[int(0.975 * (len(medians) - 1))]]


def cold_round(compiler: Path, project: Path, index: int) -> dict:
    """一次冷编：全新 build cache、关闭 stamp 与全局缓存。"""
    cache = WORK / f"cold-cache-{index}"
    output = WORK / "cold-out"
    shutil.rmtree(cache, ignore_errors=True)
    output.unlink(missing_ok=True)
    load = load1()
    result = run_build(compiler, project, output, full=True, extra_env={
        "YH_CACHE": "off",
        "YH_BUILD_CACHE": str(cache),
    })
    digest = sha256(output) if output.is_file() else ""
    # 产物只留哈希；缓存目录删掉，避免 20 MB 级中间物堆积。
    shutil.rmtree(cache, ignore_errors=True)
    output.unlink(missing_ok=True)
    return {"round": index + 1, "load1": round(load, 2),
            "seconds": round(result["seconds"], 4), "rc": result["rc"],
            "sha256": digest, "valid": result["rc"] == 0 and bool(digest)}


def main() -> int:
    """跑选定 workload，校验 checksum，输出原始数据与 CI。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", default=str(ROOT / "yh"))
    parser.add_argument("--project", default=str(ROOT / "compiler"))
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--workload", choices=("all", "no-change", "cold"),
                        default="all")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--allow-missing", action="store_true",
                        help="项目未构建时记 gap 而不是失败")
    args = parser.parse_args()
    compiler = Path(args.compiler).resolve()
    project = Path(args.project).resolve()
    output = project / ".build" / "yh"
    if not compiler.is_file():
        print(f"GAP 编译器不存在：{compiler}", file=sys.stderr)
        return 0 if args.allow_missing else 1
    needs_warm = args.workload in ("all", "no-change")
    if needs_warm and not (project / ".build").is_dir():
        print(f"GAP 项目未构建（缺 {project / '.build'}）；先跑 just dev",
              file=sys.stderr)
        return 0 if args.allow_missing else 1
    WORK.mkdir(parents=True, exist_ok=True)

    report = {
        "compiler": str(compiler.relative_to(ROOT)) if compiler.is_relative_to(ROOT)
        else str(compiler),
        "compiler_sha256": sha256(compiler),
        "workload_mode": args.workload,
        "rounds_requested": args.rounds,
    }
    invalid: list[dict] = []
    high_load: list[dict] = []

    if needs_warm:
        warm = run_build(compiler, project, output, full=True)
        if warm["rc"] != 0 or not output.is_file():
            print("FAIL 预热完整构建失败", file=sys.stderr)
            print(warm["output"], file=sys.stderr)
            return 1
        stamp_warm = run_build(compiler, project, output, full=False)
        if stamp_warm["rc"] != 0 or not output.is_file():
            print("FAIL 预热 stamp 构建失败", file=sys.stderr)
            print(stamp_warm["output"], file=sys.stderr)
            return 1
        baseline_hash = sha256(output)
        rows = []
        for index in range(args.rounds):
            load = load1()
            full = run_build(compiler, project, output, full=True)
            full_hash = sha256(output) if output.is_file() else ""
            stamp = run_build(compiler, project, output, full=False)
            stamp_hash = sha256(output) if output.is_file() else ""
            ok = (full["rc"] == 0 and stamp["rc"] == 0
                  and full_hash == stamp_hash == baseline_hash)
            row = {"round": index + 1, "load1": round(load, 2),
                   "full_s": round(full["seconds"], 4),
                   "stamp_s": round(stamp["seconds"], 4),
                   "ratio": round(full["seconds"] / stamp["seconds"], 3)
                   if stamp["seconds"] else None,
                   "valid": ok}
            if not ok:
                invalid.append({"workload": "no-change", "round": index + 1,
                                "full_rc": full["rc"], "stamp_rc": stamp["rc"],
                                "full_hash": full_hash[:16],
                                "stamp_hash": stamp_hash[:16],
                                "baseline_hash": baseline_hash[:16]})
            if load > 8:
                high_load.append({"workload": "no-change", "round": index + 1,
                                  "load1": round(load, 2)})
            rows.append(row)
        ratios = [row["ratio"] for row in rows if row["valid"] and row["ratio"]]
        ci = bootstrap_ci(ratios)
        report["no_change"] = {
            "workload": "compiler no-change build",
            "baseline_output_sha256": baseline_hash,
            "rounds": rows,
            "ratio_median": round(statistics.median(ratios), 3) if ratios else None,
            "ratio_ci95": [round(ci[0], 3), round(ci[1], 3)],
        }

    if args.workload in ("all", "cold"):
        # 预热一次冷编，排除首次页缓存差异；预热不进报告。
        cold_round(compiler, project, -1)
        cold_rows = [cold_round(compiler, project, index)
                     for index in range(args.rounds)]
        cold_hashes = {row["sha256"] for row in cold_rows if row["valid"]}
        if len(cold_hashes) > 1:
            invalid.append({"workload": "cold", "reason": "产物 SHA-256 不一致",
                            "hashes": sorted(h[:16] for h in cold_hashes)})
        for row in cold_rows:
            if not row["valid"]:
                invalid.append({"workload": "cold", "round": row["round"],
                                "rc": row["rc"]})
            if row["load1"] > 8:
                high_load.append({"workload": "cold", "round": row["round"],
                                  "load1": row["load1"]})
        times = [row["seconds"] for row in cold_rows if row["valid"]]
        report["cold"] = {
            "workload": "compiler cold build (fresh build cache, YH_CACHE=off)",
            "rounds": cold_rows,
            "median_s": round(statistics.median(times), 3) if times else None,
            "range_s": [round(min(times), 3), round(max(times), 3)] if times else None,
            "sha256": sorted(cold_hashes)[0] if len(cold_hashes) == 1 else None,
        }

    report["invalid"] = invalid
    report["high_load"] = high_load
    report["verdict"] = "invalid" if invalid else (
        "reference-only" if high_load else "ok")
    (WORK / "ab.json").write_text(json.dumps(report, ensure_ascii=False,
                                              indent=2) + "\n", encoding="utf-8")
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"workload={args.workload} rounds={args.rounds} "
              f"verdict={report['verdict']}")
        if "no_change" in report:
            for row in report["no_change"]["rounds"]:
                print(f"  no-change round {row['round']}: "
                      f"full={row['full_s']}s stamp={row['stamp_s']}s "
                      f"ratio={row['ratio']} load1={row['load1']} valid={row['valid']}")
            print(f"  no-change ratio median={report['no_change']['ratio_median']} "
                  f"CI95={report['no_change']['ratio_ci95']}")
        if "cold" in report:
            for row in report["cold"]["rounds"]:
                print(f"  cold round {row['round']}: {row['seconds']}s "
                      f"load1={row['load1']} valid={row['valid']}")
            print(f"  cold median={report['cold']['median_s']}s "
                  f"range={report['cold']['range_s']} "
                  f"sha256={str(report['cold']['sha256'])[:16]}…")
    if invalid:
        print("FAIL 性能批次无效；不得据此下结论", file=sys.stderr)
        return 1
    if high_load:
        print("WARN load1 > 8：只作参考", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
