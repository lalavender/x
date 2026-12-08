# compiler —— yh 自举编译器（.yh 源码）

> 0.0.3 起本目录是**主要开发编译器**（[ADR-0006](../docs/adr/0006-yh自举产物为主要开发编译器.md)）：仓库已删除 C 版
> stage0 与 bootstrap，构建只依赖种子 `bin/yh-<平台>-<架构>`（上一版编译器二进制，
> 用 `just fetch-seed` 从 Release 下载，不入库）。
> 自举产物默认目标取编译器构建身份（qemu 下仍为进程架构），日常验证以
> `just selfhost-native` 为主门。

用 yh 语言写成的 yh 编译器。源码是 `project.toml` 项目（name = `yh`，
source = `.`；版本号以 [project.toml](project.toml) 的 `version` 与
`cmd/yh/cmd_base.yh` 的 `YH_VERSION_TEXT` 为准，两处必须与发布 tag 一致）。

**2026-11-30 S1–S4 收口后实测：20 个模块 / 217 个 `.yh` / 67,092 行 / 110 条 import 边
/ 0 个依赖环 / 0 个超过 1000 行的文件**。目录名与模块名一一对应：`compiler/<module>/`，唯一例外是
`main` 放在 `compiler/cmd/yh/`。机器可复现的事实用以下两条命令取得：

```bash
just arch-report    # 逐模块规模、依赖边、未跨模块引用的 pub、大文件清单
just arch-check     # 同上，但按预算判定（已接入 just test）
```

`types/` 是 2026-11-10 从 `support` 拆出的语言类型模型（`TY_*`、`CType`、
`SField`、`TName`，见 [ADR-0023](../docs/adr/0023-yh-types模块独立.md)）；
同日 FileScope → proj、front_stage/ABI 分类 → check（[ADR-0024](../docs/adr/0024-yh-support再收缩.md)）。
2026-11-29 起 `cache/` 与 `proj/` 从 `build/` 下迁出，目录与模块名一致。

各层来历：`support/` 与 `token/` 是 2026-11-06 GEN1 自 `gen` 拆出的基础层
（缓冲/统计与 token 词汇/游标），`ast/` 是 2026-10-12 自 parse 拆出的 AST 阶段，
`check/` 是语义中心（类型/符号规则、`sem_*` 与 `sem_eval_*` 驱动入口、受检快照），
`builtin/` 只放 prelude 函数登记表，`ir` 是目标隔离 SSA，`build/` 是构建编排
（调度、模块发射、LLVM 流水线、缓存接线），`proj/` 是项目模型/扫描/产物路径，
`link/` 是工具链调用层，`testkit/` 是语言内测试执行器，`lower/` 是
`CheckedModule → IRModule`，`cmd/yh/` 一命令一文件、只做参数映射与调用面。

**目录职责、依赖规则、阶段契约与迁移路线以
[`docs/03-design/yh-架构设计.md`](../docs/03-design/yh-架构设计.md) 为唯一真源**；
本文只保留构建/验证命令与自举子集说明。模块导出面按「只有别的模块真的用到才
`pub`」维护（2026-10-12 两轮：`pub` 声明 1048 → 585，接口 `.s.i` 63,160 →
36,633 字节）：仅模块内使用的 `fn`/`const`/类型不写 `pub`；私有类型不得出现在
本模块的 `pub` 签名、`pub` 字段或 `pub` 别名里；入口模块 `cmd/` 只保留 `main`
为 `pub`。规则见 [模块私有类型设计](../docs/03-design/yh-模块私有类型设计.md)。

**未使用函数是编译错误（UF1，2026-10-27）**：本模块声明、既没 `pub` 也没
`extern`/C ABI 的函数定义，如果整个模块的源码里除了声明名本身没有任何同名
标识符，`build`/`run`/`test` 与单文件编译都直接报
「函数未使用（本模块没有任何引用；请删除或改为 pub）」。实现是
`build/unused_function.yh` 在 pass1 之后、pass2 之前对模块全部文件做一次
token 扫描（按名字，不按解析期引用标记）：函数级 check 切片命中时正文不会
重新解析、`$f(...)` 编译期调用在普通函数体里直接折成常量、生产构建不解析
`test` 正文，三者都会让「引用标记」在增量构建里缺项，而 token 扫描只会漏报
（同名局部变量遮蔽、递归自引用算作已使用），不会把合法程序判死。`pub`（含
入口 `main` 与 `test` 生成符号）与 `@[extern]` 的 C ABI 回调目标天然跳过。

```
bin/yh-<平台>-<架构>（Release 种子）──yh build──▶ yh ──自编──▶ yh'（固定点：模块 .s/.s.i 逐字节相同）
```

## 构建与验证

