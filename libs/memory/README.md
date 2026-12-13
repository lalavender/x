# libs/memory —— yh 显式内存管理

`import memory;` 提供三档显式分配：

| 场景 | 用什么 |
| --- | --- |
| 单个对象、生命周期跨函数 | `alloc` / `release`；需要改大小用 `reallocate` |
| 大小已知、生命周期在一个函数内 | `FixedBuffer`（调用方缓冲区，零系统调用） |
| 数量不定、生命周期一致、可整批丢 | `Arena`（按需分配块、整批回收） |

语言没有析构、引用计数与 GC；`defer` 只提供作用域出口延迟执行（不改变所有权）：
所有权完全由调用方显式管理，结构体按值复制**不产生新所有者**。设计与取舍见
[`docs/03-design/yh-memory标准库设计.md`](../../docs/03-design/yh-memory标准库设计.md)。

## 块来源与配对

所有生产代码统一 `import memory`，由本模块调用 `rt_abi`。Linux/Darwin
转发平台 libc `malloc/free`，Windows 使用 `HeapAlloc/HeapFree`。用户指针至少
16 字节对齐。默认分配器在用户指针前放 16 字节头（magic、请求长度），在 payload
末尾放 8 字节哨兵；`release` 校验 magic 和哨兵，失败时写
`memory: invalid free` 并退出。用户请求长度仍由调用方保存，因为
`resize`/`free`/`reallocate` 的旧长度是调用契约的一部分。

- `resize` / `free` / `reallocate` 都要求调用方提供旧长度；
- 分配和释放必须走同一个运行时入口；不要用平台 libc 直接释放 `memory.alloc`
  的块，Windows 与 Linux/Darwin 的内部实现不同。

`libs/rt_abi` 只保留后端符号绑定。除 `libs/memory` 与 `libs/rt_abi` 自身测试外，
生产代码不得直接调用 `rt_abi.alloc/release`；`tools/memory-seam.py` 检查这条边界。

## 堆层（api.yh）

| API | 契约 |
| --- | --- |
| `alloc(byte_count u64) *void` | 申请指定字节数；失败返回 0；`alloc(0)` 返回非空地址；结果至少 16 字节对齐；不初始化 |
| `release(data *void) void` | 释放 `alloc`/`reallocate` 的地址；允许 0 |
| `copy(destination *void, source *void, byte_count u64) *void` | 复制并返回目标；源与目标不得重叠 |
| `reallocate(data *void, old_size u64, new_size u64) *void` | 见下 |

`reallocate` 的固定顺序是「先分配 → 复制 `min(old_size, new_size)` → 成功后
释放旧块」：

- `data == 0`：等价 `alloc(new_size)`，`old_size` 忽略；
- `new_size == 0`：释放 `data` 并返回 0；
- 新分配失败：返回 0，**旧块与内容保持不变**，释放责任仍在调用方；
- `old_size` 必须与分配时一致，传错是未定义行为。

## FixedBuffer（fixed_buffer.yh）

```yh
pub struct FixedBuffer {
    buffer *u8    // 调用方缓冲区起始地址
    capacity u64  // 缓冲区总字节数
    used u64      // 已线性分配到的偏移
}
```

`fixed_buffer_init(buffer, capacity)` 只记录地址与容量，不分配、不清零。
`buffer == 0` 或 `capacity == 0` 返回零值，此后所有分配失败。

| API | 契约 |
| --- | --- |
| `fixed_buffer_alloc(fixed_buffer, byte_count)` | 16 字节绝对地址对齐；空间不足返回 0 且 `used` 不变；`0` 长度返回当前对齐地址、不推进 `used` |
| `fixed_buffer_alloc_aligned(fixed_buffer, n, alignment)` | 按绝对地址对齐；`alignment` 为 0 或非 2 的幂返回 0 |
| `fixed_buffer_resize(fixed_buffer, data, old_size, new_size)` | 最近分配可扩大/缩小并返回 1；非最近分配只在缩小时返回 1（不回收空间）；其余返回 0 |
| `fixed_buffer_free(fixed_buffer, data, byte_count)` | 仅最近分配回收并返回 1；非最近返回 0 |
| `fixed_buffer_reset(fixed_buffer)` | `used = 0`，此前地址全部失效 |
| `fixed_buffer_owns(fixed_buffer, data)` | 地址落在 `[buffer, buffer+capacity)` 返回 true；只作断言辅助 |
| `fixed_buffer_capacity(fixed_buffer)` / `fixed_buffer_used(fixed_buffer)` | 容量 / 已用偏移 |

「最近分配」判定是 `data + old_size == buffer + used`。对齐填充计入 `used`，
`free` 时保留（与 Zig `FixedBufferAllocator` 一致）。`reset` 不释放、
不清零缓冲区；缓冲区仍由调用方保管，FixedBuffer 不拥有它。

## Arena（arena.yh）

