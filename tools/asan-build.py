#!/usr/bin/env python3
"""Build an AddressSanitizer-instrumented yh compiler from its LLVM text.

This is the B path: the yh backend stays unchanged. We use the compiler's
`--emit-llvm` output, run LLVM's `asan` pass, compile the instrumented IR with
the host clang, and link a separate `yh-asan`.

Darwin note: the cached upstream LLVM `opt` emits the upstream v8 version-check
symbol, while Apple clang's runtime uses an Apple-specific symbol. A tiny stub
aliases them so the local ASan runtime can be reused.

Usage:
  tools/asan-build.py --compiler ./yh --project compiler --output tmp/yh-asan
  tools/asan-build.py --compiler ./yh --project compiler --output tmp/yh-asan --smoke
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from llvm_cache import cache_root  # noqa: E402


def which(name: str) -> str:
    found = shutil.which(name)
    if not found:
        raise RuntimeError(f"找不到 {name}")
    return found


def find_opt() -> str:
    env = os.environ.get("YH_ASAN_OPT")
    if env:
        return env
    found = shutil.which("opt")
    if found:
        return found
    cache = cache_root()
    candidates = sorted(cache.rglob("bin/opt"))
    if not candidates:
        raise RuntimeError(f"找不到 opt；检查 {cache}")
    return str(candidates[-1])


def find_clang() -> str:
    return os.environ.get("YH_ASAN_CLANG") or which("clang")


def find_clangxx() -> str:
    return os.environ.get("YH_ASAN_CLANGXX") or which("clang++")


def run(cmd: list[str], cwd: Path | None = None, env: dict | None = None) -> None:
    result = subprocess.run(cmd, cwd=cwd, env=env)
    if result.returncode != 0:
        raise RuntimeError(f"命令失败（{result.returncode}）：{' '.join(cmd)}")


def build_llvm(compiler: str, project: Path) -> tuple[Path, Path]:
    """Run the compiler with --emit-llvm and return (ll_dir, manifest)."""
    run([compiler, "build", "--emit-llvm"], cwd=project)
    candidates = sorted((project / ".build" / "targets").glob("*/llvm/*/llvm"))
    candidates = [path for path in candidates if any(path.glob("*.ll"))]
    # 工作树可能同时含宿主与容器目标的 .build；只选当前宿主平台，避免
    # 把 Linux LLVM 文本交给 Mach-O clang。
    host_marker = ("darwin" if sys.platform == "darwin"
                   else "windows" if sys.platform == "win32" else "linux")
    candidates = [path for path in candidates
                  if host_marker in "/".join(path.parts)]
    if not candidates:
        raise RuntimeError("没有找到当前宿主的 LLVM 文本目录")
    ll_dir = candidates[-1]
    manifest = ll_dir.parent / "manifest" / "link-libs.manifest"
    if not manifest.is_file():
        raise RuntimeError(f"没有找到链接清单：{manifest}")
    return ll_dir, manifest


def manifest_libs(manifest: Path) -> list[str]:
    libs = []
    for line in manifest.read_text(encoding="utf-8").splitlines():
        fields = line.split()
        if len(fields) >= 5:
            libs.append(fields[4])
    return libs


def write_asan_stub(clang: str, out_dir: Path) -> Path:
    """Apple clang runtime symbol alias for upstream LLVM asan instrumentation."""
    source = out_dir / "asan_version_stub.c"
    source.write_text(
        'void asan_version_check(void) __asm__("___asan_version_mismatch_check_v8");\n'
        'void asan_version_check(void) {}\n',
        encoding="utf-8",
    )
    obj = out_dir / "asan_version_stub.o"
    run([clang, "-c", str(source), "-o", str(obj)])
    return obj


def instrument(ll_dir: Path, out_dir: Path, opt: str, clang: str) -> list[Path]:
    objs = []
    srcs = sorted(ll_dir.glob("*.ll"))
    if not srcs:
        raise RuntimeError(f"没有 LLVM 文本：{ll_dir}")
    for src in srcs:
        ir = out_dir / f"{src.stem}.asan.ll"
        obj = out_dir / f"{src.stem}.o"
        opt_args = [opt, "-passes=asan", "-S"]
        if sys.platform == "win32":
            # COFF 的 _fltused 在每个模块都是 weak；ASan ODR 指示符会生成
            # 不同的 __odr_asan_gen__fltused default，链接器报 LNK1227。
            opt_args.append("-asan-use-odr-indicator=0")
        opt_args += [str(src), "-o", str(ir)]
        run(opt_args)
        compile_args = [clang, "-c", "-O2"]
        if sys.platform != "win32":
            compile_args.append("-fPIC")
        compile_args += [str(ir), "-o", str(obj)]
        run(compile_args)
        objs.append(obj)
    return objs


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--ll-dir", help="复用已有 LLVM 文本目录，跳过构建")
    parser.add_argument("--manifest", help="复用已有 link-libs.manifest")
    args = parser.parse_args()

    compiler = str(Path(args.compiler).resolve())
    project = Path(args.project).resolve()
    output = Path(args.output).resolve()
    darwin = sys.platform == "darwin"
    win = sys.platform == "win32"
    opt = find_opt()
    clang = find_clang()
    clangxx = find_clangxx()
    work = Path(tempfile.mkdtemp(prefix="yh-asan-"))
    print(f"asan build: opt={opt} clang={clang} work={work}", file=sys.stderr)
    if args.ll_dir:
        ll_dir = Path(args.ll_dir).resolve()
        manifest = Path(args.manifest).resolve() if args.manifest else \
            ll_dir.parent / "manifest" / "link-libs.manifest"
        if not manifest.is_file():
            raise RuntimeError(f"没有找到链接清单：{manifest}")
    else:
        ll_dir, manifest = build_llvm(compiler, project)
    objs = instrument(ll_dir, work, opt, clang)
    libs = manifest_libs(manifest)
    if win:
        # clang 默认已带 MSVC CRT；清单里的零 CRT 支持库重复链接会 LNK2005。
        crt = {"libcmt.lib", "libcpmt.lib", "libvcruntime.lib", "oldnames.lib",
               "comsuppw.lib", "libucrt.lib"}
        libs = [lib for lib in libs if Path(lib).name not in crt]
    runtime_flags = []
    runtime_file = os.environ.get("YH_LINK_RUNTIME_FLAGS")
    if runtime_file and Path(runtime_file).is_file():
        runtime_flags = Path(runtime_file).read_text(encoding="utf-8").split()
    output.parent.mkdir(parents=True, exist_ok=True)
    link = [clangxx, "-fsanitize=address", "-fno-omit-frame-pointer",
            "-o", str(output), *map(str, objs)]
    if darwin:
        # Apple clang runtime 的版本校验符号名与上游 LLVM 不同。
        link.append(str(write_asan_stub(clang, work)))
        link += [*libs, "-Wl,-dead_strip", "-Wl,-adhoc_codesign"]
    elif win:
        link += [*libs]
        sdk = os.environ.get("YH_WINDOWS_SDK")
        chkstk = Path(sdk) / "lib" / "yh_chkstk.obj" if sdk else None
        if chkstk and chkstk.is_file():
            link.append(str(chkstk))
    else:
        # LLVM 静态组件互相引用；必须整组解析，顺序来自清单但组内可回环。
        link += ["-Wl,--start-group", *libs, "-Wl,--end-group",
                 *runtime_flags, "-Wl,--gc-sections"]
    run(link)
    print(f"asan compiler: {output}", file=sys.stderr)
    if win:
        helper = ROOT / "tools" / "windows-asan-runtime.py"
        if helper.is_file():
            run([sys.executable, str(helper), "--dest", str(output.parent)])

    if args.smoke:
        env = {**os.environ, "ASAN_OPTIONS": "detect_leaks=0:halt_on_error=1"}
        run([str(output), "--version"], env=env)
        smoke_out = work / "smoke"
        run([str(output), str(ROOT / "tests/yh-run/run/defer-lifo.yh"),
             "-o", str(smoke_out)], cwd=ROOT, env=env)
        run([str(smoke_out)], env=env)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except RuntimeError as exc:
        print(f"asan-build: {exc}", file=sys.stderr)
        raise SystemExit(1)