```bash
just fetch-seed         # 首次：从 Release 下载本平台种子到 bin/
just                    # 用 bin/yh-<平台>-<架构> 冷编本目录项目，产出仓库根 yh
just test               # 三层回归：ANTLR 语法 + 编译器语法模式 + 运行语义
just test-modules-build # 项目级验收（独立 CI 每日/手动，按需）
just selfhost-native    # 本机主门：两代固定点 + 自解析 + 全量语料 + 模块/test 门
just code-stats         # 统计 compiler/ 下 yh 源码规模
just seed               # 滚种子（仅在 test 与 selfhost-native 全绿后执行）
```

`make` 的产物形态随宿主（Darwin → Mach-O arm64，Linux → ELF）。最终链接
由内嵌 lld/平台驱动完成；编译器自举闭包由 `just bootstrap` 准备。普通项目
可在 `project.toml` 的 `[link]` 中声明平台库文件，由 `yh build` 自动链入。
可直接用于编译 `.yh` 程序与跑语料：

```bash
python3 tests/yh-run/check.py --compiler $PWD/../yh
```

`just selfhost-native` 由 `tests/selfhost/bootstrap/native-selfhost.py` 执行本机全套
自举门（滚动自举，无 stage0；种子 = `just fetch-seed` 取得的 `bin/yh-<平台>-<架构>`）：

    bin/yh-<平台>-<架构> build compiler/  → cc2（冷编）
    cc2     build compiler/ → cc3（冷编）
    cc3     build compiler/ → cc4（冷编，固定点对比）

门：①固定点——cc3/cc4 全部模块 `.s`/`.s.i` 逐字节一致；②cc4 自解析
compiler/ 全部源文件；③cc4 语法语料（`tests/yh` 正例全过、反例全拒）；
④cc4 运行语料（`tests/yh-run` 全量 run/fail/pass，2026-10-25 实测 360 个
`.yh` 用例文件）；⑤模块语料（`tests/modules/check.py`）；⑥项目验收
（`tests/modules/build-check.py`，2026-10-24 记录 126 例），以及
`tests/selfhost/cache/llvm-function-cache.py` 的函数级缓存矩阵。滚种子前必须全绿。

## 内建测试

`errors/`、`token/`、`ir/`、`cache/`、`link/`、`proj/` 含 `.test.yh`，
覆盖诊断、词法词汇、SSA 校验/序列化、缓存键/store、链接路径与环境变量展开、
项目表。运行：

```bash
python3 tools/compiler-tests.py --compiler-path ./yh
```

测试体走与普通函数相同的 CheckedModule→SSA→LLVM 路径，但只在测试模式下登记，
生产构建的模块对象与 `.s.i` 不含 `__yh_test_` 符号。给本目录新增 `test` 块前，
入库种子必须已经支持 test 语法（滚种子之后）。

## 模块与目录

文件级清单、行数与依赖边会随代码变化，**不在本文硬编码**；用
`just arch-report` 生成，规则与预算见
[`docs/03-design/yh-模块职责-当前实现.md`](../docs/03-design/yh-模块职责-当前实现.md)。
目录与模块一一对应，`main` 是唯一例外：

| 目录 | 模块 | 一句话职责 | 关键入口 |
| --- | --- | --- | --- |
| `errors/` | errors | 诊断基座与源码片段渲染 | `err_span` / `err_path` / `ice` |
| `types/` | types | 语言类型模型（`TY_*`/`CType`） | 叶子，无依赖 |
| `ir/` | ir | 后端无关 SSA 与序列化 | `IRModule` / verifier |
| `support/` | support | 源/名字池/目标/会话等叶子内核 | `src_ctx` / `pool_ctx` / `cfg()` |
| `token/` | token | 词法/语法共享 token 与游标 | `token.ctx()` / `err_tok` |
| `table/` | table | 语义存储与值规则 | `ms()` / `ty_*` / `vk_*` |
| `cache/` | cache | ActionID/OutputID、全局 store、文件锁 | `cache_key` / `cache_store` |
| `lex/` | lex | 词法、插值切分、隐式 `;` 布局 | `lex_all` / `reset` |
| `proj/` | proj | 项目清单、模块/文件表、三层导入、产物路径 | `load_project` 使用的 `pj_*` 表 |
| `ast/` | ast | 纯语法 AST arena 与只读视图 | `AstStore` / `AstView` |
| `comptime/` | comptime | CT IR 执行器、布局图、静态数据 | `ct_ir` / `ct_layout` |
| `check/` | check | 语义中心、受检快照、接口发射、C ABI | `sem_*` / `CheckedModule` / `iface_emit` |
| `parse/` | parse | 语法分析与接口加载 | `parse_source` / `mod_parse_head` |
| `builtin/` | builtin | prelude 函数/内置类型登记 | `front_prepare` |
| `lower/` | lower | `CheckedModule → IRModule` | `lower_module_cached` |
| `backend/` | backend | LLVM IR 文本发射与内嵌桥 | `llvm_emit_module` / `llvm_bridge_emit` |
| `link/` | link | 平台链接驱动、进程与链接缓存 | `mb_link` / `cmd_process_*` |
| `build/` | build | 构建会话、调度、模块发射、LLVM 流水线、缓存接线 | `cmd_build` / `mb_schedule_modules` |
| `testkit/` | testkit | `yh test` 发现/构建/执行/报告 | `mb_run_test_command` |
| `cmd/yh/` | main | CLI 声明/解析/分派与宿主入口 | `main` / `parse_request` |

