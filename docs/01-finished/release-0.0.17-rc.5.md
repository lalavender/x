# 0.0.17-rc.5 — 架构降熵、Session 参数化、测试提速

rc 候选（prerelease）。种子链：0.0.16 → 0.0.17-rc.5（由 0.0.16 正式版种子
构建；rc.1～rc.4 均未发布，无可取资产）。

本 rc 的内容与 rc.1～rc.4 相同，另修掉 rc.4 暴露的 Windows 用例分支：
`posixsource` 的 run 用例在 Windows 期望退出 7，但 `.posix` 被正确排除、
`probe` 模块不存在。Windows 跳过该 run 用例，新增
`r3-posix-source-excluded`（fail，断言「模块不存在」）；Linux/Darwin 仍跑
run 7。rc.1～rc.4 的 `FindFirstFileA`、`.posix` 种子兼容与 `calloc` 修复保留。

本 rc 的内容与 rc.1～rc.3 相同，另修掉 rc.3 暴露的 Windows 测试链接失败：
SessionRoot S1 在 `errors` 里用 `calloc` 分配根/诊断状态，而 Windows 测试二进制
走零 CRT/最小链接，没有 libc `calloc`。改为内建 prelude `malloc` + 显式清零，
`errors` 模块自身发射 weak `__yh_runtime_malloc`，零 CRT 也可解析。rc.1 的
`FindFirstFileA` extern 修复与 rc.3 的 `.posix` 种子兼容修复保留。

本 rc 的内容与 rc.2 相同，另修掉 rc.2 暴露的 Windows 引导失败：
0.0.16 种子不认识 `.posix` 源标签，在 Windows 上把 `argv.posix.yh` 也编入，
与 `argv.windows.yh` 的 `argv_utf8_rebuild_impl` 顶层符号重定义。编译器自身的
`argv`/`console` 恢复为 `.linux`/`.darwin` 双文件（`.posix` 标签特性保留，供
新种子发布后的项目使用）。

本版在 0.0.16 基础上完成架构降熵 P0–P5、Session 参数化 S1–S4 与 SessionRoot S1，
并把 `yh test` 从“每个测试二进制重链完整 LLVM 闭包”收敛为“按输出缓存链接 +
最小测试链接”。无新增用户语言特性；可见变化见「从 0.0.16 升级的可见变化」。

## 主要内容

### 1. 编译诊断收尾（0.0.16 后）

- 多行跨度：跨度越过首行行尾时逐行补 `~~~`/`^`；实参个数不符改为整段调用跨度。
- 索引阶段多错误上报：单文件失败后继续扫其它 source 条目（上限 8 条）。
- 修两例右括号 caret（C ABI 回调实参、编译期实参数量）；`tail_paren` 2 → 0。

### 2. 架构降熵 P0–P5

- **P0 守卫与目录归一**：新增 `tools/arch-audit.py` 与 `just arch-report`/
  `just arch-check`（接入 `just test`）；`build/proj` → `proj`、
  `build/cache` → `cache`，20 个模块目录与模块名一一对应。
- **P1 超大文件拆分**：15 个 >1000 行文件按函数边界拆成同模块主题文件，
  `LARGE_FILE_LINES` 清空；随后 `libs/cli` 两文件也拆分（help 1,569 → 302 等）。
- **P2a 导出面收缩**：`pub` 1,370 → 1,188，未跨模块引用 256 → 34；删除死函数与
  仅模块内 `pub`。
- **P3a 项目模型迁 proj**：`build/project.yh`、`project_dir.*`、`project_resolve`、
  `project_link`、`toml` 迁入 `proj`（build 23 → 16 文件）；TOML 保留编译器专用
  实现（ADR-0029）。
- **P4 全局状态收口**：模块级可变 `let` 219 → 42（errors/proj/testkit/link/ast/
  comptime/table/check/parse 各上下文单例化）。
- **P5a/P5b 标准库**：新增 `tools/libs-audit.py` 与 `just libs-audit`/`libs-check`；
  `libs/cli` 拆分；新增 `libs/encoding` 去重 utf8/hex（json/toml 编码改薄包装）。
  libs 18 模块 / 142 文件 / 无 >1000 行文件。

### 3. Session 参数化 S1–S4 与 SessionRoot S1

- 模块级可变 `let` 42 → **1**：lex/testkit 上下文改入口局部显式传参；
  cache/token/proj/ast/table/comptime/check/parse/link/build 单例改挂
  `support.SessionCtx` 或 `BuildCtx`；只剩 `errors` 根槽。
