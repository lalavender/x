# --------------------------------------------------------------------------
# yh（玉衡）编译器 —— 自举构建（just 是唯一真源）
#
# 编译器就是 yh：由种子 bin/yh-<平台>-<架构>（上一版编译器二进制，不入库，
# 首次 just fetch-seed 下载）对 compiler/ 多模块项目 yh build 产出，形态随
# 宿主（Darwin → Mach-O，Linux → ELF）。每个版本直接用上一个版本的二进制
# 编译（无 C 编译步骤、无 stage0）：
#
#   just                 源文件比 yh 新时冷编（等价旧 make 默认目标）
#   just build           强制冷编
#   just dev             增量构建（保留 .build / BUILD_CACHE 缓存）
#   just seed            滚种子：写入当前宿主平台种子并记录 SHA-256
#   just test            三层回归（ANTLR + 编译器语法 + 运行语义）
#   just safety          内存安全门：test + fuzz + YH_MEMORY_DEBUG 真实编译
#   just asan            从 LLVM 文本构建 ASan 插桩编译器（B 路）
#   just safety-asan     asan + A 路用户程序 ASan 门 + 小规模 fuzz
#   just safety-asan-user 单独跑 A 路用户程序 ASan 冒烟
#   just ubsan           UBSan 插桩 C/C++ 桥
#   just safety-ubsan    UBSan 桥 + 小规模 fuzz
#   just judge           历史父/修复二进制红绿判据 + 弱者测试审计
#   just judge-model     缓存状态机 + parser/类型核心的模型检查
#   just verify          判据、语料结构门、不变量分级、模型与回归（轻量闭环）
#   just verify-full     verify + 自举两代固定点（重）
#   just quick           日常迭代门（ANTLR + 编译器语法语料，约 20s）
#   just test-libs       全部标准库测试（test 块 + 外部 runner + 专项/安装）
#   just test-modules-build 项目级验收（build-check；独立 CI 每日/手动，不随 full/ci-gate）
#   just selfhost-native 本机全套门（候选两代固定点 + 全量语料，无需容器）
#   just full            滚种子前的全量门（= test + selfhost-native）
#   just ci-gate         分支门与 tag 发布共用的唯一四端门禁（CI 调这一条）
#   just release-asset   把 ci-gate KEEP=1 留下的 cc4 冒烟并打包成发布资产
#   just install         安装到 PREFIX（默认 /usr/local；DESTDIR 用作打包根）
#   just uninstall       卸载
#   just explorer        启动 yh Compiler Explorer（本地浏览器图形界面）
#   just llvm-host       准备内嵌静态 LLVM 宿主（LL3；首次需要联网取固定 SDK）
#   just bootstrap       准备固定 LLVM 宿主后冷编（首次/换机的一条命令）
#   just clean           清理
#
# 命令行覆盖（just 的变量覆盖，等价旧 make 的 VAR=值）：
#   just build SEED=bin/yh-linux-arm64
#   just selfhost-native SKIP_CORPUS=1
#   just install DESTDIR=/tmp/root PREFIX=/usr
# 环境变量形式同样生效（SKIP_CORPUS=1 just selfhost-native）。
#
# 内嵌静态 LLVM（LL3，见 git 历史）：
# 根目录 yh 由种子冷编，最终链接发生在编译器内部（compiler/cmd/link_cache.yh
# 的 mb_link），按目标平台使用 clang/gcc。因此这里让 tools/seed-build.py 调宿主
# 驱动生成链接包装器目录，并**只对种子构建子进程**前置 PATH/YH_CC：编译
# （clang/gcc -c）原样透传，最终链接改用固定工具链并追加桥归档与静态 LLVM
# 参数。链接哪个架构由种子文件名决定（x86_64 宿主上用 bin/yh-linux-arm64 时
# 产物仍是 aarch64 ELF）。
#
#   YH_LLVM_HOST=auto（默认）宿主已准备才链入；缺少固定闭包时打印明确诊断；
#   YH_LLVM_HOST=1 显式要求：必要时联网准备固定 SDK，准备不了则构建失败；
#   YH_LLVM_HOST=0 关闭（不准备固定闭包；种子无内置闭包时链接会明确报错）。
# 自举闭包由构建机提供：tools/llvm-darwin-host.py prepare 生成的
# selfhost-flags.txt 经 YH_LLVM_SELFHOST_FLAGS 传给种子（Zig 式：闭包路径
# 属于构建环境，不烘焙进种子）。
# --------------------------------------------------------------------------

set shell := ["bash", "-euo", "pipefail", "-c"]

# 仓库根：所有命令都以绝对路径引用，避免子过程 cwd 变化导致的相对路径漂移。
root := justfile_directory()
host_os := os()
cpu := arch()
# 平台约定（2026-11-10）：平台专属的命令一律写成带平台属性的同名目标，而不是在
# 配方里跑 `if [ host_os = ... ]`：
#   * 三个平台各一份实现 → `[private, macos]` / `[private, linux]` / `[private, windows]`
#     （不同准备器、不同安装物）；
#   * 只 Windows 有、其它平台是空操作 → `[private, windows]` + `[private, unix]`
#     （unix 覆盖 macos/linux；同名目标不能同时有 `[unix]` 与具体平台版本）。
# 这样非目标平台既不执行、也不解析该分支，缺失的目标由变量层（platform_gate）
# 只在该平台引用。

# Python 解释器命令。Windows 上 `python3` 常是 Microsoft Store 的占位符
# （执行即返回 49，无输出），因此 Windows 宿主默认用 `python`；PY 仍可显式覆盖。
# 其他平台统一走 tools/py：它挑第一个 ≥3.10 的解释器（macOS 自带 /usr/bin/python3
# 可能是 3.9，读不了 tools/*.py 里的 `X | None`）。反引号表达式不能插值 just 变量，
# 所以反引号里也直接写 `tools/py`（反引号以 justfile 所在目录为 cwd）。
py_default := if host_os == "windows" { "python" } else { "tools/py" }
# 导出给反引号表达式与配方里的子 shell 使用（just 变量不能直接写进 `...`）。
export PY := env("PY", py_default)
py := if PY == "" { py_default } else { PY }

# 种子文件名按「yh-<平台>-<架构>」：Darwin/arm64 → darwin-arm64，
# Linux/arm64 → linux-arm64，Linux/x64 → linux-x64。
seed_arch := if cpu == "aarch64" { "arm64" } else if cpu == "arm64" { "arm64" } else if cpu == "x86_64" { "x64" } else if cpu == "amd64" { "x64" } else { cpu }
host_tag := if host_os == "macos" { "darwin" } else if host_os == "linux" { "linux" } else { lowercase(host_os) }
bin_seed := root + "/bin/yh-" + host_tag + "-" + seed_arch

# 编译、验证和滚动使用同一个宿主平台种子；显式 SEED 可用于 CI 的临时种子。
SEED := env("SEED", bin_seed)
seed := if SEED == "" { bin_seed } else { SEED }
seed_abs := absolute_path(seed)
SEED_DEST := env("SEED_DEST", bin_seed)
seed_dest := if SEED_DEST == "" { bin_seed } else { SEED_DEST }
seed_dest_abs := absolute_path(seed_dest)

# 从最新 GitHub Release 取本机平台种子时的平台名；Linux/x86_64 种子默认
# 不入库，开发机先执行 just fetch-seed 或显式设置 SEED。
seed_platform := if host_os == "macos" { "darwin-arm64" } else if host_os == "windows" { "windows-x64" } else if seed_arch == "arm64" { "linux-arm64" } else { "linux-x86_64" }

yh := if host_os == "windows" { root + "/yh.exe" } else { root + "/yh" }
yh_ext := if host_os == "windows" { "/yh.exe" } else { "/yh" }
yh_abs := absolute_path(yh)

