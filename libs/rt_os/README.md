# rt_os 标准库：从 prelude 迁出的文件与进程号入口

签名与旧 prelude 一致，调用点只做模块限定，不改变返回值语义。

```yh
import rt_os

rt_os.close_fd(fd)
rt_os.read_fd(fd, buffer, count)
rt_os.write_fd(fd, buffer, count)
rt_os.make_dir(path, mode)
rt_os.remove_path(path)
rt_os.rename_path(from, to)
rt_os.process_id()
```

C 入口用 `@[extern "name"]` 显式链接名绑定，要求编译器支持该语法。
睡眠、信号、时钟与 Darwin 目录批量读取也已迁入：`sleep_us`、`send_signal`、`read_clock`、`read_dir_entries`。进程组也已迁入：`fork_process`、`exec_path`、`exec_search`、`dup2_fd`、`wait_pid`。prelude 只剩 printf/open/linux_syscall6 与测试内部符号 __yh_test_assert。

时钟与 stat 按平台文件选择：`clock.linux/darwin/windows.yh`、`stat.linux/darwin/windows.yh`。Windows 用 GetSystemTimeAsFileTime/QueryPerformanceCounter 与 GetFileAttributesExA；Posix 平台沿用 prelude clock_gettime 与编译器桥的 stat。
