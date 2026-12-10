# compiler —— yh 自举编译器

本目录是主要开发编译器，源码用 yh 编写。0.0.3 起不再维护 C 版 stage0
（[ADR-0006](../docs/adr/0006-yh自举产物为主要开发编译器.md)）；构建只依赖
上一版种子 `bin/yh-<平台>-<架构>`，种子不入库。

版本号以 [project.toml](project.toml) 与 `cmd/yh/cmd_base.yh` 的
`YH_VERSION_TEXT` 为准，两处必须与发布 tag 一致；`just version-check` 校验。

```
bin/yh-<平台>-<架构>（Release 种子）──yh build──▶ yh ──自编──▶ yh'
固定点：两代编译器产出的模块 .s/.s.i 逐字节相同。
```

## 构建与验证

```sh
just fetch-seed         # 首次：下载本平台种子到 bin/
just                    # 冷编本目录，产出仓库根 yh
just test               # 三层回归 + 仓库守卫
just test-modules-build # 项目级验收（独立 CI 每日/手动）
just selfhost-native    # 本机主门：两代固定点 + 自解析 + 全量语料
just code-stats         # compiler/ 源码规模
just seed               # 滚种子（test 与 selfhost-native 全绿后）
```

`just selfhost-native` 由 `tests/selfhost/bootstrap/native-selfhost.py` 执行：
种子冷编 cc2，cc2 冷编 cc3，cc3 冷编 cc4；门包括固定点、自解析、语法语料、
运行语料、模块语料、项目验收与函数级缓存矩阵。滚种子前必须全绿。

## 测试入口

- `tests/yh/check.py`：ANTLR 参考语法与编译器 `--syntax-check` 两层。
- `tests/yh-run/check.py`：运行语义语料，含 run/fail/pass。
- `tests/modules/`：模块与项目验收。
- `errors/`、`token/`、`ir/`、`cache/`、`link/`、`proj/` 含 `.test.yh`；
  `python3 tools/compiler-tests.py --compiler-path ./yh` 运行。
- 语言内测试体走与普通函数相同的 CheckedModule→SSA→LLVM 路径，只在测试模式
  登记；生产模块对象与 `.s.i` 不含 `__yh_test_` 符号。给本目录新增 `test`
  块前，入库种子必须已支持 test 语法。

## 扩展路由

- 新命令：`cmd/yh/cmd_<命令>.yh` + `yh.yh` 一行分派 + `cmd_base.yh` 的
  `libs/cli` 声明。
- 新语法：`docs/yh.g4` → `parse/` + `ast/` → `check/` → `lower/` → 语料与文档。
- 新后端/ABI：`ir/` → `lower/` → `backend/` → 平台专项门。
- 新项目能力：优先 `proj/`；`build/project*.yh` 是尚未迁完的现实现。
- 新缓存：`cache/` 原语 + `build/cache_global.yh` 接线，不要出现第五套私有键。

模块职责、依赖方向、阶段契约与迁移路线以
[`docs/03-design/yh-架构设计.md`](../docs/03-design/yh-架构设计.md) 为唯一真源；
逐模块规模与依赖边用 `just arch-report` 生成，不在本文硬编码。`just arch-check`
校验依赖环、越界边、目录归位、导出面与大文件预算。

## 已实现的语义

聚合按值、切片 `{u64 长度, T* 数据}`、for-in 遍历数组/切片/区间、类型化变参、
f32/f64 传参与转换、structInit 作值、全局聚合初始化、字符串插值、`defer`
作用域延迟、语言内测试。完整边界见
[语义边界](../docs/03-design/00-语义边界-0.0.1.md) 与
[变参函数设计](../docs/03-design/yh-变参函数设计.md)。

后端分三层：前端语义（`parse/` + `ast/` + `check/`）→ 受检快照与模块 IR
（`check/checked_*`、`lower/module_snapshot_lower*`、`ir/ssa_module_*`）→
LLVM 发射（`backend/llvm_*` + 内嵌桥）。前端不持有 ISA 状态；换目标 =
目标身份 + 对应 LLVM 目标库。流程见 `tools/yh-codeflow.py`，缓存层次见
[缓存设计](../docs/03-design/yh-缓存设计.md)。
