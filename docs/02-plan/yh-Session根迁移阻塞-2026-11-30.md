# Session 根迁移阻塞说明（S5 前）

修改时间：2026-11-30
状态：**阻塞**；当前只剩 `errors.RootState` 一个模块级可变 `let`。

## 现状

```text
compiler/errors/api.yh:63  let g_root RootState
  ├─ ErrState
  └─ support.SupportCtx
       └─ SessionCtx（其余模块上下文指针）
```

42 → 1 已完成；`lex`/`testkit`/`cache` 已清零，其余模块上下文都锚定
`support.SessionCtx`。

## 为什么不能继续机械迁移

1. `support` 约有 998 个跨模块读写点，`errors` 约有 618 个调用点。
2. `support` 依赖 `errors`；若把根放回 support，errors 无法直接取到，
   反向 import 会成环。
3. 把 `*RootState` 作为参数清零，需要同时改 support/errors 的公开函数与
   所有调用者；这是全编译器签名改造，不是单模块切片。
4. 用 C thread-local 或 extern 全局可以隐藏计数，但违反 ADR-0021/本方案
   “不做 thread-local 全局作为长期方案”的约束，不能用来伪造 0。

## 可接受的下一步

- 定义显式 `Session`/`SessionRoot` 类型，先让 `main`、`build`、`worker` 持有；
- 为 support/errors 增加 `*SessionRoot` 入口，保留访问器作为兼容期；
- 按模块逐批把调用点改为显式传入，最后删除 `g_root` 与兼容访问器；
- 通过两代固定点、128/128 语料和并发探针后再进入 S5。

在上述工程完成前，S1–S5 不能标记完成。
