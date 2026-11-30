#!/usr/bin/env python3
"""libs-audit 自测：真实标准库预算、合成环与目录错位。"""

import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TOOL = ROOT / "tools" / "libs-audit.py"


def load_tool():
    """加载工具模块。"""
    spec = importlib.util.spec_from_file_location("libs_audit", TOOL)
    if spec is None or spec.loader is None:
        raise AssertionError(f"无法加载 {TOOL}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def write(path: Path, text: str) -> None:
    """创建父目录并写文件。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_synthetic(tool) -> None:
    """合成 libs：a<->b 环、c 目录错位。"""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        write(root / "a" / "api.yh", "module a\nimport b\nlet x int = 0\n")
        write(root / "b" / "api.yh", "module b\nimport a\n")
        write(root / "nested" / "c" / "api.yh", "module c\n")
        facts = tool.collect(root)
        failures = tool.check(facts)
        joined = "\n".join(failures)
        assert "依赖环" in joined, joined
        assert "目录与模块名不一致" in joined, joined
    print("PASS synthetic：环与目录错位被拒绝")


def run_tool(*args) -> subprocess.CompletedProcess:
    """跑真实 CLI。"""
    return subprocess.run([sys.executable, str(TOOL), *args],
                          capture_output=True, text=True, timeout=120)


def test_real() -> None:
    """真实 libs：17 模块、0 环、0 超大文件、报告确定。"""
    checked = run_tool("--check")
    if checked.returncode != 0:
        raise AssertionError("--check 失败：\n" + checked.stdout + checked.stderr)
    payload = run_tool("--json")
    if payload.returncode != 0:
        raise AssertionError("--json 失败：\n" + payload.stderr)
    data = json.loads(payload.stdout)
    assert len(data["modules"]) == 18, len(data["modules"])
    assert data["large"] == [], data["large"]
    first = run_tool()
    second = run_tool()
    assert first.returncode == 0 and second.returncode == 0
    assert first.stdout == second.stdout, "报告不确定"
    print("PASS real：18 模块 / 0 超大文件 / 报告确定")


def main() -> int:
    """逐项运行。"""
    try:
        tool = load_tool()
        test_synthetic(tool)
        test_real()
    except AssertionError as exc:
        print(f"FAIL {exc}", file=sys.stderr)
        return 1
    print("libs-audit: 2/2 通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
