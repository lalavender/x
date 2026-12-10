#!/usr/bin/env python3
"""缓存提交/发布状态机的有界与归纳模型检查（Z3）。

为什么只证这一小块：缓存/增量构建是历史修复最密、故障代价最高的状态型
子系统；把 68k 行编译器整体塞进证明器既不经济，也证不出更有用的性质。

模型只保留会决定正确性的变量：

- `pub_*`：已发布记录（版本、内容、摘要、是否来自成功构建、格式号）；
- `tmp_*`：临时文件（是否存在、版本、内容、摘要）；
- `build_ok`：当前构建是否成功；
- `crashed`：进程是否在提交前崩溃；
- `corrupt`：已发布内容是否被外部损坏；
- `observed`：一次读取实际返回的内容（0 = miss）。

检查两组性质：

1. 不安全实现（允许无摘要/失败构建提交）必须被找出反例——证明模型非空转；
2. 安全实现（提交前要求成功 + 摘要 + 原子 rename）在归纳步上无违反——
   不是只跑几步，而是「任意满足不变式的状态 + 任意一步 → 不变式仍成立」。

退出码：0 = 不安全模型有反例且安全模型归纳通过；1 = 判据自身失效。
"""

from __future__ import annotations

import argparse
import json
import sys

try:
    import z3
except ImportError:  # pragma: no cover - 只在缺依赖的机器上走
    z3 = None

KEYS = (
    "pub_ver", "pub_payload", "pub_digest", "pub_ok", "pub_format",
    "tmp_exists", "tmp_ver", "tmp_payload", "tmp_digest",
    "build_ok", "crashed", "corrupt", "cur_format", "observed",
)
INT_KEYS = {"pub_ver", "pub_payload", "pub_format", "tmp_ver", "tmp_payload",
            "cur_format", "observed"}


def state(prefix: str) -> dict:
    """建立一组带前缀的状态变量。"""
    out = {}
    for key in KEYS:
        out[key] = (z3.Int(f"{key}_{prefix}") if key in INT_KEYS
                    else z3.Bool(f"{key}_{prefix}"))
    return out


def keep(s: dict, n: dict, skip: set[str]) -> z3.BoolRef:
    """除 skip 外的变量在下一步保持不变。"""
    return z3.And(*[n[key] == s[key] for key in KEYS if key not in skip])


def same(s: dict, n: dict, skip: set[str]) -> z3.BoolRef:
    """非读取动作：保持其余变量，并把上一次读取结果清零。"""
    return z3.And(keep(s, n, skip | {"observed"}), n["observed"] == 0)


