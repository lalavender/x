#!/usr/bin/env python3
"""parallel-gates.py 的 fail-fast 行为验收。

覆盖：
- 一个门失败后，运行中的门被终止、排队中的门不再启动；
- --keep-going 仍按原行为跑完并汇总；
- 输出顺序仍按 --gate 声明顺序。
"""

import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "tests" / "selfhost" / "gates" / "parallel-gates.py"
WORK = ROOT / "tmp" / "parallel-gates-check"


def run_script(work: Path, jobs: int, *gate_args: str) -> subprocess.CompletedProcess:
    """调用 parallel-gates.py，返回完整进程结果。"""
    work.mkdir(parents=True, exist_ok=True)
    argv = [
        sys.executable, str(SCRIPT),
        "--jobs", str(jobs), "--workdir", str(work), "--timeout", "30",
        *gate_args,
    ]
    return subprocess.run(argv, capture_output=True, text=True, timeout=60)


def main() -> int:
    shutil.rmtree(WORK, ignore_errors=True)
    fast = WORK / "fast"
    fail_marker = fast / "queued.marker"
    slow_marker = fast / "slow.marker"
    started = time.monotonic()
    proc = run_script(
        fast, 2,
        "--gate", "fail", "--", sys.executable, "-c",
        "import time,sys; time.sleep(0.1); sys.exit(1)",
        "--gate", "slow", "--", sys.executable, "-c",
        f"import time,pathlib; time.sleep(8); "
        f"pathlib.Path({str(slow_marker)!r}).write_text('x')",
        "--gate", "queued", "--", sys.executable, "-c",
        f"import pathlib; "
        f"pathlib.Path({str(fail_marker)!r}).write_text('x')",
    )
    elapsed = time.monotonic() - started
    text = proc.stdout + proc.stderr
    fast_ok = (
        proc.returncode == 1
        and elapsed < 4.0
        and not fail_marker.exists()
        and not slow_marker.exists()
        and "FAIL（fail-fast" in text
        and "[slow] CANCEL" in text
        and "[queued] SKIP" in text
    )
    # 输出顺序必须仍是声明顺序：fail -> slow -> queued。
    order_ok = text.find("[fail] FAIL (") < text.find("[slow] CANCEL (") \
        < text.find("[queued] SKIP (")
    print(("PASS" if fast_ok and order_ok else "FAIL")
          + " fail-fast：失败后终止运行中门并跳过排队门")
    if not (fast_ok and order_ok):
        print(f"  退出码 {proc.returncode}，耗时 {elapsed:.2f}s")
        print(text[-1200:])

    keep = WORK / "keep"
    ok_marker = keep / "ok.marker"
    proc2 = run_script(
        keep, 2, "--keep-going",
        "--gate", "fail", "--", sys.executable, "-c", "import sys; sys.exit(1)",
        "--gate", "ok", "--", sys.executable, "-c",
        f"import pathlib; "
        f"pathlib.Path({str(ok_marker)!r}).write_text('x')",
    )
    text2 = proc2.stdout + proc2.stderr
    keep_ok = (
        proc2.returncode == 1
        and ok_marker.exists()
        and "[ok] OK" in text2
        and "0 取消" in text2
    )
    print(("PASS" if keep_ok else "FAIL")
          + " --keep-going：失败后仍执行其余门")
    if not keep_ok:
        print(f"  退出码 {proc2.returncode}")
        print(text2[-1200:])

    shutil.rmtree(WORK, ignore_errors=True)
    return 0 if fast_ok and order_ok and keep_ok else 1


if __name__ == "__main__":
    sys.exit(main())
