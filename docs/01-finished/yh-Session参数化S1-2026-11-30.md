# Session 参数化 S1：lex / testkit / cache / support 上下文收口

修改时间：2026-11-30
状态：**完成**（S1 的 lex/testkit/cache 三片 + support 合一；errors/token 仍待迁移）

## 1. 目标

去掉 `lex` 与 `testkit` 的模块级上下文单例，把一次词法/一次 `yh test` 的状态
放到入口函数的栈上，通过参数显式传给辅助函数；公开入口签名保持不变。

## 2. lex 片

- 删除 `compiler/lex/base.yh`、`g_lex`、`ctx()`、`pub fn reset()`。
- `lex_all` 内创建 `LexCtx`（line=1、lstart=0），传给：
  `err_here`、`lex_ident/number/escape/string/char/op`、
  `interp_expand_all/expand_string/push_text/skip_char/skip_space/lex_range/find_close`。
- 调用方不再需要 `lex.reset()`；清理入口/夹具中的调用与未使用导入。

## 3. testkit 片

- `mb_run_test_command` 内创建 `TcState` 并逐字段零初始化；`tc_discover` 再按
  原语义 `tc_reset`。
- 显式传 `*TcState` 的函数：发现侧的 `tc_reset/rel_path/identity/push_decl/
  add_decl/push_case/add_case/lookup_decl/case_less/sort/print/index_file/
  bind_targets/discover`，执行侧的 `tc_gen_runner/test_key/case_paths/
  report_case/build_and_run`。
- `test_cmd.yh` 只保留 `TCase/TDecl/TcState` 类型与记录常量，不再有 `g_tc`。

## 4. cache 片

- 删除 `compiler/cache/cache_store.yh` 的 `g_bound_store` 与 `store_bind`。
- `SessionCtx` 新增 `cache_store *void` 字段；build 在 `mb_cache_init` 直接写入，
  `cache.store_task()` 从会话上下文读取。
- Store 仍由 build 的 `BuildCtx` 持有；本次只是把绑定指针归到已有的会话结构，
  不是新的隐藏全局。

## 5. support 片

- 把 `FrontCtx` 嵌入 `SupportCtx.front`，删除 `g_front`；`support.fc()` 返回
  `&g_support.front`。
- 只做单例收口，不改变前端字段语义；`session_reset` 仍按原字段复位。
- 为避免前置类型声明，`Res`/`PubAggDeferred`/`GLabel` 定义移到 `FrontCtx` 前。

## 6. 效果

| 指标 | 改前 | lex 后 | testkit 后 | cache 后 | support 后 |
| --- | ---: | ---: | ---: | ---: | ---: |
| compiler 模块级可变 `let` | 42 | 41 | 40 | 39 | **38** |
| compiler 文件 / 行 | 219 / 66,723 | 218 / 66,698 | 218 / 66,708 | 218 / 66,695 | **218 / 66,695** |
| 全局所有者 | — | lex 0 | lex/testkit 0 | +cache 0 | **+support 1** |

## 7. 验证

- `just dev`、`just arch-check`（lex/testkit 预算均降到 0）。
- `just test`：通过；包含新回归 `tests/yh-run/run/203-lex-cursor-isolation.yh`。
- `just selfhost-native`：通过；固定点 + 项目用例 128/128。

## 8. 后续

2026-11-30 的 S4 link 首片继续把全局降到 37、总行数 66,707；见
[link 记录](yh-Session参数化S4-link-2026-11-30.md)。

## 9. 下一步

- cache 已完成 S1c；`store_task` 仍从 `support.session()` 兼容访问器取指针，
  Session 收口期再改为显式参数。
- errors/token 是高频跨模块叶子状态，必须先设计 Session 或显式参数链，再按
  模块切片迁移；不要为了减少计数做“指针改名”式假参数化。
- S2–S5 的 proj/ast/table/comptime/check/parse/build/link 仍需逐阶段推进。

> 后续汇总：本轮全部 S1–S4 收口后降到 12 个模块级 `let`，见
> [S1–S4 收口记录](yh-Session参数化S1-S4收口-2026-11-30.md)。
