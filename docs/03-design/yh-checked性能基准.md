# checked 默认档性能与体积基准

测量日期：2026-12-14。机器：Darwin arm64，12 核，测量时 load average 约 4。
本基准只比较 lowering 的 checked 开关，不比较 ASan。

## 方法

`tools/checked-benchmark.py`：

- 同一个数组求和程序
- checked 侧不设置 `YH_CHECKED`
- unchecked 侧设置 `YH_CHECKED=0`
- 两侧交替运行 9 次，报告 median、min、max
- 退出码 0 表示循环确实执行，`total == 0` 会返回 99
- 默认 checked 现在使用 O2；旧默认 unchecked 基线使用 O0
- 另测显式 O0 checked 作为无优化对照

编译器自身：

- 用当前 `yh` 冷编 `compiler/`
- checked 与 `YH_CHECKED=0` 交替各 3 次
- 记录构建墙钟时间和产物 `compiler/.build/yh` 大小

## 结果

生成程序，默认 checked O2 对比旧默认 unchecked O0：

| 项 | checked O2 | unchecked O0 | 变化 |
| --- | ---: | ---: | ---: |
| 运行 median | 0.018655 s | 0.527981 s | 快约 28 倍 |
| 代码大小 | 33,856 B | 33,600 B | +256 B，+0.76% |

生成程序，显式 O0 对照：

| 项 | checked | unchecked | 变化 |
| --- | ---: | ---: | ---: |
| 运行 median | 0.5413 s | 0.4906 s | +10.3% |
| 运行 min | 0.5360 s | 0.4826 s | +11.1% |
| 运行 max | 0.9129 s | 0.8106 s | +12.6% |
| 代码大小 | 33,792 B | 33,600 B | +192 B，+0.57% |

生成程序 O2：

- checked 和 unchecked 都被优化到约 0.0186 s。
- 代码只差 192 B。
- 该循环被优化，O2 数字不能解释 checked 的执行期开销。

编译器自身：

| 项 | checked | unchecked | 变化 |
| --- | ---: | ---: | ---: |
| 冷构建 median | 2.685 s | 2.144 s | +25.2% |
| 产物大小 | 66,742,800 B | 65,552,928 B | +1,189,872 B，+1.82% |

## 解释

- 默认 checked 使用 O2，这是运行期不下降的关键；显式 `-O0` 仍保留 +10% 的
  对照结果。

- 默认 checked 使用 O2 后，数组循环比旧默认 unchecked O0 快约 28 倍，
  默认档没有运行期性能下降。
- 显式 O0 时，checked 数组循环每个下标多一次边界比较，运行期约 +10%。
- 编译器自身模块多、索引和切片访问多，冷构建约 +25%。
- 编译器二进制增大约 1.8%。
- O2 生成程序检查被优化，默认档的运行时不再承担这些比较。
- 以上是单机、单负载区间结果。没有 profiler 归因，不能把 10% 或 25% 外推到所有项目。

## 复现

```text
python3 tools/checked-benchmark.py --compiler ./yh --runs 9
```

默认是 `--checked-opt 2 --unchecked-opt 0`。显式 O0 对照可加
`--checked-opt 0 --unchecked-opt 0`。
编译器冷构建用 `compiler/` 项目清空 `.build` 后分别设置 `YH_CHECKED=0`。
