# prelude 收敛记录

日期：2026-12-09。状态：用户可见内置只剩 `printf`、`open`、`linux_syscall6`。

## 结果

| 原 prelude 名 | 现在的位置 |
| --- | --- |
| `malloc`、`free` | `libs/rt_abi` 的 `alloc`/`release` |
| `memcpy`、`strlen` | `libs/rt` 的 `copy`/`length` |
| `exit` | `libs/rt_abi` 的 `exit_now` |
| `close`、`read`、`write` | `libs/rt_os` 的 `close_fd`/`read_fd`/`write_fd` |
| `mkdir`、`unlink`、`rename` | `libs/rt_os` 的 `make_dir`/`remove_path`/`rename_path` |
| `getpid` | `libs/rt_os` 的 `process_id` |
| `usleep`、`kill` | `libs/rt_os` 的 `sleep_us`/`send_signal` |
| `clock_gettime`、`getattrlistbulk` | `libs/rt_os` 的 `read_clock`/`read_dir_entries` |
| `fork`、`execv`、`execvp`、`dup2`、`waitpid` | `libs/rt_os` 的 `fork_process`/`exec_path`/`exec_search`/`dup2_fd`/`wait_pid` |
| `system` | 删除 |

编译器、标准库与测试语料调用点同步迁移。

## 保留的内部符号

| 符号 | 用途 |
| --- | --- |
| `__yh_runtime_malloc`、`__yh_runtime_free` | 返回切片的后备存储与释放，代码生成直接引用 |
| `__yh_test_assert` | `$assert` 降级的测试运行时入口，测试入口模块发射同名定义 |

这三个不是用户内置。前两个是后端运行时契约，第三个是测试运行时契约。

## 例外决定（2026-12-09）

采用建议 A：`__yh_test_assert` 作为测试运行时内部契约保留，不再尝试条件登记。

理由：连续三轮条件登记都失败。诊断确认 `front_prepare` 处于测试模式、符号登记成功
（返回 4），但测试构建在 `$assert` 降级之前失败。问题在测试发现路径，不在 prelude。

边界：它不是用户可见内置。用户代码不通过文档获得这个名字；`$assert` 是唯一调用方。
与它同类的内部符号还有 `__yh_runtime_malloc`、`__yh_runtime_free`，都是后端/测试
运行时契约。

## 后续（可选）

若要彻底删除 `__yh_test_assert` 的登记，需要单独修改 testkit 的测试发现/构建路径，
让 `$assert` 降级所需的符号在发现阶段就存在。该改动不属于本次 prelude 收敛。

## 种子

`libs/rt_os` 使用 `@[extern "symbol"]`。编译器已大量导入它，发布种子必须包含该语法；本机 `bin/` 种子已滚到支持该语法的编译器。
