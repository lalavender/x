#!/usr/bin/env python3
"""judge-run：用历史父/修复二进制执行红/绿判据。

判据不读 `docs/finish.md` 的结论，只认三样东西：

1. 从 git 提交构建出的父二进制与修复二进制；
2. 一条能返回 0/非 0 的可执行用例；
3. 预先声明的期望：父红、修复绿（或反向，用于特征校准）。

用法：
    python3 tests/judge/run.py --list
    python3 tests/judge/run.py --all
    python3 tests/judge/run.py --case cache-label-drift --rebuild

默认把工作树放在 `tmp/judge/worktrees/`，构建产物放在 `tmp/judge/builds/`，
运行目录放在 `tmp/judge/runs/`。这些都已被 .gitignore 覆盖。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CASES = ROOT / "tests" / "judge" / "cases.json"
WORK = ROOT / "tmp" / "judge"
IGNORE = shutil.ignore_patterns(".git", ".build", "tmp", "bin", "dist")


def sdk_env() -> dict:
    """固定 LLVM 宿主使用的 SDK 环境；缺记录时退回空字典。"""
    env: dict[str, str] = {}
    cache = (ROOT / "tmp" / "llvm-migration").resolve()
    if cache.is_dir():
        env["YH_LLVM_ROOT"] = str(cache)
        env["YH_LLVM_CACHE"] = str(cache)
    if platform.system().lower() == "darwin":
        record = cache / "darwin-sdk" / "sdk-darwin-aarch64" / "host.json"
        if record.is_file():
            try:
                sdk_root = json.loads(record.read_text(encoding="utf-8"))["sdk_root"]
                if sdk_root:
                    env["SDKROOT"] = sdk_root
            except (OSError, KeyError, json.JSONDecodeError):
                pass
        bundled = ROOT / "vendor" / "darwin-sdk"
        if bundled.is_dir():
            env["YH_DARWIN_SDK"] = str(bundled)
    return env


def host_tag() -> tuple[str, str]:
    """返回 seed-build 使用的宿主名与平台资产前缀。"""
    system = platform.system().lower()
    machine = platform.machine().lower()
    if system == "darwin":
        return "darwin-aarch64", "darwin-arm64"
    if system == "linux":
        if machine in {"aarch64", "arm64"}:
            return "linux-aarch64", "linux-arm64"
        return "linux-x86_64", "linux-x86_64"
    if system == "windows":
        return "windows-x86_64", "windows-x64"
    raise SystemExit(f"不支持的宿主：{system}/{machine}")


def run(cmd: list[str], cwd: Path | None = None, env: dict | None = None,
        timeout: int = 900) -> subprocess.CompletedProcess:
    """执行命令并保留输出；超时按失败处理。"""
    return subprocess.run(cmd, cwd=cwd, env=env, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          timeout=timeout)


def link_closure(tree: Path) -> None:
    """在 worktree 里补 tmp/llvm-migration 软链。"""
    link = tree / "tmp" / "llvm-migration"
    link.parent.mkdir(parents=True, exist_ok=True)
    if not link.exists():
        link.symlink_to((ROOT / "tmp" / "llvm-migration").resolve(),
                        target_is_directory=True)


def worktree(commit: str) -> Path:
    """取得提交对应的 worktree；已存在则复用。"""
    path = WORK / "worktrees" / commit[:12]
    if path.is_dir() and (path / ".git").exists():
        link_closure(path)
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    # 清理被删除目录留下的注册项，避免 add 因 stale worktree 失败。
    run(["git", "worktree", "prune"], cwd=ROOT, timeout=60)
    result = run(["git", "-c", "core.hooksPath=/dev/null", "worktree",
                  "add", "--detach", str(path), commit], cwd=ROOT, timeout=120)
    if result.returncode != 0:
        raise RuntimeError(f"创建 worktree 失败 {commit}: {result.stdout[-800:]}")
    # 历史清单用 ../tmp/llvm-migration 找项目外闭包；worktree 里补同一软链。
    link_closure(path)
    return path


def apply_patches(tree: Path, patches: list[dict]) -> None:
    """应用构建兼容补丁；每条补丁必须命中，避免悄悄跑错源码。"""
    for patch in patches:
        target = tree / patch["path"]
        text = target.read_text(encoding="utf-8")
        if "remove" in patch:
            needle = patch["remove"]
            if needle not in text:
                continue
            target.write_text(text.replace(needle, "", 1), encoding="utf-8")
            continue
        needle = patch.get("search")
        replacement = patch.get("replace", "")
        if needle is None or needle not in text:
            raise RuntimeError(f"补丁未命中：{patch['path']}")
        target.write_text(text.replace(needle, replacement, 1), encoding="utf-8")


def resolve_seed(case: dict) -> Path | None:
    """按候选列表找可用种子；环境变量 YH_JUDGE_SEED 优先。"""
    override = os.environ.get("YH_JUDGE_SEED")
    if override:
        path = Path(override)
        if not path.is_absolute():
            path = ROOT / path
        return path if path.is_file() else None
    for candidate in case.get("seed", {}).get("candidates", []):
        path = Path(candidate)
        if not path.is_absolute():
            path = ROOT / path
        if path.is_file() and os.access(path, os.X_OK):
            return path
    return None


def build_side(case: dict, side: str, rebuild: bool) -> dict:
    """构建父或修复二进制；返回 {ok, path, log, seed, worktree}。"""
    commit = case["commit"] if side == "fix" else case["parent"]
    tree = worktree(commit)
    patches = case.get("patches", {}).get(side, [])
    apply_patches(tree, patches)
    seed = resolve_seed(case)
    if seed is None:
        return {"ok": False, "gap": True, "reason": "没有代次兼容的种子",
                "worktree": str(tree)}
    # 种子按自身可执行文件目录找默认标准库；复制进 worktree 的 bin/，
    # 才能保证种子与待编源码使用同一份 libs，而不是仓库外的旧副本。
    local_seed = tree / "bin" / "yh-seed"
    local_seed.parent.mkdir(parents=True, exist_ok=True)
    if not local_seed.is_file() or local_seed.read_bytes() != seed.read_bytes():
        shutil.copy2(seed, local_seed)
    seed = local_seed
    out_dir = WORK / "builds" / (case.get("reuse_builds") or case["id"]) / side
    out_dir.mkdir(parents=True, exist_ok=True)
    binary = out_dir / "yh"
    stamp = out_dir / "build.json"
    wanted = {
        "commit": commit,
        "seed": str(seed),
        "seed_sha256": hashlib.sha256(seed.read_bytes()).hexdigest(),
        "patches": patches,
    }
    if binary.is_file() and stamp.is_file() and not rebuild:
        try:
            if json.loads(stamp.read_text(encoding="utf-8")) == wanted:
                return {"ok": True, "path": str(binary), "seed": str(seed),
                        "worktree": str(tree), "cached": True}
        except (OSError, json.JSONDecodeError):
            pass
    env = dict(os.environ)
    env.update(sdk_env())
    env.update({
        "PATH": "/opt/homebrew/bin:" + env.get("PATH", ""),
        "YH_CACHE": "off",
        "YH_BUILD_CACHE": str(out_dir / "cache"),
        "YH_PYTHON": sys.executable,
    })
    env.pop("YH_STDLIB", None)
    host, _asset = host_tag()
    log = out_dir / "build.log"
    command = [
        sys.executable, str(ROOT / "tools" / "seed-build.py"),
        "--compiler", str(seed),
        "--project", str(tree / "compiler"),
        "--output", str(binary),
        "--opt-level", "2",
        "--llvm-host", host,
        "--llvm-mode", "auto",
    ]
    started = time.time()
    result = run(command, cwd=ROOT, env=env, timeout=1200)
    log.write_text(result.stdout, encoding="utf-8")
    if result.returncode != 0 or not binary.is_file():
        return {"ok": False, "gap": False, "reason": "构建失败",
                "log": str(log), "worktree": str(tree),
                "tail": result.stdout[-1200:]}
    stamp.write_text(json.dumps(wanted, ensure_ascii=False, indent=2) + "\n",
                     encoding="utf-8")
    return {"ok": True, "path": str(binary), "seed": str(seed),
            "worktree": str(tree), "cached": False,
            "seconds": round(time.time() - started, 2)}


def source_tree(case: dict, side: str) -> Path | None:
    """为判据准备独立的源码副本，避免父/修复运行互相污染。"""
    spec = case.get("source")
    if spec is None:
        return None
    if spec == "parent":
        commit = case["parent"]
    elif spec == "fix":
        commit = case["commit"]
    else:
        commit = spec
    tree = worktree(commit)
    dst = WORK / "runs" / case["id"] / side / "source"
    if dst.exists():
        shutil.rmtree(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(tree / "compiler", dst / "compiler", ignore=IGNORE)
    shutil.copytree(tree / "libs", dst / "libs", ignore=IGNORE)
    # 历史清单用 ../tmp/llvm-migration 指向项目外闭包；副本里补同一软链。
    link = dst / "tmp" / "llvm-migration"
    link.parent.mkdir(parents=True, exist_ok=True)
    target = (ROOT / "tmp" / "llvm-migration").resolve()
    link.symlink_to(target, target_is_directory=True)
    return dst


def execute(case: dict, side: str, binary: str, source: Path | None,
            rebuild: bool) -> dict:
    """执行一条判据，返回退出码、耗时与输出尾部。"""
    workdir = WORK / "runs" / case["id"] / side / "work"
    if workdir.exists():
        shutil.rmtree(workdir)
    workdir.mkdir(parents=True)
    values = {
        "python": sys.executable,
        "root": str(ROOT),
        "compiler": binary,
        "workdir": str(workdir),
        "source": str(source or ""),
        "seed": str(resolve_seed(case) or ""),
    }
    command = [token.format(**values) for token in case["run"]]
    env = dict(os.environ)
    env.update(sdk_env())
    env.update({
        "PATH": "/opt/homebrew/bin:" + env.get("PATH", ""),
        "YH_CACHE": "off",
        "YH_PYTHON": sys.executable,
    })
    if source is not None:
        env["YH_STDLIB"] = str(source / "libs")
        env["YH_BUILD_CACHE"] = str(workdir / "cache")
    started = time.time()
    try:
        result = run(command, cwd=ROOT, env=env, timeout=1200)
        rc = result.returncode
        output = result.stdout
    except subprocess.TimeoutExpired as error:
        rc = 124
        output = (error.stdout or "") + "\nTIMEOUT"
    path = WORK / "runs" / case["id"] / side / "run.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(output, encoding="utf-8")
    return {"rc": rc, "seconds": round(time.time() - started, 2),
            "log": str(path), "tail": output[-1200:],
            "red": rc != 0, "green": rc == 0}


def run_case(case: dict, rebuild: bool) -> dict:
    """跑一个判据的父/修复两侧并核对期望。"""
    record = {"id": case["id"], "kind": case.get("kind"),
              "category": case.get("category"), "expect": case["expect"],
              "weak": bool(case.get("weak")), "sides": {}}
    for side in ("parent", "fix"):
        built = build_side(case, side, rebuild)
        record["sides"][side] = {"build": built}
        if not built.get("ok"):
            record["status"] = "gap" if built.get("gap") else "build-error"
            record["reason"] = built.get("reason")
            return record
        source = source_tree(case, side)
        executed = execute(case, side, built["path"], source, rebuild)
        record["sides"][side]["run"] = executed
        expected = case["expect"][side]
        record["sides"][side]["expected"] = expected
        record["sides"][side]["matched"] = (
            (expected == "red" and executed["red"])
            or (expected == "green" and executed["green"]))
    record["status"] = "pass" if all(
        item.get("matched") for item in record["sides"].values()) else "fail"
    return record


def list_cases(cases: list[dict]) -> None:
    """打印判据清单。"""
    for case in cases:
        state = "verified" if case.get("verified") else "unverified"
        print(f"{case['id']:<24} {case.get('kind',''):<20} "
              f"parent={case['parent'][:8]} fix={case['commit'][:8]} {state}")


def write_report(records: list[dict]) -> Path:
    """写机器可读报告与一句话摘要。"""
    WORK.mkdir(parents=True, exist_ok=True)
    report = WORK / "report.json"
    report.write_text(json.dumps({"cases": records}, ensure_ascii=False,
                                 indent=2) + "\n", encoding="utf-8")
    strong = [item for item in records if not item.get("weak")]
    weak = [item for item in records if item.get("weak")]
    killed = sum(1 for item in strong
                 if item.get("status") == "pass"
                 and item.get("sides", {}).get("parent", {}).get("expected") == "red"
                 and item.get("sides", {}).get("parent", {}).get("matched"))
    survivors = sum(1 for item in weak
                    if item.get("status") == "pass"
                    and item.get("sides", {}).get("parent", {}).get("expected") == "green"
                    and item.get("sides", {}).get("parent", {}).get("matched"))
    lines = ["# judge report", "",
             f"变异杀伤：{killed}/{len(strong)} 条强判据在父提交变红；"
             f"{survivors} 条弱者审计在父提交仍绿。", ""]
    for record in records:
        lines.append(f"- `{record['id']}`：{record['status']}")
        for side, data in record.get("sides", {}).items():
            built = data.get("build", {})
            executed = data.get("run", {})
            lines.append(
                f"  - {side}: build={'ok' if built.get('ok') else built.get('reason')}"
                f"，rc={executed.get('rc')}，期望={data.get('expected')}"
                f"，{'匹配' if data.get('matched') else '不匹配'}")
    (WORK / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return report


def main() -> int:
    """解析参数并顺序执行判据；任何可运行判据失败都让退出码为 1。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", action="append", default=[],
                        help="只跑指定判据（可重复）")
    parser.add_argument("--all", action="store_true", help="跑全部判据")
    parser.add_argument("--list", action="store_true", help="列出判据")
    parser.add_argument("--rebuild", action="store_true", help="强制重建父/修复二进制")
    parser.add_argument("--require", action="store_true",
                        help="种子/构建缺口也按失败处理")
    args = parser.parse_args()
    document = json.loads(CASES.read_text(encoding="utf-8"))
    cases = document.get("cases", [])
    if args.list:
        list_cases(cases)
        return 0
    selected = [case for case in cases if case["id"] in args.case] if args.case else cases
    if not args.all and not args.case:
        parser.print_help()
        return 2
    unknown = set(args.case) - {case["id"] for case in cases}
    if unknown:
        print(f"未知判据：{sorted(unknown)}", file=sys.stderr)
        return 2
    records = []
    for case in selected:
        print(f"== {case['id']} ==", flush=True)
        record = run_case(case, args.rebuild)
        records.append(record)
        for side, data in record.get("sides", {}).items():
            build = data.get("build", {})
            executed = data.get("run", {})
            print(f"  {side}: build={'ok' if build.get('ok') else build.get('reason')}"
                  f" run_rc={executed.get('rc')} "
                  f"matched={data.get('matched')}", flush=True)
        print(f"  -> {record['status']}", flush=True)
    report = write_report(records)
    print(f"报告：{report.relative_to(ROOT)}")
    strong = [item for item in records if not item.get("weak")]
    killed = sum(1 for item in strong
                 if item.get("status") == "pass"
                 and item.get("sides", {}).get("parent", {}).get("expected") == "red")
    print(f"变异杀伤：{killed}/{len(strong)} 条强判据在父提交变红")
    failed = [record for record in records if record["status"] in {"fail", "build-error"}]
    gaps = [record for record in records if record["status"] == "gap"]
    if failed or (args.require and gaps):
        return 1
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
