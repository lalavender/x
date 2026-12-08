#!/usr/bin/env python3
"""Deterministic mutation fuzz gate for the yh compiler front end.

The gate treats a crash or a hang as a failure. A diagnostic exit is a pass.
It is intentionally standalone: run it with

    python3 tests/tools/fuzz/check.py --compiler-path ./yh

Use --full N to also run N mutated sources through the complete compile path.
"""

import argparse
import glob
import os
import random
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MAX_SOURCE = 20000
MAX_CASES = 20000


def corpus_files():
    """Return small .yh files from the syntax and run corpora."""
    paths = []
    for pattern in ("tests/yh/**/*.yh", "tests/yh-run/**/*.yh"):
        paths.extend(glob.glob(str(ROOT / pattern), recursive=True))
    return [path for path in paths if os.path.isfile(path)
            and os.path.getsize(path) <= MAX_SOURCE]


def mutate(data, rng):
    """Apply a few byte-level edits. The result need not be valid yh."""
    out = bytearray(data)
    for _ in range(rng.randint(1, 6)):
        if not out:
            out = bytearray(b"x")
        index = rng.randrange(len(out))
        op = rng.randrange(6)
        if op == 0:
            out[index] = rng.randrange(256)
        elif op == 1:
            del out[index:index + rng.randint(1, 50)]
        elif op == 2:
            out[index:index] = bytes(rng.randrange(256)
                                     for _ in range(rng.randint(1, 20)))
        elif op == 3:
            out = out[:index]
        elif op == 4:
            out[index:index] = rng.choice(
                [b"{", b"}", b"(", b")", b"[", b"]", b'"', b"\x00",
                 b"\n", b"fn ", b"0x", b"..."])
        else:
            out[index:index] = out[max(0, index - 20):index]
    return bytes(out)


def run_one(args, timeout):
    """Return (status, detail). status is 'ok', 'crash', or 'timeout'."""
    try:
        result = subprocess.run(
            args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=timeout, env={**os.environ, "YH_CACHE": "off"})
    except subprocess.TimeoutExpired:
        return "timeout", ""
    if result.returncode < 0 or result.returncode >= 128:
        return "crash", f"returncode={result.returncode}"
    return "ok", ""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler-path", default=str(ROOT / "yh"))
    parser.add_argument("--cases", type=int, default=200)
    parser.add_argument("--full", type=int, default=0,
                        help="also run N cases through the full compile path")
    parser.add_argument("--seed", type=int, default=20261208)
    parser.add_argument("--timeout", type=float, default=5.0)
    args = parser.parse_args()
    if args.cases < 1 or args.cases > MAX_CASES:
        parser.error(f"--cases must be 1..{MAX_CASES}")
    compiler = str(Path(args.compiler_path).resolve())
    sources = corpus_files()
    if not sources:
        parser.error("no corpus files found")
    rng = random.Random(args.seed)
    failures = []
    with tempfile.TemporaryDirectory(prefix="yh-fuzz-") as work:
        work = Path(work)
        for index in range(args.cases):
            source = Path(rng.choice(sources)).read_bytes()
            case = work / f"case-{index}.yh"
            case.write_bytes(mutate(source, rng))
            status, detail = run_one(
                [compiler, "--syntax-check", str(case)], args.timeout)
            if status != "ok":
                failures.append((str(case), status, detail))
                break
        for index in range(args.full):
            source = Path(rng.choice(sources)).read_bytes()
            case = work / f"full-{index}.yh"
            case.write_bytes(mutate(source, rng))
            output = work / f"full-{index}.out"
            status, detail = run_one(
                [compiler, str(case), "-o", str(output)], args.timeout)
            if status != "ok":
                failures.append((str(case), status, detail))
                break
    total = args.cases + args.full
    if failures:
        for path, status, detail in failures:
            print(f"FAIL {status}: {path} {detail}", file=sys.stderr)
        print(f"fuzz: {total} cases, {len(failures)} failed")
        return 1
    print(f"fuzz: {total} cases, 0 crashes, 0 timeouts")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