# 快速暂存目录（2026-10-15）：语料门每个用例都要 exec 一遍 70MB 量级的编译器，
# 仓库挂在 9p/网络盘上时每次读二进制要 0.2–0.4s。把编译器与语料产物放到系统
# 临时目录（Linux /tmp 为 ext4/tmpfs、macOS $TMPDIR 为 APFS）后实测单次调用
# 665ms→464ms、整用例 939ms→703ms（约 −25%）。FAST_STAGE=0 关闭暂存。
FAST_STAGE := env("FAST_STAGE", "1")
fast_stage := if FAST_STAGE == "" { "1" } else { FAST_STAGE }
# 快速暂存目录：Linux/macOS 用 /tmp（或 $TMPDIR）；Windows 必须落在仓库内——
# just 的 absolute_path() 会把 "/tmp" 展开成 "C:\tmp"（不存在，stage-yh 的 cp 会失败），
# 而且 Windows 上的编译器只能编仓库目录里的项目，workdir 在 %TEMP% 会报
# 「无法创建构建目录」。
tmpdir := if host_os == "windows" { root + "/tmp" } else if env("TMPDIR", "") == "" { "/tmp" } else { env("TMPDIR", "/tmp") }
run_id := env("GITHUB_RUN_ID", "")
# 每个 worktree + 每个 CI run 独占一个快速目录：
#   - 同机并发跑多个 run 时共用 /tmp/yh-fast 会让 stage-yh 互相覆盖（release 与
#     分支门同时跑时出现过 selfhost 探针读错二进制）；
#   - 同一台机器上的多个 git worktree 也共享 $TMPDIR，共用 yh-fast 会把 staged
#     编译器与 darwin-sdk 软链指向别的工作区（实测 llvm-2 的 just test 跑到了
#     llvm-3 的二进制上，报出与本仓库无关的语料失败）。用仓库路径短哈希区分。
# 反引号里拿不到 just 变量（本 justfile 的 shell 带 -u），所以按平台写死解释器名：
# Windows 用 python（python3 常是 Store 占位符），其他平台用 python3。
worktree_tag := if host_os == "windows" { `printf '%s' "{{root}}" | python -c "import hashlib,sys;print(hashlib.sha256(sys.stdin.read().encode()).hexdigest()[:8])"` } else { `printf '%s' "{{root}}" | python3 -c "import hashlib,sys;print(hashlib.sha256(sys.stdin.read().encode()).hexdigest()[:8])"` }
FAST_DIR := env("FAST_DIR", tmpdir + "/yh-fast-" + worktree_tag + (if run_id == "" { "" } else { "-" + run_id }))
fast_dir := if FAST_DIR == "" { tmpdir + "/yh-fast-" + worktree_tag } else { FAST_DIR }
# 一律用绝对路径：harness 里 subprocess 不带 cwd，相对路径不会走 PATH 查找。
yh_run := if fast_stage == "1" { absolute_path(fast_dir + yh_ext) } else { yh_abs }
# 一律用绝对路径：harness 里 subprocess 不带 cwd，相对路径不会走 PATH 查找。
# --workdir 必须 quote()：Windows 路径带反斜杠，直接拼进 recipe 会被 sh 当成转义
# 符吃掉，于是 Python 收到 `C:UsersAdministrator...` 这种相对路径，在仓库根下
# 建出一个 `UsersAdministratorAppDataLocalTempyh-fast-…` 垃圾目录（2026-11-03 实测）。
run_work_flag := if fast_stage == "1" { "--workdir " + quote(absolute_path(fast_dir + "/yh-run-work")) } else { "" }
modcheck_work_flag := if fast_stage == "1" { "--workdir " + quote(absolute_path(fast_dir + "/modcheck")) } else { "" }

# 构建缓存根（2026-10-28）：缺省用项目内 compiler/.build；显式 BUILD_CACHE
# （或环境变量 YH_BUILD_CACHE）时，整套缓存树（targets/check 与 asm/obj/...）
# 落到该目录。同一台机器的多个 worktree 各指一处即可互不覆盖；默认可执行
# 文件仍在 compiler/.build，缓存位置不改变产物位置。
BUILD_CACHE := env("YH_BUILD_CACHE", "")
build_cache := if BUILD_CACHE == "" { "" } else { absolute_path(BUILD_CACHE) }
# 门禁脚本按项目内 .build 布局断言，统一在本 justfile 内清空该变量；
# 需要缓存的 build/dev 再显式传给编译器。
# 用 `export … := ""` 而不是裸 `unexport`：空值对编译器等价于未设置（olen==0 走缺省），
# 而容器内的 Ubuntu just 不认裸 `unexport`（release rc.2 的 linux job 就死在这一行）。
export YH_BUILD_CACHE := ""

# COMPILER_OPT：编译器自身的 LLVM 优化级（0/2）。默认 2 是 2026-12-05 的实测选择：
# 同一份源码的 O2 候选在 4.39 MB 语法语料上 1.03 s（O0 2.56–3.01 s），
# yh-run 全量 4.95 s（O0 12.24 s）；代价是冷编 7.7 s → 15 s。
# 发布候选的 O2 固定点由 tests/selfhost/bootstrap/native-selfhost.py 单独验证。
COMPILER_OPT := env("YH_COMPILER_OPT", "2")
compiler_opt := if COMPILER_OPT == "" { "2" } else { COMPILER_OPT }

# SELFHOST_WORKDIR/SELFHOST_KEEP 供 Release CI 保留 cc4 自举候选：
#   just selfhost-native SELFHOST_KEEP=1 SELFHOST_WORKDIR=dist/selfhost
# 默认不保留，保持日常门临时目录/清理行为。
SELFHOST_KEEP := env("SELFHOST_KEEP", "0")
selfhost_keep := if SELFHOST_KEEP == "" { "0" } else { SELFHOST_KEEP }
selfhost_keep_flag := if selfhost_keep == "1" { "--keep" } else { "" }
SELFHOST_WORKDIR := env("SELFHOST_WORKDIR", "")
selfhost_work_flag := if SELFHOST_WORKDIR == "" { if fast_stage == "1" { "--workdir " + quote(absolute_path(fast_dir + "/selfhost")) } else { "" } } else { "--workdir " + quote(absolute_path(SELFHOST_WORKDIR)) }

# ci-gate 的自举工作目录（cc2/cc3/cc4 落在这里）：相对 root 解析，
# --workdir 需要绝对路径。release-asset 从这里取 cc4 打包。
selfhost_dist := root + "/tmp/selfhost-dist"
# KEEP=1：ci-gate 保留 selfhost_dist 里的自举候选；发布流水线必须开，
# 分支门保持关闭（跑完即清，不占 runner 磁盘）。
KEEP := env("KEEP", "0")
keep := if KEEP == "" { "0" } else { KEEP }

# SKIP_CORPUS=1：同一轮里 just test 已经跑过等价语料时，省掉自举门里重复的
# 那遍（约 1 分钟）。默认 0——门保持最严，重复跑一遍不省。
SKIP_CORPUS := env("SKIP_CORPUS", "0")
skip_corpus := if SKIP_CORPUS == "" { "0" } else { SKIP_CORPUS }
corpus_flag := if skip_corpus == "1" { "--skip-corpus" } else { "" }

# 自举专项门并行数：默认 4。各门内部还有自己的并发（模块 worker / 用例），
# 过高会增加 CPU 与内存争用；SELFHOST_GATES_JOBS=1 可恢复串行。
SELFHOST_GATES_JOBS := env("SELFHOST_GATES_JOBS", "4")
selfhost_gates_jobs := if SELFHOST_GATES_JOBS == "" { "4" } else { SELFHOST_GATES_JOBS }

# LL10：x86_64 LLVM 语料与原生连续自举门。只在 Linux/x86_64 启动；
# A 由 ARM64 种子经 qemu 交叉生成，B/C/D 均直接原生运行。
LLVM_TARGET := env("LLVM_TARGET", "x86_64-unknown-linux-gnu")
LLVM_JOBS := env("LLVM_JOBS", "2")
llvm_jobs := if LLVM_JOBS == "" { "2" } else { LLVM_JOBS }
llvm_run_flags := "--backend llvm --target " + LLVM_TARGET

# 内嵌静态 LLVM：开关（auto/1/0）与宿主架构。宿主只按**种子文件名**判定，
# 因为 SEED_ARCH 随宿主架构而 SEED 可被显式覆盖（x86_64 宿主上默认种子里
# 没有 x64 后端，必须显式用 bin/yh-linux-arm64，此时产物是 aarch64 ELF）。
# replace() 判断等价旧 Makefile 的 $(findstring ...)：把命中串替换后与自身
# 比较，相同说明没命中。
seed_file := file_name(seed)
seed_has_arm := if replace(seed_file, "arm64", "") == seed_file { if replace(seed_file, "aarch64", "") == seed_file { "0" } else { "1" } } else { "1" }
seed_has_x64 := if replace(seed_file, "x64", "") == seed_file { "0" } else { "1" }
seed_has_darwin_arm := if replace(seed_file, "darwin-arm64", "") == seed_file { "0" } else { "1" }
seed_llvm_host := if host_os == "linux" { if seed_has_arm == "1" { "linux-aarch64" } else if seed_has_x64 == "1" { "linux-x86_64" } else { "" } } else if host_os == "macos" { if seed_has_darwin_arm == "1" { "darwin-aarch64" } else { "" } } else if host_os == "windows" { if seed_has_x64 == "1" { "windows-x86_64" } else { "" } } else { "" }
# 种子文件名不带平台标记时（过渡期自举桥产出的根目录 yh、或显式 SEED=./yh），
# 按**构建宿主**选固定闭包：桥第 2 代的自举链接必须带内嵌桥归档，否则报
# lld_bridge 的未定义符号（2026-11-03 WSL 实测）。显式平台种子仍以文件名为准。
host_llvm_host := if host_os == "linux" { if cpu == "aarch64" { "linux-aarch64" } else if cpu == "arm64" { "linux-aarch64" } else { "linux-x86_64" } } else if host_os == "macos" { "darwin-aarch64" } else if host_os == "windows" { "windows-x86_64" } else { "" }
llvm_host := if seed_llvm_host == "" { host_llvm_host } else { seed_llvm_host }
YH_LLVM_HOST := env("YH_LLVM_HOST", "auto")
llvm_mode := if YH_LLVM_HOST == "1" { "require" } else if YH_LLVM_HOST == "0" { "off" } else { "auto" }
llvm_host_flags := if llvm_host == "" { "" } else { "--llvm-host " + llvm_host + " --llvm-mode " + llvm_mode }

# LLVM 闭包缓存根：显式 YH_LLVM_CACHE 优先，否则项目外的用户缓存
# （macOS ~/Library/Caches/yh/llvm-migration；由 tools/llvm_cache.py 解析），
# 再否则复用同一 Git 仓库主 worktree 的缓存（见 tools/llvm_cache.py）。
cache_env := env("YH_LLVM_CACHE", "")
cache_root := if cache_env == "" { if host_os == "windows" { `python tools/llvm_cache.py 2>/dev/null || echo %LOCALAPPDATA%/yh/llvm-migration` } else { `tools/py tools/llvm_cache.py 2>/dev/null || echo "$HOME/Library/Caches/yh/llvm-migration"` } } else { cache_env }
# 闭包根同时导出给清单的 ${YH_LLVM_ROOT} 展开：不再靠 tmp 软链，
# 新 worktree / 换缓存目录都只改这一个环境变量。
export YH_LLVM_ROOT := cache_root
export YH_LLVM_CACHE := cache_root

