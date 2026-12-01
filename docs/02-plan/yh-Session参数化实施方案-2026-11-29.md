# yh Session 参数化实施方案（P4b）

修改时间：2026-11-29
状态：**进行中（S1–S4 主体收口已完成）**；模块级可变 `let` 从 42 降到 **1**，
只剩 errors 根指针；`SessionRoot` 已由 main 栈显式持有，兼容期由 `g_root_ptr` 指向；
support 已改为通过 `errors.current_root()` 直接读写根上的 support 指针。
lex/testkit 已显式传参；link `LiState` 已移入 `BuildCtx`；其余模块把散落
上下文按所有者合并为单一结构。**尚未达到“零全局”**：除 lex/testkit/cache
外，多数模块的入口仍通过模块内单例读写，需继续显式参数化。

## 1. 目标

把编译器从“进程/worker 单例 + 模块级 `let`”演进为“每个编译任务显式持有
一个 Session，函数通过参数接收所属上下文”，为以下能力铺路：

- 线程池 / 并发模块编译；
- 常驻编译、LSP；
- 同一进程内隔离多个编译任务（测试、缓存校对、差分）。

验收判据：

1. `compiler/` 不再有模块级可变 `let`（或只剩初始化一次的只读常量）；
2. 所有语义/解析/降低状态都从 Session 或任务参数获得；
3. 两代固定点、全量语料、`just selfhost-native` 保持绿；
4. 新增 `just arch-check` 规则：模块级 `let` 预算最终降到 0。

## 2. 当前 1 个单例的所有者

| 模块 | 数量 | 结构 |
| --- | ---: | --- |
| errors | 1 | `RootState`（`ErrState` + `support *void`；support 首次初始化挂入） |

## 3. 设计

### 3.1 不建万能 `state` 模块

沿用 ADR-0021：不新建 `state`/`sema`/`hir`。每个所有者保留自己的上下文结构：

```text
Session（build 持有）
  ├─ support: SupportCtx / FrontCtx
  ├─ proj:   ProjectCtx / FileScope / TomlState
  ├─ parse:  ParseCtx / EnumPendingState
  ├─ ast:    Ast*State
  ├─ check:  CheckedCacheState / IfaceEmitState / FullShadowState
  ├─ comptime: CtModelState / CtFactSlots / ...
  ├─ lower:  CheckedLower
  └─ link:   LiState / LinkPlan
```

`build` 的 Session 只拥有指针和生命周期，不把字段复制进 build；跨模块调用通过
`session.support` / `session.proj` 等窄口访问。

### 3.2 兼容层

种子约束下不能一次性改完调用点。分两阶段：

1. **兼容期**：保留 `support.session()`/`proj.ctx()` 等全局访问器，但返回
   `Session` 中的指针；新代码只接收显式指针。
2. **收口期**：删除全局访问器与模块级 `let`，所有入口显式传 Session。

### 3.3 迁移顺序

按“叶子 → 前端 → 后端”：

| 阶段 | 范围 | 验收 |
| --- | --- | --- |
| S0 | 本方案 + 42 单例清单 + 只减不增预算 | 文档/预算 |
| S1 | support/errors/cache/token/lex/testkit 的 1–2 个上下文 | `just test` |
| S1e | **已完成（收口）**：token `TokenCtx` 迁 `SessionCtx`，1→0 | `just test` + `selfhost-native` 128/128 |
| S1a | **已完成**：lex 游标改 `lex_all` 局部并显式传参 | `just test` + `selfhost-native` 128/128 |
| S1b | **已完成**：testkit `TcState` 改入口局部并显式传参 | `just test` + `selfhost-native` 128/128 |
| S1c | **已完成**：cache Store 指针迁 `SessionCtx`，删除绑定全局 | `just test` + C4/C6 + `selfhost-native` |
| S1d | **部分**：support 的 `FrontCtx` 并入 `SupportCtx`（2→1） | `just test` + `selfhost-native` 128/128 |
| S4a | **已完成（首片）**：link `LiState` 移入 `BuildCtx`，`*LiState` 显式传参 | `just test` + link 用例 + `selfhost-native` 128/128 |
| S2 | proj/ast/table 的 14 个上下文 | 全量语料 |
| S2a | **已完成（收口）**：proj/ast/table 全部 0，上下文锚定 `SessionCtx` | `just test` + `selfhost-native` 128/128 |
| S3 | comptime/check/parse 的 13 个上下文 | `selfhost-native` |
| S3a | **已完成（收口）**：comptime/check/parse 全部 0，上下文锚定 `SessionCtx` | `just test` + `selfhost-native` 128/128 |
| S4 | build/link 的 6 个上下文 + 删除兼容访问器 | 固定点 + 并发探针 |
| S4a | **已完成（收口）**：link/build/main 全部 0（含 Windows argv 存储） | `just test` + `selfhost-native` 128/128 + Windows 语法检查 |
| S5 | 线程池/LSP 前置 | 专项门 |

每个阶段只允许“预算下降”，不允许为了通过而新增全局。

## 4. 风险与边界

- **种子兼容**：新签名必须能被上一代种子编译；必要时两阶段落地。
- **调用点规模**：`support.session()`/`proj.ctx()` 等读点数量大，迁移成本高；
  先用 `rg` 统计并按模块切片，不跨阶段混改。
- **诊断上下文**：`ErrState` 与 `support` 源槽必须同生命周期；Session 释放顺序
  要先于诊断渲染。
- **缓存键**：Session 字段不能混入缓存键；缓存键仍只来自源/接口/目标/编译器身份。
- **不做**：thread-local 全局作为长期方案、动态插件、常驻守护进程。

## 5. 当前状态

- 已完成：42 → **1** 个模块级可变 `let`（2026-11-30）；文件 219 → 217，行
  66,723 → 67,092。仅 errors 根指针 1，SessionRoot 生命周期已移到 main。
- S1：lex 游标、testkit 发现态栈上化；cache Store、token 表迁 `SessionCtx`；
  support 双单例合一。
- S2：ast/proj/table 全部迁到 `SessionCtx`；尚未全部改成函数实参。
- S3：comptime/check/parse 全部迁到 `SessionCtx`。
- S4：link/build/main 全部迁到 `SessionCtx`；`LiState` 仍显式传入 link 计划。
- 未完成：验收判据 1（零模块级可变 `let`）未达成；`g_root_ptr` 仍需显式参数链；
  S5 线程池/LSP 前置未开始。
- 下一步：逐模块把“唯一主上下文”从访问器改为入口参数；优先从 errors/token
  这类高频叶子开始设计统一 Session，不再新增单例。
