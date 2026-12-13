# MCL/MCS 运行时 V2 契约（2.2.0）

本文定义参考宿主（`python -m mcl_sdk.server`）从 2.0.0 升级到 2.2.0 后的调用、
路由、状态提交、响应与执行契约。源码位置：`sdk/src/mcl_sdk`。

## 1. 运行时模式

`SPACE.md` frontmatter 可选：

```yaml
runtime: strict | compat | legacy
```

也接受 `runtime_mode:`。缺省取环境变量 `MCL_RUNTIME_MODE`（缺省 `compat`）。

| 模式 | 命名空间隔离 | 执行器 | 对外 `contract_version` |
| :--- | :--- | :--- | :--- |
| `strict` | 是 | 仅结构化解释器；不支持的方法在编译期报错、运行期拒绝 | 2.2.0 |
| `compat` | 是 | 支持的方法走解释器，其余走旧 `exec`；编译期诊断 + 每次调用回报执行器 | 2.2.0 |
| `legacy` | 否 | 旧裸名表 + `exec`，`statePatch` 为整份状态 | 2.0.0 |

`runtime/start`、`runtime/page` 的响应新增：

```json
"runtime": {
  "mode": "compat",
  "contract_version": "2.2.0",
  "execution": "structured",
  "execution_engine": "tree",
  "syntax_version": 2,
  "compat_imports": false,
  "state_patch": "diff",
  "event_dispatch": "nearest",
  "capabilities": {
    "structured_methods": 171,
    "legacy_methods": 4,
    "unsupported_methods": 0,
    "legacy_names": ["_http_json"],
    "unsupported_names": [],
    "capability_methods": 0,
    "capability_names": []
  },
  "capability_ports": {"http": false, "urls": true, "files": false, "documents": true, "env": false, "tasks": false}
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
| `invocation` | 不提供 | `{id, namespace, method, execution_mode, legacy_reason, engine, duration_ms}` |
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
"structuredError": {"code": "METHOD_NAMESPACE_MISMATCH", "message": "...", "error_code": "...", "error_message": "...", "is_retryable": false, "details": {"traceback": [{"namespace": "service", "method": "foo", "line": 3, "op": "call"}]}}
```

同时保留 `code`/`message` 与 `error_code`/`error_message` 两套拼写。`details.traceback` 是结构化运行时的方法帧（由内到外），只在解释器/编译执行器错误时出现；`legacy` 不提供。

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
| `CAPABILITY_UNAVAILABLE` | 访问未声明/未配置的能力模块或端口 |
| `CAPABILITY_DENIED` | 域名/路径/环境键/任务不在白名单 |
| `CAPABILITY_INVALID_REQUEST` | 端口参数非法 |
| `CAPABILITY_LIMIT_EXCEEDED` | 响应/文件/解压/任务输出超限 |
| `CAPABILITY_TIMEOUT` | 端口调用超时 |
| `CAPABILITY_CANCELLED` | 端口内部取消 |
| `CAPABILITY_ADAPTER_MISSING` | docx/pdf 可选适配器缺失 |
| `CAPABILITY_FAILURE` | 端口底层失败（DNS/OSError/任务非零退出） |
| `RESULT_TOO_LARGE` / `STATE_PATCH_TOO_LARGE` | 返回值/补丁超过上限 |
| `MCS-FLOW-004` | 动态 `exec`/`eval`/`compile`/`__import__`、类/装饰器 |

## 7. 编译诊断

| 码 | 级别 | 场景 |
| :--- | :--- | :--- |
| `MCL-DISPATCH-001` | Warning | 页面与服务同名方法共存 |
| `MCL-DISPATCH-002` | Error | 页面 `self.<服务方法>` |
| `MCL-DISPATCH-003` | Error | `mcs.<页面方法>` / `self.call("<页面方法>")` |
| `MCS-FLOW-001` | strict Error / compat Information | 不支持的语句或表达式 |
| `MCS-FLOW-002` | strict Error / compat Information | 不可用能力（import/名称） |
| `MCS-FLOW-003` | Error | dunder 属性访问 |
| `MCS-FLOW-004` | strict Error / compat Information | 动态执行、类/元类/装饰器 |
| `MCS-CAP-001` | Information | 方法引用能力端口；未配置时运行期返回 `CAPABILITY_UNAVAILABLE` |
| `MCL-EVENT-001` | Error | 事件对象缺少 `handler` |
| `MCL-LAYOUT-001` | Warning | `layout` 中无法识别的键 |