# Windows 导入库（kernel32.lib + yh_chkstk.obj）：.lib 不入库，按需生成到闭包
# 缓存根；导出给所有配方，使暂存副本（FAST_DIR/yh）也能定位 SDK。
# 非 Windows 宿主为空串：编译器与工具都把「已设为空」「当未设置处理」。
windows_sdk := cache_root + "/windows-sdk"
export YH_WINDOWS_SDK := if host_os == "windows" { windows_sdk } else { "" }

# Windows 的默认 locale 是 GBK，而门禁脚本都用 text=True 读编译器输出；
# 强制 Python UTF-8 模式，避免中文诊断在子进程管道里解码失败。
export PYTHONUTF8 := "1"

# ANTLR 参考语法门：需要 Java + antlr jar。Windows 宿主默认关闭（与 CI 口径一致：
# 参考层不是每台机器都具备的前置），显式 YH_ANTLR=1 可强制运行。
ANTLR := env("YH_ANTLR", if host_os == "windows" { "0" } else { "1" })
antlr := if ANTLR == "" { if host_os == "windows" { "0" } else { "1" } } else { ANTLR }

# Darwin 测试/自举统一使用随编译器分发的 SDK stub；显式 SDKROOT 仍优先。
# 固定 SDK 一旦准备好，就用它记录里的 SDKROOT：自举闭包末尾的 -lc++ 只能由
# 宿主真实 SDK 解析（bundled stub 不含 libc++）。SDKROOT 为空串时编译器按
# 「未设置」处理（compiler/build/darwin_link.yh 的 root_len == 0 分支）。
sdkroot := if host_os == "macos" { `tools/py -c 'import json,os,subprocess,sys
cache = subprocess.check_output([sys.executable, "tools/llvm_cache.py"], text=True).strip()
record = os.path.join(cache, "darwin-sdk", "sdk-darwin-aarch64", "host.json")
print(json.load(open(record))["sdk_root"] if os.path.isfile(record) else "")' 2>/dev/null || true` } else { "" }
export SDKROOT := sdkroot
darwin_sdk := if host_os == "macos" { absolute_path("vendor/darwin-sdk") } else { "" }
export YH_DARWIN_SDK := darwin_sdk

# 安装位置；DESTDIR 用作打包根（just install DESTDIR=/tmp/root PREFIX=/usr）。
PREFIX := env("PREFIX", "/usr/local")
prefix := if PREFIX == "" { "/usr/local" } else { PREFIX }
DESTDIR := env("DESTDIR", "")
destdir := DESTDIR
INSTALL := env("INSTALL", "install")
install_prog := if INSTALL == "" { "install" } else { INSTALL }
prefix_root := destdir + prefix

# 每平台专项门的命令：变量替旧 Makefile 里的条件赋值。
# 编译器路径一律经 quote()：Windows 的绝对路径带反斜杠与盘符，裸拼进 shell 会被
# bash 吃掉反斜杠（`C:\Users\...` → `C:Users...`），门禁报 FileNotFoundError。
runtime_test := if llvm_host == "darwin-aarch64" { py + " " + quote(root) + "/tests/selfhost/darwin/llvm-darwin-runtime.py --compiler-path " + quote(yh_run) } else if llvm_host == "linux-x86_64" { py + " " + quote(root) + "/tests/selfhost/gates/runtime-memory.py --compiler-path " + quote(yh_run) + " --llvm-x64" } else if llvm_host == "linux-aarch64" { py + " " + quote(root) + "/tests/selfhost/linux-arm64/llvm-linux-arm64.py --compiler-path " + quote(yh_run) } else { py + " " + quote(root) + "/tests/selfhost/gates/runtime-memory.py --compiler-path " + quote(yh_run) }
# link-cache 探针依赖 yh-stats 的 asm/link 计数，随统计机制一并移除（2026-11-10）。
cache_test := if llvm_host == "darwin-aarch64" { py + " " + quote(root) + "/tests/selfhost/darwin/llvm-darwin-cache.py --compiler-path " + quote(yh) } else if host_os == "windows" { "true" } else { py + " " + quote(root) + "/tests/selfhost/cache/llvm-cache.py --compiler-path " + quote(yh) + (if llvm_host == "linux-aarch64" { " --target aarch64-unknown-linux-gnu" } else { "" }) }
modcheck_flags := if llvm_host == "" { "" } else { "--backend llvm" }
selfhost_flags_test := if llvm_host == "darwin-aarch64" { py + " " + quote(root) + "/tests/selfhost/darwin/llvm-darwin-selfhost-flags.py --compiler-path " + quote(yh_run) } else { "true" }
# 链接死代码回收门（J6-L1）：Darwin 缺省 -dead_strip 生效、可回退、进链接键。
dead_strip_test := if llvm_host == "darwin-aarch64" { py + " " + quote(root) + "/tests/selfhost/darwin/darwin-dead-strip.py --compiler-path " + quote(yh_run) } else { "true" }

# CI 门禁的平台专项门（ci-gate 用）：只列 test/selfhost-native 没覆盖到的平台门。
#   Linux/x86_64  → test-llvm（LLVM O0/O2 全门）
#   Linux/AArch64 → Windows 目标编译侧（需要 CI 装的 clang/llvm-18）
#   Darwin/ARM64  → test-llvm-darwin
#   Windows/x64   → 语料交叉编译 + 本机执行
# linux-aarch64 的 test-llvm-linux-arm64 与 selfhost-native 的 runtime_test 是
# 同一脚本同一参数，不在这里重复列。
platform_gate := if host_os == "linux" {
    if seed_arch == "x64" { "test-llvm" } else { "test-windows-sdk test-windows-target test-windows-abi test-windows-corpus" }
} else if host_os == "macos" {
    "test-llvm-darwin"
} else if host_os == "windows" {
    "test-windows-corpus run-windows-corpus"
} else {
    ""
}

# 默认目标：增量构建（未变模块由编译器自身缓存命中，不删 .build）。
default: dev

# _prepare_windows_sdk：Windows 宿主构建/测试前保证导入库已生成（否则种子链接
# yh.exe 与用户程序都会报找不到 kernel32.lib）。平台专属目标：非 Windows 是空
# 实现，不再每次构建都跑一条 shell 判断。
[private, windows]
_prepare_windows_sdk:
    "{{ py }}" "{{ root }}/tools/windows-sdk.py" generate >/dev/null

[private, unix]
_prepare_windows_sdk:

# build：强制冷编（清除 compiler/.build 与 BUILD_CACHE，从种子完整重编）。
build: _prepare_windows_sdk
    rm -rf "{{ root }}/compiler/.build"
    @if [ -n "{{ build_cache }}" ]; then rm -rf "{{ build_cache }}"; fi
    YH_BUILD_CACHE="{{ build_cache }}" {{ py }} "{{ root }}/tools/seed-build.py" --compiler "{{ seed_abs }}" --project "{{ root }}/compiler" --output "{{ yh }}" --opt-level {{ compiler_opt }} {{ llvm_host_flags }}

# dev：开发迭代用增量构建。与 build 的差别是不删除 .build / BUILD_CACHE，
# 让编译器自己的对象/IR 缓存命中未变模块；只用于本地迭代，
# 不用于种子候选与固定点验收（那些必须冷编）。
dev: _prepare_windows_sdk
    YH_BUILD_CACHE="{{ build_cache }}" {{ py }} "{{ root }}/tools/seed-build.py" --compiler "{{ seed_abs }}" --project "{{ root }}/compiler" --output "{{ yh }}" --opt-level {{ compiler_opt }} {{ llvm_host_flags }}

# fetch-seed：从最新 GitHub Release 下载当前平台种子（写入 bin/...）。
# 私有仓库需要 GITHUB_REPOSITORY 与 GH_TOKEN/GITHUB_TOKEN；
# 种子不入库（2026-10-21 起不再使用 Git LFS），任何平台首次构建前执行。
fetch-seed:
    {{ py }} "{{ root }}/tools/fetch-release-seed.py" --platform {{ seed_platform }}

# _llvm_host_guard：种子必须带本平台固定 LLVM 宿主，否则后面无从准备。
[private]
_llvm_host_guard:
    @test -n "{{ llvm_host }}" || { echo "错误: 当前种子 {{ seed }} 没有对应的固定 LLVM SDK"; exit 1; }

# _llvm_host_prepare：按宿主平台选准备器（Darwin / Linux / Windows 各一份实现）。
[private, macos]
_llvm_host_prepare:
    {{ py }} "{{ root }}/tools/llvm-darwin-host.py" prepare --host "{{ llvm_host }}" --jobs {{ llvm_jobs }}

[private, linux]
_llvm_host_prepare:
    {{ py }} "{{ root }}/tools/llvm-host.py" prepare --host "{{ llvm_host }}"

[private, windows]
_llvm_host_prepare:
    {{ py }} "{{ root }}/tools/llvm-windows-closure.py" build --jobs {{ llvm_jobs }}

# llvm-host：准备内嵌静态 LLVM 宿主（桥归档 + 宿主可执行文件 + 身份记录）。
# 首次需要联网取固定 SDK；之后只用缓存包，可离线重跑。
llvm-host: _llvm_host_guard _llvm_host_prepare

