# MCL/MCS 运行时 V2 契约（2.1.0）

本文定义参考宿主（`python -m mcl_sdk.server`）从 2.0.0 升级到 2.1.0 后的调用、
路由、状态提交、响应与执行契约。源码位置：`sdk/src/mcl_sdk`。

## 1. 运行时模式

`SPACE.md` frontmatter 可选：

```yaml
runtime: strict | compat | legacy
```

也接受 `runtime_mode:`。缺省取环境变量 `MCL_RUNTIME_MODE`（缺省 `compat`）。

| 模式 | 命名空间隔离 | 执行器 | 对外 `contract_version` |
| :--- | :--- | :--- | :--- |
| `strict` | 是 | 仅结构化解释器；不支持的方法在编译期报错、运行期拒绝 | 2.1.0 |
| `compat` | 是 | 支持的方法走解释器，其余走旧 `exec`；编译期诊断 + 每次调用回报执行器 | 2.1.0 |
| `legacy` | 否 | 旧裸名表 + `exec`，`statePatch` 为整份状态 | 2.0.0 |

`runtime/start`、`runtime/page` 的响应新增：

```json
"runtime": {
  "mode": "compat",
  "contract_version": "2.1.0",
  "execution": "structured",
  "state_patch": "diff",
  "event_dispatch": "nearest",
  "capabilities": {
    "structured_methods": 171,
    "legacy_methods": 4,
    "unsupported_methods": 0,
    "legacy_names": ["_http_json"],
    "unsupported_names": []
  }
}
```

`capabilities` 让「哪里走了旧执行器」可审计，而不是静默回退。

## 2. 方法命名空间与分派

`ExecutionIRMethod` 新增 `namespace`（`page` / `service`）、`route`、
`execution_mode`、`structured_ir`、`unsupported_reasons`、`page_state_reads`。
快照方法索引为 `(namespace, route, method_name) → method`，同名不再互相覆盖。

| 调用来源 | `self.foo(...)` | `self.call("foo")` / `mcs.foo(...)` |
| :--- | :--- | :--- |
| 页面方法 | 页面命名空间（当前 route） | 服务命名空间 |
| 服务方法 | 服务命名空间 | 服务命名空间 |

入口按调用类型解析：

| 入口 | 命名空间 |
| :--- | :--- |
| `CALL_MCS` | service |
| `CALL_MCL_SCRIPT` | page |
| `TRIGGER_ACTION` / `TRIGGER_INTERACTION` | page（事件绑定表达式按页面方法求值） |
| 参考宿主 `/runtime/invoke`（渲染器通道） | `auto`：先页面、再服务 |

`auto` 只用于渲染器通道：它同时承载页面动作和直接方法调用。页面动作的
事件目标在编译期已校验为页面方法，因此动作不会落到服务方法；直接调用
（工具/测试）在页面没有同名方法时落到服务命名空间。

同名共存时：

- 两条都保留，各自可达；
- 编译诊断 `MCL-DISPATCH-001`（Warning）列出同名；
- 页面里 `self.<服务方法>` → 编译诊断 `MCL-DISPATCH-002`（Error），运行期
  `METHOD_NAMESPACE_MISMATCH`（提示改写为 `mcs.*`）；
- `mcs.<页面方法>` / `self.call("<页面方法>")` → `MCL-DISPATCH-003` + 同码错误。

不提供隐式回退。

## 3. 路由与版本解析

- 页面动作按 `(space, route)` 解析：已注册的路线快照优先；未注册时**按需编译**
  该页并注册；页面文件不存在返回 `PAGE_NOT_FOUND`，编译失败返回
  `PAGE_COMPILE_FAILED`；**任何情况都不回退入口快照**。
- 服务方法不要求页面存在：路由缺失时用入口快照执行，但沙箱的
  `self.route.path` 仍是请求路由（`echo_route` 用例固定了该行为）。
- 客户端传入的 `currentSnapshotId` 是建议值，仅作展示/诊断；不用于覆盖路由解析。
- 请求里的 `contractVersion` 只接受 `2.0.0` / `2.1.0`，其它返回
  `CONTRACT_VERSION_UNSUPPORTED`。宿主按模式广播协商版本，渲染器据广播版本
  启用 v2 语义。
