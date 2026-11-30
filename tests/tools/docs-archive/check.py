#!/usr/bin/env python3
"""docs-archive 自测：02-plan 无未引用计划，归档计数可见。"""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TOOL = ROOT / "tools" / "docs-archive.py"


def main() -> int:
    """真实仓库运行守卫。"""
    proc = subprocess.run([sys.executable, str(TOOL), "--check"],
                          capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        print("FAIL " + proc.stdout + proc.stderr, file=sys.stderr)
        return 1
    assert "unreferenced=0" in proc.stdout, proc.stdout
    report = subprocess.run([sys.executable, str(TOOL)], capture_output=True,
                            text=True, timeout=120)
    assert report.returncode == 0 and "archived_plans=" in report.stdout, report.stdout
    print("PASS 02-plan 无未引用计划；归档计数可见")
    return 0


if __name__ == "__main__":
    sys.exit(main())
