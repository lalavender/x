# Session 参数化 S4 首片：link `LiState` 去全局

修改时间：2026-11-30
状态：**完成**（S4 的 link 状态切片；S4 其余 build/link 单例仍待迁移）

## 1. 目标

把 `compiler/link` 的 `g_li LiState` 从模块级单例移入 build 会话，所有
link 辅助函数与链接计划显式接收 `*LiState`，不改变 `--link` 选择、清单校验、
库顺序、链接键与运行时环境变量行为。

## 2. 改动

- `LiState`/`LinkLib` 移到 `link/api.yh`，保证 `mb_link` 之前可见。
- `LiState` 公开给 build；`LinkLib` 保持私有，`LiState.lib` 用 `*void` 存储，
  link 内部经 `li_libs()` 解释，避免为字段暴露额外 `pub` 类型。
- 状态函数全部显式接收 `*LiState`：
  `li_eff_push`、`li_effective_groups`、`li_find_effective`、`li_unknown_group`、
  `li_lib_find_path`、`li_lib_push`、`li_rt_push`、`li_runtime_prepare`、
  `li_runtime_count/flag/hash`、`li_prepare`、`li_count/path/whole/hash`、
  `li_runtime_path`。
- `LinkPlan.li` 保存本次链接状态；`mb_link` 增加 `li *LiState` 入参。
- `BuildCtx.li` 持有一次构建命令的 `LiState`；build 的 `--link` 解析、链接与
  `yh run` 运行时环境都传 `&bc().li`。
- build 新增窄口 `link_state()`，testkit 链接测试二进制时复用同一状态。
- `g_li` 与 `let` 删除，link 全局 `let` 从 3 降到 2（argv0、Darwin 配置）。

## 3. 效果

| 指标 | 改前 | 改后 |
| --- | ---: | ---: |
| compiler 模块级可变 `let` | 38 | **37** |
| link 模块级可变 `let` | 3 | **2** |
| compiler 文件 / 行 | 218 / 66,695 | **218 / 66,707** |
| link 文件 / 行 / pub | 12 / 4,868 / 21 | **12 / 4,874 / 22** |
| build 文件 / 行 | 16 / 6,096 | **16 / 6,102** |

## 4. 验证

- `just dev`：通过。
- `just arch-check`：PASS（link 全局预算 3→2；`LinkLib` 未增加未用 pub）。
- `just test`：通过。
- `just selfhost-native`：通过；两代固定点 + **128/128** 项目用例；
  `link-static-groups`、`link-shared-group`、`link-env-manifest` 全通过。

## 5. 下一步

- S4 剩余：build 的 `g_build_ctx`/worker 父 pid/调度状态，link 的 argv0 与
  Darwin 链接配置；这些需要把 Session 入口继续向 worker/命令边界推进。
- S2/S3 的 proj/ast/table/comptime/check/parse 仍需按模块逐片迁移。

> 后续汇总：本轮全部 S1–S4 收口后降到 12 个模块级 `let`，见
> [S1–S4 收口记录](yh-Session参数化S1-S4收口-2026-11-30.md)。
