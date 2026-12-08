#!/usr/bin/env python3
"""agent-text-audit 自测：根指令预算与可验证断言全部成立。"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TOOL = ROOT / "tools" / "agent-text-audit.py"


def main() -> int:
    """跑真实仓库的盘点与守卫。"""
    proc = subprocess.run([sys.executable, str(TOOL), "--check"],
                          capture_output=True, text=True, timeout=120)
    if proc.returncode != 0 or "PASS 智能体文本" not in proc.stdout:
        print("FAIL " + proc.stdout + proc.stderr, file=sys.stderr)
        return 1
    report = subprocess.run([sys.executable, str(TOOL)],
                            capture_output=True, text=True, timeout=120)
    if report.returncode != 0 or "份，" not in report.stdout:
        print("FAIL 盘点输出缺失", file=sys.stderr)
        return 1
    print("PASS 根指令预算与断言")
    return 0


if __name__ == "__main__":
    sys.exit(main())
