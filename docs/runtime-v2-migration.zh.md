# 运行时 V2 兼容性与迁移

本文说明 2.0 → 2.1 的兼容性缺口、Space 灰度方式、回退步骤与各 Space 的实测
审计结果。契约见 [`runtime-v2-contract.zh.md`](./runtime-v2-contract.zh.md)。

## 1. 默认行为与灰度

- 参考宿主缺省以 `compat` 运行：能结构化执行的方法走新解释器，不能的走旧
  `exec`，并回报 `execution_mode` / `legacy_reason`。
- 每个 Space 可用 `SPACE.md` 的 `runtime:` 显式选择 `strict` / `compat` /
  `legacy`；环境变量 `MCL_RUNTIME_MODE` 改宿主缺省。
- 新 Space 建议 `strict`；老 Space 建议先 `compat`，观察
  `runtime.capabilities` 与按需调用里的 `invocation.execution_mode`，再把不支持
  的方法迁移完切 `strict`。
- 回退：把 `SPACE.md` 的 `runtime` 改为 `legacy`（或删除该行并把
  `MCL_RUNTIME_MODE=legacy`），重启宿主即可回到 2.0 行为。`legacy` 下
  `contract_version` 广播为 2.0.0，渲染器退回冒泡事件与整份状态补丁。

```sh
# 宿主缺省切回 2.0 语义（灰度整体回退）
MCL_RUNTIME_MODE=legacy scripts/mcl-reference-host.sh restart

# 单个 Space 回退
# SPACE.md: runtime: legacy
```

## 2. 契约差异清单

| 项目 | 2.0.0 | 2.1.0 | 影响 |
| :--- | :--- | :--- | :--- |
| 方法解析 | 裸名合并，页面覆盖服务 | 命名空间分派，同名共存 | 同名 Space 的调用目标变化；本机 5 个 Space 无同名 |
| 未打开的子页动作 | 回退入口快照 | 按需编译；缺页报错 | 之前会执行错页面方法，现在返回 `PAGE_NOT_FOUND` |
| `statePatch` | 整份页面状态 | 仅变更根 + `stateRemovedKeys` | 按根合并的客户端兼容；把 `statePatch` 当整份状态替换的客户端需要改用 `legacy` |
| `returnData` | 整份页面状态 | 方法返回值 | 渲染端只把它用于记录 `remoteDataSnapshotMap`；工具通道一直用 `methodReturnData` |
| 页面 → 服务状态 | 服务可读写页面状态并回传 | 服务只读页面状态、不回传 | 依赖「服务改页面状态」的写法需要迁到页面方法 |
| 事件分派（渲染器） | 冒泡，祖先也触发 | 最近目标；`bubble: true` 显式恢复 | 卡内按钮不再同时触发卡片；需要父级响应时加 `bubble` |
| 执行预算 | 无 | 步数/深度/超时/取消 | 死循环方法会以 `EXECUTION_*` 失败而不是挂住宿主 |
| 编译诊断 | 少量 | 新增 `MCL-DISPATCH-*`、`MCS-FLOW-*`、`MCL-EVENT-001`、`MCL-LAYOUT-001` | `mcl_compile` / `runtime/start` 的诊断列表变长，属预期 |

## 3. 各 Space 的结构化覆盖（2026-12-08 实测）

```sh
PYTHONPATH=sdk/src python sdk/bench/capability_audit.py --spaces-root ~/mcl-spaces
```

| Space | 页面方法 | 服务方法 | 结构化 | 不支持 | 缺口 |
| :--- | ---: | ---: | ---: | ---: | :--- |
| `sample-chat` | 11 | 6 | 17/17 | 0 | — |
| `calculator` | 25 | 3 | 28/28 | 0 | — |
| `sample-board` | 110 | 65 | 171/175 | 4 | `urllib` 网络抓取（`_http_json`、`_collect_hn`、`_collect_reddit`、`_collect_v2ex`） |
| `sample-docs` | 56 | 46 | 92/102 | 10 | `open`、`zipfile`、`csv`、`io`、`docx`、`pypdf`、`xml.etree`、`html`、`zlib`、`os`、`ord`、`lambda` |
| `sample-research` | 131 | 77 | 202/208 | 6 | `os`、`subprocess`、`lambda`（`sorted(key=...)`） |

结论：**所有页面方法**都能结构化执行；缺口集中在服务侧的宿主能力（文件、
网络、进程）与 `lambda`。这些正是任务要求「由宿主端口授权提供，不直接暴露
宿主环境」的部分。

### 迁移建议

1. **页面代码**：无需改动。`compat` 与 `strict` 下页面方法已全部走解释器。
2. **文件/网络/进程方法**：下一阶段增加宿主端口（`files.read_bytes`、
   `http.get_json`、`proc.run`）并在编译期把 `import open/urllib/subprocess`
   替换为端口调用；本阶段不静默改语义，也不在解释器里放行标准库。
3. **`lambda`**：用显式辅助方法或 `by keyExpr` 以外的排序键替代；`sample-research`
   的 5 个列表方法都只差这一处。
4. **`ord`**：加入内建白名单即可（无宿主风险），可在下一补丁处理。

## 4. 本机运行与验证

