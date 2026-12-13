#!/usr/bin/env python3
"""Build a UndefinedBehaviorSanitizer-instrumented yh compiler bridge.

UBSan has no module pass in the fixed LLVM `opt`, so this B-path slice
instruments the native C/C++ bridge (`bridge.c`, `lld_bridge.cpp`) and links
the compiler with `-fsanitize=undefined`. yh-generated modules are not
instrumented; the yh arithmetic is already defined (wrapping, masked shifts,
defined division).

Usage:
  tools/ubsan-build.py --compiler ./yh --project compiler --output tmp/yh-ubsan --smoke
"""

from __future__ import annotations

import argparse
import json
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


def run(cmd: list[str], cwd: Path | None = None, env: dict | None = None) -> None:
    result = subprocess.run(cmd, cwd=cwd, env=env)
    if result.returncode != 0:
        raise RuntimeError(f"命令失败（{result.returncode}）：{' '.join(cmd)}")


def build_compiler(compiler: str, project: Path) -> tuple[Path, Path]:
    run([compiler, "build", "--emit-llvm"], cwd=project)
    dirs = sorted((project / ".build" / "targets").glob("*/llvm/*"))
    host_marker = ("darwin" if sys.platform == "darwin"
                   else "windows" if sys.platform == "win32" else "linux")
    dirs = [path for path in dirs if host_marker in "/".join(path.parts)]
    for base in dirs:
        obj_dir = base / "obj"
        manifest = base / "manifest" / "link-libs.manifest"
        if any(obj_dir.glob("*.o")) and manifest.is_file():
            return obj_dir, manifest
    raise RuntimeError("没有找到编译器对象和链接清单")


def manifest_libs(manifest: Path) -> list[str]:
    libs = []
    for line in manifest.read_text(encoding="utf-8").splitlines():
        fields = line.split()
        if len(fields) >= 5:
            libs.append(fields[4])
    return libs


