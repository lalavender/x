# 0.0.17 — 架构降熵、Session 参数化、测试提速

正式版。种子链：0.0.17-rc.5 → 0.0.17（由 rc.5 候选的四端种子构建；
rc.1–rc.4 未发布，无资产可取）。

本版在 0.0.16 基础上完成架构降熵 P0–P5、Session 参数化 S1–S4 与 SessionRoot S1，
把 `yh test` 从“每个测试二进制重链完整 LLVM 闭包”收敛为“按输出缓存链接 +
最小测试链接”，并补齐架构/文档守卫。无新增用户语言特性；可见变化见
「从 0.0.16 升级的可见变化」。

## rc 历程

| tag | 结果 |
| --- | --- |
| 0.0.17-rc.1 | Windows 门红：`project_dir.windows.x64.yh` 的 `FindFirstFileA` 未声明（P3a 迁 `proj` 后 Win32 extern 仍留在 `build/api.yh`）；`publish` 跳过 |
| 0.0.17-rc.2 | Windows 门红：0.0.16 种子不认识 `.posix` 标签，`argv.posix.yh` 与 `argv.windows.yh` 重定义；`publish` 跳过 |
| 0.0.17-rc.3 | Windows 门红：SessionRoot 的 `calloc` 在零 CRT/最小链接测试二进制中未定义；`publish` 跳过 |
| 0.0.17-rc.4 | Windows 门红：`posixsource` 用例未覆盖 Windows 排除分支（期望退出 7，实得模块不存在）；`publish` 跳过 |
| 0.0.17-rc.5 | 四端全绿（linux-x64 / linux-arm64 / darwin-arm64 / windows-x64），prerelease 发布、8 资产；发布二进制验收通过 |

## 主要内容

**1. 架构降熵 P0–P5**

- 新增 `tools/arch-audit.py` 与 `just arch-report`/`arch-check`（接入 `just test`）；
  `build/proj` → `proj`、`build/cache` → `cache`，20 个模块目录与模块名一一对应。
- 15 个 >1000 行文件按函数边界拆分，`LARGE_FILE_LINES` 清空；`libs/cli` 随后也拆分。
- 导出面收缩：`pub` 1,370 → 1,188，未跨模块引用 256 → 34。
- 项目模型迁 `proj`（build 23 → 16 文件）；TOML 保留编译器专用实现（ADR-0029）。
- `libs/encoding` 去重 utf8/hex；`json`/`toml` 编码改薄包装。

**2. Session 参数化 S1–S4 与 SessionRoot S1**

- 模块级可变 `let` 42 → **1**：lex/testkit 上下文改入口局部显式传参；其余模块
  上下文锚定 `support.SessionCtx`/`BuildCtx`；只剩 `errors` 根槽。
- `errors` 新增 `SessionRoot`/`session_bind`/`current_root`，`main` 入口绑定；
  独立测试进程可惰性建根。ErrState 分配用内建 `malloc` + 清零（零 CRT 可用）。
- `link` 的 `LiState` 移入 `BuildCtx`，链接计划显式接收 `*LiState`。

**3. 平台与标准库公开面（P3b/P5b）**

- Linux arm64/x64 的 `project_dir` 合并为 `project_dir.linux.yh`；删除 3 个空的
  `backend/llvm_bind.*.yh` 占位。
- 源文件标签新增 `.posix`（Linux/Darwin 选入，Windows 不选）；编译器自身的
  `argv`/`console` 仍用 `.linux`/`.darwin` 双文件，等含该支持的种子发布后再合并。
- 标准库公开面按消费者审计 767 → 765 `pub`，仅私有化两个 cli 测试钩子。

**4. `yh test` 性能**

- 链接缓存改为 `manifest/link.<out-hash>.manifest`；测试闭包不含 `backend` 时走
  最小链接并跳过项目 `[link]` 组。
- 测试目标使用 `.test` 产物标签，选择摘要只作用于解析测试体的模块；
  `YH_TEST_JOBS` 缺省 8。
- `yh test` 全量热跑 6.30 s → **1.14 s**（0 编译 / 0 lld）；`yh test errors` 冷
  1.99 s → 1.08 s、热 0.62 s → 0.53 s，测试二进制 6.4 MB → **90 KB**；
  `compiler-tests.py` 热跑 15–17 s → 6.38 s。

**5. 自举门与 CI**

- `tests/selfhost/gates/parallel-gates.py`：14 个专项门并行（默认 4），完整门
  140 s → **32.3 s**。
- 项目级 build-check（128 项）移出 `selfhost-native`，新增按需
  `just test-modules-build`；`just full` 与 `just ci-gate` 显式依赖。
- `tests/modules/test-check.py` 42 项按 19 组并行；`ci.yml` 新增 `release-tag`
  守卫，tag 与分支同 push 时分支门让位 release.yml。

