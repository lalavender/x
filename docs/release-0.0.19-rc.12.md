# 0.0.19-rc.12 — 内存分配统一、build stamp、判据闭环

rc 候选（prerelease）。种子链：0.0.18 → 0.0.19-rc.12（由 0.0.18 正式版种子
构建；rc.1～rc.11 均未发布，无资产可取种）。

> **未发布**：`darwin-arm64` 的 native 门失败：
> `OSError: Directory not empty: compiler/.build`。parallel-gates 把 native 与
> 其他门并行，native 重建 `.build` 时与其他门冲突；`publish` 跳过、未产生
> Release。修复（native 先串行，其余门再并行）后以
> [0.0.19-rc.13](release-0.0.19-rc.13.md) 重新发布。

本 rc 的内容与 rc.11 相同，另修 rc.11 暴露的 style 自测 Windows 误报：
合成夹具 `compiler/good.yh` 改用 `write_bytes`，避免 Python 文本模式在 Windows
写 CRLF。真实源码的 LF 由 `.gitattributes` 保证。

本 rc 的内容与 rc.10 相同，另加仓库级 `.gitattributes`（`* text=auto eol=lf`）：
Windows checkout 不再把源文件转成 CRLF，style 门四端一致。rc.10 的
testkit waitpid/kill 修复保留。

本 rc 的内容与 rc.9 相同，另修 rc.9 暴露的 Windows 测试记录读取竞态：
`rt_os.wait_pid` 在 Windows 是用户侧不支持桩；testkit 直接调用编译器 Windows
shim 的 `waitpid`/`kill`，等待子进程结束再读记录。CI 失败时同时上传
`tmp/test-check` 诊断目录。

本 rc 的内容与 rc.8 相同，另修 rc.8 暴露的 Windows 进程符号缺口：
`rt_os` 的 fork/exec/dup2/waitpid/kill 拆到 process.<os>.yh，Windows 用
不支持桩；`rt_abi.exit_now` 在 Windows 走 prelude exit（ExitProcess）。

本 rc 的内容与 rc.7 相同，另修 rc.7 暴露的 Windows build-stamp ctime 缺口：
Windows stat 改由 windows-sdk 支撑对象的 `__yh_file_stat_ns` 提供，读取
`FILE_BASIC_INFO` 的 ChangeTime（元数据变化也失效），不再用创建时间代替 ctime。

本 rc 的内容与 rc.6 相同，另修 rc.6 暴露的 Windows 测试 fixture 问题：
`ytestfail` 用 `@[extern "_exit"]` 模拟提前退出，Windows 零 CRT 没有 `_exit`；
改用四个目标都有的 prelude `exit` / `getpid`。

本 rc 的内容与 rc.5 相同，另修 rc.5 暴露的 Windows 运行时缺口：
`libs/rt_os` 的时钟与 stat 拆成平台文件；Windows 用 GetSystemTimeAsFileTime/
QueryPerformanceCounter 与 GetFileAttributesExA，build_stamp 改经
`rt_os.file_stat_ns`，不再引用 Windows 闭包中缺失的桥符号。

本 rc 的内容与 rc.4 相同，另修 rc.4 暴露的 Windows 交叉语料失败：
`run/yh-extern-linkname.yh` 原用 POSIX `getenv` 验证链接名，Windows 零 CRT
没有该符号；改用四个目标运行时都有定义的 `strlen`（同时验证与 prelude 同名
符号的链接名解耦）。

本 rc 的内容与 rc.3 相同，另修 rc.3 暴露的发布门范围问题：项目级 build-check
已设计为独立 `.github/workflows/modules-build.yml`，但 `test-llvm` 仍调用它，
导致 token 夹具的 libs 布局迁移未收口时阻断 `ci-gate`。本 rc 从 `test-llvm`
移除两处 build-check 调用；项目级验收只由独立 workflow 执行。

本 rc 的内容与 rc.2 相同，另修 rc.2 暴露的 CI 浅克隆失败：judge 的历史红绿
判据需要读取修复提交及其父提交，`actions/checkout` 默认只取一个提交。ci 与
release 的平台 checkout 改为 `fetch-depth: 0`；其余内容不变。

本 rc 的内容与 rc.1 相同，另修 rc.1 暴露的种子兼容失败：0.0.18 种子不认识
`@[extern "symbol"]` 链接名。`libs/rt_abi`、`libs/rt_os` 改回种子内置的 prelude
名（malloc/free/close/read/...），`compiler/builtin/api.yh` 保留这些旧名作为
兼容别名；native-selfhost 的种子探针也改用旧 prelude。`libs.memory` seam 不变。

本版在 0.0.18 基础上把编译器与标准库的分配/释放统一到 `libs.memory`，运行时分配器
改用平台 libc（Windows 保持 HeapAlloc）；加入无改动构建的 stat stamp 快速路径、
单文件大函数 O0 策略与判据/不变量回归门；删除函数级 IR 缓存与 `--legacy-system`。

## 主要内容

**1. 分配器与 memory seam**

- `compiler/` 与 `libs/`（`memory`/`rt_abi` 自身除外）不再直接调用
  `rt_abi.alloc/release`，统一经 `libs.memory`；新增 `tools/memory-seam.py`
  守卫并接入 `just test`。
