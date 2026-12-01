# Session 参数化 S1–S4 主体收口：42 → 1 个模块级 `let`

修改时间：2026-11-30
状态：**主体完成**（未达到最终 0 全局；S5 未开始）

## 1. 总结果

| 指标 | 起点 | 结果 |
| --- | ---: | ---: |
| compiler 模块级可变 `let` | 42 | **1** |
| 每模块最大上下文数 | 6 | **1** |
| compiler 文件 / 行 | 219 / 66,723 | **221 / 66,914** |
| 依赖环 / 超 1000 行文件 | 0 / 0 | **0 / 0** |

最终 1 个单例：

```text
errors.RootState（ErrState + support 指针）
```

其余模块上下文全部锚定到 `support.SessionCtx`；support 自身也经该根槽惰性挂载；
lex/testkit 已显式传参。

## 2. S1：叶子状态

- **lex**：删除 `g_lex`/`reset`；`lex_all` 内栈上 `LexCtx`，显式传扫描器。
- **testkit**：`TcState` 改 `mb_run_test_command` 局部，显式传发现/执行函数。
- **cache**：删除 `g_bound_store`/`store_bind`；Store 指针迁
  `support.SessionCtx.cache_store`。
- **support**：`FrontCtx` 并入 `SupportCtx`，2→1；最终 support 状态也挂到
  errors 根槽，support 模块级 `let` 清零。
- **token**：`TokenCtx` 迁 `SessionCtx.token_ctx`，1→0。

## 3. S2：项目 / AST / 表

- **proj 5→0**：
  - `TomlState` 惰性挂到 `ProjectCtx.toml`；
  - `FileScope` 惰性挂到 `ProjectCtx.fscope`；
  - topo 路径栈 `pathstk/pathstk_n` 迁 `ProjectCtx`。
- **ast 6→0**：新建 `AstArenas`，收拢 `AstStore` + 五个 arena 状态。
- **table 3→0**：`TablesState`/`StaticDataState` 惰性挂到 `ModelStore`。

## 4. S3：comptime / check / parse

- **comptime 6→0**：新增 `ct_zz_state.yh` 的 `CtState`，收拢 model/facts/
  pubagg/agg/frame/pos。
- **check 4→0**：新增 `zz_check_state.yh` 的 `CheckState`，收拢
  checked/iface/full/full_local。
- **parse 3→0**：新增 `zz_parse_state.yh` 的 `ParseState`，收拢
  ctx/enum_pending/bind_idx。

## 5. S4：build / link / main

- **link 3→0**：
  - `LiState` 移入 build；`mb_link` 与 link 计划显式接收 `*LiState`；
  - `lk_argv0` 与 `DarwinLinkConfig` 合并为 `LinkState`。
- **build 3→0**：
  - `PJ_SCAN_ERROR_LIMIT` 改为 `const`；
  - worker 父 pid 迁 `BuildCtx.worker_parent`。
- **main 2→0**：Windows argv 行缓冲与指针表合并为 `ArgvUtf8Storage`。

## 6. 语义保持

- 所有合并都是“同一生命周期、同一所有者”的收口；不改变字段初值、清零点、
  分配失败诊断和访问顺序。
- 需要惰性分配的状态（toml/fscope/tables/static_data）统一走 `support.alloc`，
  内存不足立即终止，不在调用方解引用空指针。
- link `LiState` 是行为变化最大的一片：`--link` 选择、manifest、库顺序、
  运行时环境变量全部由 `BuildCtx` 持有并显式传递。

## 7. 验证

- `just dev`：通过。
- `just arch-check`：PASS（逐模块 `GLOBAL_LET_BUDGET` 降到 1/0）。
- `just test`：通过（394/396，2 跳过；fail/pass 全通过）。
- `just selfhost-native`：通过；两代固定点 + **128/128** 项目用例。
- `just docs-check` / `docs-archive` / `version-check`：PASS。

## 8. 未完成

- 只剩 errors 根槽；除 lex/testkit/cache/token/link `LiState` 外，
  其余模块仍经 `SessionCtx` 访问器读取。
- errors 根槽仍需最终显式参数化。
- S5 线程池/LSP 前置未开始。
- 最终验收判据 1（模块级可变 `let` = 0）尚未达成。