## 8. 结构化执行 IR

编译期把归一化后的方法体（`analyze_skill_flow` 的 `ast.unparse` 结果）编译成
JSON 指令树（`version: 1`），运行时由 `FlowInterpreter` 执行。解释器不调用
`exec`/`eval`，名称解析是封闭的。

支持语句：赋值（含多目标/元组解包/带星号解包/属性/下标）、`augassign`、
`if/elif/else`、`for`、`while`、`break/continue`、`try/except as/else/finally`、
`raise`（含 `from`）、`return`、`pass`、`del`、同步 `with`、白名单 `import`、
表达式语句。

支持表达式：常量（含 `bytes`）、名称、属性、下标、切片、调用（位置/关键字/
`*`/`**`）、算术/比较（链式）/布尔/一元、条件表达式、list/tuple/set/dict
（含 `**` 解包）、f-string、`await`、赋值表达式、推导式（list/dict/set/
generator）、`lambda`（位置参数 + 默认值；闭包按引用捕获外层作用域）。

不支持（编译期诊断，不静默回退）：`yield`/`yield from`（语料无依据；生成器
表达式已支持）、嵌套函数、类/元类/装饰器、`global/nonlocal`、`match`、
`async for/with`、任意 import、动态 `exec`/`eval`/`compile`/`__import__`。

能力模块白名单：`uuid`、`json`、`datetime`、`math`、`re`；此外可引用六个主机
能力端口 `http`/`urls`/`files`/`documents`/`env`/`tasks`（见 §10）。
内建函数白名单见 `flow_ir.ALLOWED_BUILTINS`（含 `ord`/`chr` 等）；
异常类白名单见 `flow_ir.ALLOWED_EXCEPTIONS`。数据库、Agent、MCP 仍由既有宿主
端口提供（`db` / `self.execute_skill` / `self.call_mcp` /
`self.trigger_agent_session`）。

## 9. 执行预算

| 环境变量 | 缺省 | 含义 |
| :--- | ---: | :--- |
| `MCL_EXEC_MAX_STEPS` | 200000 | 单次最外层调用的指令/循环步数 |
| `MCL_EXEC_MAX_DEPTH` | 32 | 嵌套方法调用深度（含页面↔服务） |
| `MCL_EXEC_TIMEOUT_MS` | 30000 | 墙钟预算；每 256 步检查一次 |
| `MCL_PROFILE` | 关 | 打开响应 `timings` |

预算由一次最外层调用共享：嵌套调用计入同一个 `ExecutionBudget`，`finally`
里归还深度。每次能力端口调用都计入 `io_calls` 并立即检查取消/墙钟；端口有效
超时 = `min(端口默认, budget.remaining_ms())`。`EXECUTION_*` / `CALL_DEPTH_EXCEEDED`
走 `ExecutionControlError`（`BaseException`），业务代码的 `except Exception`
无法吞掉预算/超时/取消。

`legacy` 模式只继承调用深度限制；步数预算、墙钟超时与取消检查只在结构化路径
上生效（解释器每一步都能插桩，`exec` 不能）。

## 10. 宿主能力端口（2.2.0 新增）

结构化方法通过六个裸名访问宿主能力；它们不是标准库对象，未配置/越界时返回
稳定失败而不是抛宿主异常。SQL/Agent/MCP 仍走既有 `db` / `self.*` 端口。

