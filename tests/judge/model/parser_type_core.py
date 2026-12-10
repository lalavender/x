#!/usr/bin/env python3
"""parser/type 核心的显式状态模型检查。

为什么用显式状态：这两块状态空间很小，穷举可达闭包就能给出完整反例路径，
不需要 SMT。它不是“再跑一遍测试”，而是把解析嵌套与类型表的不变量写成状态机，
枚举所有可达状态后检查性质。

模型一：解析分隔符/嵌套深度
- 开/闭 `()[]{}` 维护一个有界栈；深度不得超过 3；
- `finish` 只能在栈空时发生；
- 不安全实现允许溢出、错配、带深度结束；模型必须找到反例。

模型二：类型表引用
- 类型 0..2 逐个登记：内建、指针、数组、结构体、别名；
- 指针/数组/别名引用的类型必须已存在且完整；
- 数组长度 > 0，大小等于元素大小乘长度；别名不得形成二环；
- 不安全实现允许悬空引用、零长数组、别名环；模型必须找到反例。

退出码：0 = 安全闭包无违反且不安全实现有反例；1 = 模型判据自身失效。
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import deque

MAX_DEPTH = 3
MAX_TYPES = 3
MAX_SIZE = 6


def align_up(value: int, align: int) -> int:
    """向上取整到 align；align 为正。"""
    return (value + align - 1) // align * align


def parser_actions(state, unsafe: bool):
    """解析模型的动作；返回 (action, next_state) 列表。"""
    depth, top0, top1, top2, done, error = state
    tops = [top0, top1, top2]
    out = []

    def push(kind: int, label: str):
        if done or error:
            return
        if depth >= MAX_DEPTH and not unsafe:
            return
        if depth >= len(tops):
            return
        new_tops = list(tops)
        new_tops[depth] = kind
        out.append((f"open{label}",
                    (depth + 1, new_tops[0], new_tops[1], new_tops[2], done, error)))

    def close(kind: int, label: str):
        if done:
            return
        if depth == 0:
            if unsafe:
                out.append((f"close{label}-empty",
                            (depth, tops[0], tops[1], tops[2], done, True)))
            return
        if tops[depth - 1] == kind:
            new_tops = list(tops)
            new_tops[depth - 1] = 0
            out.append((f"close{label}",
                        (depth - 1, new_tops[0], new_tops[1], new_tops[2], done, error)))
        elif unsafe:
            out.append((f"close{label}-mismatch",
                        (depth, tops[0], tops[1], tops[2], done, True)))

    push(1, "(")
    push(2, "[")
    push(3, "{")
    close(1, ")")
    close(2, "]")
    close(3, "}")
    if not error:
        if depth == 0:
            out.append(("finish", (0, 0, 0, 0, True, False)))
        elif unsafe:
            out.append(("finish-nonempty", (depth, tops[0], tops[1], tops[2], True, error)))
    return out


def parser_invariant(state) -> bool:
    """解析不变量：深度有界；失败状态不允许；结束时栈空。"""
    depth, top0, top1, top2, done, error = state
    if depth < 0 or depth > MAX_DEPTH:
        return False
    if error:
        return False
    if done and depth != 0:
        return False
    if depth == 0 and (top0 or top1 or top2):
        return False
    if depth >= 1 and top0 == 0:
        return False
    if depth >= 2 and top1 == 0:
        return False
    if depth >= 3 and top2 == 0:
        return False
    return True


def type_invariant(state) -> bool:
    """类型表不变量：引用完整、数组大小自洽、别名无二环。"""
    n, types = state
    if n < 0 or n > MAX_TYPES:
        return False
    for i in range(MAX_TYPES):
        kind, size, align, elem, length, complete = types[i]
        if i >= n:
            if kind != 0 or complete:
                return False
            continue
        if kind not in (1, 2, 3, 4, 5):
            return False
        if not complete or align <= 0 or size < 0 or size > MAX_SIZE:
            return False
        if kind in (2, 3, 5):
            if elem < 0 or elem >= n or not types[elem][5]:
                return False
        if kind == 3:
            if length <= 0 or size != types[elem][1] * length:
                return False
        if kind == 4:
            if length != 2 or size > MAX_SIZE:
                return False
        if kind == 5:
            if types[elem][0] == 5 and types[elem][3] == i:
                return False
    return True


def type_actions(state, unsafe: bool):
    """类型模型的动作；返回 (action, next_state) 列表。"""
    n, types = state
    out = []
    if n >= MAX_TYPES:
        return out

    def append(kind, size, align, elem, length):
        new_types = list(types)
        new_types[n] = (kind, size, align, elem, length, True)
        out.append((f"add-kind{kind}-size{size}", (n + 1, tuple(new_types))))

    append(1, 1, 1, -1, 0)
    for elem in range(n):
        if not types[elem][5]:
            continue
        append(2, 1, 1, elem, 0)
        for length in (1, 2):
            size = types[elem][1] * length
            if size <= MAX_SIZE:
                append(3, size, types[elem][2], elem, length)
        # 两个字段的结构体：先按第二个字段对齐，再加第二个字段。
        for other in range(n):
            if not types[other][5]:
                continue
            align = max(types[elem][2], types[other][2])
            size = align_up(types[elem][1], types[other][2]) + types[other][1]
            if size <= MAX_SIZE:
                append(4, size, align, -1, 2)
        append(5, types[elem][1], types[elem][2], elem, 0)

    if unsafe:
        # 悬空指针、零长数组、别名二环。
        append(2, 1, 1, n, 0)
        append(3, 0, 1, 0, 0)
        for i in range(n):
            for j in range(n):
                if i == j:
                    continue
                new_types = list(types)
                new_types[i] = (5, types[j][1], types[j][2], j, 0, True)
                new_types[j] = (5, types[i][1], types[i][2], i, 0, True)
                out.append((f"alias-cycle-{i}-{j}", (n, tuple(new_types))))
    return out


def explore(initial, actions_fn, invariant, unsafe: bool, limit: int = 20000):
    """广度优先穷举；返回 (状态数, 反例路径或 None)。"""
    queue = deque([initial])
    parent = {initial: (None, None)}
    seen = {initial}
    violation = None
    while queue and len(seen) <= limit:
        state = queue.popleft()
        if not invariant(state):
            violation = state
            break
        for label, nxt in actions_fn(state, unsafe):
            if nxt in seen:
                continue
            seen.add(nxt)
            parent[nxt] = (state, label)
            queue.append(nxt)
    path = []
    if violation is not None:
        cursor = violation
        while parent[cursor][0] is not None:
            prev, label = parent[cursor]
            path.append((label, cursor))
            cursor = prev
        path.reverse()
    return len(seen), violation, path


def run_parser() -> dict:
    """解析模型：安全闭包无违反；不安全实现找到反例。"""
    initial = (0, 0, 0, 0, False, False)
    safe_states, safe_bad, _ = explore(initial, parser_actions, parser_invariant, False)
    bad_states, _, bad_path = explore(initial, parser_actions, parser_invariant, True)
    return {"initial": initial, "safe_states": safe_states,
            "safe_violation": safe_bad, "unsafe_states": bad_states,
            "unsafe_path": bad_path}


def run_types() -> dict:
    """类型模型：安全闭包无违反；不安全实现找到反例。"""
    initial = (0, tuple((0, 0, 0, -1, 0, False) for _ in range(MAX_TYPES)))
    safe_states, safe_bad, _ = explore(initial, type_actions, type_invariant, False)
    bad_states, _, bad_path = explore(initial, type_actions, type_invariant, True)
    return {"initial": initial, "safe_states": safe_states,
            "safe_violation": safe_bad, "unsafe_states": bad_states,
            "unsafe_path": bad_path}


def main() -> int:
    """跑两个模型并输出结论；--json 给 CI 消费。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    parser_result = run_parser()
    type_result = run_types()
    report = {"parser": parser_result, "types": type_result}
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2, default=list))
    else:
        print(f"parser: safe={parser_result['safe_states']} states "
              f"violation={parser_result['safe_violation']}；"
              f"unsafe path={len(parser_result['unsafe_path'])} steps")
        for label, state in parser_result["unsafe_path"][:8]:
            print(f"  {label} -> {state}")
        print(f"types: safe={type_result['safe_states']} states "
              f"violation={type_result['safe_violation']}；"
              f"unsafe path={len(type_result['unsafe_path'])} steps")
        for label, state in type_result["unsafe_path"][:8]:
            print(f"  {label} -> n={state[0]}")
    safe_ok = (parser_result["safe_violation"] is None
               and type_result["safe_violation"] is None)
    kill_ok = bool(parser_result["unsafe_path"]) and bool(type_result["unsafe_path"])
    if not (safe_ok and kill_ok):
        print("FAIL parser/type 模型判据自身失效", file=sys.stderr)
        return 1
    print("PASS parser/type 核心：安全闭包无违反，不安全实现均被证伪")
    return 0


if __name__ == "__main__":
    sys.exit(main())
