# Changelog

## 0.2.1 — 2026-12-03

### Changed

- **零第三方依赖**：`mcl_sdk` 不再依赖 pydantic。新增 `mcl_sdk/model.py` 提供 SDK 实际用到的那一小块模型能力（字段默认值与 `default_factory`、`model_dump`、`model_validator(mode="after")`、`ConfigDict(extra=...)`、`model_copy` / `model_validate`），其余全部走标准库。
- `pyproject.toml` 的 `dependencies` 清空；`dev` 只剩 `pytest`。

### Why

host 插件要自带宿主：它得在目标机上直接跑 `python -m mcl_sdk.server`。host 桌面运行时自带的 Python 是带 hardened runtime 签名的，拒绝加载未签名的扩展模块（`pydantic_core` 会报 `different Team IDs`），所以宿主要么捆绑一个独立运行时（几十 MB），要么彻底不依赖任何 C 扩展。后者更小、更稳，也符合"参考宿主只用标准库"的原始定位。

### Deliberate limits

- 构造时不做类型强制转换（JSON 进来本来就是正确类型）；未知字段默认忽略，`extra="forbid"` 时报错。
- after-validator 可以改 `self`；没有 before-validator、alias 之外的 pydantic 特性。

### Tests

`sdk/tests/test_model.py` 8 项；全量 127 项通过。

## 0.3.0 — 2026-12-08

MCL/MCS 运行时 V2：隔离页面与服务契约，结构化执行 IR 窄范围原型，看板端到端 PoC。

### Added

- **方法命名空间**：`ExecutionIRMethod` 增加 `namespace` / `route` /
  `execution_mode` / `structured_ir` / `unsupported_reasons` /
  `page_state_reads`；快照索引改为 `(namespace, route, name)`，页面方法与 MCS
  方法同名时各自可达，不再互相覆盖。
- **三种运行时模式**：`SPACE.md` 的 `runtime: strict | compat | legacy`
  （或 `MCL_RUNTIME_MODE`）。`strict` 只跑解释器；`compat` 结构化优先、其余
  走旧 `exec` 并回报 `execution_mode`/`legacy_reason`；`legacy` 回到 2.0 语义。
  `runtime/start` / `runtime/page` 新增 `runtime` 块（模式、契约版本、补丁粒度、
  事件分派、能力统计）。
- **结构化执行 IR + 解释器**（`domain/parser/flow_ir.py`、
  `application/runtime/interpreter.py`）：把归一化方法体编译成封闭 JSON 指令树，
  由 `FlowInterpreter` 执行；能力模块白名单（`uuid/json/datetime/math/re`）、
  内建与异常白名单、dunder 拒绝、未定义名静态拦截。支持赋值/条件/循环/
  try-except/return/del/await/推导式等。
- **执行预算**：`MCL_EXEC_MAX_STEPS`（200000）、`MCL_EXEC_MAX_DEPTH`（32）、
  `MCL_EXEC_TIMEOUT_MS`（30000）、`ctx.cancel_event`；新增
  `CALL_DEPTH_EXCEEDED` / `EXECUTION_BUDGET_EXCEEDED` / `EXECUTION_TIMEOUT` /
  `EXECUTION_CANCELLED`。
- **状态差异补丁**：2.1 响应 `statePatch` 只含变更根，新增
  `stateRemovedKeys` / `stateVersion`；`returnData` 回到方法返回值语义。页面
  状态提交只发生在最外层调用结束；页面→服务调用只注入服务实际读取的页面根。
- **路由按需编译**：未打开过的子页动作按 `(space, route)` 按需编译，不再回退
  入口快照；缺页返回 `PAGE_NOT_FOUND`/`PAGE_COMPILE_FAILED`。
- **迟到响应**：`runtime/start`/`runtime/page` 重置状态时递增代际；迟到调用不
  写页面状态并标 `stale`。
- **编译诊断**：`MCL-DISPATCH-001/002/003`、`MCS-FLOW-001/002/003`、
  `MCL-EVENT-001`、`MCL-LAYOUT-001`。
- **结构化样式**：组件 `layout` 属性块（`direction/gap/align/justify/padding/
  width/height`…）编译为内联样式，不再落到 DOM 属性。
- **事件对象形态**：`"onClick": {"handler": "...", "bubble": true}`。
- **参考宿主计时**：`MCL_PROFILE=1` 时响应带 `timings`（`method_run_ms`、
  `interpreter_steps`、`persist_ms`、`response_bytes`）。
- **基准与 PoC**：`sdk/bench/runtime_bench.py`、`sdk/bench/kanban_poc.py`、
  `sdk/bench/capability_audit.py`；`scripts/verify-runtime-v2.sh`。
- 文档：`docs/runtime-v2-contract.zh.md`、`runtime-v2-adr.zh.md`、
  `runtime-v2-migration.zh.md`、`runtime-v2-baseline.zh.md`。

### Changed

- `MCSExecutionRuntime.execute` 增加 `namespace` / `is_current`；内部嵌套调用
  共享同一个 `ExecutionBudget` 与 data 代理，服务帧不再回写页面状态。
- `ReferenceRuntime.execute` 返回差异补丁/元数据；错误统一为同时含
  `code`/`message` 与 `error_code`/`error_message` 的 `structuredError`。
- `contract_version` 广播为 `2.1.0`（`legacy` 模式仍广播 `2.0.0`）。

### Compatibility

- `legacy` 模式保留 2.0 的全部行为（裸名表、整份状态补丁、`exec`）。
- 默认 `compat`：本机 5 个 Space 的页面方法全部结构化；服务侧缺口是
  `urllib`/`zipfile`/`csv`/`docx`/`pypdf`/`os`/`subprocess`/`lambda` 等宿主
  能力，见 `docs/runtime-v2-migration.zh.md`。

### Tests

SDK 177 项 + browser 87 项；新增 `test_runtime_contract_v2.py`（21）、
`test_structured_interpreter.py`（16）、`test_kanban_poc.py`（2，环境依赖）、
`browser/test/runtimeV2.test.ts`（5）、`browser/test/pocKanban.test.ts`（1，环境依赖）。
