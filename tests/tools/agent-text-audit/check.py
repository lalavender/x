#!/usr/bin/env python3
"""agent-text-audit 自测：真实仓库通过，合成违规逐项被报告。"""

import importlib.util
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TOOL = ROOT / "tools" / "agent-text-audit.py"


def load_tool():
    """加载工具模块，便于对临时根目录跑断言。"""
    spec = importlib.util.spec_from_file_location("agent_text_audit", TOOL)
    if spec is None or spec.loader is None:
        raise AssertionError(f"无法加载 {TOOL}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def point_at(module, root: Path) -> None:
    """把模块的全局根指向临时仓库。"""
    module.ROOT = root
    module.DESIGN_INDEX = root / "docs" / "03-design" / "README.md"
    module.ENTRY_DOCS = (
        root / "README.md",
        root / "compiler" / "README.md",
        module.DESIGN_INDEX,
    )


def baseline(root: Path) -> None:
    """建一份最小合法仓库。"""
    for child in root.iterdir():
        if child.is_dir():
            shutil.rmtree(child)
        else:
            child.unlink()
    (root / "docs" / "03-design").mkdir(parents=True)
    (root / "AGENTS.md").write_text("# yh\n\n- 构建并验证。\n", encoding="utf-8")
    (root / "README.md").write_text("# yh\n\n[设计](docs/03-design/README.md)\n",
                                    encoding="utf-8")
    (root / "justfile").write_text("test:\n    @true\n", encoding="utf-8")
    (root / "docs" / "03-design" / "README.md").write_text(
        "# 设计\n\n- [规范](spec.md)\n", encoding="utf-8")
    (root / "docs" / "03-design" / "spec.md").write_text("# 规范\n", encoding="utf-8")


def errors(module, root: Path) -> list[str]:
    """跑一次断言。"""
    point_at(module, root)
    return module.instruction_errors()


def main() -> int:
    """先跑真实仓库，再对合成违规逐项断言。"""
    real = subprocess.run([sys.executable, str(TOOL), "--check"],
                          capture_output=True, text=True, timeout=120)
    if real.returncode != 0 or "PASS 智能体文本" not in real.stdout:
        print("FAIL " + real.stdout + real.stderr, file=sys.stderr)
        return 1
    print("PASS real：根指令预算、目标与路径断言全部成立")

    module = load_tool()
    with tempfile.TemporaryDirectory(prefix="agent-text-") as folder:
        root = Path(folder)
        baseline(root)
        assert errors(module, root) == [], errors(module, root)

        cases = [
            ("AGENTS 预算", lambda: (root / "AGENTS.md").write_text(
                "# yh\n" + "x" * 2000 + "\n", encoding="utf-8"), "AGENTS.md"),
            ("根目录多余 Markdown", lambda: (root / "CONTEXT.md").write_text(
                "# 多余\n", encoding="utf-8"), "根目录多余 Markdown"),
            ("第二份系统提示词", lambda: (
                (root / ".seed").mkdir(),
                (root / ".seed" / "APPEND_SYSTEM.md").write_text("# x\n", encoding="utf-8"),
            ), ".seed/"),
            ("设计文档未入索引", lambda: (
                (root / "docs" / "03-design" / "orphan.md").write_text("# x\n", encoding="utf-8"),
            ), "设计文档未入索引"),
            ("不存在的 just 目标", lambda: (root / "AGENTS.md").write_text(
                "# yh\n\n`just no-such-target`\n", encoding="utf-8"), "不存在的 just 目标"),
            ("不存在的路径", lambda: (root / "README.md").write_text(
                "# yh\n\n`docs/missing.md`\n", encoding="utf-8"), "不存在的路径"),
        ]
        for label, mutate, needle in cases:
            baseline(root)
            mutate()
            found = errors(module, root)
            assert any(needle in error for error in found), f"{label}: {found}"
            print(f"PASS synthetic：{label} 被报告")
    print("agent-text-audit: 7/7 通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
