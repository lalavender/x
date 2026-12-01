# 契约版本输出与 testkit 门面收口

日期：2026-11-29

## 1. `yh version --contracts` 输出六组契约

`compiler/build/api.yh::mb_print_contracts` 现在输出：

```text
iface-min=1
iface-max=3
ctiface=1
ir-function=9
ir-module=3
cache-schema=3
ir-function-cache=3
```

原先缺 `cache-schema` 与 `ir-function-cache`；`CACHE_SCHEMA_VERSION` /
`IR_FUNCTION_CACHE_VERSION` 改为 pub，供构建侧统一输出。常量仍由
`check`/`ir`/`cache` 各自拥有，统一入口是 `--contracts`。

`tests/modules/build-check.py` 的契约键检查已同步加入两项。

## 2. testkit 剩余门面

新增：

- `build.mb_test_init`：自身路径 + 标准库装载
- `build.mb_test_index_file`：测试发现的单文件索引
- `build.mb_test_restore_file`：前端文件快照切回

testkit 的直接 build 调用从 8 处/7 符号降到 **7 处/6 符号**，全部为
`mb_test_*` 或 `mb_build_modules`；`mb_resolve_self_path` /
`mb_restore_front_file` / `load_stdlib` / `pj_index_file` 已降为 build 私有。

## 3. 验证

```text
just test            通过（50s）
just selfhost-native 通过（1m38s；固定点 + 127/127→128/128 项目用例）
```

未滚种子。
