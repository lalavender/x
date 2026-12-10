# 判据 harness

## 一条命令

```bash
just judge
```

第一次会为父/修复提交建 `tmp/judge/worktrees/`、各编一次编译器（约 20 s），
之后复用 `tmp/judge/builds/`。报告写在 `tmp/judge/report.json` 与
`tmp/judge/report.md`。

## 判据清单

`cases.json` 里每条判据声明：

- `commit` / `parent`：修复与父提交；
- `seed.candidates`：代次兼容的种子（相对仓库根）；
- `source`：判据负载用哪一侧的源码（`parent`/`fix`/提交号/null）；
- `run`：命令模板，支持 `{python}`、`{root}`、`{compiler}`、`{workdir}`、
  `{source}`、`{seed}`；
- `expect`：`parent`/`fix` 各期望 `red` 或 `green`；
- `patches`：构建兼容补丁（不是被测行为）；
- `weak: true`：弱者审计，期望两侧同色，证明旧测试杀不死 bug。

## 判据不是测试

新增回归测试必须先在父提交失败。只加一个「修复后通过」的测试不算数：
它会进入 `test-only`，不会进入 `covered`。`just judge` 里的 weak 用例就是
用来抓这种假法官的。

## 种子

历史种子不入库。本机缓存：

- `tmp/wt-s42c/bin/yh-darwin-arm64`（0.0.14）；
- `tmp/yh-gen1`（0.0.18 过渡，仍接受 `memcpy` 内建）。

CI 应按 `cases.json` 的版本下载对应 Release；缺失时判据记 `gap`，
`just judge` 带 `--require` 会失败，不会静默变绿。可用
`YH_JUDGE_SEED=/path/to/seed` 覆盖。

## 扩展

1. 选一个有可复现输入/命令的修复提交；
2. 写一个退出码 0=绿、非 0=红的脚本到 `cases/`；
3. 在 `cases.json` 声明父/修复与期望；
4. 先跑 `just judge` 确认父红/修复绿，再把 `verified` 设为 true；
5. 跑 `just judge-audit` 把该提交从 gap 清成 covered。
