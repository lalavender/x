# yh 当前架构模型 · 证据索引

- 快照：2026-11-23，`llvm` 分支 HEAD `57ac470`，工作区干净，版本 `0.0.16`。
- 产出技能：`system-modeler`（场景）+ `c4model` / `graphviz`（图源格式）。
- sourceRefs 均为仓库相对路径，行号以快照时刻为准；可直接解析。
- 置信度：high = 代码/配置直接证据；medium = 多处间接证据一致；low = 推断；unknown = 待验证。

## 1. L1/L2 节点（system-model.dsl）

| ID | 节点 | 类型 | 置信度 | sourceRefs |
| --- | --- | --- | --- | --- |
| actor.developer | yh 开发者 | actor | high | AGENTS.md:11-40；justfile:1-25 |
| sys.github | GitHub Releases / Actions | external-system | high | .github/workflows/ci.yml:10；release.yml:1-17；stdlib.yml |
| sys.host-sdk | 宿主平台 SDK | external-system | high | justfile:214-222（SDKROOT 回退与优先级）；compiler/project.toml 的 [link-*] 清单 |
| sys.host-cc | 宿主 C/C++ 工具链 | external-system | high | tools/llvm-host.py:45-48（gcc shim）；tools/llvm-darwin-host.py:26-28（bridge.c / lld_bridge.cpp） |
| sys.antlr | ANTLR 参考语法 | external-system | high | justfile:209-212,424-427；.github/workflows/ci.yml（YH_ANTLR 口径） |
| sys.user-project | 用户 yh 项目 | external-system | high | README.md:58-96；docs/03-design/yh-模块与项目管理设计.md |
| sys.yh | yh 编译器工具链（系统边界） | system | high | docs/03-design/yh-架构设计.md §1.1（复合体边界表） |
| container.compiler | yh 编译器单二进制 | container | high | compiler/project.toml:1-6；compiler/cmd/yh/yh.yh |
| container.stdlib | 标准库 yh_libs | container | high | libs/project.toml:1-35；compiler/project.toml 的 `[dependencies] libs` |
| container.seed | 上一代种子 | container | high | justfile:291-296,353；bin/yh-darwin-arm64（实物 + .sha256） |
| container.closure | LLVM/lld 静态闭包 | container | high | compiler/llvm/bridge.h；compiler/project.toml [link-darwin-*] / [link-linux-*] / [link-windows-*]；justfile:299-317 |
| container.orchestrator | justfile + tools 编排 | container | high | justfile:264-540（唯一真源声明）；.github/workflows/*.yml |
| container.tests | 测试套件 | container | high | justfile:426-511；tests/（yh/yh-run/modules/selfhost/perf/windows/…） |
| container.cache-store | 构建缓存 | container(database) | high | compiler/cache/api.yh；AGENTS.md「缓存」节（YH_CACHE v1 布局） |

## 2. L1/L2 关键边

| 边 | 类型/协议 | 置信度 | sourceRefs |
| --- | --- | --- | --- |
| developer → compiler | CLI 调用 | high | README.md:75-96；compiler/cmd/yh/yh.yh（分派） |
| developer → orchestrator | just 调用 | high | justfile:264（default: dev）；AGENTS.md |
| compiler → user-project | 读源码/清单，写 .build | high | docs/03-design/yh-编译流程-当前实现.md；compiler/build/project_index.yh、project_load.yh；compiler/proj/{project_link,project_resolve,toml,project_dir.*}.yh |
| compiler → stdlib | 三层来源解析 import | high | docs/03-design/yh-模块与项目管理设计.md；compiler/build/api.yh:17 |
| compiler → closure | 进程内 C ABI 调桥 | high | compiler/llvm/bridge.h；compiler/backend/api.yh:3-5 |
| compiler → host-sdk | 平台链接回退 | high | justfile:214-222 |
| compiler → cache-store | 文件读写 | high | compiler/cache/；docs/03-design/yh-缓存设计.md |
| orchestrator → seed | HTTPS 取种 | high | justfile:291-296；tools/fetch-release-seed.py |
| seed → compiler | 种子冷编 compiler/ | high | justfile:277-286；tools/seed-build.py |
| orchestrator → closure | 平台准备器 | high | justfile:299-317 |
| orchestrator → host-cc | 编译桥源码 | high | tools/llvm-host.py:38-48；tools/llvm-darwin-host.py:26-28 |
| orchestrator → tests → compiler | 子进程驱动 | high | justfile:426-511；tests/ |
| orchestrator → tests → stdlib | 标准库专项门 | high | justfile:458-505（test-libs / test-stdlib-*） |
| tests → antlr | 本机参考语法层 | high | justfile:427；CI 关闭（YH_ANTLR=0） |
| orchestrator → github | 取种/发布 | high | tools/fetch-release-seed.py；tools/publish-release.py |
| github → orchestrator | Actions 调门禁 | high | ci.yml:84,112,144,186；release.yml:171-345；stdlib.yml |

## 3. compiler/ 模块节点与 import 边（compiler-modules.dot）

20 个模块（2026-11-29 `just arch-report`：219 文件 / 66,701 行 / 110 条边；docs/03-design/yh-模块职责-当前实现.md:3-7）。
声明均在各目录 `api.yh:1`（`cmd/yh` 声明 `module main`）。下表为 **api.yh 头部 import
+ 实现文件补充 import** 的实测并集（2026-11-23 逐文件核实）。

| 模块 | 声明证据 | import 实测 | 证据（行号为 api.yh / 实现文件） |
| --- | --- | --- | --- |
| errors | errors/api.yh:1 | ∅（最底层） | 全文无 import |
| types | types/api.yh:1 | ∅（语言类型模型叶子） | 全文无 import |
| ir | ir/api.yh:1 | ∅（SSA IR 模型） | 全文无 import |
| support | support/api.yh:1 | errors | support/api.yh:3 |
| token | token/api.yh:1 | errors, support | token/api.yh:3-4 |
| table | table/api.yh:1 | types, support, errors | table/api.yh:3-5 |
| lex | lex/api.yh:1 | errors, support, token | lex/api.yh:3-5 |
| cache | compiler/cache/api.yh:1 | token, hash, support, libs.list | cache/api.yh:3-6 |
| proj | compiler/proj/api.yh:1 | errors, support, token, libs.list | proj/api.yh:3-6 |
| comptime | comptime/api.yh:1 | errors, support, table, token | comptime/api.yh:3-6 |
| ast | ast/api.yh:1 | token, errors, types, support, table, proj, comptime | ast/api.yh:3-9 |
| check | check/api.yh:1 | errors, types, support, table, token, ast, ir, proj, cache, comptime | check/api.yh:3-12 |
| builtin | builtin/api.yh:1 | check, types, support, table | builtin/api.yh:3-6 |
| parse | parse/api.yh:1 | errors, support, table, token, check, lex, ast, ir, proj | parse/api.yh:3-11 |
| lower | lower/api.yh:1 | ir, check；实现层另 + errors, types, support, table, token, ast, proj, cache | lower/api.yh:3-4；lower/module_snapshot_lower.yh |
| backend | backend/api.yh:1 | errors, support, ir | backend/api.yh:3-5 |
| link | link/api.yh:1 | errors, support, backend, proj, hash | link/api.yh:3-7 |
| build | build/api.yh:1 | cache, errors, support, table, proj, link, hash, ir, token, lex, parse, ast, check, builtin, libs.list；实现层另 + comptime, lower, backend, libs.os | build/api.yh:3-17；build/llvm_emit.yh:6；build/llvm_pipeline.yh:6-7；build/cache_admin.yh:6 |
| testkit | testkit/api.yh:1 | token, ast, errors, support, build, parse, proj, link；实现层另 + time | testkit/api.yh:3-10；testkit/test_run.yh:10 |
| main | cmd/yh/api.yh:1 | libs.cli, support；实现层另 + build, check, errors, lex, parse, proj, link, testkit, libs.os | cmd/yh/api.yh:3-5；common.yh:2-8；cmd_single.yh:2-8；cmd_test.yh:2-3 |

非 import 边：

| 边 | 类型 | 置信度 | sourceRefs |
| --- | --- | --- | --- |
| backend → llvm 桥 | extern C ABI（进程内静态链接） | high | compiler/llvm/bridge.h；docs/03-design/yh-模块职责-当前实现.md §4 |
| cache/proj/link/build/testkit/main → yh_libs | 跨包 import（三层搜索命中直接依赖 libs） | high | §3.1 各 import 行 |
| main → build/testkit | 命令分派（进程内调用） | high | compiler/cmd/yh/yh.yh；cmd_build.yh；cmd_test.yh |
| build → fork worker | 进程 spawning（≤4，COW） | high | docs/03-design/yh-架构设计.md §1.2；build/build_scheduler.yh:11-56 |

分层基准（L0–L6）：docs/03-design/yh-模块职责-当前实现.md:12-25。三条硬约束（support 为
叶子候选、comptime 不依赖 check、lower 不回依赖 parse）目前**仅靠评审**——`tools/arch-check.py`
已于 2026-11-09 删除，且模块职责文档 §3 的允许边表已滞后于代码（见 §7 冲突 1）。

## 4. libs/ 模块节点与 import 边（stdlib-modules.dot）

17 个模块目录；`libs/project.toml:18-32` 的 `[lib]` 注册 14 项
（os/io/net/math/sys/time/cli/libc/toml/num/json/fmt/hash/list）。
下表只计**生产源码** import，`*.test.yh` 的测试专用 import（cli→string、toml→io）不计入。

| 模块 | 依赖 | 代表证据 |
| --- | --- | --- |
| sys / memory / num / math / libc / hash / testing | ∅（叶子） | 各 api.yh 无 import |
| string | memory | libs/string/api.yh:3 |
| list | memory | libs/list/api.yh:3 |
| os | sys | libs/os/api.yh:3 |
| time | sys | libs/time/time.linux.yh:3；time.windows.yh:3（Darwin 实现无模块 import） |
| io | os | libs/io/api.yh:3 |
| net | os, string, sys | libs/net/api.yh:3-4；net/tcp.darwin.yh:3-4 |
| fmt | string, os, io | libs/fmt/api.yh:3-4；fmt/output.yh:3-5 |
| cli | os, io | libs/cli/api.yh:3-4；cli/help.yh:10-11 |
| json | num, string, memory, os | libs/json/api.yh:3-4；json/serialize.yh:3；json/stream.darwin.yh:3-4 |
| toml | os | libs/toml/file.{darwin,linux,windows}.yh:3 |

平台差异经 `*.darwin.yh` / `*.linux.yh` / `*.windows.yh` 后缀在构建期选择。
string / memory / testing 未列入 `[lib]`（待验证其对外可导入性，见 §7 冲突 4）。

## 5. 构建运行链路（compile-pipeline.dot）

| 阶段 | 证据 | 置信度 |
| --- | --- | --- |
| argv → main：libs/cli 声明解析、请求分派 | compiler/cmd/yh/{yh,cmd_base}.yh；libs/cli | high |
| 项目发现 → 模块索引 → 三层解析 → 拓扑 → 调度 | compiler/build/{project_index,project_load}.yh；compiler/proj/{project,project_resolve,project_link,toml,project_dir.*}.yh | high |
| fork worker（≤4，COW 只读快照）；无 fork 宿主走 `--emit-module` 子进程 | docs/03-design/yh-架构设计.md §1.2；compiler/build/build_scheduler.yh:11-56 | high |
| parse pass1 / pass2a / pass2b 分遍 | compiler/parse/api.yh:102,465,522,548,667 | high |
| check 语义表/布局/常量 → CheckedModule 快照 | compiler/check/api.yh；docs/03-design/yh-模块职责-当前实现.md §2 | high |
| lower → IRModule → backend LLVM IR 文本 → 内嵌桥 .o | compiler/lower；compiler/backend/llvm_module.yh；compiler/llvm/bridge.c | high |
| 原子 rename 发布 .s / .s.i；父进程 manifest → link（内嵌 lld）→ 可执行 | compiler/build/module_emit.yh；compiler/link/{darwin,windows}_link.yh | high |
| 缓存旁路：模块缓存 / 函数级 IR 缓存 / 链接缓存 / 全局 C4 | compiler/build/{module_cache,function_ir_cache}.yh；compiler/link/link_plan.yh + compiler/link/link_cache.yh；compiler/cache/ | high |
| yh test：发现 → 复用构建 → 逐例执行（fd 3 记录协议 + 超时） | compiler/testkit/test_run.yh；libs/testing | high |

更细的阶段顺序与缓存键见 docs/03-design/yh-编译流程-当前实现.md（基线 0.0.12，
部分入口已变，作 medium 证据使用）。

## 6. 假设与低置信度项

| 项 | 置信度 | 说明 |
| --- | --- | --- |
| 「开发者」是唯一人类 actor | medium | 仓库证据只有开发者工作流；无其他角色证据 |
| 用户项目作为 external system 建模 | medium | 它是编译器的输入/输出对象而非独立系统；C4 中按外部依赖处理 |
| x86_64-apple-darwin 目标 | unknown | README 记录 triple 被接受但未验证、CI 不覆盖；未画入确认路径 |
| 宿主 C/C++ 工具链是必需外部依赖 | medium | 仅构建机准备闭包/桥时使用；预置闭包的环境可不需要直接调用 |

## 7. 证据冲突与待验证项（不是评审发现，不做 remediation）

1. **模块职责文档 §3 允许边表滞后于代码**。代码实测新增：support→errors、backend→errors、
   table→types/support/errors、ast→types/table/errors、check→types/table/errors、
   builtin→table/types、parse→table/types/errors、lower→table/types/errors。
   docs/03-design/yh-模块职责-当前实现.md:75-99 的允许边表多数未列这些边；同文 §1/§2 又写
   「support 只依赖 types/errors」，而 support 的实际 import 只有 errors（`types.` 仅出现在注释）。
   验证：下轮文档刷新时以代码为准统一 §1/§2/§3。
2. **模块与规模数字多处漂移**。2026-11-29 已更新为 20 模块/110 边；后续以 `just arch-report` 为准，
   :153 写 19 模块/63,396 行；当前为 20 模块 / 219 文件 / 66,701 行（2026-11-29 arch-report）。
3. **README 版本滞后**。README.md:9 写「当前版本 0.0.12」；compiler/project.toml 与
   compiler/cmd/yh/api.yh 均为 0.0.16。
4. **string/memory/testing 未注册 [lib]**。三模块存在且被项目内 import（net→string、
   json→memory 等），但 libs/project.toml:18-32 未列登记。项目内解析与对外暴露是两回事；
   验证：用户项目或编译器能否 `import string`（三层搜索的依赖层是否要求 [lib] 注册）。
5. **AGENTS.md 的 cmdline 模块已过时**。AGENTS.md:62 仍写 CLI 声明在 `compiler/cmdline/`
   （`module cmdline`）；该目录已不存在，声明并入 `main`（cmd/yh/api.yh:3 import libs.cli）。
6. **分层规则无机器门禁**。`tools/arch-check.py` 已于 2026-11-09 删除；L0–L6 与硬约束
   仅靠评审，本模型的模块边是快照实测，不构成持续校验。
7. **已解决**：release.yml 版本号提取已改读 `compiler/cmd/yh/api.yh`（release.yml:87-88），
   与 YH_VERSION_TEXT 唯一来源一致。上一版证据中的该冲突不再成立。
