#!/usr/bin/env python3
"""version-check 自测：真实仓库三处版本一致。"""

import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TOOL = ROOT / "tools" / "version-check.py"


def main() -> int:
    """跑真实工具，断言退出码与输出。"""
    proc = subprocess.run([sys.executable, str(TOOL)], capture_output=True, text=True)
    if proc.returncode != 0 or "PASS 版本一致" not in proc.stdout:
        print("FAIL " + proc.stdout + proc.stderr, file=sys.stderr)
        return 1
    print("PASS 版本一致")
    return 0


if __name__ == "__main__":
    sys.exit(main())
