# 状态机与核心模型

## 文件

- `cache_atomicity.py`：缓存提交/发布的 Z3 有界展开 + 归纳步；退出码 0 表示
  「不安全实现有反例，安全实现归纳不变」。
- `CacheAtomicity.tla`：缓存状态机的同构 TLA+ 规格。TLC 未随仓库分发。
- `parser_type_core.py`：parser 分隔符栈与类型表引用的显式状态穷举；安全闭包
  无违反、不安全实现均找到反例，退出码 0 才算通过。

## 边界

缓存模型只覆盖一个记录、两个内容版本、一次构建、崩溃、外部损坏与格式号漂移。
它不建模真实 fsync、部分写、多 key 交错或锁竞争。

parser/类型模型只覆盖核心不变量：

- 分隔符栈匹配、深度有界、结束时栈空；
- 类型引用已存在且完整、数组大小自洽、别名无二环。

它不覆盖完整语法、类型推导、泛型或代码生成。整个编译器不塞进证明器。

## 运行

```bash
just judge-model
# 或
python3 tests/judge/model/cache_atomicity.py --json
python3 tests/judge/model/parser_type_core.py --json
```

缺 z3 时缓存模型用 `--allow-missing` 记 gap；默认失败，避免静默跳过。
