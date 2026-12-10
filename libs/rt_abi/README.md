# rt_abi 标准库：后端运行时符号绑定

源名与 C 符号解耦：分配/释放用 `@[extern "__yh_runtime_malloc"]` 等显式链接名，退出用 `_exit`。需要支持 `@[extern "symbol"]` 的编译器构建。

```yh
import rt_abi

let p *void = rt_abi.alloc(64)
rt_abi.release(p)
rt_abi.exit_now(1)
```

- `alloc`/`release` 绑定 `__yh_runtime_malloc`/`__yh_runtime_free` 弱符号。
- `exit_now` 绑定 `_exit`，带 noreturn。
- 依赖 `@[extern "symbol"]`；发布种子需包含该语法。