# bootstrap：准备固定 LLVM 宿主（幂等）后冷编，首次/换机的一条命令。
bootstrap: llvm-host build

# _seed_copy：把刚构建的 yh 原子覆盖入库种子（先写 .tmp 再 mv）。
[private]
_seed_copy:
    @cp -f "{{ yh }}" "{{ seed_dest_abs }}.tmp"
    @mv -f "{{ seed_dest_abs }}.tmp" "{{ seed_dest_abs }}"

# _seed_sign：macOS 重新 ad-hoc 签名；Linux 与 Windows 是空实现。
[private, macos]
_seed_sign:
    @codesign -s - -f "{{ seed_dest_abs }}" 2>/dev/null || true

[private, linux]
_seed_sign:

[private, windows]
_seed_sign:

# _seed_hash：写种子同名 SHA-256 记录（各平台一致）。
[private]
_seed_hash:
    @{{ py }} "{{ root }}/tools/selfhost_snapshot_gate.py" --write-seed-hash "{{ seed_dest_abs }}"

# _seed_windows_sdk：Windows 导入库随种子一起分发；其它平台是空实现。
[private, windows]
_seed_windows_sdk:
    @rm -rf "{{ root }}/bin/windows-sdk"
    @cp -R "{{ windows_sdk }}" "{{ root }}/bin/windows-sdk"

[private, unix]
_seed_windows_sdk:

# seed：滚种子——把刚构建并验证过的 yh 覆盖入库种子。
# 只应在 just test 与 just selfhost-native 全绿后执行（不作为依赖，
# 防止未验证产物污染种子）。平台专属步骤按依赖顺序排：拷贝 → 签名 → 哈希 → 分发。
seed: _seed_copy _seed_sign _seed_hash _seed_windows_sdk
    @echo "宿主平台种子已更新：{{ seed_dest }}"

# _install_platform：平台专属安装物。Darwin 装静态 SDK，Windows 装导入库
# （编译器按 <exe>/windows-sdk/lib 查找），Linux 没有额外文件。
[private, macos]
_install_platform:
    {{ install_prog }} -d "{{ prefix_root }}/share/yh/darwin-sdk/usr/lib"
    {{ install_prog }} -m644 vendor/darwin-sdk/usr/lib/libSystem.tbd "{{ prefix_root }}/share/yh/darwin-sdk/usr/lib/"
    {{ install_prog }} -m644 vendor/darwin-sdk/SDKSettings.json vendor/darwin-sdk/manifest.json vendor/darwin-sdk/README.md "{{ prefix_root }}/share/yh/darwin-sdk/"

[private, windows]
_install_platform:
    rm -rf "{{ prefix_root }}/bin/windows-sdk"
    mkdir -p "{{ prefix_root }}/bin/windows-sdk"
    cp -R "{{ windows_sdk }}/." "{{ prefix_root }}/bin/windows-sdk/"

[private, linux]
_install_platform:

# install：安装到 PREFIX（DESTDIR 用作打包根）。平台专属文件由 _install_platform 负责。
install: dev _install_platform
    #!/usr/bin/env bash
    set -euo pipefail
    {{ install_prog }} -d "{{ prefix_root }}/bin"
    {{ install_prog }} -m755 "{{ yh }}" "{{ prefix_root }}/bin"
    {{ install_prog }} -d "{{ prefix_root }}/share/yh/libs"
    (
      cd "{{ root }}/libs"
      find . -path './cli/test' -prune -o -path './tmp' -prune -o -type f \( -name '*.yh' -o -name 'project.toml' \) -print | while read -r f; do
        d="{{ prefix_root }}/share/yh/libs/$(dirname "$f")"
        {{ install_prog }} -d "$d"
        {{ install_prog }} -m644 "$f" "$d"
      done
    )

# _uninstall_platform：删除平台专属安装物（与 _install_platform 对称）。
[private, macos]
_uninstall_platform:
    rm -rf "{{ prefix_root }}/share/yh/darwin-sdk"

[private, windows]
_uninstall_platform:
    rm -rf "{{ prefix_root }}/bin/windows-sdk"

[private, linux]
_uninstall_platform:

# uninstall：卸载（与 install 对称）。
uninstall: _uninstall_platform
    rm -f "{{ prefix_root }}/bin/yh"
    rm -rf "{{ prefix_root }}/share/yh/libs"

# _stage_darwin_sdk：快速暂存目录里补 Darwin SDK 软链（其它平台为空实现）。
[private, macos]
_stage_darwin_sdk:
    @if [ "{{ fast_stage }}" = "1" ]; then mkdir -p "{{ fast_dir }}"; ln -sfn "{{ root }}/vendor/darwin-sdk" "{{ fast_dir }}/darwin-sdk"; fi

[private, linux]
_stage_darwin_sdk:

[private, windows]
_stage_darwin_sdk:

# stage-yh：把 yh 复制到快速暂存目录（FAST_STAGE=0 时退化为空操作）。
# 先写 .tmp 再 mv，避免并发读到半个 70MB 二进制。
[private]
stage-yh: dev _stage_darwin_sdk
    @if [ "{{ fast_stage }}" = "1" ]; then mkdir -p "{{ fast_dir }}"; cp -f "{{ yh }}" "{{ yh_run }}.tmp" && mv -f "{{ yh_run }}.tmp" "{{ yh_run }}"; fi
    @YH_STAGE_PATH="{{ yh_run }}" {{ py }} -c "import os;p=os.environ['YH_STAGE_PATH'];st=os.stat(p);print(f'编译器: {p} {st.st_size} bytes mtime={int(st.st_mtime)}')" 

# test：三层回归——ANTLR 参考语法 + 编译器语法模式 + 运行语义语料。
# 语料门的编译器一律用暂存副本 yh_run；ANTLR 层在单进程内解析，不需要编译器。
test: stage-yh
    @if [ "{{ antlr }}" = "1" ]; then {{ py }} "{{ root }}/tests/yh/check.py"; else echo "跳过 ANTLR 参考语法层（YH_ANTLR={{ antlr }}）"; fi
    YH_CACHE=off {{ py }} "{{ root }}/tests/yh/check.py" --compiler --compiler-path "{{ yh_run }}"
    YH_CACHE=off {{ py }} "{{ root }}/tests/yh-run/check.py" --compiler "{{ yh_run }}" {{ run_work_flag }}
    YH_CACHE=off {{ py }} "{{ root }}/tests/modules/test-check.py" --compiler-path "{{ yh_run }}"
    YH_CACHE=off {{ py }} "{{ root }}/tests/build-cache/check.py" --compiler-path "{{ yh_run }}"
    {{ py }} "{{ root }}/tests/build-stamp/check.py" --compiler "{{ yh_run }}"
    YH_CACHE=off {{ py }} "{{ root }}/tests/modules/opt-level.py" --compiler-path "{{ yh_run }}" --workdir "{{ root }}/tmp/dep-opt"
    @cd "{{ root }}/libs" && YH_CACHE=off "{{ yh_run }}" test --timeout 60
    YH_CACHE=off {{ py }} "{{ root }}/tools/compiler-tests.py" --compiler-path "{{ yh_run }}"
    YH_CACHE=off {{ py }} "{{ root }}/tests/fmt/interp.py" --compiler "{{ yh_run }}" --stdlib "{{ root }}/libs" --workdir "{{ root }}/tmp/fmt-interp"
    {{ py }} "{{ root }}/tests/selfhost/cache/llvm-global-cache.py" --compiler-path "{{ yh_run }}"
    YH_CACHE=off {{ py }} "{{ root }}/tests/tools/yh-code-stats/check.py"
    YH_CACHE=off {{ py }} "{{ root }}/tests/tools/yh-codeflow/check.py"
    YH_CACHE=off {{ py }} "{{ root }}/tests/tools/arch-audit/check.py"
    {{ py }} "{{ root }}/tools/memory-seam.py"
    {{ py }} "{{ root }}/tests/tools/docs-links/check.py"
    {{ py }} "{{ root }}/tests/tools/version-check/check.py"
    {{ py }} "{{ root }}/tests/tools/message-format-json/check.py" --compiler "{{ yh_run }}"
    {{ py }} "{{ root }}/tests/tools/agent-text-audit/check.py"
    {{ py }} "{{ root }}/tests/tools/doc-comment-check/check.py"
    {{ py }} "{{ root }}/tests/tools/yh-style-check/check.py"
    {{ py }} "{{ root }}/tests/tools/front-coupling/check.py"
    {{ py }} "{{ root }}/tests/tools/parallel-gates/check.py"
    {{ py }} "{{ root }}/tests/judge/check.py"
    YH_CACHE=off {{ py }} "{{ root }}/tests/tools/front-syntax/check.py" --compiler "{{ yh_run }}"
    YH_CACHE=off {{ py }} "{{ root }}/tests/tools/front-full/check.py" --compiler "{{ yh_run }}"

# safety：编译器内存安全门。test 已含 memory-seam；bounds + fuzz + debug allocator 真实编译。
safety: test bounds allocator
    YH_CACHE=off {{ py }} "{{ root }}/tests/tools/fuzz/check.py" --compiler-path "{{ yh_run }}" --cases 1000 --full 20 --project-cases 100 --iface-cases 20 --link-cases 5
    YH_MEMORY_DEBUG=1 "{{ yh_run }}" --version >/dev/null
    YH_CACHE=off YH_MEMORY_DEBUG=1 "{{ yh_run }}" "{{ root }}/tests/yh-run/run/defer-lifo.yh" -o "{{ root }}/tmp/safety-defer" >/dev/null