- `errors` 新增 `SessionRoot`/`session_bind`/`current_root`，`main` 在入口绑定；
  兼容期保留 `g_root_ptr` 与访问器，独立测试进程可惰性建根。
- `link` 的 `LiState` 移入 `BuildCtx`，链接计划与辅助函数显式接收 `*LiState`。

### 4. 平台与测试门面（P3b）

- Linux arm64/x64 的 `project_dir` 合并为 `project_dir.linux.yh`（按宿主 arch 选
  syscall 编号与目录 flag）；删除 3 个空的 `backend/llvm_bind.*.yh` 占位。
- testkit 新增 `mb_test_build_modules`/`mb_test_init`/`mb_test_index_file`/
  `mb_test_restore_file` 门面；直接 build 调用面继续收窄。
- 标准库公开面按消费者审计 767 → 765 `pub`，仅私有化两个 cli 测试钩子。

### 5. POSIX 平台源

- `project.toml` 的源文件标签新增 `.posix`（Linux/Darwin 选入，Windows 不选）。
- 编译器自身的 `argv`/`console` 暂用 `.linux`/`.darwin` 双文件：0.0.16 种子不
  识别 `.posix`，引导期会把 `.posix.yh` 当普通文件编入并与 Windows 实现重复；
  等含该支持的种子（rc.5）发布后，后续版本方可改回 `.posix`。`posixsource`
  夹具仍覆盖新标签（由候选编译器执行）。

### 6. `yh test` 性能

- 链接缓存改为 `manifest/link.<out-hash>.manifest`，固定 `link.manifest` 只作完成
  哨兵；测试闭包不含 `backend` 时走最小链接并跳过项目 `[link]` 组。
- 测试目标模块使用 `.test` 产物标签，依赖使用测试中性标签；worker 新增
  `--test-filter`，选择摘要只作用于真正解析测试体的模块。
- `YH_TEST_JOBS` 缺省 8。`yh test` 全量热跑 6.30 s → **1.14 s**（0 编译 / 0 lld）；
  `yh test errors` 冷 1.99 s → 1.08 s、热 0.62 s → 0.53 s，测试二进制
  6.4 MB → **90 KB**；`compiler-tests.py` 热跑 15–17 s → 6.38 s。

### 7. 自举门与 CI

- 新增 `tests/selfhost/gates/parallel-gates.py`：`selfhost-native` 的 14 个专项门
  并行（默认 4，`SELFHOST_GATES_JOBS=1` 恢复串行），完整门 140 s → **32.3 s**。
- 项目级 build-check（128 项）移出 `selfhost-native`，新增按需
  `just test-modules-build`；`just full` 与 `just ci-gate` 显式依赖。
- `tests/modules/test-check.py` 42 项按 19 个互不共享 workdir 的组并行
  （默认 `min(8, CPU)`），12.36 s → 2.04 s。
- `ci.yml` 新增 `release-tag` 守卫：tag 与分支同一次 push 时分支门整体跳过，
  四端门禁只由 `release.yml` 跑一遍。

### 8. 仓库守卫与文档

- 新增 `tools/docs-links.py`、`version-check.py`、`docs-archive.py` 及自测，接入
  `just test`；对应 `just docs-check`/`version-check`/`docs-archive`。
- 75 个未引用计划归档到 `01-finished/archive/plan/`；286 份完成文档归档到
  `01-finished/archive/2026-09`、`2026-10`；平铺完成文档限制 ≤200。
- 新增三个文档目录 README 入口；`.pi` 提示词迁到 `.seed`（`goal` 不入库）。

## 从 0.0.16 升级的可见变化

- 诊断：多行跨度逐行下划线；索引阶段可一次报出最多 8 个文件错误。
- `project.toml` 源文件标签支持 `.posix`（Linux/Darwin）。
- `yh test` 显著提速；`YH_TEST_JOBS` 默认 4 → 8；测试产物使用 `.test` 变体
  （只影响构建缓存目录命名，不影响源码/API）。
- `libs/cli` 的 `test_alloc_count`、`test_fail_alloc_after` 改为模块内私有。
- 构建门：`just selfhost-native` 不再跑项目 build-check；新增
  `just test-modules-build`（`just full`/CI 仍执行）。

## 种子与后续

- 本 rc 发布的四端种子将作为 0.0.17 正式版的构建种子（发布成功后按「发布二进制
  验收」流程取种）。