**6. 诊断与仓库守卫**

- 多行跨度逐行下划线、索引阶段多错误上报（上限 8）、两例右括号 caret 修正。
- 新增 `docs-links`/`version-check`/`docs-archive` 工具并接入 `just test`；
  75 个未引用计划与 286 份完成文档归档，三个文档目录补 README 入口。
- 新增 `tests/yh-run/run/201`–`203`、`link_plan.test.yh`、`ytestmulti`、
  `posixsource` 等回归用例。

## 从 0.0.16 升级的可见变化

- 诊断：多行跨度逐行下划线；索引阶段可一次报出最多 8 个文件错误。
- `project.toml` 源文件标签支持 `.posix`（Linux/Darwin）。
- `yh test` 显著提速；`YH_TEST_JOBS` 默认 8；测试产物使用 `.test` 变体
  （只影响构建缓存目录命名，不影响源码/API）。
- `libs/cli` 的 `test_alloc_count`、`test_fail_alloc_after` 改为模块内私有。
- 构建门：`just selfhost-native` 不再跑项目 build-check；新增
  `just test-modules-build`（`just full`/CI 仍执行）。

## 种子与后续

- 0.0.17 的四端种子可用于后续 0.0.18 构建。
- 显式 Session 根仅完成 S1（`g_root_ptr` 兼容期）；S2+ 按
  [显式 Session 根全量改造](../02-plan/yh-显式Session根全量改造-2026-11-30.md) 推进。
- `libs/sync`（多线程标准库）仍不随本版发布，恢复条件不变。
- 新源标签（如 `.posix`）要用于**编译器自身**源码，需等含该支持的种子到位；
  0.0.17 种子已包含，下一版可把 `argv`/`console` 改回 `.posix`。

## 本地验收（打 tag 前，使用 0.0.17-rc.5 种子）

| 门 | 结果 |
| --- | --- |
| `just build` | 通过；`./yh --version` = `yh 0.0.17` |
| `YH_ANTLR=0 just full` | 通过（`test` + `test-modules-build` + `SKIP_CORPUS=1 selfhost-native`） |
| `just test` | 通过（三层语料 + libs 171 项 + compiler-tests 10/10 + 工具门 + C4/C6） |
| `just selfhost-native` | 通过；并行专项门 14/14 |
| `just test-modules-build` | 通过；`project cases 128/128` |
| `just arch-check` / `docs-check` / `version-check` | 通过（已含在 `just test`） |

本机 `YH_ANTLR=0`：本地 `antlr4` 安装缺 `antlr4_tool_runner`，ANTLR 参考语法层
跳过；CI 同样配置 `YH_ANTLR=0`。

## 发布验收（用发布出去的二进制）

- **四端**（`release.yml` run `47086271957`）：`linux-x64` / `linux-arm64` /
  `darwin-arm64` / `windows-x64` 全部 success，`publish` 成功；Release 为正式版
  （非 prerelease，GitHub `Latest`），8 个资产（四端 `yh-0.0.17-<平台>.tar.gz`
  与对应 `.sha256`）。
- 首次 Windows 尝试在 project build-check 的 `gen3-split-narrow-ports` 运行期
  报 0xC0000005（访问违例，编译与链接均已完成）；对失败作业执行
  `gh run rerun --failed` 后通过。该例是复制真实模块子集的内部夹具，记为待观察
  的 Windows 运行期抖动，若复现再定位。
- **发布二进制验收**（本机 darwin-arm64）：`rm -rf bin && just fetch-seed` 取到
  `0.0.17`（sha256 `4c4c8ae5…`，`--version` = `yh 0.0.17`）；
  `YH_CACHE=off just build` 冷编通过；`YH_ANTLR=0 just test`、
  `just selfhost-native`（并行专项门 14/14）、`just test-modules-build`
  （project cases 128/128）全绿。ANTLR 参考层因本机缺 `antlr4_tool_runner`
  按 CI 口径跳过。

## 已知限制

- Linux `project_dir` 合并后的 syscall 分支只在 CI 的 Linux runner 真实执行；
  开发机仅做 `--syntax-check`。
- 最底层模块新增 libc 调用必须走内建 prelude/运行时（如 `malloc`），不能直接
  依赖 `calloc` 等零 CRT 测试二进制没有的符号。
- 新增平台标签用例必须同时覆盖宿主的排除分支（`run` 与 `fail`）。
- 语义检查阶段仍首错即停（多错误目前只覆盖索引/装载阶段）。
- Session 根仍保留兼容指针；线程池/常驻编译前需要继续 S2+。
- 本机完整 Windows 链接需要 `YH_WINDOWS_SDK`；打 tag 前只做模块级自检。
