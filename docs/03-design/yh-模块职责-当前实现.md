# yh 编译器模块职责（当前实现）

基线：`llvm` 分支（0.0.16 之后），**20 个模块 / 219 个文件 / 66,701 行**
（2026-11-29 实测 `just code-stats` 与 `just arch-report`）。模块身份以文件头
`module NAME` 为准；2026-11-29 起**目录名与模块名一一对应**：

```text
compiler/<module>/          # 除 main 外的 19 个模块
compiler/cmd/yh/            # module main（命令入口）
```

依赖边、环、导出面与预算的机器事实见 `just arch-report`；守卫见
`just arch-check`（已接入 `just test`）。本文是「每个模块干什么、该改哪里」的
人读清单，分层理由与历史决策见 [架构设计](yh-架构设计.md)。

## 1. 分层总览

```text
L6  main（CLI 声明/分派）       testkit（yh test runner）
L5  build（构建编排）
L4  link（链接驱动）
L3  backend（LLVM IR 发射）
L2  lower（IR 降低）  parse（语法分析）  builtin（内建登记）
L1  check（语义中心） comptime（CT 执行器） ast（语法树） proj（项目模型）
L0  errors  types  support  table  token  ir  cache  lex
```

依赖只能**向下**（箭头指向被依赖方）。`errors` 是诊断叶子，任何模块都可依赖；
`types` 与 `ir` 不 import 任何编译器模块；`support` 只依赖 `types`/`errors`。
`libs.*` 依赖是显式白名单（见守卫矩阵），不要为了省事把标准库拖进叶子模块。

## 2. 逐模块职责

### L0 基础层

| 模块 | 规模（文件/行） | 实际依赖 | 职责与关键入口 |
| --- | ---: | --- | --- |
| **errors** | 3 / 1,127 | — | 诊断基座：`DiagCtx`/`diag()`、位置级 `err_span`、源码片段渲染 `fmt_diag`/`fmt_snippet`、ICE 与颜色三态 |
| **types** | 1 / 83 | — | 语言类型模型：`TY_*`、`CType`、`SField`、`TName`。只有数据形状与种类编码，存储与规则在 `table`/`check` |
| **ir** | 13 / 5,472 | — | 后端无关 SSA IR：`IRModule`/`IRFunction`/`IRInst`、构建器、verifier、模块序列化与函数级缓存编码 |
| **table** | 3 / 1,595 | types, support, errors | 编译期语义存储：`ModelStore`/`CSym`、类型/符号/签名表、值规则（`vk_*`）、字符串标签/枚举成员、静态数据目录 |
| **support** | 6 / 1,346 | types, errors | 叶子内核（平台无关）：源缓冲 `src_ctx`、名字池 `pool_ctx`、诊断转发、`append_*`/`alloc`、会话开关 `session()`、目标身份 `TargetInfo`/`cfg()`；跨层共享态 `ModuleSym`/`FrontCtx`/`Res` |
| **token** | 3 / 424 | support, errors | 词法/语法共享词汇：`TK_*`/`TOK_*`/`ATTR_*`、`Tok`、`PDecl`、token 数组与游标 `ctx()`、`err_tok` |
| **cache** | 7 / 1,069 | support, token, hash, list | 内容寻址缓存原语：ActionID/OutputID、缓存键 schema、全局 store（C4）、跨平台文件锁（C6）。不依赖 check/lower，避免共享键原语成环 |
| **lex** | 5 / 1,063 | support, token, errors | 词法器：保留字/数字/转义/注释、字符串插值切分、布局判定（隐式 `;`） |

### L1 语义与前端数据

| 模块 | 规模（文件/行） | 实际依赖 | 职责与关键入口 |
| --- | ---: | --- | --- |
| **proj** | 15 / 3,938 | support, token, errors, list | 项目模型：`project.toml` 解析（`toml.yh`）、项目/模块/文件/导入表、三层导入绑定、`[link]`/目录枚举、产物路径与 `FileScope`。前端与构建层共用的数据层 |
| **ast** | 6 / 1,762 | types, table, support, token, errors, proj, comptime | 语法树 arena + 只读视图：声明索引、语句/表达式节点、函数上下文、绑定。**纯语法，不 import check** |
| **comptime** | 22 / 6,292 | table, support, token, errors | 编译期执行器：CT IR 模型与求值、布局图、静态数据、函数注册表、枚举/浮点、CT 诊断；语义事实经零拷贝镜像 `ct_facts` 读取，不 import check |
| **check** | 30 / 10,333 | types, table, support, token, errors, proj, ast, comptime, cache, ir | **语义中心**：类型/符号规则、声明/语句/表达式语义、`sem_*` 与 `sem_eval_*` 驱动入口、影子门、C ABI 分类、受检快照 `CheckedModule`、CT 镜像绑定 `ct_facts_sync`、接口发射 `iface_emit` |

