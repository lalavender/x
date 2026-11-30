#!/usr/bin/env python3
"""docs-links 自测：当前文档全可达，且合成死链会被报告。"""

import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TOOL = ROOT / "tools" / "docs-links.py"


def load_tool():
    """加载工具模块。"""
    spec = importlib.util.spec_from_file_location("docs_links", TOOL)
    if spec is None or spec.loader is None:
        raise AssertionError(f"无法加载 {TOOL}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def main() -> int:
    """逐项断言。"""
    try:
        real = subprocess.run([sys.executable, str(TOOL), "--check"],
                              capture_output=True, text=True, timeout=120)
        if real.returncode != 0:
            raise AssertionError("当前文档存在死链：\n" + real.stdout + real.stderr)
        print("PASS real：当前文档链接全部可达")

        tool = load_tool()
        probe = ROOT / "tmp" / "docs-links-probe.md"
        probe.parent.mkdir(parents=True, exist_ok=True)
        probe.write_text("[坏链](missing-target.md)\n", encoding="utf-8")
        try:
            bad = tool.broken_links([probe])
        finally:
            probe.unlink(missing_ok=True)
        assert bad and bad[0][1] == "missing-target.md", bad
        print("PASS synthetic：死链被报告")
    except AssertionError as exc:
        print(f"FAIL {exc}", file=sys.stderr)
        return 1
    print("docs-links: 2/2 通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
