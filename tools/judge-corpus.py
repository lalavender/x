#!/usr/bin/env python3
"""judge-corpus：把 git 历史里的修复提交变成可审计的 bug 语料清单。

这个工具只做两件事，刻意不跑构建：

1. 扫描全部 fix/修复/回归提交，记录父提交、改动文件、测试文件与分类；
2. 把 `tests/judge/cases.json` 里的已验证判据关联回提交。

输出是机器可读的 `tests/judge/corpus.json`。`--check` 是结构门：
基线日期之后的新修复提交，必须有已验证的判据（或明确的平台/工具豁免），
否则失败。存量缺口保留在清单里，不假装已经覆盖。

用法：
    python3 tools/judge-corpus.py --write
    python3 tools/judge-corpus.py --check
    python3 tools/judge-corpus.py --markdown
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "tests" / "judge" / "corpus.json"
CASES = ROOT / "tests" / "judge" / "cases.json"

# 这些 scope 的修复不改变编译器/标准库的可观察行为，或者依赖本机没有的
# Windows/Darwin 专用环境。豁免只表示「当前不要求红/绿判据」，不表示已验证。
TOOLING_SCOPES = {
    "ci", "release", "docs", "tools", "just", "justfile", "examples",
    "selfhost", "llvm-host", "test", "tests", "build-check", "perf",
    "cli-test", "yh-codeflow", "docs-links",
}
PLATFORM_SCOPES = {"windows"}
# 兼容旧提交里没有 scope 的写法；分类时仍以实际改动文件为准。
COMPILER_SCOPES = {
    "cache", "build", "link", "lower", "backend", "ast", "check", "comptime",
    "parse", "lex", "proj", "project", "ast-ir", "errors", "list", "json",
    "testkit", "yh", "cmd", "none",
}

FIX_RE = re.compile(r"^fix(?:\(([^)]+)\))?(?:!)?\s*[:：]?\s*(.*)$")
REGRESSION_RE = re.compile(r"修复|回归|bug", re.IGNORECASE)
TEST_FILE_RE = re.compile(
    r"(^tests/|\.test\.yh$|/test/|(^|/)check\.py$|(^|/)run\.py$|conformance\.py$)")


def git(*args: str) -> str:
    """执行 git 并返回 stdout；失败直接抛错，避免静默产出空清单。"""
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True)


def is_fix(subject: str) -> bool:
    """修复提交的判定口径：fix 前缀，或标题里明确写了修复/回归/bug。"""
    return bool(FIX_RE.match(subject)) or bool(REGRESSION_RE.search(subject))


def split_subject(subject: str) -> tuple[str, str]:
    """拆出 fix(scope) 与去掉前缀后的说明。"""
    match = FIX_RE.match(subject)
    if not match:
        return "", subject
    return (match.group(1) or "").strip(), (match.group(2) or "").strip()


def changed_files(commit: str) -> list[str]:
    """列出提交改动的文件（merge 提交按第一父比较）。"""
    output = git("-c", "core.quotePath=false", "show", "--name-only",
                 "--format=", commit)
    return [line for line in output.splitlines() if line]


def test_files(files: list[str]) -> list[str]:
    """识别测试文件：tests/、*.test.yh、check.py/run.py/conformance.py。"""
    return [path for path in files if TEST_FILE_RE.search(path)]


def classify(scope: str, files: list[str], subject: str = "") -> str:
    """把修复提交归类为 compiler / tooling / platform。"""
    lowered = subject.lower()
    if subject.startswith(("debug", "merge", "docs", "release")):
        return "tooling"
    if "未使用 import" in subject:
        return "tooling"
    if scope in PLATFORM_SCOPES:
        return "platform"
    if ("windows" in lowered or "win32" in lowered or "coff" in lowered
            or "elf 函数" in lowered or ".exe" in lowered
            or any("windows" in path.lower() or "win32" in path.lower()
                   or "coff" in path.lower() or ".linux." in path.lower()
                   or ".windows." in path.lower() for path in files)):
        return "platform"
    if scope in TOOLING_SCOPES:
        return "tooling"
    if files and all(path.startswith(("tools/", "tests/", "docs/", ".github/", ".gitea/"))
                     or path in ("justfile", "README.md", "Makefile", ".gitignore")
                     for path in files):
        return "tooling"
    compiler_paths = ("compiler/", "libs/")
    if any(path.startswith(compiler_paths) for path in files):
        return "compiler"
    if scope in COMPILER_SCOPES:
        return "compiler"
    return "tooling"


def load_cases() -> dict:
    """读取判据清单；文件不存在时返回空表，方便首次生成。"""
    if not CASES.is_file():
        return {"version": 1, "cases": []}
    return json.loads(CASES.read_text(encoding="utf-8"))


def case_index(cases: dict) -> dict[str, dict]:
    """建立 commit -> case 的索引；同一提交多个判据时保留全部。"""
    index: dict[str, list[dict]] = {}
    for case in cases.get("cases", []):
        commit = case.get("commit")
        if commit:
            index.setdefault(commit, []).append(case)
    return index


def scan(baseline: str) -> dict:
    """扫描全部修复提交，返回可直接写入 corpus.json 的对象。"""
    cases_doc = load_cases()
    by_commit = case_index(cases_doc)
    lines = git("log", "--format=%H%x1f%ad%x1f%s", "--date=short").splitlines()
    commits = []
    for line in lines:
        commit, date, subject = line.split("\x1f", 2)
        if not is_fix(subject):
            continue
        scope, reason = split_subject(subject)
        files = changed_files(commit)
        tests = test_files(files)
        body = git("show", "-s", "--format=%B", commit)
        category = classify(scope, files, subject + "\n" + body)
        matched = by_commit.get(commit, [])
        if matched and all(case.get("verified") for case in matched):
            status = "covered"
            evidence = ", ".join(case["id"] for case in matched)
        elif category == "tooling":
            status = "exempt"
            evidence = "工具/CI/文档改动，不改变编译器可观察行为"
        elif category == "platform":
            status = "exempt"
            evidence = "平台专用修复；本机无对端宿主，记为平台缺口"
        elif tests:
            status = "test-only"
            evidence = "提交改了测试，但没有做父/修复红绿或变异验证"
        else:
            status = "gap"
            evidence = "没有可执行判据"
        commits.append({
            "commit": commit,
            "short": commit[:8],
            "date": date,
            "scope": scope or "none",
            "subject": subject,
            "reason": reason,
            "category": category,
            "files": len(files),
            "test_files": tests,
            "cases": [case["id"] for case in matched],
            "status": status,
            "evidence": evidence,
        })
    commits.sort(key=lambda row: (row["date"], row["commit"]))
    return {
        "version": 1,
        "baseline": baseline,
        "source": "git log 全部 fix/修复/回归 提交；父提交与测试文件来自 git show",
        "cases": sorted(case["id"] for case in cases_doc.get("cases", [])),
        "counts": dict(Counter(row["status"] for row in commits)),
        "commits": commits,
    }


def check(corpus: dict) -> int:
    """结构门：新提交不得裸奔；已声明判据必须存在。"""
    errors: list[str] = []
    case_ids = set(corpus.get("cases", []))
    for row in corpus["commits"]:
        unknown = [cid for cid in row.get("cases", []) if cid not in case_ids]
        if unknown:
            errors.append(f"{row['short']} 引用了不存在的判据 {unknown}")
        if row["date"] < corpus["baseline"]:
            continue
        if row["status"] in {"gap", "test-only"}:
            errors.append(
                f"{row['short']} {row['date']} {row['subject'][:60]} "
                f"状态={row['status']}；基线之后必须有已验证判据")
    counts = Counter(row["status"] for row in corpus["commits"])
    print(f"修复提交 {len(corpus['commits'])}："
          + " / ".join(f"{key}={counts.get(key, 0)}"
                       for key in ("covered", "test-only", "gap", "exempt")))
    if errors:
        for error in errors:
            print("FAIL " + error, file=sys.stderr)
        return 1
    print(f"PASS judge-corpus：基线 {corpus['baseline']} 之后没有未验证的修复提交")
    return 0


def markdown(corpus: dict) -> str:
    """生成适合贴进交付记录的精简表。"""
    counts = Counter(row["status"] for row in corpus["commits"])
    by_scope = Counter(row["scope"] for row in corpus["commits"])
    lines = [
        "# yh 修复语料清单",
        "",
        f"- 基线：{corpus['baseline']}（之后的新修复必须有已验证判据）",
        f"- 修复提交：{len(corpus['commits'])}",
        f"- 状态：covered={counts.get('covered', 0)}，"
        f"test-only={counts.get('test-only', 0)}，"
        f"gap={counts.get('gap', 0)}，exempt={counts.get('exempt', 0)}",
        "",
        "## 按 scope",
        "",
        "| scope | 数量 |",
        "| --- | ---: |",
    ]
    for scope, count in by_scope.most_common():
        lines.append(f"| {scope} | {count} |")
    lines += ["", "## 已覆盖判据", ""]
    for row in corpus["commits"]:
        if row["status"] == "covered":
            lines.append(f"- `{row['short']}` {row['subject']} → {', '.join(row['cases'])}")
    lines += ["", "## 存量缺口（最近 30 条）", ""]
    gaps = [row for row in corpus["commits"] if row["status"] in {"gap", "test-only"}]
    for row in reversed(gaps[-30:]):
        lines.append(f"- `{row['short']}` {row['date']} [{row['status']}] "
                     f"{row['subject']}")
    return "\n".join(lines) + "\n"


def main() -> int:
    """解析参数；--write/--check/--markdown 可组合。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="写 tests/judge/corpus.json")
    parser.add_argument("--check", action="store_true", help="跑结构门")
    parser.add_argument("--markdown", action="store_true", help="输出 Markdown 摘要")
    parser.add_argument("--baseline", default="2026-12-09",
                        help="新提交判据要求的起始日期（默认本次工作日期）")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    args = parser.parse_args()
    baseline = args.baseline
    if CORPUS.is_file() and not args.write:
        existing = json.loads(CORPUS.read_text(encoding="utf-8"))
        baseline = existing.get("baseline", baseline)
    corpus = scan(baseline)
    if args.write:
        CORPUS.parent.mkdir(parents=True, exist_ok=True)
        CORPUS.write_text(json.dumps(corpus, ensure_ascii=False, indent=2) + "\n",
                          encoding="utf-8")
        print(f"写入 {CORPUS.relative_to(ROOT)}：{len(corpus['commits'])} 条修复提交")
    if args.markdown:
        print(markdown(corpus), end="")
    if args.json:
        print(json.dumps(corpus, ensure_ascii=False, indent=2))
    if args.check:
        return check(corpus)
    return 0


if __name__ == "__main__":
    sys.exit(main())