### L2/L3 前端装配与降低

| 模块 | 规模（文件/行） | 实际依赖 | 职责与关键入口 |
| --- | ---: | --- | --- |
| **parse** | 18 / 7,849 | types, table, support, token, errors, proj, ast, comptime, check, ir, lex | 语法分析：声明/语句/表达式/类型、comptime 语法、全局初始化、导入；接口 `.s.i`/`.s.ct` 的加载与发射。表达式语义已外置到 check，`parse→check` 受 `front-coupling` 预算约束 |
| **builtin** | 3 / 208 | types, table, support, check | 语言内建：内建函数/类型登记、prelude 外部接口（含平台 syscall 绑定） |
| **lower** | 19 / 5,958 | types, table, support, token, errors, proj, ast, check, cache, ir | `CheckedModule` → `IRModule`：表达式/调用/控制流/for-in/全局与静态数据降低；只吃快照，不 import parse/build |

### L4-L6 后端、链接、构建与入口

| 模块 | 规模（文件/行） | 实际依赖 | 职责与关键入口 |
| --- | ---: | --- | --- |
| **backend** | 13 / 4,131 | ir, support, errors | 唯一 LLVM 后端：`llvm_emit_module(IRModule, target, out)` 发 LLVM IR 文本；`llvm_bridge_emit` 调内嵌静态桥产出目标文件；平台 ABI/运行时变体按文件名选择 |
| **link** | 12 / 4,868 | backend, proj, support, errors, hash, os | 链接驱动：Darwin（内嵌 lld/系统 `ld`）、Windows（`lld-link`）、进程调用与输出捕获、链接键与链接缓存。位于 build 之下，不得 import build |
| **build** | 16 / 6,073 | 全部下层 + cache/hash/list/os | 构建编排：会话初始化、前端项目装载/索引（`project_index`/`project_load`）、模块图与调度（fork worker）、模块发射、LLVM 流水线、产物发布、函数级 IR 缓存、全局缓存管理（`yh cache`） |
| **testkit** | 5 / 1,669 | ast, build, link, parse, proj, support, time, token, errors | `yh test` 的发现/构建/逐例执行/报告；逐例超时用 `time.monotonic_ns` |
| **main** | 19 / 1,441 | build, check, lex, link, parse, proj, support, testkit, errors, cli, os | CLI 声明/解析（唯一允许 `libs/cli` 的模块）、中文帮助、`YH_VERSION_TEXT`、请求分派；一命令一文件，入口只做映射 |

## 3. 依赖规则（机器可校验）

`tools/arch-audit.py` 的 `ALLOWED` 是唯一矩阵，`just arch-check` 会拒绝：

1. **依赖环**（含自环）；
2. **越界边**（矩阵外的 import）；
3. **未知导入**（既不是编译器模块，也不在标准库白名单）；
4. **模块目录错位**（除 `main` 外，文件必须在 `compiler/<module>/`）；
5. **模块集合漂移**（新增/删除模块未同步矩阵与文档）；
6. **导出债/全局态/大文件预算增长**（见 §6）。

三条不可违反的方向：

- `support` 必须是叶子：它不能 import table/proj/parse/check/ast/comptime/lower/build；
- `comptime` 不得依赖 `check`/`ast`/`parse`：CT 执行器只读槽绑定，语义在 check；
- `lower` 不得依赖 `parse`/`build`：只消费 check 的受检快照。

允许的 `libs.*` 边只有：`build→hash/list/os`、`cache→hash/list`、`proj→list`、
`link→hash/os`、`testkit→time`、`main→cli/os`。新增一条要在矩阵与设计文档中说明。

## 4. 去哪里改（Agent 路由表）

