# 0.0.18 — defer 作用域延迟、memory 标准库、O2 默认

正式版。种子链：0.0.17 → 0.0.18（由 0.0.17 正式版种子构建）。

本版在 0.0.17 基础上加入 `defer` 作用域出口延迟执行、`libs/memory` 显式内存管理，
编译器自身默认 O2；同时完成 parse 递归守卫、缓存临时文件安全、确定性变异门
与仓库/CI 收紧。

## 主要内容

**1. `defer` 语言特性（ADR-0030）**

- `defer <语句>` 改为 Zig 式**作用域出口**语义：函数体、块、循环体、`if/else`
  分支、`switch case` 各是一层；正常走完、`break`/`continue` 退出、`return`
  退栈时执行，同层后进先出。
- 延迟语句在出口处重新执行，变量读当时的值（不拍参数快照）；循环体每轮执行
  自己的延迟语句；延迟语句发散（如 `exit`）时停止继续退栈。
- 允许表达式语句、赋值、局部声明、块、`if`、`switch`、`for`；不允许
  `return`/`break`/`continue`/`goto`/`label`/内层 `defer`。
- 运行期零 defer 状态：lowering 用作用域栈 + 语句编号表发射出口代码。
- 限制：`@[comptime]` 函数暂不支持；含 `goto`/`label` 的函数与 `defer` 互斥。
- 用例：`tests/yh-run/run/defer-*`、`tests/yh-run/fail/224–228`、
  `tests/yh/04-stmt/10_defer.yh`。

**2. `libs/memory` 显式内存管理**

- 21 个 `pub` API：`alloc`/`release`/`reallocate`/`copy`；
  `FixedBuffer`（调用方缓冲区上的线性分配，零系统调用）；
  `Arena`（按需映射、几何增长、LIFO 回收、`reset(free_all/retain)`）。
- 三档均覆盖 O0/O2 测试；跨模块消费者
  `tests/modules/projects/memoryuse`（`mem1-memory-model`）。
- 设计：[memory 标准库设计](03-design/yh-memory标准库设计.md)。

**3. 性能**

- 编译器自身默认 `-O2`（`YH_COMPILER_OPT=0` 可回退）：4.39 MB 语法语料
  2.56–3.01 s → **1.03 s**；yh-run 全量 12.24 s → **4.95 s**；
  `YH_ANTLR=0 just test` 36.81 s → **23.14 s**。代价是冷编 7.66 s → 16.61 s。
- 内嵌 LLVM 桥默认关闭逐遍 IR 验证（`compiler/llvm/bridge.c`）。
- 自举候选 cc2/cc3/cc4 同步固定 O2，固定点仍逐字节一致。

**4. 稳健性**

- `parse_type_syntax` / `parse_block` 增加类型递归上限 256、语句块嵌套上限 512；
  超限按语法错误拒绝，不再宿主 SIGSEGV。未绑定 Session 时回退
  `errors.current_root()`，避免自递归。
- 缓存临时文件独占打开且不跟随符号链接（`O_EXCL`/`O_NOFOLLOW` 语义），
  防止预置临时路径/符号链接影响中间产物。
- 新增确定性变异 fuzz 门（`tests/tools/fuzz`），不接入阻断链。

**5. 仓库与发布流程**

- 仓库瘦身：历史完成记录、计划与过时设计移出工作树（内容保留在 git 历史）；
  根指令精简到 155 B；`docs/todo.md` 收口删除。
- 发布说明改为 `docs/release-<tag>.md`（rc 与正式版都必须写）；
  `release.yml`/`publish-release.py`/README 同步。
- 新增 `tools/agent-text-audit.py`、`tools/doc-comment-check.py` 及其自测；
  `docs-links` 继续守当前文档链接。
- CI 四端统一 matrix `fail-fast`；项目级 build-check 移到独立
  `.github/workflows/modules-build.yml`（每日定时/手动），
  `just full` 与 `just ci-gate` 不再包含 `test-modules-build`。

## 从 0.0.17 升级的可见变化

- 新增 `defer` 语法（作用域出口语义）；`@[comptime]` 函数和含 `goto`/`label`
  的函数暂不支持。
- 新增 `import memory;` 的显式内存管理 API。
- 编译器构建默认 O2；`YH_COMPILER_OPT=0` 可回退，缓存键按优化级别分离。
- 发布说明路径改为 `docs/release-<tag>.md`；历史文档只在 git 历史中。
- `just test-modules-build` 仍可按需运行，但不再随 `just full`/`ci-gate` 执行。

## 种子与后续

- 0.0.18 的四端种子可作为 0.0.19 及后续版本的构建种子。
- `defer` 的编译期函数支持、`defer` 内控制转移与 `goto` 交叉分析留在后续版本。
- `libs/memory` 的 `FixedPool`/`Allocator` vtable 仍按需（当前无消费者）。

## 本地验收（打 tag 前，使用 0.0.17 种子）

| 门 | 结果 |
| --- | --- |
| `just build` | 通过；`./yh --version` = `yh 0.0.18` |
| `YH_ANTLR=0 just full` | 通过（`test` + `SKIP_CORPUS=1 selfhost-native`） |
| `just test-modules-build` | 通过；`project cases 129/129` |
| Windows 目标模块编译 | 0.0.17 种子 `--target x86_64-pc-windows-msvc` 编译全部模块通过（仅链接缺 `YH_WINDOWS_SDK`） |
| `just version-check` / `docs-check` | 通过（已含在 `just test`） |

本机 `YH_ANTLR=0`：本地 `antlr4` 安装缺 `antlr4_tool_runner`，ANTLR 参考语法层
跳过；CI 同样配置 `YH_ANTLR=0`。

## 发布验收（用发布出去的二进制）

- **四端**（`release.yml` run `48038648130`）：`linux-x64` / `linux-arm64` /
  `darwin-arm64` / `windows-x64` 全部 success，`publish` 成功；Release 为正式版
  （非 prerelease，GitHub `Latest`），8 个资产（四端 `yh-0.0.18-<平台>.tar.gz`
  与对应 `.sha256`）。首次运行时 `darwin-arm64` 在排队阶段被 runner 取消
  （未进入任何 step），对失败作业执行 `gh run rerun --failed` 后通过。
- **发布二进制验收**（本机 darwin-arm64）：`rm -rf bin && just fetch-seed` 取到
  `0.0.18`（sha256 `67ba28b6…`，`--version` = `yh 0.0.18`）；
  `YH_CACHE=off just build` 冷编通过；`YH_ANTLR=0 just test`、
  `just selfhost-native`（并行专项门 14/14）、`just test-modules-build`
  （project cases 129/129）全绿。ANTLR 参考层因本机缺 `antlr4_tool_runner`
  按 CI 口径跳过。

## 已知限制

- `defer` 暂不支持 `@[comptime]` 函数；含 `goto`/`label` 的函数与 `defer` 互斥。
- `libs/memory` 未提供 `FixedPool` 与 `Allocator` vtable；堆上任意对齐仍不提供。
- Windows CRT 的文件 API 按 ACP 解释路径（VENC-2；CI 按 ACP 精确跳过）。
- C 裸变参、切片越界与数组转切片生命周期等既有边界不变。
- Linux 平台源分支与 Windows 链接仍需 CI 四端真实验证；本机只做模块级自检。