def compile_bridge(work: Path, clang: str, clangxx: str) -> Path:
    cache = cache_root()
    if sys.platform == "win32":
        include = Path(os.environ.get("YH_LLVM_INCLUDE", r"C:\Program Files\LLVM\include"))
        bridge_o = work / "bridge_ubsan.obj"
        run([clang, "-std=c11", "-O1", "-g", "-fsanitize=undefined",
             "-fno-sanitize-recover=all", "-I" + str(include),
             "-I" + str(ROOT / "compiler/llvm"),
             "-c", str(ROOT / "compiler/llvm/bridge.c"), "-o", str(bridge_o)])
        # lld_bridge.cpp 仍用闭包里的未插桩对象：Windows LLVM 安装不一定带 lld 头，
        # 且桥 C 文件已覆盖编译器与 C ABI 的主要 UB 面。
        return bridge_o
    if sys.platform == "darwin":
        config_dir = cache / "llvm-host-darwin-aarch64"
        record = config_dir / "host.json"
        include = cache / "darwin-sdk" / "sdk-darwin-aarch64" / "include"
    else:
        config_dir = cache / "sdk" / "bridge-linux-arm64"
        record = cache / "llvm-host-linux-aarch64" / "host.json"
        include = cache / "sdk" / "linux-arm64-capi" / "include"
    config = config_dir / "lld_link_config.h"
    if not config.is_file() or not record.is_file():
        raise RuntimeError(f"没有找到宿主记录：{config_dir}")
    common = ["-O1", "-g", "-fsanitize=undefined", "-fno-sanitize-recover=all",
              "-I" + str(include)]
    if sys.platform == "darwin":
        host = json.loads(record.read_text(encoding="utf-8"))
        sdk_root = Path(host["sdk_root"])
        min_os = host.get("min_os", "14.0.0")
        if not include.is_dir() or not sdk_root.is_dir():
            raise RuntimeError(f"没有找到 SDK：{sdk_root} / {include}")
        common += ["-isysroot", str(sdk_root), f"-mmacosx-version-min={min_os}"]
    elif not include.is_dir():
        raise RuntimeError(f"没有找到 Linux LLVM SDK 头：{include}")
    bridge_o = work / "bridge_ubsan.o"
    lld_o = work / "lld_bridge_ubsan.o"
    run([clang, "-std=c11", *common, "-I" + str(ROOT / "compiler/llvm"),
         "-c", str(ROOT / "compiler/llvm/bridge.c"), "-o", str(bridge_o)])
    run([clangxx, "-std=c++17", *common, "-I" + str(config_dir),
         "-c", str(ROOT / "compiler/llvm/lld_bridge.cpp"), "-o", str(lld_o)])
    archive = work / "libyh-llvm-bridge-ubsan.a"
    run(["ar", "rcs", str(archive), str(bridge_o), str(lld_o)])
    return archive


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--obj-dir", help="复用已有编译器对象目录")
    parser.add_argument("--manifest", help="复用已有 link-libs.manifest")
    args = parser.parse_args()
    compiler = str(Path(args.compiler).resolve())
    project = Path(args.project).resolve()
    output = Path(args.output).resolve()
    clang = which("clang")
    clangxx = which("clang++")
    work = Path(tempfile.mkdtemp(prefix="yh-ubsan-"))
    if args.obj_dir:
        obj_dir = Path(args.obj_dir).resolve()
        manifest = Path(args.manifest).resolve() if args.manifest else \
            obj_dir.parent / "manifest" / "link-libs.manifest"
        if not obj_dir.is_dir() or not manifest.is_file():
            raise RuntimeError("--obj-dir 或 --manifest 不存在")
    else:
        obj_dir, manifest = build_compiler(compiler, project)
    bridge = compile_bridge(work, clang, clangxx)
    libs = [lib for lib in manifest_libs(manifest)
            if Path(lib).name not in ("libyh-llvm-bridge.a", "libyh_llvm.a")]
    if sys.platform == "win32":
        crt = {"libcmt.lib", "libcpmt.lib", "libvcruntime.lib", "oldnames.lib",
               "comsuppw.lib", "libucrt.lib"}
        libs = [lib for lib in libs if Path(lib).name not in crt]
        # UBSan runtime 的 Windows 符号化依赖 dbghelp，C++ runtime 另在
        # ubsan_standalone_cxx；clang++ 对纯 .obj 链接不一定自动补齐。
        for parent in (Path(clang).parent.parent / "lib" / "clang",):
            for lib in parent.rglob("clang_rt.ubsan_standalone_cxx-x86_64.lib"):
                libs.append(str(lib)); break
        kits = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Windows Kits" / "10" / "Lib"
        for name in ("dbghelp.lib", "psapi.lib", "ole32.lib", "oleaut32.lib",
                     "uuid.lib", "advapi32.lib", "shell32.lib", "user32.lib"):
            found = next(kits.glob(f"*/um/x64/{name}"), None)
            if found:
                libs.append(str(found))
    output.parent.mkdir(parents=True, exist_ok=True)
    link = [clangxx, "-fsanitize=undefined", "-fno-sanitize-recover=all",
            "-o", str(output), *map(str, sorted(obj_dir.glob("*.o"))),
            str(bridge)]
    if sys.platform == "darwin":
        link += [*libs, "-Wl,-dead_strip", "-Wl,-adhoc_codesign"]
    elif sys.platform == "win32":
        link += [*libs]
        # 固定 LLVM 的 Windows UBSan runtime 引用 __coe_win 的 COE 接口，
        # 但该接口在 standalone 库里没有定义；提供最小桩。
        stub_src = work / "ubsan_coe_stub.cpp"
        stub_src.write_text(
            "namespace __coe_win {\n"
            "bool ContinueOnError() { return false; }\n"
            "void RawWrite(const char *) {}\n"
            "}\n", encoding="utf-8")
        stub_obj = work / "ubsan_coe_stub.obj"
        run([clangxx, "-c", str(stub_src), "-o", str(stub_obj)])
        link.append(str(stub_obj))
        sdk = os.environ.get("YH_WINDOWS_SDK")
        chkstk = Path(sdk) / "lib" / "yh_chkstk.obj" if sdk else None
        if chkstk and chkstk.is_file():
            link.append(str(chkstk))
    else:
        runtime_flags = []
        runtime_file = os.environ.get("YH_LINK_RUNTIME_FLAGS")
        if runtime_file and Path(runtime_file).is_file():
            runtime_flags = Path(runtime_file).read_text(encoding="utf-8").split()
        link += ["-Wl,--start-group", *libs, "-Wl,--end-group",
                 *runtime_flags, "-Wl,--gc-sections"]
    run(link)
    print(f"ubsan compiler: {output}", file=sys.stderr)
    if sys.platform == "win32":
        import shutil as _shutil
        for directory in (Path(clang).parent, Path(clang).parent.parent / "lib" / "clang"):
            for dll in directory.rglob("clang_rt.ubsan*.dll"):
                _shutil.copy2(dll, output.parent / dll.name)
    if args.smoke:
        env = {**os.environ, "UBSAN_OPTIONS": "halt_on_error=1:print_stacktrace=1"}
        run([str(output), "--version"], env=env)
        out = work / "smoke"
        run([str(output), str(ROOT / "tests/yh-run/run/defer-lifo.yh"),
             "-o", str(out)], cwd=ROOT, env=env)
        run([str(out)], env=env)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except RuntimeError as exc:
        print(f"ubsan-build: {exc}", file=sys.stderr)
        raise SystemExit(1)