| 需求 | 先改 | 同步 |
| --- | --- | --- |
| 新语言语法 | `docs/yh.g4`、`parse/`、`ast/` | `tests/yh/` 正反例、`docs/03-design/yh-编码规范.md` |
| 类型/可见性/初始化规则 | `check/`（规则）、`table/`（存储） | `tests/yh-run/` fail 用例、诊断文案 |
| `CheckedModule`/切片/缓存键 | `check/checked_*.yh`、`cache/` | `lower/`、`build/function_ir_cache.yh`、契约版本 |
| 新 IR 指令/SSA 校验 | `ir/` | `lower/`、`backend/`、`ir/*.test.yh` |
| 新 LLVM 特性/ABI | `backend/` | `tests/selfhost/` 平台门、ABI 设计文档 |
| 新链接器/平台 | `link/` | `proj/project_link.yh`/`project_dir.*`、平台专项门 |
| 项目清单/模块发现 | `proj/`（目标态）、`build/project_index.yh`（现实现） | `docs/03-design/yh-模块与项目管理设计.md` |
| 新 CLI 命令 | `cmd/yh/cmd_<name>.yh`、`yh.yh` 一行分派 | `cmd_base.yh` 的 `libs/cli` 声明、`--help` |
| 新缓存 | `cache/` 原语、`build/cache_global.yh` 接线 | `docs/03-design/yh-缓存设计.md`、C4/C6 专项 |
| 新标准库模块 | `libs/<name>/` | 这里的 `libs` 白名单、`just test-libs` |

规则：**一个主题一个文件**；文件超过 1000 行先拆再改（见 §6 预算）；不要为
“看起来整齐”跨模块搬文件，跨模块搬动必须过 `just arch-check` 与固定点。

## 5. 规模速查（2026-11-29）

| 模块 | 文件 | 行 | 模块 | 文件 | 行 |
| --- | ---: | ---: | --- | ---: | ---: |
| check | 30 | 10,333 | link | 12 | 4,868 |
| parse | 18 | 7,849 | backend | 13 | 4,131 |
| build | 16 | 6,073 | proj | 15 | 3,938 |
| comptime | 22 | 6,292 | ast | 6 | 1,762 |
| lower | 19 | 5,958 | testkit | 5 | 1,669 |
| ir | 13 | 5,472 | table | 3 | 1,595 |
| main | 19 | 1,441 | support | 6 | 1,346 |
| errors | 3 | 1,127 | cache | 7 | 1,069 |
| lex | 5 | 1,063 | token | 3 | 424 |
| builtin | 3 | 208 | types | 1 | 83 |
| **合计** | **219** | **66,701** | | | |

## 6. 结构债与预算（只减不增）

| 债 | 当前基线 | 守卫 |
| --- | ---: | --- |
| 超过 1000 行的文件 | 0（P1 已拆完；最大 `link/darwin_link.yh` 1000） | `LARGE_FILE_LINES`，新文件 >1000 即失败 |
| 未跨模块引用的 `pub` | 35 / 1,200（comptime 10、check 8、support 6、proj 6，其余为 public 访问器返回/字段类型） | `PUB_UNUSED_BUDGET`，逐模块只减不增 |
| 模块级可变 `let` | 42（ast 6、comptime 6、proj 5、check 4、build 3、link 3、parse 3、table 3、main 2、support 2） | `GLOBAL_LET_BUDGET`，逐模块只减不增；上下文化留 P4 |
| `build` 仍持有项目装载编排 | `build/project_index.yh`、`project_load.yh`（需 lex/parse/link，不能直接迁 `proj`） | 目标是把扫描/索引结果进一步收窄为 proj 输入；不新增项目逻辑 |
| `testkit → build` 内部符号 | 8 处 / 7 个符号（`mb_*`/`pj_*`/项目装载） | `mb_build_modules` 合并 mkdir+调度；项目装载已收成 `mb_test_open_current/at` 两个门面 |
| 两套 TOML | `proj/toml.yh` 与 `libs/toml` | ADR-0029 决定保留编译器专用实现；`libs/toml` 服务用户代码 |
| 平台变体复制 | `project_dir.*`、`llvm_bind.*`、`*_runtime.*` 各多份 | 目标 `TargetDesc` 描述符表 |

预算常量在 `tools/arch-audit.py` 顶部；每次真正缩小后同步下调，不要留“宽松余量”。
新增文件、模块、pub、全局 `let` 都应先问：能不能放进现有主题文件/模块里？

**导出面统计口径**：`arch-audit` 只扫描 `compiler/` 内部的跨模块引用；
`tests/modules/` 里复制编译器模块的 fixture 也可能消费某个 `pub`。删除被标记的
声明前，先 `rg '<名字>' tests/` 确认没有测试消费者。
