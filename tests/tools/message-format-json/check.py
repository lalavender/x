#!/usr/bin/env python3
"""message-format-json 自测：编译器 stderr 的每一行都必须是合法 JSON。"""

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_COMPILER = ROOT / "yh"
FAIL_CASE = ROOT / "tests" / "yh-run" / "fail" / "02-bad-assign.yh"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--compiler", default=str(DEFAULT_COMPILER))
    args = ap.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "json-probe"
        proc = subprocess.run(
            [args.compiler, "--message-format", "json", "-o", str(out),
             str(FAIL_CASE)],
            capture_output=True, text=True, timeout=60)
    if proc.returncode == 0:
        print("FAIL 预期编译失败", file=sys.stderr)
        return 1
    lines = [line for line in proc.stderr.splitlines() if line.strip()]
    if not lines:
        print("FAIL 没有诊断输出", file=sys.stderr)
        return 1
    for index, line in enumerate(lines, 1):
        try:
            item = json.loads(line)
        except json.JSONDecodeError as exc:
            print(f"FAIL 第 {index} 行不是 JSON: {exc}: {line}",
                  file=sys.stderr)
            return 1
        if item.get("type") != "diagnostic" or not item.get("message"):
            print(f"FAIL 第 {index} 行缺少诊断字段: {line}", file=sys.stderr)
            return 1
    print(f"PASS JSON 诊断 {len(lines)} 行")
    return 0


if __name__ == "__main__":
    sys.exit(main())
