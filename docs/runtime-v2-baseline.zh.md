# 运行时 V2 基线与看板 PoC 结果（2026-12-08）

本文件记录可复现的基线与端到端 PoC 证据。**结论不以「换了 VM」作为性能依据**：
下面把解释执行、持久化、响应体积分别测量，并给出看板链路在同源码、同隔离
数据下新旧运行时的逐项对比。

- 机器：本机 macOS（Apple Silicon），Python 3.13.16，Node v22.23.3
- 数据：`~/mcl-spaces/sample-board` 的源码副本，**删除 `data.json`** 后由 Space
  自身 `bootstrap` 写入固定种子（2 迭代 + 10 任务），每次运行重新准备
- 复现：

```sh
MCL_PROFILE=1 python sdk/bench/runtime_bench.py --iterations 10
python sdk/bench/kanban_poc.py --compare
PYTHONPATH=sdk/src python sdk/bench/capability_audit.py --spaces-root ~/mcl-spaces
```

原始数据：`sdk/bench/results/`。

## 1. 延迟与体积

每步 10 次迭代；数值为 HTTP 往返 p50/p95（毫秒），体积为响应 JSON 字节数 p50。

| 步骤 | strict p50 | strict p95 | legacy p50 | legacy p95 | strict 字节 | legacy 字节 |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| `init`（看板加载） | 8.94 | 14.82 | 29.91 | 35.30 | 1,149 | 51,530 |
| `open_task_detail` | 2.31 | 2.73 | 5.86 | 6.18 | 1,895 | 52,940 |
| `advance_next` | 18.51 | 23.22 | 50.45 | 51.82 | 58,208 | 86,287 |
| `advance_prev` | 21.00 | 21.64 | 53.02 | 59.05 | 58,178 | 86,226 |
| `reload`（start+page+init） | 23.58 | 24.23 | 44.12 | 48.84 | 9,279 | 51,530 |

整体（52 次调用）：

| 模式 | invoke p50 | invoke p95 | 方法执行 p50 | 持久化 p50 | 执行占比 | 持久化占比 | 解释器调用 |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | :--- |
| `strict` | 18.51 | 24.03 | 8.26 | 0.001 | 68.8% | 1.1% | 52/52 |
| `legacy` | 44.12 | 53.26 | 28.53 | 0.001 | 86.1% | 0.5% | 0/52 |

## 2. 归因

1. **响应体积**是最确定的收益：`init` 从 51.5KB 降到 1.1KB（整份状态 → 差异
   补丁）；`advance` 仍要携带 `devspace_store_v1`（Space 自己的全量集合快照），
   从 86KB 降到 58KB。体积收益来自**补丁契约**，与新解释器无关。
2. **执行耗时**：`strict` 的方法执行 p50 8.26ms，`legacy` 28.53ms。差异主要
   来自旧路径在每次嵌套调用里整份导出/回写页面状态
   （`export_state` + `plain_state_value`），cProfile 显示其曾占 `board` 调用的
   60% 以上；V2 只注入服务方法实际读取的页面根（`page_state_reads`）后，
   同一调用从 158ms 降到 22ms（cProfile 口径）。
3. **持久化不是热点**：`_snapshot_all()` + `data.json` 写盘 p50 ≈ 0.001ms、
   p95 ≈ 0.43ms，占比 ≤1.1%。本次**不修改**持久化格式；如果未来 Space 的集合
   规模变大，应单独评估按根存储/增量写入，而不是归因给解释器。
4. **HTTP/序列化开销**：`invoke - method_run` 的差值主要是 loopback 请求、
   JSON 序列化与响应编码；`strict` 的 58KB 响应仍比 `legacy` 的 86KB 小。

## 3. 看板端到端 PoC

判定标准：同源码、同隔离种子，走通「打开任务详情 → 推进到相邻状态 → 弹窗与
看板刷新 → 重载后复核数据」，并验证失败/版本冲突不会被当成成功。

| 断言 | strict | legacy |
| :--- | :--- | :--- |
| 任务 `task-dw-seed`（doing → review） | ✅ | ✅ |
| 打开详情后 `modal = task_detail` | ✅ | ✅ |
| 推进后详情状态 = `review`、列计数变化 | ✅ | ✅ |
| 刷新（start + page + init）后仍为 `review` | ✅ | ✅ |
| 过期 `expected_version` → `conflict: true` | ✅ | ✅ |
| 每步 `methodReturnData` 一致 | ✅ | ✅ |
| 最终看板列内容一致 | ✅ | ✅ |
| 执行器 | 4 步全部 `structured` | 旧 `exec`（无 `invocation` 元数据） |

看板链路在 `strict` 下的每一步都是结构化执行；唯一没走解释器的是 4 个网络
抓取方法（本次 PoC 不触发它们）。

### 点击级（jsdom）

