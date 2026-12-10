#!/usr/bin/env python3
"""yh 编译器架构度量与守卫。

单一入口输出可复现的架构事实：模块/文件/规模、import 依赖边、依赖环、
分层越界、未跨模块引用的 `pub` 声明、模块级可变 `let`、超大文件与
“模块名 ≠ 目录名”的例外。`--check` 把这些事实变成只减不增的门禁预算。

设计约束：
1. 只用 Python 标准库，不依赖 yh 编译器或第三方包；
2. 模块身份以文件头 `module NAME` 为准，目录只用于物理定位；
3. 扫描跳过 `tmp/` 与 `.build/`，与编译器源码扫描口径一致；
4. 输出顺序全部排序，保证同输入产生逐字节相同的 Markdown/JSON；
5. 预算只锁“不继续变坏”，缩小后应同步下调常量（见下方各 BUDGET）。

导出面统计 `compiler/` 内部跨模块引用，并把 `tests/modules/projects` 与
`tests/selfhost` 里的 fixture 引用也算作消费者（它们会复制编译器模块）；
`tests/perf/corpus-r0` 等历史副本不参与统计。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPILER = ROOT / "compiler"
SKIP_DIRS = {"tmp", ".build"}

# 模块集合与目录基线：新增/删除模块必须同步这里和 docs/03-design/yh-架构设计.md。
EXPECTED_MODULES = {
    "ast", "backend", "build", "builtin", "cache", "check", "comptime",
    "errors", "ir", "lex", "link", "lower", "main", "parse", "proj",
    "support", "table", "testkit", "token", "types",
}
# main 的唯一入口目录；其余模块的目录必须与模块同名（2026-11-29 起）。
MODULE_DIRS = {"main": Path("cmd/yh")}

# 标准库模块（目录 libs/ 下）允许被编译器直接 import 的白名单。
STDLIB_MODULES = {
    "cli", "fmt", "hash", "io", "json", "libc", "list", "math", "memory",
    "net", "num", "os", "project", "rt", "rt_abi", "rt_os", "string", "sync", "sys",
    "testing", "time", "toml",
}

# 允许依赖矩阵：只允许“向下”。errors 是诊断叶子，任何模块都可依赖。
# 每条边都必须在这里出现；新增边先改矩阵与文档，再写代码。
ALLOWED = {
    "errors": set(),
    "types": set(),
    "ir": set(),
    "support": {"types", "errors"},
    "token": {"support", "errors"},
    "table": {"types", "support", "errors"},
    "cache": {"support", "token", "errors", "hash", "list", "rt"},
    "lex": {"support", "token", "errors"},
    "proj": {"support", "token", "errors", "list"},
    "ast": {"types", "table", "support", "token", "errors", "proj", "comptime"},
    "comptime": {"table", "support", "token", "errors"},
    "check": {"types", "table", "support", "token", "errors", "proj", "ast",
              "comptime", "cache", "ir"},
    "builtin": {"types", "table", "support", "check", "errors"},
    "parse": {"types", "table", "support", "token", "errors", "proj", "ast",
              "comptime", "check", "ir", "lex"},
    "lower": {"types", "table", "support", "token", "errors", "proj", "ast",
              "check", "ir", "cache"},
    "backend": {"support", "ir", "errors"},
    "link": {"support", "proj", "backend", "errors", "hash", "os", "rt"},
    "build": {"ast", "backend", "builtin", "cache", "check", "comptime",
              "errors", "hash", "ir", "lex", "link", "list", "lower", "os",
              "parse", "proj", "rt", "support", "table", "token"},
    "testkit": {"ast", "build", "errors", "link", "parse", "proj", "support",
                "time", "token"},
    "main": {"build", "check", "cli", "errors", "lex", "link", "os", "parse",
             "proj", "rt", "support", "testkit"},
}

# 未跨模块引用的 pub 声明预算（2026-11-29 基线，只减不增）。
# 缩小后同步下调；新增 pub 只有在别的模块真的用到时才不增加该计数。
PUB_UNUSED_BUDGET = {
    # 2026-11-29 P2：256 → 34；P3 把 project_link/resolve/toml 迁 proj 后，
    # proj 多一个 TomlSec（pub 访问器返回类型），其余模块不变。
    "ast": 1, "backend": 1, "build": 0, "builtin": 0, "cache": 0,
    "check": 8, "comptime": 10, "errors": 1, "ir": 0, "lex": 0,
    "link": 0, "lower": 0, "main": 0, "parse": 1, "proj": 6,
    "support": 6, "table": 1, "testkit": 0, "token": 0, "types": 0,
}

# 模块级可变 `let` 预算（2026-11-29 基线，只减不增）。
GLOBAL_LET_BUDGET = {
    "ast": 0, "backend": 0, "build": 0, "builtin": 0, "cache": 0,
    "check": 0, "comptime": 0, "errors": 1, "ir": 0, "lex": 0,
    "link": 0, "lower": 0, "main": 0, "parse": 0, "proj": 0,
    "support": 0, "table": 0, "testkit": 0, "token": 0, "types": 0,
}

# 超过 1000 行的文件预算：2026-11-29 P1 拆完后为空；新增 >1000 行文件即失败。
# 路径相对 compiler/；未来若确需临时豁免，必须写明拆分截止日。
LARGE_FILE_LINES = {}

MODULE_RE = re.compile(r"^\s*module\s+([A-Za-z_][A-Za-z0-9_]*)\s*$", re.M)
IMPORT_RE = re.compile(
    r"^import\s+([A-Za-z_][A-Za-z0-9_.]*)(?:\s+as\s+([A-Za-z_][A-Za-z0-9_]*))?",
    re.M)
PUB_RE = re.compile(
    r"^(pub\s+)(fn|struct|union|enum|type|const|let)\s+([A-Za-z_][A-Za-z0-9_]*)",
    re.M)
GLOBAL_LET_RE = re.compile(r"^let\s", re.M)
QUALIFIED_RE = re.compile(
    r"(?<![A-Za-z0-9_.])([A-Za-z_][A-Za-z0-9_]*)\.([A-Za-z_][A-Za-z0-9_]*)")


@dataclass
class PubDecl:
    """一个导出声明的身份与位置。"""
    module: str
    kind: str
    name: str
    file: str
    line: int


@dataclass
class ModuleInfo:
    """单个模块的源文件、导入、导出与全局状态摘要。"""
    name: str
    files: list[str] = field(default_factory=list)
    lines: int = 0
    imports: set[str] = field(default_factory=set)
    imports_raw: set[str] = field(default_factory=set)
    pub: list[PubDecl] = field(default_factory=list)
    globals: int = 0


@dataclass
class Audit:
    """一次完整扫描的架构事实。"""
    modules: dict[str, ModuleInfo] = field(default_factory=dict)
    edges: list[tuple[str, str]] = field(default_factory=list)
    unknown_imports: list[tuple[str, str, str]] = field(default_factory=list)
    missing_modules: list[str] = field(default_factory=list)
    extra_modules: list[str] = field(default_factory=list)
    cycles: list[list[str]] = field(default_factory=list)
    layer_violations: list[tuple[str, str, str]] = field(default_factory=list)
    unused_pub: list[PubDecl] = field(default_factory=list)
    large_files: list[tuple[str, int]] = field(default_factory=list)
    dir_mismatches: list[tuple[str, str, str]] = field(default_factory=list)

    def to_json(self) -> dict:
        """转成稳定排序的 JSON 结构，供 Agent 或 CI 消费。"""
        return {
            "modules": {
                name: {
                    "files": sorted(info.files),
                    "lines": info.lines,
                    "imports": sorted(info.imports),
                    "imports_raw": sorted(info.imports_raw),
                    "pub_count": len(info.pub),
                    "unused_pub_count": sum(
                        1 for d in self.unused_pub if d.module == name),
                    "globals": info.globals,
                }
                for name, info in sorted(self.modules.items())
            },
            "edges": [list(e) for e in sorted(self.edges)],
            "unknown_imports": [list(v) for v in sorted(self.unknown_imports)],
            "missing_modules": sorted(self.missing_modules),
            "extra_modules": sorted(self.extra_modules),
            "cycles": sorted(self.cycles),
            "layer_violations": [list(v) for v in sorted(self.layer_violations)],
            "unused_pub": [
                {"module": d.module, "kind": d.kind, "name": d.name,
                 "file": d.file, "line": d.line}
                for d in sorted(self.unused_pub,
                                key=lambda d: (d.module, d.file, d.line))
            ],
            "large_files": [list(v) for v in sorted(self.large_files)],
            "dir_mismatches": [list(v) for v in sorted(self.dir_mismatches)],
        }


def source_files(compiler: Path = COMPILER) -> list[Path]:
    """递归列出编译器源码，跳过 tmp/.build 与不可读项。"""
    files = []
    for path in sorted(compiler.rglob("*.yh")):
        rel = path.relative_to(compiler)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        files.append(path)
    return files


def strip_noise(text: str) -> str:
    """把注释与字符串/字符字面量替换为空格，保留换行与字节位置。"""
    out = list(text)
    i = 0
    n = len(text)
    state = None  # None / line / block / string / char
    while i < n:
        c = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if state is None:
            if c == "/" and nxt == "/":
                state = "line"
                out[i] = out[i + 1] = " "
                i += 2
                continue
            if c == "/" and nxt == "*":
                state = "block"
                out[i] = out[i + 1] = " "
                i += 2
                continue
            if c == '"':
                state = "string"
                out[i] = " "
                i += 1
                continue
            if c == "'":
                state = "char"
                out[i] = " "
                i += 1
                continue
        elif state == "line":
            if c == "\n":
                state = None
            else:
                out[i] = " "
        elif state == "block":
            if c == "*" and nxt == "/":
                out[i] = out[i + 1] = " "
                i += 2
                state = None
                continue
            if c != "\n":
                out[i] = " "
        else:  # string / char
            quote = '"' if state == "string" else "'"
            if c == "\\" and i + 1 < n:
                if text[i + 1] != "\n":
                    out[i] = " "
                out[i + 1] = " "
                i += 2
                continue
            if c == quote:
                state = None
            if c != "\n":
                out[i] = " "
        i += 1
    return "".join(out)


def import_target(path: str) -> str:
    """把 import 路径映射成模块名：libs.X 取 X，其余取最后一段。"""
    parts = path.split(".")
    if parts[0] == "libs" and len(parts) > 1:
        return parts[1]
    return parts[-1]


def parse_imports(text: str) -> list[tuple[str, str]]:
    """解析文件内全部 import，返回 (路径, 绑定名) 列表。"""
    result = []
    for path, alias in IMPORT_RE.findall(strip_noise(text)):
        result.append((path, alias or import_target(path)))
    return result


def find_cycles(edges: dict[str, set[str]]) -> list[list[str]]:
    """Tarjan 求强连通分量，只返回真正的环（含自环）。"""
    index = {}
    low = {}
    on_stack = set()
    stack = []
    components = []

    def visit(node: str) -> None:
        index[node] = low[node] = len(index)
        stack.append(node)
        on_stack.add(node)
        for nxt in sorted(edges.get(node, ())):
            if nxt not in index:
                visit(nxt)
                low[node] = min(low[node], low[nxt])
            elif nxt in on_stack:
                low[node] = min(low[node], index[nxt])
        if low[node] == index[node]:
            comp = []
            while True:
                item = stack.pop()
                on_stack.discard(item)
                comp.append(item)
                if item == node:
                    break
            if len(comp) > 1 or (len(comp) == 1 and comp[0] in edges.get(comp[0], ())):
                components.append(sorted(comp))

    for node in sorted(edges):
        if node not in index:
            visit(node)
    return sorted(components)


def collect_extra_references(references: Counter[tuple[str, str]]) -> None:
    """统计 tests/modules/projects 与 tests/selfhost 对编译器模块的限定引用。

    这些 fixture 会复制真实编译器模块并通过 `模块.名字` 消费；它们不是
    perf/corpus 里的历史副本，必须算作 pub 的真实消费者。
    """
    roots = [ROOT / "tests" / "modules" / "projects", ROOT / "tests" / "selfhost"]
    for root in roots:
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("*.yh")):
            if any(part in SKIP_DIRS for part in path.parts):
                continue
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            clean = strip_noise(text)
            aliases = {}
            for raw, alias in parse_imports(text):
                target = import_target(raw)
                if target in EXPECTED_MODULES:
                    aliases[alias] = target
            for alias, name in QUALIFIED_RE.findall(clean):
                target = aliases.get(alias)
                if target is None and alias in EXPECTED_MODULES:
                    target = alias
                if target is not None:
                    references[(target, name)] += 1


def collect(compiler: Path = COMPILER) -> Audit:
    """扫描编译器源码并填充全部架构事实。"""
    audit = Audit()
    references: Counter[tuple[str, str]] = Counter()
    all_sources = []

    for path in source_files(compiler):
        text = path.read_text(encoding="utf-8", errors="replace")
        rel = path.relative_to(compiler).as_posix()
        match = MODULE_RE.search(text)
        if match is None:
            audit.missing_modules.append(rel)
            continue
        module = match.group(1)
        info = audit.modules.setdefault(module, ModuleInfo(module))
        info.files.append(rel)
        info.lines += len(text.splitlines())
        info.globals += len(GLOBAL_LET_RE.findall(strip_noise(text)))

        imports = parse_imports(text)
        alias_map = {}
        for raw, alias in imports:
            target = import_target(raw)
            info.imports.add(target)
            info.imports_raw.add(raw)
            alias_map[alias] = target
            if target not in EXPECTED_MODULES and target not in STDLIB_MODULES:
                audit.unknown_imports.append((module, target, rel))

        for pub in PUB_RE.finditer(text):
            line = text.count("\n", 0, pub.start()) + 1
            info.pub.append(PubDecl(module, pub.group(2), pub.group(3), rel, line))

        clean = strip_noise(text)
        for alias, name in QUALIFIED_RE.findall(clean):
            target = alias_map.get(alias)
            if target is not None and target != module:
                references[(target, name)] += 1
        all_sources.append((module, rel, path, text))

    if compiler.resolve() == COMPILER.resolve():
        collect_extra_references(references)

    audit.edges = sorted((src, dst) for src, info in audit.modules.items()
                         for dst in info.imports)
    edge_map = {name: set(info.imports) for name, info in audit.modules.items()}
    audit.cycles = find_cycles(edge_map)

    for src, dst in audit.edges:
        # rt 是纯 yh 的字节/字符串叶模块，任何编译器模块都可用，与 errors 同级。
        if dst == "rt" or dst == "rt_abi" or dst == "rt_os":
            continue
        if src not in ALLOWED or dst not in ALLOWED[src]:
            audit.layer_violations.append((src, dst, ""))

    for module, info in audit.modules.items():
        for decl in info.pub:
            if references.get((module, decl.name), 0) == 0:
                audit.unused_pub.append(decl)

    for path in source_files(compiler):
        rel = path.relative_to(compiler).as_posix()
        lines = len(path.read_text(encoding="utf-8", errors="replace").splitlines())
        if lines > 1000:
            audit.large_files.append((rel, lines))

    for module, info in audit.modules.items():
        expected = MODULE_DIRS.get(module, Path(module)).as_posix()
        for rel in info.files:
            parent = Path(rel).parent.as_posix()
            if parent != expected:
                audit.dir_mismatches.append((module, rel, expected))

    audit.missing_modules.extend(sorted(EXPECTED_MODULES - set(audit.modules)))
    audit.extra_modules.extend(sorted(set(audit.modules) - EXPECTED_MODULES))
    return audit


def budget_failures(audit: Audit) -> list[str]:
    """按预算比较当前事实，返回失败原因（空表示全绿）。"""
    failures = []
    if audit.cycles:
        failures.append(f"依赖环：{audit.cycles}")
    if audit.unknown_imports:
        failures.append(f"未知导入：{audit.unknown_imports}")
    if audit.layer_violations:
        failures.append(f"越界依赖：{audit.layer_violations}")
    if audit.missing_modules:
        failures.append(f"缺失/缺头模块：{audit.missing_modules}")
    if audit.extra_modules:
        failures.append(f"未登记模块：{audit.extra_modules}")
    if audit.dir_mismatches:
        failures.append(f"模块目录不一致：{audit.dir_mismatches}")

    unused = Counter(d.module for d in audit.unused_pub)
    for module in sorted(EXPECTED_MODULES):
        current = unused.get(module, 0)
        limit = PUB_UNUSED_BUDGET.get(module, 0)
        if current > limit:
            failures.append(f"pub 导出债增长：{module} {current} > {limit}")

    for module in sorted(EXPECTED_MODULES):
        current = audit.modules[module].globals if module in audit.modules else 0
        limit = GLOBAL_LET_BUDGET.get(module, 0)
        if current > limit:
            failures.append(f"模块级 let 增长：{module} {current} > {limit}")

    for rel, lines in audit.large_files:
        limit = LARGE_FILE_LINES.get(rel, 1000)
        if lines > limit:
            failures.append(f"超大文件增长：{rel} {lines} > {limit}")
    return failures


def module_rows(audit: Audit) -> list[list[str]]:
    """生成 Markdown 的逐模块行。"""
    in_degree = Counter(dst for _, dst in audit.edges)
    unused = Counter(d.module for d in audit.unused_pub)
    rows = []
    for name in sorted(audit.modules):
        info = audit.modules[name]
        rows.append([
            name, len(info.files), f"{info.lines:,}", len(info.pub),
            unused.get(name, 0), info.globals, len(info.imports),
            in_degree.get(name, 0),
            ", ".join(sorted(info.imports)) or "—",
        ])
    return rows


def render_markdown(audit: Audit) -> str:
    """生成面向人和 Agent 的 Markdown 报告。"""
    total_lines = sum(info.lines for info in audit.modules.values())
    total_pub = sum(len(info.pub) for info in audit.modules.values())
    total_globals = sum(info.globals for info in audit.modules.values())
    lines = [
        "# yh 编译器架构度量",
        "",
        "> 由 `tools/py tools/arch-audit.py` 生成；数字随源码变化，不要手工编辑。",
        "",
        "## 总览",
        "",
        f"- 模块：{len(audit.modules)}",
        f"- 文件：{sum(len(info.files) for info in audit.modules.values())}",
        f"- 总行数：{total_lines:,}",
        f"- import 边：{len(audit.edges)}",
        f"- 依赖环：{len(audit.cycles)}",
        f"- `pub` 声明：{total_pub}（未跨模块引用 {len(audit.unused_pub)}）",
        f"- 模块级可变 `let`：{total_globals}",
        f"- 超过 1000 行的文件：{len(audit.large_files)}",
        f"- 模块目录不一致：{len(audit.dir_mismatches)}",
        "",
        "## 逐模块",
        "",
        "| 模块 | 文件 | 总行 | pub | 未跨模块引用 pub | 模块级 let | 出度 | 入度 | 允许依赖（实际） |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for row in module_rows(audit):
        lines.append("| " + " | ".join(str(cell) for cell in row) + " |")
    lines += ["", "## 依赖边", ""]
    for src, dst in audit.edges:
        lines.append(f"- `{src}` → `{dst}`")
    lines += ["", "## 未跨模块引用的 pub（收缩清单）", ""]
    by_module = defaultdict(list)
    for decl in audit.unused_pub:
        by_module[decl.module].append(decl)
    for module in sorted(by_module):
        items = sorted(by_module[module], key=lambda d: (d.file, d.line))
        lines.append(f"### {module}（{len(items)}）")
        lines.append("")
        for decl in items:
            lines.append(f"- `{decl.name}`（{decl.kind}，{decl.file}:{decl.line}）")
        lines.append("")
    lines += ["## 超过 1000 行的文件", ""]
    for rel, count in sorted(audit.large_files, key=lambda item: -item[1]):
        lines.append(f"- `{rel}`：{count:,} 行")
    lines += ["", "## 守卫结果", ""]
    failures = budget_failures(audit)
    if failures:
        for failure in failures:
            lines.append(f"- FAIL：{failure}")
    else:
        lines.append("- PASS：依赖环、未知导入、越界依赖、目录归位、pub/let/大文件预算全部通过")
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    """命令行入口：默认打印 Markdown；--check 只跑预算；--json 输出机器格式。"""
    parser = argparse.ArgumentParser(description="yh 编译器架构度量与守卫")
    parser.add_argument("--compiler", default=str(COMPILER),
                        help="编译器项目根（默认 compiler/）")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    parser.add_argument("--write", metavar="PATH", help="把 Markdown 写入文件")
    parser.add_argument("--check", action="store_true", help="只跑预算，失败退出 1")
    args = parser.parse_args()

    audit = collect(Path(args.compiler).resolve())
    if args.json:
        print(json.dumps(audit.to_json(), ensure_ascii=False, indent=2, sort_keys=True))
        return 0

    failures = budget_failures(audit)
    if args.check:
        for failure in failures:
            print(f"FAIL {failure}")
        if failures:
            return 1
        print("PASS 架构守卫：依赖环=0 未知导入=0 越界依赖=0 目录归位=全部 "
              "pub/let/大文件预算内")
        return 0

    report = render_markdown(audit)
    if args.write:
        Path(args.write).write_text(report, encoding="utf-8")
        print(f"写入 {args.write}")
    else:
        print(report)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
