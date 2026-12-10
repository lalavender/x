#!/usr/bin/env python3
"""yh-style-check 自测：真实源码通过，合成违规逐项被报告。"""

import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TOOL = ROOT / "tools" / "yh-style-check.py"


def run(root: Path) -> subprocess.CompletedProcess:
    """在指定根目录跑检查工具。"""
    return subprocess.run(
        [sys.executable, str(TOOL), "--root", str(root), "--check"],
        capture_output=True, text=True, timeout=120,
    )


def main() -> int:
    """先跑真实仓库，再对合成文件逐项断言。"""
    real = run(ROOT)
    if real.returncode != 0:
        print("FAIL 真实源码：\n" + real.stdout + real.stderr, file=sys.stderr)
        return 1
    print("PASS real：真实源码排版通过")

    with tempfile.TemporaryDirectory(prefix="yh-style-") as folder:
        root = Path(folder)
        (root / "compiler").mkdir()
        (root / "tests").mkdir()
        good = root / "compiler" / "good.yh"
        good.write_text("module good\n", encoding="utf-8")
        clean = run(root)
        assert clean.returncode == 0, clean.stdout + clean.stderr

        cases = {
            "tab": "module bad\n\tlet x int = 1\n",
            "trail": "module bad\nlet x int = 1   \n",
            "crlf": "module bad\r\nlet x int = 1\r\n",
            "eof": "module bad\nlet x int = 1",
        }
        for name, body in cases.items():
            path = root / "compiler" / f"bad_{name}.yh"
            path.write_bytes(body.encode("utf-8"))
            proc = run(root)
            assert proc.returncode != 0, f"{name}: 违规未报告"
            assert f"bad_{name}.yh" in proc.stdout, f"{name}: 报告未点名\n{proc.stdout}"
            path.unlink()

        tab = root / "tests" / "fixture.yh"
        tab.write_text("module fixture\n\tlet x int = 1\n", encoding="utf-8")
        allowed = run(root)
        assert allowed.returncode == 0, "tests/ 的 tab 被误报\n" + allowed.stdout
    print("PASS synthetic：tab/行尾空白/CRLF/缺尾换行均被报告，tests/ tab 放行")
    print("yh-style-check: 6/6 通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