`browser/test/pocKanban.test.ts` 在真实页面产物上：

- 点击任务卡片 → 详情弹窗出现，且只产生 **1 次** invoke（最近目标分派）；
- 点击「下一列 →」→ 状态标签变为目标状态，只产生 **1 次** invoke；
- 该用例在 `MCL_POC_BASE_URL` 指向的 PoC 宿主上通过；无宿主时跳过。

## 4. 运行时的能力覆盖

| Space | 结构化覆盖率 | 主要缺口 |
| :--- | ---: | :--- |
| `sample-chat` | 17/17 | — |
| `calculator` | 28/28 | — |
| `sample-board` | 171/175 | `urllib` 网络 |
| `sample-docs` | 92/102 | 文件/压缩/CSV/DOCX/PDF/`os`/`lambda` |
| `sample-research` | 202/208 | `os`/`subprocess`/`lambda` |

详见 [`runtime-v2-migration.zh.md`](./runtime-v2-migration.zh.md)。

## 5. 局限

- 延迟是 loopback + jsdom/进程内测量，不等同于真实浏览器点击到可见更新的
  p95；真实浏览器需在面板重建渲染包后测（见迁移文档第 5 节）。
- 单机单次采样；表里的数字用于**同机对比与归因**，不作为绝对性能承诺。
- `advance` 的 58KB 响应仍被 Space 自己的 `devspace_store_v1` 撑大；如果把它
  改成增量快照，响应会进一步下降，但这属于 Space 业务/持久化改造，不在本次
  范围内。

## 6. 2.2.0 三引擎基线（2026-12-08）

复现：

```sh
MCL_PROFILE=1 python sdk/bench/runtime_bench.py \
  --iterations 10 --engines tree,compiled,legacy
```

原始数据：`sdk/bench/results/runtime-bench-20261208-2240.json`。计时与内存分两
轮：计时轮不打 `tracemalloc`；内存轮用 1 次迭代测量每步峰值（含 loopback 与
序列化开销），不参与延迟统计。

### 6.1 每步 p50/p95 与峰值内存

| 步骤 | tree p50 | tree p95 | compiled p50 | compiled p95 | legacy p50 | legacy p95 |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| `init` | 10.72 | 16.86 | 12.90 | 20.10 | 30.49 | 33.78 |
| `open_task_detail` | 2.59 | 3.20 | 3.00 | 3.67 | 5.80 | 6.46 |
| `advance_next` | 30.40 | 35.29 | 33.28 | 40.44 | 59.80 | 66.43 |
| `advance_prev` | 32.60 | 33.41 | 35.79 | 37.60 | 62.89 | 68.23 |
| `reload` | 25.13 | 31.67 | 27.64 | 28.80 | 44.59 | 55.68 |

| 引擎 | invoke p50 | 方法执行 p50 | 持久化 p50 | 峰值内存 p50 | 每步成本 | 步数 | 执行占比 |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `tree`（默认） | 25.13 | 9.83 | 0.001 | 1,162 KB | 6.19 µs | 127,216 | 76.9% |
| `compiled` | 27.64 | 12.03 | 0.001 | 1,075 KB | 7.14 µs | 126,592 | 79.1% |
| `legacy` | 44.59 | 29.27 | 0.001 | 1,476 KB | —（`exec` 不插桩） | — | 87.8% |

### 6.2 归因

1. **默认仍是树遍历**：编译闭包执行器把每步 dict 分派换成了闭包调用，但每个
   表达式/语句多一次 Python 函数调用，在 kanban 链路上比树遍历慢约 10–15%
   （方法执行 9.83 → 12.03ms，每步 6.19 → 7.14µs）。因此 `MCL_EXEC_ENGINE`
   默认 `tree`；compiled 保留为可切换实现，后续可做内联/跳转表优化。这个
   结论以基准为准，不把「换执行器」当收益。
2. **legacy 仍慢在整份状态导出/回写**：方法执行 29.27ms，约是 tree 的 3 倍；
   `init` 响应 51.6KB vs 1.2KB（差补丁契约）。与 2.1.0 的归因一致。
3. **持久化不是热点**：`persist_ms` p50 0.001ms，占比 <1%。
4. **内存**：compiled 峰值最低（1,075KB），tree 1,162KB，legacy 1,476KB；
   `tracemalloc` 口径包含 HTTP loopback/序列化，用于同机相对比较。

### 6.3 端口/差分证据

- `sdk/bench/results/capability-audit-*.json`：默认 559/573、lowering-on 570/573。
- `sdk/bench/results/differential-*.json`：6 个 Space 动态 11 个用例零分歧，
  Space 源码 SHA-256 前后一致。
- 端口单测覆盖未配置/越界/超限/超时/取消；`test_capabilities.py` 与
  `test_capability_facades.py`。
