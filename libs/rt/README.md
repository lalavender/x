# rt 标准库：纯 yh 字节与字符串运行时

`rt.copy` 与 `rt.length` 不声明任何外部符号，旧种子也能编译。分配、释放与
退出绑定在 [rt_abi](../rt_abi/README.md)。

```yh
import rt

rt.copy(dst, src, n)
rt.length(cstr)
```

从 prelude 迁出的 `memcpy`/`strlen` 由这两个入口承担；链接名冲突场景由
`rt_abi` 使用 `@[extern "name"]` 处理。