```sh
# 1) 单测 / golden
cd sdk && ../.venv/bin/python -m pytest -q
cd ../sdk && ../.venv/bin/python tests/run_golden_cases.py

# 2) 渲染包
cd browser && npm test && npm run build

# 3) 重启参考宿主（8765），面板所见即新契约
scripts/mcl-reference-host.sh restart
curl -s http://127.0.0.1:8765/api/space/spaces/sample-board/runtime/start | head -c 400

# 4) 看板 PoC（同源码 + 隔离种子，strict 与 legacy 对比）
python sdk/bench/kanban_poc.py --compare

# 5) 性能基线
MCL_PROFILE=1 python sdk/bench/runtime_bench.py --iterations 10
```

## 5. host 面板与插件

- 参考宿主由插件配置指向本仓 8765，插件无需改配置；重启宿主即生效。
- 插件的浏览器半包是**预构建产物**，本次没有改插件仓。服务端契约（差异补丁、
  `stateRemovedKeys`、`invocation`）对现有渲染端兼容，面板可以验证看板链路
  （`invocation.execution_mode` 在工具返回里可见）。
- UI V2 的「最近目标事件分派」属于渲染器行为：已在 `browser/` 实现并由
  `browser/test/runtimeV2.test.ts`、`browser/test/pocKanban.test.ts` 覆盖；要
  在面板里生效，需要在 `extension` 仓用 `browser/dist` 重建
  `client/client.js` 并发版（本任务范围外）。
- 现有插件渲染端把 `statePatch` 按根合并，因此在 `strict`/`compat` 的看板上
  不需要改插件即可工作；若遇到把补丁当整份状态替换的旧宿主，使用 `legacy`。

## 6. 已知限制

- 参考宿主仍是单用户、进程内 `db`；页面状态按路由快照共享，不是多会话隔离。
- `_snapshot_all()` 与整份 `data.json` 写盘仍是 Space 业务代码的选择；本次只
  测量与归因，不改进持久化格式（见基线文档）。
- 解释器不支持的语法在 `compat` 下走旧执行器，不会「半结构化」执行；同一个
  方法要么全程解释、要么全程 `exec`。
- `lambda` 与 `with` 在 `strict` 下是编译错误；需要时先迁移或留在 `compat`。

## 7. 2.2.0 升级：语义 v2、能力端口与 lowering

### 7.1 行为差异

| 项目 | 2.1.0 | 2.2.0 | 影响 |
| :--- | :--- | :--- | :--- |
| `lambda` | 编译期不支持 | 支持（位置参数/默认值） | sample-docs / sample-research 的 `sorted(key=...)` 方法转为结构化 |
| `ord`/`chr` 等 | 不支持 | 支持 | `_col_index` 转为结构化 |
| 同步 `with` | 不支持 | 支持 | 端口句柄/façade 的标准写法 |
| 动态 `exec`/`eval`/`compile` | 普通未定义名 | `MCS-FLOW-004` | 诊断更明确 |
| 预算/超时/取消 | `InterpretationError` | `ExecutionControlError`（不可被 `except Exception` 吞） | 业务异常处理更安全 |
| 契约版本 | 2.1.0 | 2.2.0（继续接受 2.0.0/2.1.0） | 增量字段，不改既有语义 |
| 引擎 | 仅树遍历 | 树遍历（默认）/编译闭包（`MCL_EXEC_ENGINE=compiled`） | 默认不变 |

### 7.2 覆盖（2026-12-08 实测，5 个业务 Space + sample-lab）

```sh
PYTHONPATH=sdk/src python sdk/bench/capability_audit.py --spaces-root ~/mcl-spaces
PYTHONPATH=sdk/src python sdk/bench/capability_audit.py --spaces-root ~/mcl-spaces --compat-imports
```

| Space | 默认 structured / total | lowering-on structured / total |
| :--- | ---: | ---: |
| sample-chat | 17/17 | 17/17 |
| calculator | 28/28 | 28/28 |
| sample-board | 171/175 | 175/175 |
| sample-docs | 94/102 | 100/102 |
| sample-research | 206/208 | 207/208 |
| sample-lab | 43/43 | 43/43 |

剩余不可支持项（lowering-on）：`_docx_to_markdown`（python-docx API，需宿主
documents 适配器）、`_pdf_to_text`（pypdf/PyPDF2/fitz，需宿主适配器）、
`sync_gsc_now`（通用 subprocess/sys/tempfile，需改用声明式 `tasks` 端口）。

### 7.3 启用 lowering（验证用，默认关闭）

```sh
MCL_CAP_COMPAT_IMPORTS=1 \
MCL_CAP_FILES_ROOTS="$HOME/mcl-spaces,$PWD" \
MCL_CAP_HTTP_HOSTS="api.example.com" \
scripts/mcl-reference-host.sh restart

# 查看端口配置与审计
curl -s http://127.0.0.1:8765/api/internal/mcl/capabilities | head -c 800
```

关掉 `MCL_CAP_COMPAT_IMPORTS`（或设 0）并重启即回到默认行为；Space 源码无需
改动。不要在没有文件/网络白名单的机器上打开 lowering，否则对应方法会以
`CAPABILITY_DENIED` / `CAPABILITY_UNAVAILABLE` 失败（这是稳定、可观测的失败，
不是静默降级）。

### 7.4 回退

- 任何 Space：`SPACE.md` 的 `runtime: legacy`，或宿主 `MCL_RUNTIME_MODE=legacy`。
- 只回退 lowering：`MCL_CAP_COMPAT_IMPORTS=0` + 重启宿主。
- 只回退执行器：`MCL_EXEC_ENGINE=tree`（2.2.0 默认即 tree）。
