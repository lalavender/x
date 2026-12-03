# 显式 Session 根全量改造

修改时间：2026-11-30
状态：**S1 已完成**；`SessionRoot` 已由 main 栈持有，`g_root_ptr` 仅作兼容期当前根指针

## 1. 目标

把：

```text
errors.RootState
  ├─ ErrState
  └─ support.SupportCtx
```

改成：

```text
main / build
  └─ *SessionRoot（显式持有）
       ├─ ErrState
       └─ SupportCtx
            └─ SessionCtx（其余模块上下文）
```

最终删除 `g_root`、`root_support/root_set_support` 和所有兼容访问器。

## 2. 当前规模

- `support.*` 调用点约 3,612 处；
- `errors.*` 调用点约 616 处；
- `support` 依赖 `errors`；反向持有会成环；
- 当前 `support` 通过 `errors.root_support()` 取根。

## 3. 分阶段

### S0：冻结契约

- 冻结 `SessionRoot` 字段：`err ErrState` + `support *void`；
- 禁止再新增模块级可变状态；
- `just arch-check` 预算保持 `errors=1`、其余 0。

### S1：类型与生命周期

- 在 `errors` 内把 `RootState` 重命名为 `SessionRoot`；
- 增加 `session_init(root, ...)` / `session_reset(root)`；
- `main` 创建根（最终可由 `main` 栈持有）；
- 兼容期 `g_root` 仍指向同一个根，行为不变。

验收：`just test` + `selfhost-native` 绿，`arch-check` 仍为 1。

### S2：support 入口显式化

按 support 的主题文件分批：

1. `source/buffer/name_pool`：显式 `*SupportCtx`；
2. `target`；
3. `api` 访问器。

兼容策略：公开访问器暂时保留，内部函数先接收 `*SupportCtx`；调用点按模块迁移。

### S3：errors 入口显式化

- `fail/fail_path/err_*` 接收 `*SessionRoot`；
- 先迁叶子模块（cache/lex/token/link），再迁前端/后端；
- 每批跑 `just test`，不跨阶段混改。

### S4：删除兼容层

- 删除 `g_root`；
- 删除 `root_support/root_set_support`；
- `support` 与 `errors` 的入口必须显式持有 Session；
- `arch-check` 的 `GLOBAL_LET_BUDGET` 全部降为 0。

### S5：线程池/LSP 前置

- 以 `Session` 为单位创建 worker；
- 并发探针：两个 Session 并行编译同一项目，输出与串行一致；
- 仍保持 fork/COW 作为正式执行器，线程池只做专项验证。

## 4. 风险

- 3,000+ 调用的签名迁移不能一次完成；必须按模块批次保持可构建；
- support→errors 依赖需要先解环，不能靠反向 import；
- 大规模改动必须能被上一代种子编译；
- 不允许用 thread-local/extern 隐藏全局来伪造 0。

## 5. 当前状态

- 42 → 1 已完成；
- S1：`SessionRoot` 类型完成；main 栈持有并 `session_bind`；独立测试进程惰性分支；
  `just test`/`selfhost-native` 绿；
- 阻塞点：`support` 与 `errors` 的根参数化；
- S1 完成：main 栈持有 SessionRoot；support 改为从 `errors.current_root()` 直接读写根。
- 0.0.17 发布前修：SessionRoot 的 ErrState 分配从 `calloc` 改为内建 prelude
  `malloc` + 显式清零——Windows 测试二进制走零 CRT/最小链接，没有 libc
  `calloc`；`errors` 模块自身发射 weak `__yh_runtime_malloc`。
- S2 已启动：support 内部入口具备显式根指针；`session_reset(root)`、`set_source_path(root, path)`、
  `bind_cfg(root, ...)` 与 `cfg_at(root)` 已迁移，main/build/test fixture 已适配；
  下一步迁移 source/buffer/name_pool 的其余访问器与 api。
