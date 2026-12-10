#!/usr/bin/env python3
"""判据清单自检：schema、提交存在性、占位符、语料关联与不变量结构。

它不跑历史构建（那是 `just judge`），只守住清单本身不会悄悄腐化：
- cases.json 的 commit/parent 必须存在；
- run 模板只能使用已知占位符；
- expect 只能是 red/green；
- corpus.json 的 covered 必须引用真实 case；
- invariants.json 通过 tools/judge-invariants.py --check。
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CASES = ROOT / "tests" / "judge" / "cases.json"
CORPUS = ROOT / "tests" / "judge" / "corpus.json"
PLACEHOLDERS = {"python", "root", "compiler", "workdir", "source", "seed"}


def fail(message: str) -> int:
    """统一失败输出。"""
    print(f"FAIL {message}")
    return 1


def commit_exists(commit: str) -> bool:
    """提交对象必须在当前仓库里。"""
    result = subprocess.run(["git", "cat-file", "-e", f"{commit}^{{commit}}"],
                            cwd=ROOT, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)
    return result.returncode == 0


def main() -> int:
    """逐条检查；任一失败返回 1。"""
    cases_doc = json.loads(CASES.read_text(encoding="utf-8"))
    cases = cases_doc.get("cases", [])
    ids = set()
    for case in cases:
        cid = case.get("id")
        if not cid or cid in ids:
            return fail(f"case id 缺失或重复：{cid!r}")
        ids.add(cid)
        for side in ("commit", "parent"):
            commit = case.get(side, "")
            if not commit or not commit_exists(commit):
                return fail(f"{cid}: {side} 提交不存在：{commit!r}")
        if case.get("expect") not in (
                {"parent": "red", "fix": "green"},
                {"parent": "green", "fix": "green"}):
            return fail(f"{cid}: expect 只能是父红/修复绿或双绿")
        if not isinstance(case.get("run"), list) or not case["run"]:
            return fail(f"{cid}: run 必须是非空列表")
        for token in case["run"]:
            for name in re.findall(r"\{([a-z_]+)\}", token):
                if name not in PLACEHOLDERS:
                    return fail(f"{cid}: 未知占位符 {{{name}}}")
        if not case.get("verified"):
            return fail(f"{cid}: verified 未置 true")
    print(f"PASS cases.json：{len(cases)} 条判据 schema 与提交存在")

    if not CORPUS.is_file():
        return fail("缺 tests/judge/corpus.json；先跑 tools/judge-corpus.py --write")
    corpus = json.loads(CORPUS.read_text(encoding="utf-8"))
    corpus_ids = set(corpus.get("cases", []))
    if not ids.issubset(corpus_ids):
        return fail(f"corpus 未收录 case：{sorted(ids - corpus_ids)}")
    for row in corpus.get("commits", []):
        if row.get("status") == "covered" and not row.get("cases"):
            return fail(f"{row.get('short')}: covered 但没有 case")
        for cid in row.get("cases", []):
            if cid not in ids:
                return fail(f"{row.get('short')}: 引用未知 case {cid}")
    print(f"PASS corpus.json：{len(corpus.get('commits', []))} 条提交与 case 关联")

    checked = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "judge-invariants.py"), "--check"],
        cwd=ROOT, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if checked.returncode != 0:
        print(checked.stdout[-1000:])
        return fail("不变量清单结构无效")
    print("PASS invariants.json：分级与证据路径有效")
    return 0


if __name__ == "__main__":
    sys.exit(main())