| 端口 | 方法 | 说明 |
| :--- | :--- | :--- |
| `http` | `get_text` / `get_json` / `get_bytes` | 域名白名单、https、私有地址默认拒绝、重定向逐跳校验、2MB/超时上限 |
| `urls` | `quote` / `unquote` / `urlencode` / `parse_qs` / `urlsplit` / `urljoin` | 纯函数，始终可用 |
| `files` | `read_bytes` / `read_text` / `exists` / `stat` | 只读；根目录 realpath 守卫、符号链接逃逸拒绝、大小上限 |
| `documents` | `xlsx_sheets` / `csv_rows` / `html_to_text` / `docx_to_markdown` / `pdf_to_text` | xlsx/csv/html 用标准库；docx/pdf 走可选宿主适配器 |
| `env` | `get` / `keys` | 只读，键名白名单；值不写入审计 |
| `tasks` | `run` | 声明式任务注册表，argv 列表、无 shell、cwd/超时/输出上限/取消 |

端口方法返回统一结果模型：

```json
{"ok": true, "value": ..., "meta": {"duration_ms": 1.2, "bytes": 42}}
{"ok": false, "error": {"code": "CAPABILITY_DENIED", "message": "...", "retryable": false, "details": {}}}
```

错误码见 §6。预期失败不抛异常；`CapabilityError` 是宿主侧/适配器内部异常，
Space 需要时可 `except CapabilityError`。每次调用写一条 `mcl.capability` 审计，
`GET /api/internal/mcl/capabilities` 返回脱敏配置、启用状态与最近审计。

### 10.1 兼容 lowering（显式开关）

`MCL_CAP_COMPAT_IMPORTS=1` 时，编译期额外放行语料实际使用的标准库形态，并把
它们绑定到**端口背书的 façade**，不绑定真实标准库对象：

| import | 端口 | 说明 |
| :--- | :--- | :--- |
| `urllib.request` / `urllib.error` | `http` | `Request` / `urlopen`（上下文管理器）/ `URLError` |
| `urllib.parse` | `urls` | 纯函数 |
| `open`（只读） | `files` | 写模式 `CAPABILITY_DENIED` |
| `os.path` | `files` | `exists/isfile/isdir/getsize` + 纯路径函数；不暴露 `os.environ`/`os.remove` |
| `zipfile` | `files` + `documents` | 只读、解压大小上限 |
| `xml.etree.ElementTree` | `documents` | 拒绝 DOCTYPE/ENTITY、输入上限 |
| `csv` / `io` / `html` / `zlib` | — / `documents` | 纯逻辑；zlib 解压输出上限 |

开关默认关闭，现有 Space 行为不变。`MCL_CAP_COMPAT_IMPORTS=1` 的实测覆盖见
[`runtime-v2-migration.zh.md`](./runtime-v2-migration.zh.md)。不提供 façade 的
`subprocess`/`sys`/`tempfile`/`docx`/`pypdf`/`fitz` 仍是明确的不可支持项。

## 11. strict syntax v2 清单

| 构造 | 状态 | 诊断/备注 |
| :--- | :--- | :--- |
| `lambda`（位置参数、默认值） | 支持 | 闭包按引用捕获；不支持 `*args/**kwargs`、仅位置/仅关键字参数 |
| 同步 `with` | 支持 | 嵌套左进右出；`return`/`break`/`continue` 不传异常；用户异常可被 `__exit__` 抑制 |
| `ord` / `chr` / `divmod` / `pow` / `format` | 支持 | 纯内建 |
| `raise ... from ...` | 支持 | 设置 `__cause__` |
| 带星号解包赋值 | 支持 | 单个星号；多个星号报 `MCS-FLOW-001` |
| 类/元类/装饰器 | 不支持 | `MCS-FLOW-004` |
| 动态 `exec`/`eval`/`compile`/`__import__` | 不支持 | `MCS-FLOW-004` |
| `yield`/`yield from` | 不支持 | `MCS-FLOW-001`（语料无依据；生成器表达式已支持） |
| `async for`/`async with` | 不支持 | `MCS-FLOW-001` |
| 嵌套函数、`global/nonlocal`、`match` | 不支持 | `MCS-FLOW-001` |
| 任意 import | 不支持 | `MCS-FLOW-002`；lowering 开启时只放行 §10.1 的形态 |