# bounds：checked 编译档。数组/切片下标越界必须在运行期转为稳定诊断。
bounds: stage-yh
    @mkdir -p "{{ root }}/tmp/checked"
    YH_CACHE=off "{{ yh_run }}" --sanitize=bounds "{{ root }}/tests/security/bounds-oob.yh" -o "{{ root }}/tmp/checked/oob"
    @if "{{ root }}/tmp/checked/oob" >"{{ root }}/tmp/checked/oob.log" 2>&1; then \
        echo "checked 模式未拦截越界"; cat "{{ root }}/tmp/checked/oob.log"; exit 1; \
    fi
    @grep -q "bounds-oob.yh:.*错误: 数组或切片下标越界" "{{ root }}/tmp/checked/oob.log" || { cat "{{ root }}/tmp/checked/oob.log"; exit 1; }
    YH_CACHE=off "{{ yh_run }}" --sanitize=bounds "{{ root }}/tests/security/null-oob.yh" -o "{{ root }}/tmp/checked/null"
    @if "{{ root }}/tmp/checked/null" >"{{ root }}/tmp/checked/null.log" 2>&1; then \
        echo "checked 模式未拦截空指针"; cat "{{ root }}/tmp/checked/null.log"; exit 1; \
    fi
    @grep -q "null-oob.yh:.*错误: 空指针解引用" "{{ root }}/tmp/checked/null.log" || { cat "{{ root }}/tmp/checked/null.log"; exit 1; }
    YH_CACHE=off "{{ yh_run }}" --sanitize=bounds "{{ root }}/tests/security/slice-range-oob.yh" -o "{{ root }}/tmp/checked/range"
    @if "{{ root }}/tmp/checked/range" >"{{ root }}/tmp/checked/range.log" 2>&1; then \
        echo "checked 模式未拦截切片区间"; cat "{{ root }}/tmp/checked/range.log"; exit 1; \
    fi
    @grep -q "slice-range-oob.yh:.*错误: 切片范围超出长度" "{{ root }}/tmp/checked/range.log" || { cat "{{ root }}/tmp/checked/range.log"; exit 1; }
    YH_CACHE=off "{{ yh_run }}" --sanitize=bounds "{{ root }}/tests/security/bounds-ok.yh" -o "{{ root }}/tmp/checked/ok"
    "{{ root }}/tmp/checked/ok"
    @if YH_CACHE=off "{{ yh_run }}" --sanitize=bounds "{{ root }}/tests/security/stack-escape-reject.yh" -o "{{ root }}/tmp/checked/reject" >"{{ root }}/tmp/checked/reject.log" 2>&1; then \
        echo "checked 模式未拒绝栈逃逸"; exit 1; \
    fi
    @grep -q "拒绝返回局部栈地址" "{{ root }}/tmp/checked/reject.log" || { cat "{{ root }}/tmp/checked/reject.log"; exit 1; }
    @echo "checked 边界门通过"

# allocator：默认分配器校验 double free 与尾部越界写。
allocator: stage-yh
    @cd "{{ root }}/tests/security/allocator-double-free" && rm -rf .build && YH_CACHE=off YH_STDLIB="{{ root }}/libs" "{{ yh_run }}" build >/dev/null
    @if "{{ root }}/tests/security/allocator-double-free/.build/allocator_double_free" >"{{ root }}/tmp/allocator-double-free.log" 2>&1; then \
        echo "默认分配器未拒绝 double free"; cat "{{ root }}/tmp/allocator-double-free.log"; exit 1; \
    fi
    @grep -q "invalid free" "{{ root }}/tmp/allocator-double-free.log" || { cat "{{ root }}/tmp/allocator-double-free.log"; exit 1; }
    @cd "{{ root }}/tests/security/allocator-canary" && rm -rf .build && YH_CACHE=off YH_STDLIB="{{ root }}/libs" "{{ yh_run }}" build >/dev/null
    @if "{{ root }}/tests/security/allocator-canary/.build/allocator_canary" >"{{ root }}/tmp/allocator-canary.log" 2>&1; then \
        echo "默认分配器未发现越界写"; cat "{{ root }}/tmp/allocator-canary.log"; exit 1; \
    fi
    @grep -q "invalid free" "{{ root }}/tmp/allocator-canary.log" || { cat "{{ root }}/tmp/allocator-canary.log"; exit 1; }
    @echo "默认分配器校验门通过"

# benchmark-checked：默认 checked 与 YH_CHECKED=0 的生成程序基准。
benchmark-checked: stage-yh
    {{ py }} "{{ root }}/tools/checked-benchmark.py" --compiler "{{ yh_run }}" --runs 9 --opt 0

# asan：B 路。用 --emit-llvm 输出，经 opt 的 asan pass 插桩，再用系统 clang 链接独立 ASan 编译器。
asan: stage-yh
    {{ py }} "{{ root }}/tools/asan-build.py" --compiler "{{ yh_run }}" --project "{{ root }}/compiler" --output "{{ root }}/tmp/yh-asan" --smoke

# safety-asan-user：A 路单文件冒烟。越界程序必须在 ASan 下产生报告。
safety-asan-user: stage-yh
    @mkdir -p "{{ root }}/tmp/asan-user"
    YH_CACHE=off "{{ yh_run }}" --sanitize=address "{{ root }}/tests/security/asan-stack-oob.yh" -o "{{ root }}/tmp/asan-user/oob"
    @if ASAN_OPTIONS=detect_leaks=0 "{{ root }}/tmp/asan-user/oob" >"{{ root }}/tmp/asan-user/out.log" 2>&1; then \
        echo "ASan 未拦截越界"; exit 1; \
    fi
    @grep -q "AddressSanitizer" "{{ root }}/tmp/asan-user/out.log" || { cat "{{ root }}/tmp/asan-user/out.log"; exit 1; }
    YH_CACHE=off "{{ yh_run }}" --sanitize=address "{{ root }}/tests/security/asan-stack-escape.yh" -o "{{ root }}/tmp/asan-user/escape"
    @if ASAN_OPTIONS=detect_leaks=0:detect_stack_use_after_return=1 "{{ root }}/tmp/asan-user/escape" >"{{ root }}/tmp/asan-user/escape.log" 2>&1; then \
        echo "ASan 未拦截栈逃逸"; exit 1; \
    fi
    @grep -q "stack-use-after-return" "{{ root }}/tmp/asan-user/escape.log" || { cat "{{ root }}/tmp/asan-user/escape.log"; exit 1; }
    @echo "ASan 用户程序门通过"

# ubsan：UBSan 插桩 C/C++ 桥和 UBSan runtime；yh 模块本身不插桩。
ubsan: stage-yh
    {{ py }} "{{ root }}/tools/ubsan-build.py" --compiler "{{ yh_run }}" --project "{{ root }}/compiler" --output "{{ root }}/tmp/yh-ubsan" --smoke

# safety-ubsan：UBSan 编译器 + 小规模 fuzz，验证 C/C++ 桥的 UBSan 覆盖。
safety-ubsan: ubsan
    UBSAN_OPTIONS=halt_on_error=1 YH_CACHE=off {{ py }} "{{ root }}/tests/tools/fuzz/check.py" --compiler-path "{{ root }}/tmp/yh-ubsan" --cases 200 --full 5 --project-cases 20 --iface-cases 20 --link-cases 5

# safety-asan：B 路 ASan 编译器 + A 路单文件冒烟 + 小规模 fuzz。
safety-asan: asan safety-asan-user
    ASAN_OPTIONS=detect_leaks=0:detect_stack_use_after_return=1 YH_CACHE=off {{ py }} "{{ root }}/tests/tools/fuzz/check.py" --compiler-path "{{ root }}/tmp/yh-asan" --cases 200 --full 5 --project-cases 20 --iface-cases 20 --link-cases 5

# judge：第一次会建 worktree 并各编一次；之后复用 tmp/judge 缓存。
# judge：历史父/修复二进制红绿判据（缺种子失败）。
judge:
    {{ py }} "{{ root }}/tests/judge/run.py" --all --require

# judge-audit：基线之后的新 fix 必须有已验证判据。
judge-audit:
    {{ py }} "{{ root }}/tools/judge-corpus.py" --check

# judge-invariants：11 条不变量的证据分级与 gap 审计。
judge-invariants:
    {{ py }} "{{ root }}/tools/judge-invariants.py" --check

# judge-model：缓存状态机 + parser/类型核心的模型检查。
judge-model:
    {{ py }} "{{ root }}/tests/judge/model/cache_atomicity.py"
    {{ py }} "{{ root }}/tests/judge/model/parser_type_core.py"

# judge-deletion：删除候选与源码/对象/二进制三种大小的只读审计。
judge-deletion:
    {{ py }} "{{ root }}/tools/judge-deletion.py"

# judge-perf：整个编译器 workload：no-change A/B + cold build。
judge-perf:
    {{ py }} "{{ root }}/tools/judge-perf.py" --workload all --rounds 3

# judge-memory：3000/6000 函数峰值 RSS 回归门。
judge-memory:
    {{ py }} "{{ root }}/tests/judge/memory.py" --compiler "{{ root }}/yh"


# verify：判据闭环 + 三层回归 + 性能 A/B。
verify: judge-audit judge-invariants judge-model judge
    @just -d "{{ root }}" test
    @just -d "{{ root }}" judge-perf
    @just -d "{{ root }}" judge-memory
    @echo "verify: 判据闭环、回归、性能 A/B 与内存门全绿"