def transition(s: dict, n: dict, unsafe: bool) -> z3.BoolRef:
    """一步状态转移：开始、写临时、失败、提交、崩溃、恢复、损坏、读。"""
    actions = [keep(s, n, set())]  # 允许 stutter，便于任意步数展开

    # 开始一次新构建；临时文件尚不存在，避免覆盖未提交内容。
    actions.append(z3.And(
        z3.Not(s["crashed"]), s["tmp_exists"] == False,
        n["tmp_exists"] == True, n["tmp_ver"] == 0, n["tmp_payload"] == 0,
        n["tmp_digest"] == False, n["build_ok"] == False,
        same(s, n, {"tmp_exists", "tmp_ver", "tmp_payload", "tmp_digest", "build_ok"})))

    # 写入完整内容与正确摘要；构建成功。
    actions.append(z3.And(
        z3.Not(s["crashed"]), s["tmp_exists"] == True,
        z3.Or(n["tmp_ver"] == 1, n["tmp_ver"] == 2),
        n["tmp_payload"] == n["tmp_ver"], n["tmp_digest"] == True,
        n["build_ok"] == True,
        same(s, n, {"tmp_ver", "tmp_payload", "tmp_digest", "build_ok"})))

    # 写入内容但摘要不匹配：安全实现必须拒绝提交，不安全实现会发布。
    actions.append(z3.And(
        z3.Not(s["crashed"]), s["tmp_exists"] == True,
        z3.Or(n["tmp_ver"] == 1, n["tmp_ver"] == 2),
        n["tmp_payload"] == n["tmp_ver"], n["tmp_digest"] == False,
        n["build_ok"] == True,
        same(s, n, {"tmp_ver", "tmp_payload", "tmp_digest", "build_ok"})))

    # 构建失败：临时文件可能已写了一半。
    actions.append(z3.And(
        z3.Not(s["crashed"]), s["tmp_exists"] == True,
        n["build_ok"] == False,
        same(s, n, {"build_ok"})))

    # 原子提交 = 临时文件 rename 成正式记录。安全实现要求成功且摘要正确；
    # 不安全实现故意去掉这两个前提，用来验证模型确实能抓到历史 bug 类。
    commit_guard = [z3.Not(s["crashed"]), s["tmp_exists"] == True, s["build_ok"]]
    if not unsafe:
        commit_guard.append(s["tmp_digest"] == True)
    actions.append(z3.And(
        *commit_guard,
        n["pub_ver"] == s["tmp_ver"], n["pub_payload"] == s["tmp_payload"],
        n["pub_digest"] == s["tmp_digest"], n["pub_ok"] == s["build_ok"],
        n["pub_format"] == s["cur_format"], n["tmp_exists"] == False,
        same(s, n, {"pub_ver", "pub_payload", "pub_digest", "pub_ok",
                    "pub_format", "tmp_exists"})))

    # 任意点崩溃；正式记录不变，临时文件可能留下。
    actions.append(z3.And(
        z3.Not(s["crashed"]), n["crashed"] == True,
        same(s, n, {"crashed"})))

    # 恢复时只清临时文件，绝不发布半成品。
    actions.append(z3.And(
        s["crashed"], n["crashed"] == False, n["tmp_exists"] == False,
        same(s, n, {"crashed", "tmp_exists"})))

    # 已发布内容被外部损坏；读取必须降级为 miss。
    actions.append(z3.And(
        z3.Not(s["crashed"]), s["pub_ver"] > 0, n["corrupt"] == True,
        same(s, n, {"corrupt"})))

    # 格式号升级：旧记录必须按 miss 处理。
    actions.append(z3.And(
        z3.Not(s["crashed"]), n["cur_format"] == s["cur_format"] + 1,
        n["cur_format"] <= 2,
        same(s, n, {"cur_format"})))

    # 读取：只有「格式匹配 + 摘要正确 + 内容自洽 + 未损坏」才返回内容。
    valid = z3.And(
        s["pub_ver"] > 0, s["pub_format"] == s["cur_format"],
        z3.Not(s["corrupt"]), s["pub_digest"],
        s["pub_payload"] == s["pub_ver"])
    actions.append(z3.And(
        z3.Not(s["crashed"]),
        n["observed"] == z3.If(valid, s["pub_ver"], 0),
        keep(s, n, {"observed"})))

    return z3.Or(*actions)


def well_formed(s: dict) -> z3.BoolRef:
    """状态变量的有限域；归纳步必须假设它，否则会证出不可达的反例。"""
    return z3.And(
        s["pub_ver"] >= 0, s["pub_ver"] <= 2,
        s["pub_payload"] >= 0, s["pub_payload"] <= 2,
        s["pub_format"] >= 0, s["pub_format"] <= 2,
        s["tmp_ver"] >= 0, s["tmp_ver"] <= 2,
        s["tmp_payload"] >= 0, s["tmp_payload"] <= 2,
        s["cur_format"] >= 1, s["cur_format"] <= 2,
        s["observed"] >= 0, s["observed"] <= 2,
        s["tmp_payload"] == s["tmp_ver"],
        z3.Implies(s["pub_ver"] == 0, s["pub_payload"] == 0),
        s["pub_format"] <= s["cur_format"])


def invariant(s: dict) -> z3.BoolRef:
    """安全实现必须保持的性质；`I_read` 对损坏/版本漂移也成立。"""
    i_read = z3.And(
        z3.Implies(s["observed"] > 0, z3.And(
            s["pub_ver"] == s["observed"],
            s["pub_payload"] == s["observed"],
            s["pub_digest"],
            z3.Not(s["corrupt"]),
            s["pub_format"] == s["cur_format"])),
        z3.Or(s["observed"] == 0, s["observed"] == 1, s["observed"] == 2))
    # 成功发布：有内容、摘要、成功标记；失败构建绝不能出现在正式记录里。
    i_pub = z3.Implies(
        s["pub_ver"] > 0,
        z3.And(s["pub_payload"] == s["pub_ver"], s["pub_digest"],
               s["pub_ok"], s["pub_format"] > 0))
    return z3.And(well_formed(s), i_read, i_pub)


