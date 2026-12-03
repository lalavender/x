#!/usr/bin/env python3
"""并行运行互不共享工作目录的自举专项门。

用法：
    python3 tests/selfhost/gates/parallel-gates.py --jobs 4 \
        --workdir tmp/gates \
        --gate runtime --env YH_CACHE=off -- <command...> \
        --gate libs --env YH_CACHE=off --cwd libs -- <command...>

每个 --gate 块是一组「标签 + 可选环境变量/工作目录 + argv 命令」，直到
下一个 --gate。门之间并发执行，输出按命令行中的顺序统一打印，失败返回 1。
调用方负责保证各门的 workdir 不冲突；本脚本只做调度、超时和日志留档。
"""

import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def parse_gates(argv):
    """解析 --gate 块；返回 [(label, env, argv)]。"""
    gates = []
    i = 0
    while i < len(argv):
        if argv[i] != "--gate":
            raise SystemExit(f"错误：期望 --gate，得到 {argv[i]!r}")
        if i + 1 >= len(argv):
            raise SystemExit("错误：--gate 缺少标签")
        label = argv[i + 1]
        i += 2
        env = {}
        cwd = None
        while i < len(argv) and argv[i] in ("--env", "--cwd"):
            if i + 1 >= len(argv):
                raise SystemExit(f"错误：{label} 的 {argv[i]} 缺少值")
            if argv[i] == "--env":
                if "=" not in argv[i + 1]:
                    raise SystemExit(f"错误：{label} 的 --env 需要 KEY=VALUE")
                key, value = argv[i + 1].split("=", 1)
                env[key] = value
            else:
                cwd = argv[i + 1]
            i += 2
        if i >= len(argv) or argv[i] != "--":
            raise SystemExit(f"错误：{label} 的命令前需要 --")
        i += 1
        start = i
        while i < len(argv) and argv[i] != "--gate":
            i += 1
        cmd = argv[start:i]
        if not cmd:
            raise SystemExit(f"错误：{label} 没有命令")
        gates.append((label, env, cwd, cmd))
    return gates


def run_gate(gate, workdir: Path, timeout: int):
    """执行一个门，返回 (label, rc, output, seconds)。"""
    label, extra_env, gate_cwd, cmd = gate
    environment = dict(os.environ)
    environment.update(extra_env)
    cwd = Path(gate_cwd).resolve() if gate_cwd else ROOT
    started = time.monotonic()
    try:
        proc = subprocess.run(cmd, cwd=cwd, env=environment,
                              capture_output=True, text=True, timeout=timeout)
        output = (proc.stdout + proc.stderr).rstrip()
        rc = proc.returncode
    except subprocess.TimeoutExpired as error:
        output = (error.stdout or "") + (error.stderr or "")
        output = output.rstrip() if isinstance(output, str) else ""
        output += f"\n超时：{timeout} 秒"
        rc = 124
    except OSError as error:
        output = f"无法启动：{error}"
        rc = 127
    elapsed = time.monotonic() - started
    (workdir / f"{label}.log").write_text(
        f"[{label}] rc={rc} {elapsed:.2f}s\n{output}\n", encoding="utf-8")
    return label, rc, output, elapsed


def parse_options(argv):
    """解析 --gate 之前的全局选项；返回 (jobs, workdir, timeout, gates_argv)。"""
    jobs = 4
    workdir = None
    timeout = 1800
    i = 0
    while i < len(argv) and argv[i] != "--gate":
        option = argv[i]
        if i + 1 >= len(argv):
            raise SystemExit(f"错误：{option} 缺少值")
        if option == "--jobs":
            jobs = int(argv[i + 1])
        elif option == "--workdir":
            workdir = argv[i + 1]
        elif option == "--timeout":
            timeout = int(argv[i + 1])
        else:
            raise SystemExit(f"错误：未知选项 {option!r}")
        i += 2
    if workdir is None:
        raise SystemExit("错误：缺少 --workdir")
    return jobs, workdir, timeout, argv[i:]


def main() -> int:
    jobs, workdir_value, timeout, rest = parse_options(sys.argv[1:])
    gates = parse_gates(rest)
    if not gates:
        print("错误：没有 --gate", file=sys.stderr)
        return 2
    labels = [gate[0] for gate in gates]
    if len(set(labels)) != len(labels):
        print("错误：--gate 标签重复", file=sys.stderr)
        return 2
    workdir = Path(workdir_value).resolve()
    workdir.mkdir(parents=True, exist_ok=True)
    jobs = max(1, min(jobs, len(gates)))
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        results = list(pool.map(
            lambda gate: run_gate(gate, workdir, timeout), gates))

    failed = 0
    for label, rc, output, elapsed in results:
        state = "OK" if rc == 0 else "FAIL"
        print(f"--- [{label}] {state} ({elapsed:.2f}s)")
        if output:
            print(output)
        if rc != 0:
            failed += 1
    print(f"并行专项门：{len(gates) - failed}/{len(gates)} 通过")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
