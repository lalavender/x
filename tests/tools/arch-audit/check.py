#!/usr/bin/env python3
"""arch-audit 自测：解析边界、依赖环、导出面与真实仓库预算。

失败模式是「报告数字好看，但扫描漏了字符串/注释或子目录」：这里先用合成
目录验证 strip_noise/import_target/环检测/未用 pub，再对真实 compiler/ 跑
`--check`，并断言报告可重复。
"""

import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TOOL = ROOT / "tools" / "arch-audit.py"


def load_tool():
    """加载真实工具；dataclass 需要模块先进入 sys.modules。"""
    spec = importlib.util.spec_from_file_location("arch-audit", TOOL)
    if spec is None or spec.loader is None:
        raise AssertionError(f"无法加载工具：{TOOL}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def write(path: Path, text: str) -> None:
    """创建父目录并写入测试源码。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_noise(tool) -> None:
    """注释与字符串里的限定名不能贡献导出引用计数。"""
    source = (
        '// check.comment\n'
        '/* check.block */\n'
        'let s *char = "check.string"\n'
        "let c char = 'x'\n"
        'let keep int = 1\n'
    )
    clean = tool.strip_noise(source)
    assert "check." not in clean, clean
    assert "keep" in clean
    assert clean.count("\n") == source.count("\n")
    print("PASS strip_noise 剥离注释与字面量")


def test_import_target(tool) -> None:
    """libs.X 取 X；本地点分路径取最后一段。"""
    cases = {
        "libs.list": "list",
        "libs.os": "os",
        "a.cache": "cache",
        "proj": "proj",
    }
    for raw, expected in cases.items():
        got = tool.import_target(raw)
        assert got == expected, f"{raw}: {got} != {expected}"
    print("PASS import_target 路径映射")


def test_cycles(tool) -> None:
    """Tarjan 只报告真环，忽略无环的叶子节点。"""
    edges = {"a": {"b"}, "b": {"a"}, "c": {"a"}, "d": set()}
    assert tool.find_cycles(edges) == [["a", "b"]], tool.find_cycles(edges)
    assert tool.find_cycles({"a": set()}) == []
    print("PASS find_cycles 识别环与叶子")


def test_synthetic(tool) -> None:
    """合成目录：跨文件 import、别名引用、未用 pub、模块目录错位。"""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        write(root / "a" / "api.yh",
              "module a\n\nimport b\n\n"
              "pub fn used() void {}\n"
              "pub fn unused() void {}\n"
              "let state int = 0\n")
        write(root / "b" / "api.yh",
              "module b\n\nimport a as aa\n\n"
              "pub fn helper() void {}\n"
              "fn call() void { aa.used() }\n")
        write(root / "nested" / "c" / "api.yh", "module c\n")
        audit = tool.collect(root)
        assert sorted(audit.modules) == ["a", "b", "c"], sorted(audit.modules)
        assert sorted(audit.edges) == [("a", "b"), ("b", "a")], audit.edges
        assert audit.cycles == [["a", "b"]], audit.cycles
        unused = {(d.module, d.name) for d in audit.unused_pub}
        assert ("a", "unused") in unused
        assert ("a", "used") not in unused
        assert ("b", "helper") in unused
        assert audit.modules["a"].globals == 1
        assert any(m == "c" for m, _, _ in audit.dir_mismatches)
    print("PASS synthetic 目录：别名引用、未用 pub、环与目录错位")


def run_tool(*args) -> subprocess.CompletedProcess:
    """以子进程运行工具，验证用户实际使用的命令行。"""
    return subprocess.run([sys.executable, str(TOOL), *args],
                          capture_output=True, text=True, timeout=120)


def test_real_repo() -> None:
    """真实仓库：守卫通过、模块/边数量稳定、报告可重复。"""
    checked = run_tool("--check")
    if checked.returncode != 0:
        raise AssertionError("--check 失败：\n" + checked.stdout + checked.stderr)
    payload = run_tool("--json")
    if payload.returncode != 0:
        raise AssertionError("--json 失败：\n" + payload.stderr)
    data = json.loads(payload.stdout)
    # 具体数字随代码演进；这些是“报告仍然可信”的下界/上界，不是架构快照。
    assert len(data["modules"]) >= 15, len(data["modules"])
    assert len(data["edges"]) >= 80, len(data["edges"])
    assert data["cycles"] == [], data["cycles"]
    assert data["unknown_imports"] == [], data["unknown_imports"]
    assert data["dir_mismatches"] == [], data["dir_mismatches"]
    assert len(data["large_files"]) <= 100, data["large_files"]
    first = run_tool()
    second = run_tool()
    assert first.returncode == 0 and second.returncode == 0
    assert first.stdout == second.stdout, "Markdown 报告不是确定性的"
    print(f"PASS real 仓库：{len(data['modules'])} 模块 / {len(data['edges'])} 边 "
          f"/ 0 环 / 报告确定")


def main() -> int:
    """逐项运行；任一断言失败返回 1。"""
    try:
        tool = load_tool()
        test_noise(tool)
        test_import_target(tool)
        test_cycles(tool)
        test_synthetic(tool)
        test_real_repo()
    except AssertionError as exc:
        print(f"FAIL {exc}", file=sys.stderr)
        return 1
    print("arch-audit: 5/5 通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
