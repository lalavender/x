# 0.0.19 — memory seam、build stamp、判据闭环

正式版。种子链：0.0.19-rc.13 → 0.0.19（由 rc.13 的四端种子构建；rc.1～rc.12
均未发布，无资产可取种）。

本版在 0.0.18 基础上把编译器与标准库的分配/释放统一到 `libs.memory`，运行时
分配器改用平台 libc（Windows 保持 HeapAlloc）；加入无改动构建的 stat stamp
快速路径、单文件大函数 O0 策略与判据/不变量回归门；删除函数级 IR 缓存与
`--legacy-system`，并补齐 Windows 运行时平台入口。

## rc 历程

| tag | 结果 |
| --- | --- |
| rc.1 | 0.0.18 种子不认识 `@[extern "symbol"]`，运行时库无法引导 |
| rc.2 | CI 浅克隆，judge 历史判据找不到提交 |
| rc.3 | `test-llvm` 仍调用已独立的 project build-check |
| rc.4 | Windows 交叉语料用 POSIX `getenv`，零 CRT 无符号 |
| rc.5 | Windows 编译器链接缺 `clock_gettime`/`yh_file_stat_ns` |
| rc.6 | 时钟/stat 平台化后，Windows test-check 读记录过早 |
| rc.7 | `ytestfail` 绑定 POSIX `_exit`，零 CRT 无符号 |
| rc.8 | Windows build-stamp 用创建时间代替 ctime |
| rc.9 | `rt_os` POSIX 进程入口在 Windows 无定义 |
| rc.10 | testkit 使用被桩掉的 `wait_pid`，等待循环立即退出 |
| rc.11 | Windows checkout 把源码转 CRLF，style 门红 |
| rc.12 | style 自测合成文件被 Python 写成 CRLF |
| rc.13 | native 门与并行门争用 `.build`；四端全绿并发布，8 资产 |

## 主要内容

**1. memory seam 与平台分配器**

- `compiler/` 与 `libs/`（`memory`/`rt_abi` 自身除外）统一经 `libs.memory`
  分配/释放；`tools/memory-seam.py` 守卫接入 `just test`。
- Darwin/Linux 运行时 `malloc/free` 改用 libc；Windows 保持 HeapAlloc。
  3000 函数峰值 RSS 434 → **142 MB**，6000 函数 828 → **253 MB**。
- Windows 时钟/stat/进程入口拆平台文件；stat 用 `FILE_BASIC_INFO.ChangeTime`，
  testkit 直接调用编译器 shim 的 `waitpid`/`kill`。

**2. 构建性能**

- 无改动构建走 stat stamp：0.51 s → **0.17 s**，产物 SHA-256 一致。
- 单文件超过 2000 函数默认 O0：3000/6000 函数峰值 45/66 MB；
  `YH_SINGLE_FILE_O2=1` 可恢复 O2。
- 删除函数级 IR 缓存 `.fir` 与相关 lower 合并代码、`--legacy-system`。

**3. 判据与回归**

- `tests/judge/corpus.json` + `just judge-audit`；不变量 gap 清零；
  Z3/TLA+ 缓存提交状态机；parser/类型核心显式状态穷举。
- Mach-O 可复现链接、comptime alias、testkit 历史、临时 symlink、
  3000/6000 函数内存门、确定性变异 fuzz 10k。
- printf 字面量格式串数量/类型检查；局部对象 8 MiB 上限。

**4. 仓库与 CI**

- `.gitattributes` 统一 LF；CI 失败时上传 `tmp/test-check` 诊断目录。
- native 门先串行，其余 13 门并行，避免 `compiler/.build` 竞态。
- 项目级 build-check 只由独立 modules-build workflow 执行。

## 从 0.0.18 升级的可见变化

- 新增 `@[extern "name"]`、类型化变参与 printf 格式串/栈对象检查。
- 编译器默认 O2；单文件超大函数默认 O0（`YH_SINGLE_FILE_O2=1` 恢复）。
- `--legacy-system` 不再存在。
- Windows 测试运行时使用 shim 的进程等待；源码统一 LF。

## 本地验收（打 tag 前，使用 0.0.19-rc.13 种子）

| 门 | 结果 |
| --- | --- |
| `just build` | 通过；`./yh --version` = `yh 0.0.19` |
| `YH_ANTLR=0 just test` | 通过（三层语料 + libs + compiler-tests + 工具门） |
| `YH_ANTLR=0 just full` | 通过（native + 13/13 并行专项门） |
| `just test-modules-build` | **未通过**：复制真实模块的夹具 libs 布局仍在迁移；独立 workflow，不随 full/ci-gate |
| `just version-check` / `docs-check` | 通过 |

## 发布验收（用发布出去的二进制）

- **四端**（`release.yml` run `48845871311`）：`linux-x64` / `linux-arm64` /
  `darwin-arm64` / `windows-x64` 全部 success，`publish` 成功；Release 为正式版
  （非 prerelease，GitHub `Latest`），8 个资产。
- **发布二进制验收**（本机 darwin-arm64）：取到 `0.0.19`（sha256 `48bae150…`，
  `--version` = `yh 0.0.19`）；`just build` 冷编、`YH_ANTLR=0 just test`、
  `YH_ANTLR=0 just full`（native + 13/13 并行门）全绿。
- `just test-modules-build` 仍因夹具 libs 布局迁移未通过（独立 workflow）。

## 已知限制

- `test-modules-build` 夹具布局迁移未完成（独立每日 workflow）。
- Windows 的 POSIX 进程入口为不支持桩；libs/os 的 Win32 实现仍可用。
- Windows 零 CRT 的宿主 libc/POSIX 边界与 ACP 路径遗留不变。