- Darwin/Linux 运行时 `malloc/free` 改用 libc；Windows 保持 HeapAlloc。
  3000 函数峰值 RSS 434 → **142 MB**（3.06×），6000 函数 828 → **253 MB**
  （3.27×），墙钟约 1.2–1.5×。
- **prelude 兼容层**：0.0.18 种子内置的 `malloc`/`free`/`memcpy`/`strlen`/
  `exit` 与 OS 入口在 prelude 中保留为兼容别名；新代码优先用 `libs.memory` /
  `libs.rt*`。`@[extern "symbol"]` 仍是新编译器特性，但编译器自身的引导源码
  不使用它，保证能被上一代种子构建。

**2. 构建性能与体积**

- 无改动构建走 stat stamp：0.51 s → **0.17 s**（3 轮中位约 3.0×），产物
  SHA-256 一致；删除函数级 IR 缓存 `.fir` 与相关 lower 合并代码。
- 单文件超过 2000 函数默认 O0 代码生成：3000/6000 函数峰值 45/66 MB，达到
  64/128 MB 目标；`YH_SINGLE_FILE_O2=1` 可恢复 O2。
- 删除空开关 `--legacy-system`（CLI/会话位/缓存键/测试 fixture 同步）。

**3. 判据与不变量**

- 新增 `tests/judge/corpus.json` 与 `just judge-audit`；扫 130 条修复提交，
  不变量 gap 清零（test 5 / model 5 / test+model 1 / gap 0）。
- 缓存提交状态机用 Z3 找到不安全实现反例，并对安全实现给出有界 8 步与归纳步
  unsat；TLA+ 同构规格保留。parser/类型核心用显式状态穷举。
- 新增 Mach-O 可复现链接、comptime alias、testkit 历史、临时文件 symlink、
  3000/6000 函数内存门、确定性变异 fuzz（10k）等回归。

**4. 语言与前端**

- `@[extern "符号"]` linkname；类型化变参（`rest ... int`）与位置校验。
- `parse_fn` 拆分；深嵌套 scope 栈按需增长。

**5. 文档与智能体**

- 新增判据与验证设计、每函数内存去向、与 rustc 的内存/安全对比、
  prelude 收敛记录与变参设计。
- 根指令 155 B；`tools/yh-style-check.py`、`agent-text-audit`、`doc-comment-check`
  接入 `just test`。

## 从 0.0.18 升级的可见变化

- prelude 旧名（`malloc`/`free`/`memcpy`/`strlen`/`exit` 与 OS 入口）保留为
  兼容别名；新代码推荐 `import memory;` / `libs.rt*`。
- `--legacy-system` 不再存在，传入会报未知选项。
- 单文件超过 2000 函数默认 O0；`YH_SINGLE_FILE_O2=1` 恢复 O2。
- 新增 `@[extern "name"]` 与类型化变参。

## 本地验收（打 tag 前，使用 0.0.18 种子）

| 门 | 结果 |
| --- | --- |
| `just build` | 通过；`./yh --version` = `yh 0.0.19-rc.1` |
| `YH_ANTLR=0 just full` | 通过（`test` + `SKIP_CORPUS=1 selfhost-native`；14/14 专项门） |
| `tools/memory-seam.py` | 通过：生产代码只经 memory 分配/释放 |
| `just version-check` / `docs-check` | 通过（已含在 `just test`） |

本机 `YH_ANTLR=0`：本地 `antlr4` 安装缺 `antlr4_tool_runner`，ANTLR 参考语法层
跳过；CI 同样配置 `YH_ANTLR=0`。

**已知未收口**：`just test-modules-build`（独立每日 workflow）中复制真实模块的
部分夹具仍在迁移 `libs.rt*`/`libs.memory` 布局；该门不随 `just full`/`ci-gate`
执行，后续单独收口。

## 发布验收（用发布出去的二进制）

本 tag **未发布**（`publish` 跳过，未产生 Release，资产未上传）：

- `windows-x64` / `linux-x64` / `linux-arm64` success；`darwin-arm64` 的 native
  门与并行门争用 `compiler/.build`，rmtree 报 Directory not empty。
- 本机 `just build` / `test` / `full` 全绿（13/13 并行门 + native）。

## 已知限制

- prelude 旧名是兼容别名；编译器自身引导源码不使用 `@[extern "symbol"]`。
- judge 历史判据要求完整 git 历史；CI checkout 已改为 `fetch-depth: 0`。
- `test-modules-build` 的夹具 libs 布局迁移仍未收口；该门只由独立 workflow 执行。
- Windows 交叉语料用例必须使用四个目标运行时都存在的符号。
- Windows 时钟/stat 由 `rt_os` 平台文件提供；Windows 实机链接仍需 CI 复核。
- 跨目标测试 fixture 避免直接绑定 POSIX-only 符号（如 `_exit`）。
- Windows stat 的 ChangeTime 来自 windows-sdk 支撑对象；导出面变更需同步
  `vendor/windows-sdk/def` 与 manifest。
- Windows 的 POSIX 进程入口（fork/exec/dup2/waitpid/kill）为不支持桩，走 libs/os 的 Win32 实现；testkit 例外，直接用编译器 shim 的 waitpid/kill。
- Windows 零 CRT 的宿主 libc/POSIX 边界与 ACP 路径遗留不变。
- `test-modules-build` 夹具布局迁移未收口（独立 workflow）。
- Linux 平台源分支与 Windows 链接仍需 CI 四端真实验证。
