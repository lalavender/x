#!/usr/bin/env python3
"""生成 LLVM C API 头目录，供没有 LLVM dev 包的 CI 使用。

只下载 llvm-c 的 30 个头，并写最小 llvm/Config 定义。bridge.c 只用 C API；
不把整个 LLVM 源码树带进工作区。
"""

from __future__ import annotations

import argparse
import urllib.request
from pathlib import Path

TAG = "llvmorg-21.1.8"
BASE = f"https://raw.githubusercontent.com/llvm/llvm-project/{TAG}/"
HEADERS = [
    "Analysis.h", "BitReader.h", "BitWriter.h", "Comdat.h", "Core.h",
    "DataTypes.h", "DebugInfo.h", "Deprecated.h", "Disassembler.h",
    "DisassemblerTypes.h", "Error.h", "ErrorHandling.h", "ExecutionEngine.h",
    "ExternC.h", "IRReader.h", "LLJIT.h", "LLJITUtils.h", "Linker.h",
    "Object.h", "Orc.h", "OrcEE.h", "Remarks.h", "Support.h", "Target.h",
    "TargetMachine.h", "Transforms/PassBuilder.h", "Types.h", "Visibility.h",
    "blake3.h", "lto.h",
]
TARGETS = ["AArch64", "X86"]


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dest", required=True)
    args = parser.parse_args()
    include = Path(args.dest) / "include"
    for name in HEADERS:
        target = include / "llvm-c" / name
        if target.is_file():
            continue
        url = BASE + f"llvm/include/llvm-c/{name}"
        target.parent.mkdir(parents=True, exist_ok=True)
        last = None
        for attempt in range(3):
            try:
                with urllib.request.urlopen(url, timeout=60) as response:
                    target.write_bytes(response.read())
                last = None
                break
            except OSError as error:
                last = error
        if last is not None:
            raise SystemExit(f"下载 {url} 失败：{last}") from last
    config = include / "llvm" / "Config"
    defs = {
        "Targets.def": "LLVM_TARGET",
        "AsmParsers.def": "LLVM_ASM_PARSER",
        "AsmPrinters.def": "LLVM_ASM_PRINTER",
        "Disassemblers.def": "LLVM_DISASSEMBLER",
        "TargetMCAs.def": "LLVM_TARGETMCA",
    }
    for filename, macro in defs.items():
        body = [f"#ifndef {macro}\n#error define {macro}(TargetName)\n#endif\n"]
        body += [f"{macro}({target})\n" for target in TARGETS]
        body += [f"#undef {macro}\n"]
        write(config / filename, "".join(body))
    write(config / "llvm-config.h", """#ifndef LLVM_CONFIG_H
#define LLVM_CONFIG_H
#define LLVM_DEFAULT_TARGET_TRIPLE "x86_64-pc-windows-msvc"
#define LLVM_HOST_TRIPLE "x86_64-pc-windows-msvc"
#define LLVM_ENABLE_THREADS 1
#define LLVM_HAS_ATOMICS 1
#define LLVM_ON_WIN32 1
#define LLVM_VERSION_MAJOR 21
#define LLVM_VERSION_MINOR 1
#define LLVM_VERSION_PATCH 8
#define LLVM_VERSION_STRING "21.1.8"
#define LLVM_ENABLE_ZLIB 0
#define LLVM_ENABLE_ZSTD 0
#endif
""")
    print(include)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