# verify-full：verify + 自举两代固定点。
verify-full: verify
    @just -d "{{ root }}" selfhost-native

# front-shadow：S4-2 影子门全语料——`check.full` 从语法节点重算表达式语义，
# 与 parse 注解逐字段比对；不一致即构建失败。迁移期专用（`just test` 里的
# front-full 只覆盖夹具形状，这里跑全部语料与标准库）。
front-shadow: stage-yh
    YH_AST_FULL_CHECK=1 YH_AST_FULL_FILL=1 YH_CACHE=off {{ py }} "{{ root }}/tests/yh-run/check.py" --compiler "{{ yh_run }}" {{ run_work_flag }}
    @cd "{{ root }}/libs" && YH_AST_FULL_CHECK=1 YH_AST_FULL_FILL=1 YH_CACHE=off "{{ yh_run }}" check

# fuzz：确定性变异门（1000 语法 + 20 完整编译）。
fuzz:
    {{ py }} "{{ root }}/tests/tools/fuzz/check.py" --compiler-path "{{ yh }}" --cases 1000 --full 20 --project-cases 100 --iface-cases 20 --link-cases 5

# fuzz-full：nightly 规模（10k 语法 + 100 完整编译）。
fuzz-full:
    {{ py }} "{{ root }}/tests/tools/fuzz/check.py" --compiler-path "{{ yh }}" --cases 10000 --full 100 --project-cases 1000

# quick：日常迭代门。只跑不依赖后端的语法语料（ANTLR + 编译器 --syntax-check），
# 秒级到十几秒；运行语义与自举门留给 test/full。
quick: stage-yh
    @if [ "{{ antlr }}" = "1" ]; then {{ py }} "{{ root }}/tests/yh/check.py"; else echo "跳过 ANTLR 参考语法层（YH_ANTLR={{ antlr }}）"; fi
    {{ py }} "{{ root }}/tests/yh/check.py" --compiler --compiler-path "{{ yh_run }}"

# 缺 *.test.yh 的库只提示、不阻断（2026-10-25 决策 D9）。
# test-libs-core：跨平台标准库核心门（test 块 O0 + O2）。CI 的 Windows 端只跑这一半。
test-libs-core: stage-yh
    YH_CACHE=off {{ py }} "{{ root }}/tests/tools/libs-audit/check.py"
    @cd "{{ root }}/libs" && for d in */; do case "$d" in tmp/) continue;; esac; ls "$d"*.test.yh >/dev/null 2>&1 || echo "提示：libs/${d%/} 还没有测试文件（*.test.yh）"; done
    @cd "{{ root }}/libs" && YH_CACHE=off "{{ yh_run }}" test --timeout 60
    @rm -rf "{{ root }}/tmp/libs-o2"
    @cp -R "{{ root }}/libs" "{{ root }}/tmp/libs-o2"
    @rm -rf "{{ root }}/tmp/libs-o2/tmp" "{{ root }}/tmp/libs-o2/.build"
    @cd "{{ root }}/tmp/libs-o2" && YH_CACHE=off "{{ yh_run }}" -O2 test --timeout 60

# test-libs-extras：Unix 专属标准库门（外部 runner、安装布局、TOML/string/num/fmt 专项）。
# `install` 依赖 GNU install 与 DESTDIR/PREFIX 布局，Windows 上不执行。
test-libs-extras: stage-yh
    YH_CACHE=off {{ py }} "{{ root }}/libs/cli/test/run.py" --compiler "{{ yh_run }}" --workdir "{{ root }}/tmp/libs-cli"
    YH_CACHE=off {{ py }} "{{ root }}/libs/cli/test/diff.py" --compiler "{{ yh_run }}" --workdir "{{ root }}/tmp/libs-cli-diff"
    YH_CACHE=off {{ py }} "{{ root }}/libs/os/test/run.py" --compiler "{{ yh_run }}" --workdir "{{ root }}/tmp/libs-os"
    YH_CACHE=off {{ py }} "{{ root }}/libs/libc/test/run.py" --compiler "{{ yh_run }}" --workdir "{{ root }}/tmp/libs-libc"
    YH_CACHE=off {{ py }} "{{ root }}/tests/toml/conformance.py" --prepare
    YH_CACHE=off {{ py }} "{{ root }}/tests/toml/conformance.py" --compiler "{{ yh_run }}" --stdlib "{{ root }}/libs" --workdir "{{ root }}/tmp/toml-conformance"
    YH_CACHE=off {{ py }} "{{ root }}/tests/toml/injection.py" --compiler "{{ yh_run }}" --stdlib "{{ root }}/libs" --workdir "{{ root }}/tmp/toml-inject"
    YH_CACHE=off {{ py }} "{{ root }}/tests/toml/install.py" --workdir "{{ root }}/tmp/toml-install"
    YH_CACHE=off {{ py }} "{{ root }}/tests/string/run.py" --compiler "{{ yh_run }}" --stdlib "{{ root }}/libs" --workdir "{{ root }}/tmp/string-test" --opt-level 0
    YH_CACHE=off {{ py }} "{{ root }}/tests/string/reference.py" --compiler "{{ yh_run }}" --stdlib "{{ root }}/libs" --workdir "{{ root }}/tmp/string-reference" --opt-level 0
    YH_CACHE=off {{ py }} "{{ root }}/tests/string/run.py" --compiler "{{ yh_run }}" --stdlib "{{ root }}/libs" --workdir "{{ root }}/tmp/string-test-o2" --opt-level 2
    YH_CACHE=off {{ py }} "{{ root }}/tests/string/reference.py" --compiler "{{ yh_run }}" --stdlib "{{ root }}/libs" --workdir "{{ root }}/tmp/string-reference-o2" --opt-level 2
    YH_CACHE=off {{ py }} "{{ root }}/tests/string/install.py" --workdir "{{ root }}/tmp/string-install"
    YH_CACHE=off {{ py }} "{{ root }}/tests/num/reference.py" --compiler "{{ yh_run }}" --stdlib "{{ root }}/libs" --workdir "{{ root }}/tmp/num-reference"
    YH_CACHE=off {{ py }} "{{ root }}/tests/fmt/interp.py" --compiler "{{ yh_run }}" --stdlib "{{ root }}/libs" --workdir "{{ root }}/tmp/fmt-interp"
    YH_CACHE=off {{ py }} "{{ root }}/tests/fmt/install.py" --workdir "{{ root }}/tmp/fmt-install"

# test-libs：全部标准库测试 = 跨平台核心 + Unix 专属外部验收。
test-libs: test-libs-core test-libs-extras

# 并发用例重复次数（stdlib CI 与本地压测共用；`SYNC_REPEAT=50 just test-sync-stress`）。
sync_repeat := env("SYNC_REPEAT", "10")

# test-sync-stress：重复执行 sync 模块的并发用例，抓偶发死锁/丢失唤醒。
# 未实现线程后端的平台（Windows 占位）上用例自身跳过，不失败。
# `libs/sync` 暂缓发布（0.0.15 先不发该库）：目录不存在时直接跳过，保留目标
# 以便恢复时无需改 CI 侧引用。
test-sync-stress: stage-yh
    @if [ ! -d "{{ root }}/libs/sync" ]; then echo "跳过 test-sync-stress（libs/sync 暂缓发布）"; else cd "{{ root }}/libs" && for i in $(seq 1 {{ sync_repeat }}); do YH_CACHE=off "{{ yh_run }}" test --filter sync --timeout 60; done; fi

# test-stdlib-unix：标准库专项门（.github/workflows/stdlib.yml 的 Linux/Darwin 端）。
[unix]
test-stdlib-unix: test-libs-core test-libs-extras test-sync-stress

# test-stdlib-windows：Windows 标准库专项门（核心 + 并发压力；安装布局验收仅 Unix）。
[windows]
test-stdlib-windows: test-libs-core test-sync-stress

# test-modules-build：项目级验收（tests/modules/build-check.py，128 项）。
# 每个用例复制 fixture 后真实 build/run，覆盖模块解析、接口、链接与缓存；
# 约 30–40s。已从 selfhost-native/full/ci-gate 移出，由独立 workflow
# `.github/workflows/modules-build.yml` 每日定时或手动触发；本地按需运行。
test-modules-build: stage-yh
    YH_CACHE=off {{ py }} "{{ root }}/tests/modules/build-check.py" --compiler-path "{{ yh_run }}" {{ modcheck_flags }} {{ modcheck_work_flag }}