## 12. 资源上限

| 环境变量 | 缺省 | 含义 |
| :--- | ---: | :--- |
| `MCL_CAP_HTTP_MAX_BYTES` | 2000000 | HTTP 响应体上限 |
| `MCL_CAP_FILES_MAX_BYTES` | 64000000 | 单文件读取上限 |
| `MCL_CAP_DOCUMENTS_MAX_BYTES` | 64000000 | 文档解析/解压上限 |
| `MCL_CAP_TASKS_MAX_OUTPUT_BYTES` | 1000000 | 任务 stdout/stderr 上限 |
| `MCL_EXEC_MAX_RESULT_BYTES` | 8000000 | 方法返回值上限（`RESULT_TOO_LARGE`） |
| `MCL_EXEC_MAX_PATCH_BYTES` | 8000000 | 状态/数据补丁上限（`STATE_PATCH_TOO_LARGE`） |
| `MCL_EXEC_ENGINE` | `tree` | `tree`（默认，基准见基线文档）/ `compiled`（闭包执行器） |
| `MCL_CAP_COMPAT_IMPORTS` | `0` | 兼容 lowering 开关 |
| `MCL_CAP_AUDIT` | `1` | 能力审计日志 |

编译执行器：`CompiledFlowInterpreter` 把 IR 编译成闭包，方法级缓存按 IR 内容
哈希；语义与树遍历一致，但当前基准在 kanban 链路上约慢 10–15%，因此默认仍是
树遍历，`compiled` 作为可切换/可继续优化的实现保留。

### 7.1 组件契约诊断（0.5.0）

`MCL-COMP-*` 只对内建/planned 组件生效，全部为 Warning（不阻断现有页面）：

| 码 | 级别 | 场景 |
| :--- | :--- | :--- |
| `MCL-COMP-001` | Warning | 未知 prop |
| `MCL-COMP-002` | Warning | 不支持的事件 |
| `MCL-COMP-003` | Warning | 缺少必填 prop |
| `MCL-COMP-004` | Warning | 静态值类型/枚举不符（绑定值跳过） |
| `MCL-COMP-005` | Warning | 废弃组件（`text_input` → `input`） |
| `MCL-COMP-007` | Warning | 使用 planned 组件，按万能组件渲染 |
| `MCL-COMP-008` | Warning | 组件名形如 `[class: x]` / `[id: x]`：整串方括号内容是组件名，节点不带 class/id 属性 |

`MCL-COMP-008` 每页只报一条（聚合本页所有形如 `[class: x]` 的节点）。这类写法的节点会渲染成
`data-mcl-component="class: x"`，`{"class":"x"}` 规则永远匹配不到它——通常表现为整页样式失效。

### 7.2 样式诊断

| 码 | 级别 | 场景 |
| :--- | :--- | :--- |
| `MCL-STYLE-001` | Warning | 无法识别样式选择器（缺少闭合括号等） |
| `MCL-STYLE-002` | Warning | class/id 规则匹配不到本页任何节点，该规则不会生效 |

`MCL-STYLE-002` 的两种形态：

- **定向提示**：本页存在 `[class: x]` 组件、而样式写成 `{"class":"x"}` 时，逐条报告并给出改法；
- **聚合提示**：普通死规则每页合并成一条，最多列出前 6 个选择器。

为避免误报，以下情况不报告：样式值内含伪类（`{"class":"btn:hover"}`）、复合 class（`{"class":"kpi.ok"}`）、
以及页面存在 `"class": "$expr"` 之类的动态 class 绑定（此时 class 名不可静态判定）。

组件描述符、P0/P1/P2 清单、命名兼容与 T3 适配器消费方式见
[`components.zh.md`](./components.zh.md)。