- 导航/`runtime/start`/`runtime/page` 会重置页面状态；invoke 路径只注册、不重置。

## 4. 调用事务与状态提交

1. 一次最外层 invoke 是一个事务：页面沙箱只有一个 `_SandboxState`，嵌套页面
   方法共享它（局部变量隔离、页面状态与 `data` 代理共享）。
2. 页面 → 服务：服务帧拿到**页面状态中它实际读取的根**（`page_state_reads`
   静态分析）+ **共享的 data 代理**。服务对页面状态的写入不回传。
3. 页面状态提交只发生在最外层结束时（含 `await` 完成）；中途异常不提交页面
   状态。`db` 写入沿用单方法事务语义。
4. 状态补丁 = 本次事务内被观察到的根与进入时基线不同者；同时合入 `data`
   变更根，保证绑定 `$<data_root>` 的视图刷新。删除的页面根进
   `stateRemovedKeys`。
5. 代际校验：`runtime/start`/`runtime/page` 重置任一 route 状态时递增
   `space.state_generations`。invoke 开始时捕获，结束时不一致则**不写
   `memory_state`**，响应 `stale: true`（补丁照常返回，客户端按自身 epoch 丢弃）。
6. 流式 `/runtime/invoke/stream`：帧内 `snapshotId` 保持今日取值，另带
   `route`、`invocationId`、递增 `eventSequence`；最终 `complete` 走同一提交与
   代际规则。

## 5. 响应契约

`POST /api/space/spaces/{id}/runtime/invoke`（渲染器通道）：

| 字段 | 2.0.0 / `legacy` | 2.1.0 / `strict`·`compat` |
| :--- | :--- | :--- |
| `statePatch` | 整份页面状态 | 仅变更根 |
| `stateRemovedKeys` | 不提供 | 删除根列表 |
| `returnData` | 整份页面状态（旧语义） | 方法返回值（= `methodReturnData`） |
| `methodReturnData` | 方法返回值 | 同 |
| `stateVersion` | 不提供 | 每次实际提交 +1 |
| `route` / `page` | 不提供 | `{route, source_hash, snapshot_id}` |
| `invocation` | 不提供 | `{id, namespace, method, execution_mode, legacy_reason, duration_ms}` |
| `runtimeContract` | 不提供 | `{version, mode, state_patch, event_dispatch, execution}` |
| `stale` | 不提供 | 代际已变时为 true |
| `dataPatch` / `dataRemovedRoots` / `isPersisted` / `dataVersion` / `clientActionList` / `fallbackActionList` | 不变 | 不变 |
| `timings` | 仅 `MCL_PROFILE=1` | 同（含 `method_run_ms` / `interpreter_steps` / `persist_ms` / `response_bytes`） |

`/api/internal/mcl/invoke`（工具通道）在 2.1.0 下追加
`stateRemovedKeys` / `stateVersion` / `route` / `page` / `invocation` /
`runtimeContract`；`returnData` 仍是方法返回值。

`get_state` 是宿主级状态读取，两种模式都返回整份投影：

```json
{"isSuccess": true, "returnData": {"...": "整份页面状态"}, "statePatch": {}}
```

错误统一为：

```json
"structuredError": {"code": "METHOD_NAMESPACE_MISMATCH", "message": "...", "error_code": "...", "error_message": "...", "is_retryable": false}
```

同时保留 `code`/`message` 与 `error_code`/`error_message` 两套拼写。

## 6. 错误码