扩展路由：

- 新命令：`cmd/yh/cmd_<命令>.yh` + `yh.yh` 一行分派 + `cmd_base.yh` 的 `libs/cli` 声明；
- 新语法：`docs/yh.g4` → `parse/` + `ast/` → `check/` → `lower/` → 语料与文档；
- 新后端/ABI：`ir/` → `lower/` → `backend/` → 平台专项门；
- 新项目能力：优先 `proj/`；`build/project*.yh` 是尚未迁完的现实现；
- 新缓存：`cache/` 原语 + `build/cache_global.yh` 接线，不要出现第五套私有键。

## 已实现的语义

- **聚合按值**：struct/union/数组作参数与返回，调用点拷贝 + 指针传递，
  >16 字节返回经 x8 隐藏缓冲；嵌套结构体字面量。
- **切片**：`[]T` 规范化视图 `{u64 长度, T* 数据}`，`len`、下标、
  `[N]T.to_type([]T)` 视图构造、切片实参与遍历。
- **for-in**：数组、切片、区间 `a..b`（左闭右开）三种迭代源，
  元素/下标绑定为每轮值拷贝。
- **类型化变参**：末尾 `name ... T` 打包为 `[]T` 切片，零变参为空切片。
- **浮点**：f32/f64 经 d0-d7 传参与返回，`+ - * /` 与比较、
  `f32↔f64`、整数↔浮点 `to_type`。
- **structInit 作值**：结构体字面量可用于初始化、实参、返回、嵌套字段。
- **全局聚合初始化**：`parse_global_init.yh`，命名/位置/嵌套/字符串字面量
  （字节镜像 + 节内 `R_DATA_PTR` 重定位）。
- **字符串插值**：`"${expr:spec}"` 端到端（`lex/interp` → `parse_interp` →
  fmt 库），编译期校验 spec 与类型。
- **defer**：作用域出口执行延迟语句，同层后进先出，循环体每轮执行；
  被延迟语句不能转移控制（return/break/continue/goto/label/内层 defer），
  编译期函数与 goto 暂不支持。
  见 [ADR-0030](../docs/adr/0030-yh-defer作用域延迟执行.md)。
- **语言内测试**：`test "..." { }` 与 `--filter`/`--timeout`，由 `testkit` 执行。

## 架构与多平台

后端分三层：前端语义（`parse/parse_*.yh` + `ast/ast_*.yh` +
`check/` 的规则与 `sem_eval_*` 驱动入口）→ 受检快照/模块 IR
（`check/checked_*.yh`、`lower/module_snapshot_lower*.yh`、`ir/ssa_module_*.yh`）→ LLVM 发射
（`backend/llvm_*.yh` + 内嵌桥）。前端不持有 ISA 状态；换目标 = 目标身份 +
对应 LLVM 目标库。LL12 已删除 `em_*` 抽象机原语与旧 arm64 发射器，
系统架构与迁移路线见[架构设计](../docs/03-design/yh-架构设计.md)。
逐阶段当前流程见 `tools/yh-codeflow.py`。
缓存层次与键/manifest 见[缓存设计](../docs/03-design/yh-缓存设计.md)。

依赖方向见[架构设计 §3.1](../docs/03-design/yh-架构设计.md) 与
[模块职责 §3](../docs/03-design/yh-模块职责-当前实现.md)，并由 `just arch-check`
机器校验：`errors`/`types`/`ir`/`support` 是底座，`parse`/`ast`/`check`/
`comptime`/`lower`/`backend` 在其上，`proj`/`build` 装配下层，`main` 在最顶。
当前 20 模块 110 条边、0 个环；越界边、目录错位与预算增长都会让 `just test` 失败。

## 自编子集与已知边界

编译器自身源码遵守的自举子集：整数/字节/指针、结构体字段、堆缓冲、
全局/局部变量、普通函数、递归、`if` 与条件 `for`（无限循环写
`for 1 { }`）、赋值与位运算、`sizeof(T)`、prelude 的
open/read/write/close/malloc/free/memcpy/strlen/exit。

**已知边界**（详见 [架构设计](../docs/03-design/yh-架构设计.md) §5.5）：

- 切片越界与生命周期运行时防护不做（[ADR-0001](../docs/adr/0001-yh数组按值调用边界.md) 既定）。
- 浮点参数超过 8 个（超出 d0-d7）未实现。
- 裸 C 变参 `...` 在用户源码被显式拒绝，仅编译器内置 prelude 使用。