```yh
pub struct Arena {
    head *void     // 最新块；私有布局，0 表示无块
    block_size u64 // 初始块容量；0 表示默认 64 KiB，只由 arena_init 设置
}
```

零值 Arena 等价「默认块大小且尚未映射」，可以直接 `arena_alloc`。
新块容量取三者最大并向上取整到 16：`block_size`、当前块 `size + size/2`
（约 1.5 倍）、请求所需的最小容量（含最坏对齐余量）。新块挂链头。

| API | 契约 |
| --- | --- |
| `arena_init(block_size)` | 只记录容量；0 表示默认 64 KiB，非 0 向上取整到 16，超过 `ARENA_MAX_BLOCK_SIZE` 时钳到上界（映射阶段失败） |
| `arena_alloc(arena, byte_count)` | 16 字节绝对地址对齐；失败返回 0，已有块与内容不变 |
| `arena_alloc_aligned(arena, n, alignment)` | 绝对地址对齐；非法对齐返回 0；新块容量包含最坏对齐余量 |
| `arena_resize(arena, data, old_size, new_size)` | 仅最近分配可原地调整；非最近缩小返回 1（不回收）；其余返回 0 |
| `arena_free(arena, data, byte_count)` | 仅最近分配回收；非最近返回 0 |
| `arena_reset(arena, mode)` | `free_all` 释放全部块并归零；`retain` 保留最新块、释放其余、`used = 0` |
| `arena_release(arena)` | 释放全部块，`block_size` 保留以便复用 |
| `arena_capacity(arena)` | 所有块 payload 容量之和（不含块头） |

`arena_reset` / `arena_release` 之后此前返回的所有地址立即失效，不调用任何
析构。逐对象 `arena_free` 只在最近分配上有效；批量场景一律走 `reset`。
`block_size` 在 `test` 之外只由 `arena_init` 设置，不要手改 `head`。

## 失败与误用

| 场景 | 行为 |
| --- | --- |
| 映射/空间不足、加法溢出 | 返回 0；保留已有块与内容 |
| 对齐参数非法（0、非 2 的幂） | 返回 0 |
| 零长度分配 | 返回非空地址，不推进游标 |
| `release(0)` / `*_free(…, 0)` / `*_resize(…, 0)` | 无操作（resize 返回 0） |
| 非最近分配 free / 扩大 resize | 返回 0，不回收 |
| 重复释放、释放非本分配器地址、释放后使用、空句柄 | 快速模式未定义行为；debug 模式拒绝 |
| 复制句柄后双释放 | 快速模式未定义行为；debug 模式拒绝 |

快速模式不保留分配元数据，重复释放仍是未定义行为。测试期可调用
`memory_debug_enable()` 或给编译器设置 `YH_MEMORY_DEBUG=1`，启用 32 字节头、
尾哨兵和 live 链表；`release` 会校验头部与哨兵，释放前填毒，非法释放写
stderr 后以 1 退出。debug 模式只支持单线程。

## debug 分配器（测试期）

```yh
memory_debug_enable()
let p *void = alloc(16)
// ... 写入 p
release(p)
$assert(memory_debug_live_count() == 0, "泄漏")
memory_debug_disable()
```

- 头 32 字节：`magic/size/next/reserved`；payload 后 8 字节哨兵。
- `memory_debug_validate(data)` 检查头与哨兵；`memory_debug_release(data)` 返回
  1 成功、0 拒绝，便于测试越界写。
- `memory_debug_live_count()` 返回未释放的跟踪块数。
- 编译器入口识别 `YH_MEMORY_DEBUG=1`，在第一次分配前启用，并在退出时报告
  未释放块数。
- 只用于测试和诊断；正式构建保持快速模式，不付头部和哨兵成本。

## 与 Zig 的差异

- 没有泛型 `Allocator` vtable：本模块是直接 API；`FixedPool`/`Allocator`
  只在出现真实消费者时才排期（设计文档 §8）。
- 没有 `resize`/`remap`/堆上任意对齐：运行时头部不记用户长度，也没有公开的
  原地 resize/remap；大对齐走 `fixed_buffer_alloc_aligned` / `arena_alloc_aligned`。
- Arena 的 `retain` 不把最后一块预扩到总容量（运行时不提供原地扩块接口）。

## 测试

- 语言内测试：`memory.test.yh` 五个 `test` 块，覆盖堆、debug 分配器、
  FixedBuffer、Arena 与映射失败注入；在 `libs/` 目录执行
  `yh test --filter memory`（O0），`yh -O2 test --filter memory`（O2）。
- 跨模块消费者：`tests/modules/projects/memoryuse`，登记在
  `tests/modules/build-check.py` 的 `stdlib-run` 用例里。

失败注入只服务 Arena 映射路径：`arena.yh` 的私有
`memory_test_fail_after` 默认 `-1`（关闭）、`memory_test_map_count` 默认 `0`，
测试在模块内改写，不向接口文件导出 `test_*`。
