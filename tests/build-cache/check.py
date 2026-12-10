#!/usr/bin/env python3
"""YH_BUILD_CACHE 验收：构建缓存可整体迁到指定目录（多 worktree 各指一处）。

用例把 tests/modules/projects/inlineorder 复制到 tmp/build-cache 后构建三次：

    1. 设置 YH_BUILD_CACHE        → 对象等中间产物落在缓存根 targets/...，
                                     项目内不产生 .build/targets；
    2. 同一缓存再构建一次          → 增量缓存命中，仍成功且对象仍在；
    3. 不设置 YH_BUILD_CACHE      → 回到项目内 .build/targets（缺省行为不变）。

用法：
    python3 tests/build-cache/check.py [--compiler-path ./yh]

退出码：全部通过 0；有失败 1。
"""

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
FIXTURE = ROOT / "tests" / "modules" / "projects" / "inlineorder"
WORK = ROOT / "tmp" / "build-cache"


def copy_fixture(dst: Path) -> None:
    """复制一个最小的宿主项目；不带缓存目录，避免旧产物干扰。"""
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(FIXTURE, dst,
                    ignore=shutil.ignore_patterns(".build", "tmp"))


def run_build(compiler: Path, project: Path, cache: Path | None,
              extra_env: dict | None = None):
    """在项目里执行 yh build；cache 非空时经 YH_BUILD_CACHE 指定缓存根。"""
    env = dict(os.environ)
    env.pop("YH_BUILD_CACHE", None)
    env.setdefault("YH_STDLIB", str(ROOT / "libs"))
    if cache is not None:
        env["YH_BUILD_CACHE"] = str(cache)
    if extra_env:
        env.update(extra_env)
    return subprocess.run([str(compiler), "build"], cwd=project,
                          capture_output=True, text=True, env=env, timeout=300)


def objects(cache: Path):
    """缓存里的模块对象（布局 targets/<triple>/llvm/O<n>/obj/*.o）。"""
    return sorted(cache.glob("targets/*/llvm/O*/obj/*.o"))


LITERAL_A = '''module main

// tag：与 b.yh 共享字面量 "dup"（共享标签；后续文件按此后的标签编号引用）。
pub fn tag() *char {
    return "dup"
}
'''

LITERAL_B = '''module main

// pick：先复用 "dup"，再引用 "struct"；切片复用时标签漂移会串位。
pub fn pick(i int) *char {
    if (i == 2) {
        return "dup"
    }
    if (i == 1) {
        return "struct"
    }
    return "zzz"
}
'''

LITERAL_MAIN = '''module main

// main：pick(1) 必须仍然是 "struct"（首字符 s）。
fn main() int {
    let p *char = pick(1)
    if (p[0] != 's') {
        return 1
    }
    return 0
}
'''


def write_literal_project(dst: Path) -> None:
    """写一个两文件同模块项目：b.yh 的字面量排在 a.yh 之后。"""
    dst.mkdir(parents=True)
    (dst / "project.toml").write_text(
        '[project]\nos = "host"\narch = "host"\nname = "litlab"\nsource = "."\n')
    (dst / "a.yh").write_text(LITERAL_A)
    (dst / "b.yh").write_text(LITERAL_B)
    (dst / "main.yh").write_text(LITERAL_MAIN)


def run_binary(compiler: Path, project: Path):
    """运行项目产物（.build/<project.name>）；缺失返回 None。"""
    binary = project / ".build" / "litlab"
    if not binary.exists():
        return None
    env = dict(os.environ)
    env.setdefault("YH_STDLIB", str(ROOT / "libs"))
    return subprocess.run([str(binary)], cwd=project, capture_output=True,
                          text=True, env=env, timeout=60)


