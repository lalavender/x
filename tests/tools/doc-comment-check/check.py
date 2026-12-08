#!/usr/bin/env python3
"""doc-comment-check 自测：真实仓库的声明注释欠账不超过基线。"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TOOL = ROOT / "tools" / "doc-comment-check.py"


def main() -> int:
    """跑真实工具，断言退出码与输出。"""
    proc = subprocess.run([sys.executable, str(TOOL)], capture_output=True, text=True, timeout=120)
    if proc.returncode != 0 or "PASS 声明注释" not in proc.stdout:
        print("FAIL " + proc.stdout + proc.stderr, file=sys.stderr)
        return 1
    print("PASS 声明注释预算")
    return 0


if __name__ == "__main__":
    sys.exit(main())