# selfhost-native：本机全套门（无需容器、无 stage0）。
# 旧种子迁移代 + 候选两代固定点 + 自解析/语法/运行语料 + 模块/test 门。
# 项目级 build-check 已移出，按需运行 `just test-modules-build`。
# parallel-gates.py 默认 fail-fast：任一门失败即终止运行中门并跳过排队门；
# 局部排查可直接跑该脚本并加 --keep-going。
# link-cache 探针需要观测编译器调用的外部汇编/链接工具，因此它继续用
# 仓库根 yh，不能用暂存副本。
selfhost-native: stage-yh
    # native 会重建编译器项目 .build；它必须单独先跑，不能与其他门并行，
    # 否则别的门在同一 .build 上写文件时 rmtree 会报 Directory not empty。
    YH_CACHE=off {{ py }} "{{ root }}/tests/selfhost/bootstrap/native-selfhost.py" --seed "{{ seed_abs }}" {{ selfhost_work_flag }} {{ corpus_flag }} {{ selfhost_keep_flag }}
    {{ py }} "{{ root }}/tests/selfhost/gates/parallel-gates.py" --jobs {{ selfhost_gates_jobs }} \
        --workdir "{{ fast_dir }}/gates" \
        --gate scratch --env YH_CACHE=off -- {{ py }} "{{ root }}/tests/selfhost/bootstrap/scratch-isolation.py" --compiler-path "{{ yh_run }}" --jobs 4 \
        --gate runtime --env YH_CACHE=off -- {{ runtime_test }} \
        --gate flags --env YH_CACHE=off -- {{ selfhost_flags_test }} \
        --gate dead-strip --env YH_CACHE=off -- {{ dead_strip_test }} \
        --gate check-command --env YH_CACHE=off -- {{ py }} "{{ root }}/tests/selfhost/gates/check-command.py" --compiler-path "{{ yh_run }}" \
        --gate llvm-architecture --env YH_CACHE=off -- {{ py }} "{{ root }}/tests/selfhost/gates/llvm-architecture.py" --compiler-path "{{ yh_run }}" \
        --gate global-cache -- {{ py }} "{{ root }}/tests/selfhost/cache/llvm-global-cache.py" --compiler-path "{{ yh_run }}" \
        --gate foreign-fs --env YH_CACHE=off -- {{ py }} "{{ root }}/tests/selfhost/gates/foreign-fs-build.py" --compiler-path "{{ yh_run }}" \
        --gate cache --env YH_CACHE=off -- {{ cache_test }} \
        --gate modules-check --env YH_CACHE=off -- {{ py }} "{{ root }}/tests/modules/check.py" --compiler-path "{{ yh_run }}" \
        --gate test-check --env YH_CACHE=off -- {{ py }} "{{ root }}/tests/modules/test-check.py" --compiler-path "{{ yh_run }}" \
        --gate libs-test --env YH_CACHE=off --cwd "{{ root }}/libs" -- "{{ yh_run }}" test --timeout 60 \
        --gate compiler-tests --env YH_CACHE=off -- {{ py }} "{{ root }}/tools/compiler-tests.py" --compiler-path "{{ yh_run }}"

# full：滚种子前的全量门（test + selfhost-native）。
# test 已用等价编译器跑过一遍语料，selfhost-native 里重复的那遍用
# SKIP_CORPUS=1 省掉（约 1 分钟）。项目级 build-check 由独立 CI 覆盖。
full: judge-audit test
    @SKIP_CORPUS=1 SEED="{{ seed_abs }}" SEED_DEST="{{ seed_dest_abs }}" just selfhost-native

# ci-gate：顺序为修复语料结构门 → 三层回归 test → 平台专项门 → 自举两代。
# ci-gate：judge-audit 拦「新 fix 没有已验证判据」。
# 项目级 build-check 不在这里：由 modules-build.yml 每日/手动独立执行。
# 语料只留 test 那一遍（自举门的用 SKIP_CORPUS=1 关掉），与 just full 口径一致。
# CI 里必须配 YH_ANTLR=0（参考语法层要 Java + antlr venv，runner 没有）；
# 本机直接跑则按缺省执行 ANTLR 层，比 CI 更严。
# KEEP=1 保留 tmp/selfhost-dist 里的 cc4；四端唯一门禁。
ci-gate: judge-audit test
    @if [ -n "{{ platform_gate }}" ]; then just -d "{{ root }}" {{ platform_gate }}; fi
    @just -d "{{ root }}" SEED="{{ seed_abs }}" SKIP_CORPUS=1 SELFHOST_KEEP="{{ keep }}" SELFHOST_WORKDIR="{{ selfhost_dist }}" selfhost-native

# release-asset：把 ci-gate KEEP=1 留下的自举候选（cc4）冒烟并打包成发布资产。
# 资产名与成员约定：yh-<tag>-<平台>.tar.gz，包内只有一个名为 yh 的成员
# （fetch-release-seed.py 的 extract_yh 只认这个名字），旁边同名校验和。
# sha256 命令按平台归一：sha256sum（Git Bash 会写成 "<hash> *<name>"，去掉 `*`）
# / shasum（macOS 自带）。
release-asset tag asset:
    #!/usr/bin/env bash
    set -euo pipefail
    cc4=""
    for cand in "{{ selfhost_dist }}/cc4" "{{ selfhost_dist }}/cc4.exe"; do
      if [ -f "$cand" ]; then cc4="$cand"; break; fi
    done
    if [ -z "$cc4" ]; then
      echo "FAIL 没有自举候选：先用 KEEP=1 just ci-gate（{{ selfhost_dist }}）" >&2
      ls -la "{{ selfhost_dist }}" >&2 || true
      exit 1
    fi
    echo "自举候选：$cc4"
    cp "$cc4" "{{ yh }}"
    rm -rf "{{ selfhost_dist }}"
    # 打包自检：产物必须支持换行终结（rc.4 曾打包出不含该特性的旧二进制）。
    "{{ yh }}" --syntax-check "{{ root }}/tests/yh/02-basic/04_newline_terminator.yh"
    name="yh-{{ tag }}-{{ asset }}"
    stage="{{ root }}/dist/.stage-{{ asset }}"
    rm -rf "$stage"
    mkdir -p "$stage"
    cp "{{ yh }}" "$stage/yh"
    # 在 dist 内用相对输出名：Windows 的 GNU tar 会把 -f 里的 `D:` 当远程主机，
    # 绝对路径必须避开（--force-local 在 macOS bsdtar 上不可用）。
    ( cd "{{ root }}/dist" && tar -czf "$name.tar.gz" -C "$stage" yh )
    rm -rf "$stage"
    if command -v sha256sum >/dev/null 2>&1; then
      ( cd "{{ root }}/dist" && sha256sum "$name.tar.gz" | sed 's/ \*/  /' > "$name.sha256" )
    else
      ( cd "{{ root }}/dist" && shasum -a 256 "$name.tar.gz" > "$name.sha256" )
    fi
    ls -l "{{ root }}/dist/$name.tar.gz" "{{ root }}/dist/$name.sha256"

# test-llvm：LLVM x64 O0/O2 全量语法/运行/模块/项目语料、统计覆盖与专项门。
# 平台专属（[linux]）：其它宿主上这个目标不存在，而不是运行后报错退出。
[linux]
test-llvm: stage-yh
    @test "{{ cpu }}" = "x86_64" -o "{{ cpu }}" = "amd64" || { echo "错误: test-llvm 首期要求 Linux/x86_64"; exit 1; }
    {{ py }} "{{ root }}/tests/selfhost/bootstrap/llvm-selfhost.py" --self-test
    {{ py }} "{{ root }}/tests/yh/check.py" --compiler --compiler-path "{{ yh_run }}" --quiet
    {{ py }} "{{ root }}/tests/yh-run/check.py" --compiler "{{ yh_run }}" {{ llvm_run_flags }} --opt-level 0 --quiet --jobs {{ llvm_jobs }} --workdir "{{ root }}/tmp/llvm-test/yh-run-O0"
    {{ py }} "{{ root }}/tests/yh-run/check.py" --compiler "{{ yh_run }}" {{ llvm_run_flags }} --opt-level 2 --quiet --jobs {{ llvm_jobs }} --workdir "{{ root }}/tmp/llvm-test/yh-run-O2"
    {{ py }} "{{ root }}/tests/modules/check.py" --compiler-path "{{ yh_run }}" {{ llvm_run_flags }} --opt-level 0 --quiet --jobs {{ llvm_jobs }}
    {{ py }} "{{ root }}/tests/modules/check.py" --compiler-path "{{ yh_run }}" {{ llvm_run_flags }} --opt-level 2 --quiet --jobs {{ llvm_jobs }}
    # 项目级 build-check 已移到独立 workflow .github/workflows/modules-build.yml；
    # 它不随 ci-gate/full 执行（夹具仍在迁移 libs.rt* 布局）。
    {{ py }} "{{ root }}/tests/selfhost/bootstrap/llvm-driver.py" --compiler-path "{{ yh_run }}"
    {{ py }} "{{ root }}/tests/selfhost/gates/runtime-memory.py" --compiler-path "{{ yh_run }}" --llvm-x64
    {{ py }} "{{ root }}/tests/selfhost/host/llvm-lld.py"

# test-llvm-linux-arm64：F1 Linux/AArch64 LLVM 运行时、C ABI、对象架构与 O0/O2。
# 平台专属（[linux]）；只在 arm64 容器内原生运行，x64 宿主上明确拒绝。
[linux]
test-llvm-linux-arm64: stage-yh
    @test "{{ cpu }}" = "aarch64" -o "{{ cpu }}" = "arm64" || { echo "错误: test-llvm-linux-arm64 要求 Linux/aarch64"; exit 1; }
    {{ py }} "{{ root }}/tests/selfhost/linux-arm64/llvm-linux-arm64.py" --compiler-path "{{ yh_run }}"