def main() -> int:
    """跑三个用例，逐个打印 PASS/FAIL，失败任一返回 1。"""
    ap = argparse.ArgumentParser()
    ap.add_argument("--compiler-path", default=str(ROOT / "yh"))
    args = ap.parse_args()
    compiler = Path(args.compiler_path).resolve()
    WORK.mkdir(parents=True, exist_ok=True)
    failed = 0

    def check(case: str, ok: bool, detail: str = "") -> None:
        nonlocal failed
        if ok:
            print(f"PASS {case}")
            return
        failed += 1
        print(f"FAIL {case}" + (f": {detail}" if detail else ""))

    # 1+2：缓存根在项目外；产物与对象都不应落进项目 .build/targets。
    project = WORK / "cached"
    cache = WORK / "cache"
    shutil.rmtree(cache, ignore_errors=True)
    copy_fixture(project)
    first = run_build(compiler, project, cache)
    built = objects(cache)
    check("cache-env-build", first.returncode == 0 and bool(built),
          f"退出码 {first.returncode}，缓存对象 {len(built)}，stderr={first.stderr[-400:]!r}")
    check("cache-env-keeps-project-clean",
          not (project / ".build" / "targets").exists(),
          f"项目内仍出现 .build/targets: {project / '.build'}")
    second = run_build(compiler, project, cache)
    check("cache-env-incremental",
          second.returncode == 0 and len(objects(cache)) == len(built),
          f"退出码 {second.returncode}，对象数 {len(objects(cache))}（首轮 {len(built)}），"
          f"stderr={second.stderr[-400:]!r}")

    # 3：不设置环境变量时缺省布局不变。
    default = WORK / "default"
    copy_fixture(default)
    plain = run_build(compiler, default, None)
    check("cache-default-layout",
          plain.returncode == 0
          and bool(list((default / ".build").glob("targets/*/llvm/O*"))),
          f"退出码 {plain.returncode}，stderr={plain.stderr[-400:]!r}")

    # 4：字面量布局改动后的增量复用（P1：函数/检查切片按数据标签引用字面量）。
    # 冷编 → 同步热编写入函数级记录 → 在 b.yh 之前插入新字面量（后续标签整体漂移）
    # → 第三次构建必须仍产出含 "struct" 的对象，且二进制返回 0。
    literal = WORK / "literal-edit"
    literal_cache = WORK / "literal-cache"
    shutil.rmtree(literal, ignore_errors=True)
    shutil.rmtree(literal_cache, ignore_errors=True)
    write_literal_project(literal)
    first_lit = run_build(compiler, literal, literal_cache)
    run_build(compiler, literal, literal_cache)
    (literal / "a.yh").write_text(
        LITERAL_A + '\n// probe：新增字面量让 b.yh 的标签整体后移。\n'
        'pub fn probe() *char {\n    return "probe-literal"\n}\n')
    rebuilt = run_build(compiler, literal, literal_cache)
    run = run_binary(compiler, literal)
    objects_ok = any(b"struct\x00" in p.read_bytes()
                     for p in literal_cache.glob("targets/*/llvm/O*/obj/*.o"))
    check("cache-literal-edit-incremental",
          first_lit.returncode == 0 and rebuilt.returncode == 0
          and run is not None and run.returncode == 0 and objects_ok,
          f"首次 {first_lit.returncode}，改后 {rebuilt.returncode}，"
          f"运行 {None if run is None else run.returncode}，struct 对象 {objects_ok}，"
          f"stderr={rebuilt.stderr[-400:]!r}")


    # 5：命中/未命中可观测。YH_CACHE_DEBUG=1 必须给出 action 与 local hit/miss，
    # 不能只能靠时间差猜。
    debug = WORK / "debug-observable"
    debug_cache = WORK / "debug-cache"
    shutil.rmtree(debug, ignore_errors=True)
    shutil.rmtree(debug_cache, ignore_errors=True)
    copy_fixture(debug)
    debug_env = {"YH_CACHE_DEBUG": "1", "YH_BUILD_STAMP": "0"}
    debug_first = run_build(compiler, debug, debug_cache, debug_env)
    debug_second = run_build(compiler, debug, debug_cache, debug_env)
    first_text = debug_first.stdout + debug_first.stderr
    second_text = debug_second.stdout + debug_second.stderr
    check("cache-debug-observable",
          debug_first.returncode == 0 and debug_second.returncode == 0
          and "module local miss" in first_text
          and "module local hit" in second_text,
          f"首次 {debug_first.returncode}，二次 {debug_second.returncode}，"
          f"first={first_text[-400:]!r} second={second_text[-400:]!r}")

    # 6：结构体布局变化必须让依赖函数的缓存记录失效。
    layout = WORK / "struct-layout"
    layout_cache = WORK / "struct-layout-cache"
    shutil.rmtree(layout, ignore_errors=True)
    shutil.rmtree(layout_cache, ignore_errors=True)
    layout.mkdir(parents=True)
    (layout / "project.toml").write_text(
        '[project]\nos = "host"\narch = "host"\nname = "layout_demo"\nsource = "."\n')
    layout_a = layout / "a.yh"
    layout_a.write_text(
        'module main\n\npub struct S {\n    x int\n}\n\n'
        'pub fn make() S {\n    let s S = S{x: 7}\n    return s\n}\n')
    (layout / "main.yh").write_text(
        'module main\n\nfn main() int {\n    let s S = make()\n'
        '    return s.x - 7\n}\n')
    layout_first = run_build(compiler, layout, layout_cache)
    run_build(compiler, layout, layout_cache)
    layout_a.write_text(
        'module main\n\npub struct S {\n    x int\n    y int\n}\n\n'
        'pub fn make() S {\n    let s S = S{x: 7, y: 1}\n    return s\n}\n')
    layout_rebuilt = run_build(compiler, layout, layout_cache)
    layout_run = subprocess.run([str(layout / ".build" / "layout_demo")],
                                 cwd=layout, capture_output=True, text=True,
                                 timeout=60)
    check("cache-struct-layout-incremental",
          layout_first.returncode == 0 and layout_rebuilt.returncode == 0
          and layout_run.returncode == 0,
          f"首次 {layout_first.returncode}，改后 {layout_rebuilt.returncode}，"
          f"运行 {layout_run.returncode}，stderr={layout_rebuilt.stderr[-400:]!r}")


    # 7：临时文件不跟随符号链接。接口 ready 由 worker 用临时文件原子发布；
    # 在其临时路径放 symlink，构建必须 unlink 链接，不能覆盖 victim。
    sym = WORK / "temp-symlink"
    sym_cache = WORK / "temp-symlink-cache"
    shutil.rmtree(sym, ignore_errors=True)
    shutil.rmtree(sym_cache, ignore_errors=True)
    copy_fixture(sym)
    sym_build = run_build(compiler, sym, sym_cache,
                          {"YH_BUILD_STAMP": "0", "YH_CACHE": "off"})
    sym_objects = objects(sym_cache)
    manifests = sorted(p for p in sym_cache.rglob("manifest/*.manifest")
                       if not p.name.startswith("link.")) if sym_build.returncode == 0 else []
    if os.name == "nt":
        print("SKIP cache-temp-symlink（Windows 创建符号链接需要额外权限）")
    elif sym_build.returncode != 0 or not sym_objects or not manifests:
        check("cache-temp-symlink", False,
              f"冷编 {sym_build.returncode}，对象 {len(sym_objects)}，manifest {len(manifests)}")
    else:
        victim = WORK / "temp-symlink-victim"
        victim.write_text("VICTIM", encoding="utf-8")
        sym_obj = sym_objects[0]
        sym_manifest = manifests[0]
        sym_obj.unlink()
        sym_manifest.unlink()
        env = dict(os.environ)
        env.pop("YH_BUILD_CACHE", None)
        env.setdefault("YH_STDLIB", str(ROOT / "libs"))
        env["YH_BUILD_CACHE"] = str(sym_cache)
        env["YH_BUILD_STAMP"] = "0"
        env["YH_CACHE"] = "off"
        proc = subprocess.Popen([str(compiler), "build"], cwd=sym, env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True)
        links = []
        try:
            # manifest 由模块 worker 写入，pid 不是编译器主进程。覆盖一段连续
            # pid，确保 worker 的 <manifest>.tmp.<pid> 在构建前是符号链接。
            for offset in range(0, 512):
                link = Path(str(sym_manifest) + ".tmp." + str(proc.pid + offset))
                try:
                    os.symlink(victim, link)
                    links.append(link)
                except FileExistsError:
                    links.append(link)
        except OSError as error:
            proc.kill()
            proc.communicate()
            check("cache-temp-symlink", False, f"创建 symlink 失败: {error}")
        else:
            out, err = proc.communicate(timeout=300)
            used = any(not link.is_symlink() for link in links)
            victim_ok = victim.read_text(encoding="utf-8") == "VICTIM"
            for link in links:
                if link.is_symlink():
                    link.unlink(missing_ok=True)
            check("cache-temp-symlink",
                  proc.returncode == 0 and used and sym_manifest.exists()
                  and sym_obj.exists() and victim_ok,
                  f"rc={proc.returncode} used={used} manifest={sym_manifest.exists()} "
                  f"obj={sym_obj.exists()} victim={victim.read_text(errors='replace')[:20]!r} "
                  f"stderr={(out + err)[-400:]!r}")

    if failed:
        print(f"总计：失败 {failed}")
        return 1
    print("总计：全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
