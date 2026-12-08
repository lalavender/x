#!/usr/bin/env python3
"""并行运行互不共享工作目录的自举专项门。

用法：
    python3 tests/selfhost/gates/parallel-gates.py --jobs 4 \
        --workdir tmp/gates \
        --gate runtime --env YH_CACHE=off -- <command...> \
        --gate libs --env YH_CACHE=off --cwd libs -- <command...>

每个 --gate 块是一组「标签 + 可选环境变量/工作目录 + argv 命令」，直到
下一个 --gate。门之间并发执行，默认 **fail-fast**：任一门失败后取消尚未
启动的门，并终止正在运行的门；输出按命令行中的顺序统一打印。
`--keep-going` 可恢复“全部跑完再汇总”的排查模式。
调用方负责保证各门的 workdir 不冲突；本脚本只做调度、超时和日志留档。
"""

import os
import signal
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def parse_gates(argv):
    """解析 --gate 块；返回 [(label, env, cwd, cmd)]。"""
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


def terminate_process(proc):
    """终止一个门进程及其子进程树；调用方随后用 communicate 回收输出。"""
    if proc.poll() is not None:
        return
    if os.name == "nt":
        # Git Bash 下没有 killpg；taskkill /T 覆盖子进程树。
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                       capture_output=True, text=True)
        return
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        try:
            proc.terminate()
        except ProcessLookupError:
            return


def reap_process(proc, timeout=5):
    """回收已终止进程的输出与退出码；超时后 SIGKILL。"""
    try:
        output, _ = proc.communicate(timeout=timeout)
        return output or ""
    except subprocess.TimeoutExpired:
        if os.name == "nt":
            proc.kill()
        else:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                proc.kill()
        output, _ = proc.communicate()
        return output or ""


def run_gate(gate, workdir: Path, timeout: int, stop: threading.Event,
    fail_fast: int):
    """执行一个门，返回 (label, rc, output, seconds, state)。

    state = OK / FAIL / CANCEL（因其他门失败被终止）/ SKIP（未启动）。
    fail_fast != 0 时，本门失败会立即设置 stop，让排队中的门不再启动。
    """
    label, extra_env, gate_cwd, cmd = gate
    if stop.is_set():
        return label, 0, "已取消：其他门先失败（fail-fast）", 0.0, "SKIP"
    environment = dict(os.environ)
    environment.update(extra_env)
    cwd = Path(gate_cwd).resolve() if gate_cwd else ROOT
    started = time.monotonic()
    spawn_kwargs = {}
    if os.name == "nt":
        spawn_kwargs["creationflags"] = getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        spawn_kwargs["start_new_session"] = True
    try:
        proc = subprocess.Popen(
            cmd, cwd=cwd, env=environment,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, **spawn_kwargs)
    except OSError as error:
        elapsed = time.monotonic() - started
        (workdir / f"{label}.log").write_text(
            f"[{label}] rc=127 {elapsed:.2f}s\n无法启动：{error}\n",
            encoding="utf-8")
        return label, 127, f"无法启动：{error}", elapsed, "FAIL"

    output = ""
    rc = 0
    state = "OK"
    while True:
        try:
            output, _ = proc.communicate(timeout=0.1)
            rc = proc.returncode
            break
        except subprocess.TimeoutExpired:
            if stop.is_set():
                terminate_process(proc)
                output = reap_process(proc)
                output += "\n取消：其他门失败（fail-fast）"
                rc = 130
                state = "CANCEL"
                break
            if time.monotonic() - started >= timeout:
                terminate_process(proc)
                output = reap_process(proc)
                output += f"\n超时：{timeout} 秒"
                rc = 124
                state = "FAIL"
                break
    elapsed = time.monotonic() - started
    if rc != 0 and state == "OK":
        state = "FAIL"
        if fail_fast != 0:
            stop.set()
    (workdir / f"{label}.log").write_text(
        f"[{label}] rc={rc} {elapsed:.2f}s {state}\n{output}\n",
        encoding="utf-8")
    return label, rc, output, elapsed, state


def parse_options(argv):
    """解析 --gate 之前的全局选项；返回 (jobs, workdir, timeout, fail_fast, gates)。"""
    jobs = 4
    workdir = None
    timeout = 1800
    fail_fast = True
    i = 0
    while i < len(argv) and argv[i] != "--gate":
        option = argv[i]
        if option == "--keep-going":
            fail_fast = False
            i += 1
            continue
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
    return jobs, workdir, timeout, fail_fast, argv[i:]


def main() -> int:
    jobs, workdir_value, timeout, fail_fast, rest = parse_options(sys.argv[1:])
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
    stop = threading.Event()
    results = [None] * len(gates)
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        futures = {
            pool.submit(run_gate, gate, workdir, timeout, stop,
                        1 if fail_fast else 0): index
            for index, gate in enumerate(gates)
        }
        announced = False
        for future in as_completed(futures):
            index = futures[future]
            result = future.result()
            results[index] = result
            if result[1] != 0 and fail_fast and not announced:
                announced = True
                print(f"--- [{result[0]}] FAIL（fail-fast：取消其余门）",
                      flush=True)

    failed = 0
    cancelled = 0
    for result in results:
        label, rc, output, elapsed, state = result
        print(f"--- [{label}] {state} ({elapsed:.2f}s)")
        if output:
            print(output)
        if state == "FAIL":
            failed += 1
        elif state in ("CANCEL", "SKIP"):
            cancelled += 1
    passed = len(results) - failed - cancelled
    suffix = "（fail-fast）" if fail_fast and cancelled else ""
    print(f"并行专项门：{passed} 通过 / {failed} 失败 / {cancelled} 取消{suffix}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