- 显式 Session 根仅完成 S1（`g_root_ptr` 兼容期）；S2+ 继续按
  [显式 Session 根全量改造](../02-plan/yh-显式Session根全量改造-2026-11-30.md) 推进。
- `libs/sync`（多线程标准库）仍不随本版发布，恢复条件不变：先发出不含 sync 的种子。
- `just selfhost-native` 与 CI 的四端口径以 `just ci-gate` 为准（含
  `test-modules-build`）。

## 本地验收（打 tag 前）

| 门 | 结果 |
| --- | --- |
| `just build` | 通过；`./yh --version` = `yh 0.0.17-rc.5` |
| `YH_ANTLR=0 just full` | 通过（`test` + `test-modules-build` + `SKIP_CORPUS=1 selfhost-native`） |
| `just test` | 通过（三层语料 + libs 171 项 + compiler-tests 10/10 + 工具门 + C4/C6） |
| `just test-modules-build` | 通过；`project cases 128/128` |
| `just selfhost-native` | 通过；固定点 cc3→cc4 一致，并行专项门 14/14（语料已由 `just test` 覆盖，`full` 内用 `SKIP_CORPUS=1`） |
| `just arch-check` / `docs-check` / `version-check` | 通过（已含在 `just test`） |
| 0.0.16 种子跨目标构建 | `../bin/yh-darwin-arm64 build --target x86_64-pc-windows-msvc` 编译全部模块通过（仅链接缺 `YH_WINDOWS_SDK`） |
| Windows 目标模块自检 | `--emit-module proj --target x86_64-pc-windows-msvc`（新编译器与 0.0.16 种子）均通过 |
| Windows 零 CRT 符号 | `yh-errors.ll` 不再引用 `calloc`，改用 `__yh_runtime_malloc`（weak 定义随模块发射） |
| posixsource 平台分支 | Darwin：`run` 退出 7；Windows 目标：构建退出 1 且报「模块不存在」；Windows 用例分支已登记 |

本机 `YH_ANTLR=0`：本地 `antlr4` 安装缺 `antlr4_tool_runner`，ANTLR 参考语法层
跳过；CI 同样配置 `YH_ANTLR=0`。四端（linux-x64 / linux-arm64 / darwin-arm64 /
windows-x64）由 `release.yml` 在 tag 推送后构建，结果以 Actions 与 Release 页为准。

## 发布验收（用发布出去的二进制）

- **四端**（`release.yml` run `47057223288`）：`linux-x64` / `linux-arm64` /
  `darwin-arm64` / `windows-x64` 全部 success，`publish` 成功；Release 为
  prerelease，8 个资产（四端 `yh-0.0.17-rc.5-<平台>.tar.gz` 与对应 `.sha256`）。
  rc.1–rc.4 的 Windows 引导/链接/用例问题已全部消除。
- **发布二进制验收**（本机 darwin-arm64）：`rm -rf bin && just fetch-seed` 取到
  `0.0.17-rc.5`（sha256 `ab8f4320…`，`--version` = `yh 0.0.17-rc.5`）；
  `just`（dev）构建出同版本编译器；`YH_ANTLR=0 just test`、
  `just selfhost-native`（并行专项门 14/14）、`just test-modules-build`
  （project cases 128/128）全绿。ANTLR 参考层因本机缺 `antlr4_tool_runner`
  按 CI 口径跳过。

## 已知限制

- Linux `project_dir` 合并后的 syscall 分支只在 CI 的 Linux runner 真实执行；
  开发机仅做 `--syntax-check`。
- 新源标签（如 `.posix`）必须等含该支持的种子发布后才能用于**编译器自身**的
  源码；rc.5 种子发布后，后续版本可把 `argv`/`console` 改回 `.posix`。
- 新增平台标签用例必须同时覆盖宿主的排除分支（`run` 与 `fail`），否则
  Windows 等排除平台会拿错预期。
- 最底层模块新增 libc 调用必须走内建 prelude/运行时（如 `malloc`），不能直接
  依赖 `calloc` 等零 CRT 测试二进制没有的符号。
- 语义检查阶段仍首错即停（多错误目前只覆盖索引/装载阶段）。
- Session 根仍保留兼容指针；线程池/常驻编译前需要继续 S2+。
- 本机完整 Windows 链接需要 `YH_WINDOWS_SDK`；打 tag 前只做模块级自检。