# test-llvm-darwin：Darwin/ARM64 静态 SDK、弱桩兼容、LLVM 对象与 Apple ABI 探针。
# 平台专属（[macos]）；只支持 ARM64 种子。
[macos]
test-llvm-darwin: stage-yh
    @test "{{ seed_arch }}" = "arm64" || { echo "错误: test-llvm-darwin 要求 Darwin/ARM64"; exit 1; }
    {{ py }} "{{ root }}/tests/selfhost/darwin/llvm-darwin-sdk.py"
    {{ py }} "{{ root }}/tests/selfhost/darwin/llvm-darwin-host.py"
    {{ py }} "{{ root }}/tools/link-closure.py" check --host darwin-aarch64
    {{ py }} "{{ root }}/tests/selfhost/darwin/llvm-darwin-bridge.py" --compiler-path "{{ yh_run }}" --require-embedded
    {{ py }} "{{ root }}/tests/selfhost/darwin/llvm-darwin-object.py" --compiler-path "{{ yh_run }}"
    {{ py }} "{{ root }}/tests/selfhost/darwin/llvm-darwin-abi.py" --suite full --compiler-path "{{ yh_run }}"
    {{ py }} "{{ root }}/tests/selfhost/darwin/llvm-darwin-cache.py" --compiler-path "{{ yh_run }}"
    {{ py }} "{{ root }}/tests/selfhost/darwin/llvm-darwin-default.py" --compiler-path "{{ yh_run }}"
    {{ py }} "{{ root }}/tests/selfhost/darwin/llvm-darwin-bundled-sdk.py" --compiler-path "{{ yh }}"
    {{ py }} "{{ root }}/tests/selfhost/darwin/llvm-darwin-selfhost.py" --self-test
    {{ py }} "{{ root }}/tests/selfhost/darwin/llvm-darwin-runtime.py" --compiler-path "{{ yh_run }}"
    {{ py }} "{{ root }}/tests/selfhost/darwin/llvm-darwin-selfhost-flags.py" --compiler-path "{{ yh_run }}"
    {{ py }} "{{ root }}/tests/selfhost/darwin/llvm-darwin-link.py" --compiler-path "{{ yh_run }}"
    {{ py }} "{{ root }}/tools/llvm-darwin-host.py" status --host darwin-aarch64

# —— Windows 目标（W1-4）：导入库 stub ——
# 仓库只保存文本 .def 与 manifest（vendor/windows-sdk/）；.lib 按需生成到缓存根，
# 因为仓库根 .gitignore 把 *.lib 当构建产物。编译器侧消费（链接模板）在 W1-5。

# windows-sdk：按清单生成 Windows 导入库（kernel32.lib 等）。
windows-sdk:
    "{{ py }}" "{{ root }}/tools/windows-sdk.py" generate

# test-windows-sdk：W1-4 门禁——def 与清单一致、生成确定性、导入面只含 KERNEL32。
test-windows-sdk:
    "{{ py }}" "{{ root }}/tests/selfhost/windows/llvm-windows-sdk.py"

# test-windows-abi：W1-2b 门禁——Win64 按值聚合与 clang 编出的 C 桩互操作（4/8/12 字节 + 纯浮点）。
test-windows-abi: stage-yh windows-sdk
    "{{ py }}" "{{ root }}/tests/selfhost/windows/llvm-windows-abi.py" --compiler-path "{{ yh_run }}" --sdk-root "{{ windows_sdk }}" --workdir "{{ root }}/tmp/llvm-windows-abi" --manifest-out "{{ root }}/tmp/windows-abi/manifest.json"

# test-windows-target：W1 目标门——交叉出 COFF/PE、零 CRT 运行时、导入面、可复现性、负例。
# **编译侧目标**：在 WSL/Linux/macOS（能跑现有种子）执行；运行侧另跑 run-exe.py。
# 同时写出运行清单（tmp/windows-target/manifest.json），供 Windows 侧跑：
#   python3 tests/windows/run-exe.py --manifest tmp/windows-target/manifest.json
test-windows-target: stage-yh windows-sdk
    "{{ py }}" "{{ root }}/tests/selfhost/windows/llvm-windows-target.py" --compiler-path "{{ yh_run }}" --manifest-out "{{ root }}/tmp/windows-target/manifest.json" --workdir "{{ root }}/tmp/windows-target"

# test-windows-corpus：整份运行语料按 Windows 目标交叉编译并写清单（编译侧，W1-7）。
# 编译侧只需 LLVM 闭包 + 导入库；运行交给 run-windows-corpus（真 Windows）。
test-windows-corpus: stage-yh windows-sdk
    YH_WINDOWS_SDK="{{ windows_sdk }}" "{{ py }}" "{{ root }}/tests/yh-run/check.py" --compiler "{{ yh_run }}" --target x86_64-pc-windows-msvc --run-platform windows-x64 --emit-manifest "{{ root }}/tmp/windows-corpus/manifest.json" --workdir "{{ root }}/tmp/windows-corpus" --jobs {{ llvm_jobs }} --quiet

# test-windows-asan：Windows 原生 A 路 ASan 冒烟。链接切外部 clang，
# 运行期 ASan DLL 由 CI 的 PATH 提供；越界必须产生诊断。
[private, windows]
test-windows-asan: stage-yh
    @mkdir -p "{{ tmpdir }}/windows-asan"
    @{{ py }} "{{ root }}/tools/windows-asan-runtime.py" --dest "{{ tmpdir }}/windows-asan"
    YH_CACHE=off "{{ yh_run }}" --sanitize=address "{{ root }}/tests/security/asan-stack-oob.yh" -o "{{ tmpdir }}/windows-asan/oob.exe"
    @if "{{ tmpdir }}/windows-asan/oob.exe" >"{{ tmpdir }}/windows-asan/oob.log" 2>&1; then \
        echo "Windows ASan 未拦截越界"; cat "{{ tmpdir }}/windows-asan/oob.log"; exit 1; \
    fi
    @grep -q "AddressSanitizer" "{{ tmpdir }}/windows-asan/oob.log" || { cat "{{ tmpdir }}/windows-asan/oob.log"; exit 1; }
    @cd "{{ root }}/tests/security/asan-project" && rm -rf .build && if ! YH_CACHE=off "{{ yh_run }}" build --sanitize=address -o .build/asanproj.exe >"{{ tmpdir }}/windows-asan/project-build.log" 2>&1; then cat "{{ tmpdir }}/windows-asan/project-build.log"; exit 1; fi
    @cp "{{ tmpdir }}/windows-asan"/clang_rt.asan*.dll "{{ root }}/tests/security/asan-project/.build/" || true
    @if "{{ root }}/tests/security/asan-project/.build/asanproj.exe" >"{{ tmpdir }}/windows-asan/project.log" 2>&1; then \
        echo "Windows 项目 ASan 未拦截越界"; cat "{{ tmpdir }}/windows-asan/project.log"; exit 1; \
    fi
    @grep -q "AddressSanitizer" "{{ tmpdir }}/windows-asan/project.log" || { cat "{{ tmpdir }}/windows-asan/project.log"; exit 1; }
    @echo "Windows ASan 用户程序门通过"

# run-windows-corpus：在真实 Windows 上执行上一步的清单（运行侧）。
# 平台专属（[windows]）：WSL 里跨解释器调用会撞 UNC cwd 限制，清单是仓库相对路径，
# 跨机器/跨挂载点都能用；WSL 侧只负责 test-windows-corpus。
[windows]
run-windows-corpus:
    "{{ py }}" "{{ root }}/tests/windows/run-exe.py" --manifest "{{ root }}/tmp/windows-corpus/manifest.json"

# explorer：启动 yh Compiler Explorer（本地浏览器图形界面）。
explorer:
    {{ py }} "{{ root }}/tools/yh-explorer.py"

# version-check：检查版本号三处来源一致。
version-check:
    {{ py }} "{{ root }}/tools/version-check.py"

# docs-check：检查当前设计文档/README 的相对链接。
docs-check:
    {{ py }} "{{ root }}/tools/docs-links.py" --check

# agent-check：根指令预算 + 指令里可机器验证的 just 目标/路径。
agent-check:
    {{ py }} "{{ root }}/tools/agent-text-audit.py" --check

# doc-comment-check：声明注释欠账不增长（存量见 tools/doc-comment-baseline.json）。
doc-comment-check:
    {{ py }} "{{ root }}/tools/doc-comment-check.py"

# style-check：yh 源码排版（tab/行尾空白/CRLF/缺尾换行）。
style-check:
    {{ py }} "{{ root }}/tools/yh-style-check.py" --check

# libs-audit：打印标准库规模/依赖/目录报告。
libs-audit:
    {{ py }} "{{ root }}/tools/libs-audit.py"

# libs-check：标准库守卫（无环、目录=模块名、无 >1000 行文件）。
libs-check:
    {{ py }} "{{ root }}/tools/libs-audit.py" --check

# arch-report：打印架构度量（模块/依赖边/导出面/预算），Markdown 到 stdout。
arch-report:
    {{ py }} "{{ root }}/tools/arch-audit.py"

# arch-check：架构守卫（依赖环/越界/目录归位/pub/let/大文件预算），失败退出 1。
arch-check:
    {{ py }} "{{ root }}/tools/arch-audit.py" --check

# code-stats：统计 compiler/ 下 yh 源码规模；独立运行，不依赖编译器构建。
code-stats:
    {{ py }} "{{ root }}/tools/yh-code-stats.py"

# codeflow：扫描当前 compiler/ 生成自包含 HTML 代码流程图（tmp/codeflow/index.html）。
codeflow:
    {{ py }} "{{ root }}/tools/yh-codeflow.py"

# clean：删除 yh 与编译器缓存（含 BUILD_CACHE；保留 tmp 下的 LLVM 闭包缓存）。
clean:
    rm -f "{{ yh }}"
    rm -rf "{{ root }}/compiler/.build" "{{ root }}/compiler/tmp" "{{ root }}/tmp/selfbuild-gate" "{{ root }}/tmp/selfhost" "{{ root }}/tmp/modcheck"
    @if [ -n "{{ build_cache }}" ]; then rm -rf "{{ build_cache }}"; fi