| 码 | 触发 |
| :--- | :--- |
| `METHOD_NOT_FOUND` | 命名空间里没有该方法 |
| `METHOD_NAMESPACE_MISMATCH` | 方法在另一个命名空间（消息给出正确写法） |
| `METHOD_SYNTAX_UNSUPPORTED` | `strict` 下调用不支持的方法 |
| `PAGE_NOT_FOUND` / `PAGE_COMPILE_FAILED` | 路由不存在 / 页面编译失败 |
| `CONTRACT_VERSION_UNSUPPORTED` | 请求的契约版本不在支持范围 |
| `CALL_DEPTH_EXCEEDED` | 嵌套深度超过 `MCL_EXEC_MAX_DEPTH`（缺省 32） |
| `EXECUTION_BUDGET_EXCEEDED` | 步数超过 `MCL_EXEC_MAX_STEPS`（缺省 200000） |
| `EXECUTION_TIMEOUT` | 超过 `MCL_EXEC_TIMEOUT_MS`（缺省 30000） |
| `EXECUTION_CANCELLED` | `ctx.cancel_event` 置位 |
| `ATTRIBUTE_FORBIDDEN` / `ATTRIBUTE_NOT_FOUND` | dunder 属性 / 不存在的属性 |
| `UNDEFINED_NAME` | 解释器作用域里没有该名称（编译期通常已拦截） |
| `CAPABILITY_UNAVAILABLE` | 访问未声明的能力模块 |

## 7. 编译诊断

| 码 | 级别 | 场景 |
| :--- | :--- | :--- |
| `MCL-DISPATCH-001` | Warning | 页面与服务同名方法共存 |
| `MCL-DISPATCH-002` | Error | 页面 `self.<服务方法>` |
| `MCL-DISPATCH-003` | Error | `mcs.<页面方法>` / `self.call("<页面方法>")` |
| `MCS-FLOW-001` | strict Error / compat Information | 不支持的语句或表达式 |
| `MCS-FLOW-002` | strict Error / compat Information | 不可用能力（import/名称） |
| `MCS-FLOW-003` | Error | dunder 属性访问 |
| `MCL-EVENT-001` | Error | 事件对象缺少 `handler` |
| `MCL-LAYOUT-001` | Warning | `layout` 中无法识别的键 |

## 8. 结构化执行 IR

编译期把归一化后的方法体（`analyze_skill_flow` 的 `ast.unparse` 结果）编译成
JSON 指令树（`version: 1`），运行时由 `FlowInterpreter` 执行。解释器不调用
`exec`/`eval`，名称解析是封闭的。

支持语句：赋值（含多目标/元组解包/属性/下标）、`augassign`、`if/elif/else`、
`for`、`while`、`break/continue`、`try/except as/else/finally`、`raise`、
`return`、`pass`、`del`、白名单 `import`、表达式语句。

支持表达式：常量、名称、属性、下标、切片、调用（位置/关键字/`*`/`**`）、
算术/比较（链式）/布尔/一元、条件表达式、list/tuple/set/dict（含 `**` 解包）、
f-string、`await`、赋值表达式、推导式（list/dict/set/generator）。

不支持：`with`、`yield`、`lambda`、嵌套函数、`class`、`global/nonlocal`、
装饰器、`match`、`async for/with`。

能力模块白名单：`uuid`、`json`、`datetime`、`math`、`re`。内建函数白名单见
`flow_ir.ALLOWED_BUILTINS`；异常类白名单见 `flow_ir.ALLOWED_EXCEPTIONS`。
数据库、Agent、MCP 仍由既有宿主端口提供（`db` / `self.execute_skill` /
`self.call_mcp` / `self.trigger_agent_session`）。

## 9. 执行预算

| 环境变量 | 缺省 | 含义 |
| :--- | ---: | :--- |
| `MCL_EXEC_MAX_STEPS` | 200000 | 单次最外层调用的指令/循环步数 |
| `MCL_EXEC_MAX_DEPTH` | 32 | 嵌套方法调用深度（含页面↔服务） |
| `MCL_EXEC_TIMEOUT_MS` | 30000 | 墙钟预算；每 256 步检查一次 |
| `MCL_PROFILE` | 关 | 打开响应 `timings` |

预算由一次最外层调用共享：嵌套调用计入同一个 `ExecutionBudget`，`finally`
里归还深度。`legacy` 模式只继承调用深度限制；步数预算、墙钟超时与取消检查只在解释器路径上生效（解释器每一步都能插桩，`exec` 不能）。