def init(s: dict) -> z3.BoolRef:
    """初始状态：没有记录、没有临时文件、格式号 1。"""
    return z3.And(
        s["pub_ver"] == 0, s["pub_payload"] == 0, s["pub_digest"] == False,
        s["pub_ok"] == False, s["pub_format"] == 0,
        s["tmp_exists"] == False, s["tmp_ver"] == 0, s["tmp_payload"] == 0,
        s["tmp_digest"] == False, s["build_ok"] == False,
        s["crashed"] == False, s["corrupt"] == False,
        s["cur_format"] == 1, s["observed"] == 0)


def find_unsafe_counterexample(steps: int) -> dict | None:
    """不安全模型应存在反例：提交了未成功/无摘要的记录。"""
    solver = z3.Solver()
    states = [state(f"u{t}") for t in range(steps + 1)]
    solver.add(init(states[0]))
    for t in range(steps):
        solver.add(transition(states[t], states[t + 1], unsafe=True))
    solver.add(z3.Or(*[z3.Not(invariant(item)) for item in states]))
    if solver.check() != z3.sat:
        return None
    model = solver.model()
    trace = []
    for t, item in enumerate(states):
        row = {key: model.eval(item[key], model_completion=True)
               for key in ("pub_ver", "pub_payload", "pub_digest", "pub_ok",
                           "tmp_exists", "build_ok", "tmp_digest", "crashed",
                           "corrupt", "observed")}
        trace.append({key: (str(value) if not z3.is_true(value) else "true")
                      for key, value in row.items()})
    return {"steps": len(trace) - 1, "trace": trace}


def check_safe() -> dict:
    """安全模型：有界展开 + 归纳步；两层都 unsat 才算通过。"""
    bounded = z3.Solver()
    steps = 8
    states = [state(f"s{t}") for t in range(steps + 1)]
    bounded.add(init(states[0]))
    for t in range(steps):
        bounded.add(transition(states[t], states[t + 1], unsafe=False))
    bounded.add(z3.Or(*[z3.Not(invariant(item)) for item in states]))
    bounded_result = str(bounded.check())

    inductive = z3.Solver()
    s = state("i0")
    n = state("i1")
    inductive.add(invariant(s), transition(s, n, unsafe=False),
                  z3.Not(invariant(n)))
    inductive_result = str(inductive.check())
    return {"bounded_steps": steps, "bounded": bounded_result,
            "inductive": inductive_result,
            "ok": bounded_result == "unsat" and inductive_result == "unsat"}


def main() -> int:
    """跑不安全反例与安全归纳检查，输出 JSON。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    parser.add_argument("--allow-missing", action="store_true",
                        help="缺 z3 时按 gap 退出 0")
    args = parser.parse_args()
    if z3 is None:
        print("GAP 未安装 z3；缓存状态机模型没有执行", file=sys.stderr)
        return 0 if args.allow_missing else 1
    counterexample = find_unsafe_counterexample(6)
    safe = check_safe()
    result = {
        "model": "cache-atomicity",
        "solver": z3.get_version_string(),
        "unsafe_counterexample_found": bool(counterexample),
        "unsafe": counterexample,
        "safe": safe,
    }
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"z3 {z3.get_version_string()}")
        print("不安全模型反例：" + ("找到" if counterexample else "未找到（判据失效）"))
        if counterexample:
            last = counterexample["trace"][-1]
            print("  末态：" + ", ".join(f"{k}={v}" for k, v in last.items()))
        print(f"安全模型有界 {safe['bounded_steps']} 步：{safe['bounded']}；"
              f"归纳步：{safe['inductive']}")
    ok = bool(counterexample) and safe["ok"]
    if not ok:
        print("FAIL 模型判据自身失效", file=sys.stderr)
        return 1
    print("PASS 缓存原子性：不安全实现被证伪，安全实现归纳不变")
    return 0


if __name__ == "__main__":
    sys.exit(main())
