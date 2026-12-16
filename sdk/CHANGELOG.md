# Changelog

## 0.7.0 — 2026-12-16

`.mcl` / `.mcs` 文件图标：SDK 附带规范图形与三平台安装器。装了 SDK 的机器上，
两类源码在 Finder、Explorer 和 Linux 文件管理器中显示自己的图标，不再回落成
通用文稿图标。运行时契约仍为 2.2.0，Space 源码零改动。

### Added

- **`mcl_sdk.file_icons`**：`FILE_KINDS`、`FileKind`、`asset_root()`、
  `icon_path()`、`svg_path()`、`install()`、`status()`、`uninstall()`。
  两个类型共用一套身份：UTI `im.mesocosm.mcl` / `im.mesocosm.mcs`，MIME
  `text/x-mcl` / `text/x-mcs`。
- **`mcl-file-icons` 命令**（等价于 `python -m mcl_sdk.file_icons`）：
  `install [--dry-run]`、`uninstall`、`status`、`assets`，全部支持 `--json`。
- **图形资产**：8 个 SVG（color / mono / reverse，另含 32px 像素对齐版）、
  16–1024 PNG、macOS ICNS（16/32/64/128/256/512/1024 完整阶梯）、
  Windows ICO（16–256）。
- **macOS**：在 `~/Library/Application Support/mcl-sdk/File Icons/` 写入最小
  helper bundle，导出两个 UTI 并注册到 LaunchServices。文档类型用 `Viewer`
  + `Alternate`，只提供图标，不夺取默认打开方式。
- **Windows**：在 `HKCU\Software\Classes` 下按用户写 ProgID 与
  `DefaultIcon`；扩展名的 `OpenWithProgids` 只加入打开方式列表。
- **Linux**：`shared-mime-info` 包 + hicolor 主题（16–512 与 scalable），
  随后刷新 `update-mime-database` / `gtk-update-icon-cache`。
- **`scripts/build_file_icons.py`**：从 SVG 重新生成全部位图资产；`--check`
  校验尺寸与容器结构。
- **`sdk/tests/test_file_icons.py`**：29 项，覆盖资产结构、三平台安装器、
  幂等性、卸载回退与 CLI。

### Changed

- SDK 版本 0.6.0 → 0.7.0；`pyproject.toml` 增加 `mcl-file-icons` 脚本入口与
  `file_icons/assets/**/*` 包数据。

### Compatibility

- 安装器只写当前用户主目录（Application Support / `HKCU` / `~/.local/share`），
  幂等，可 `uninstall` 完整回退；不需要管理员权限，不修改系统级注册表或主题。
- 图标注册不改变默认打开程序；未安装 SDK 的机器不受影响。

## 0.6.0 — 2026-12-09

T3 原生渲染：渲染器无关契约、Canvas 窄原型、Native surface 契约与
Go/No-Go。默认渲染器仍是 DOM，现有 Space 零改动。

### Added

- **适配器契约**：`browser/src/render/adapter/` 定义虚拟树 → 布局/测量 →
  绘制命令 → 命中测试/事件分派；`RendererAdapter` 增加可选
  `setPageStyles/getDiagnostics/getMetrics/getA11yTree/hitTest/debugSnapshot`。
- **Canvas 适配器**：`renderAdapterType: "canvas"`，支持 container/box、
  text（测量/换行/CJK/省略/line-clamp）、button、input（宿主 input 覆盖层）、
  list/conditional、fixed overlay/modal；flex 子集 + 等宽 grid 子集；
  裁剪/滚动/焦点/键盘；不支持的组件走 DOM 混合渲染。
- **Native surface**：`NativeSurface` 契约 + `RecordingNativeSurface` spike
  （文本/盒子/按钮/列表 + 滚动 + 输入/IME + a11y 树）；`renderAdapterType:
  "native"` 需 `rendererOptions.native.surface`。
- **能力矩阵**：`capability_export.py` 生成
  `contracts/renderer-capability.json` 与
  `browser/src/render/adapter/capabilityMatrix.generated.ts`；
  `scripts/generate-renderer-capability.py --check` 锁一致性。
  `registry.py` 将 `button`/`input` 的 canvas/native 支持标为 `full`。
- **基准与证据**：`browser/bench/fixtures/kanban.ts` 与
  `browser/bench/render-adapter-bench.ts`（`npm run bench:adapter`）；
  `scripts/render-adapter-bench.sh`；真实看板页冒烟
  `browser/test/canvasPlanPage.test.ts`。
- **文档**：`docs/renderer-adapter-contract.zh.md`、
  `docs/render-native-go-no-go.zh.md`。

### Compatibility

- `renderAdapterType` 联合类型加宽，缺省仍为 `dom`；所有现有宿主配置不变。
- 新增依赖为零；Canvas/Native 代码使用现有 TypeScript 工具链。
- 不修改任何 Space 源码；`contracts/components.json` 仅 `renderer_support`
  值变化。

### Changed

- `http` 端口的默认 `User-Agent` 改为中性的 `MCL-Capability/1.0`（不再带
  产品品牌），宿主可用 `MCL_CAP_HTTP_UA` 覆盖；留空回落中性默认。

### Tests

- browser 154 项（152 pass + 2 环境跳过）；新增契约/样式/布局/命中/Canvas/
  fallback/native/parity 测试。
- SDK 275 项通过；新增 `test_renderer_capability.py`。
- `scripts/verify-runtime-v2.sh` 全绿（含能力矩阵 --check）。

## 0.5.0 — 2026-12-08

T2 组件库：契约化、P0/P1 原语与一致性。运行时契约仍为 2.2.0；现有 Space
零改动，`compat`/`legacy` 行为不变。

### Added

- **组件描述符单一来源**：`registry.py` 的 `COMPONENT_SPECS` 提供 props schema、
  events、slots、input_context、a11y_role、behavior、theme_tokens、layout 与
  renderer_support；旧 `required/optional/target_tag/supported_events` 形状由
  描述符派生，既有编译器/测试兼容。
- **生成物**：`scripts/generate-component-contract.py` 生成
  `contracts/components.json` 与 `browser/src/render/componentContract.generated.ts`；
  `--check` 与 SDK 测试锁定一致性。
- **P0 组件**：`table`（含 `data_grid` 别名）、`tab_view`、`dialog`、`notice`、
  `form_field`。P1：`badge`、`avatar`、`progress`、`pagination`、`tooltip`、
  `popover`、`menu`（含 `dropdown` 别名）。
- **组件行为层**：`componentBehavior.ts` 提供 dialog 焦点陷阱/Escape/恢复、
  tablist 方向键、menu 键盘；`RendererAdapter` 在挂载/更新/销毁时 attach/
  update/detach，并延迟到子树接入 DOM 后初始化焦点。
- **通用事件桥**：`RenderKernel` 的 `props.__mclEmit` 让复合组件把行选择/tab
  切换/关闭/排序转为既有 MCS 事件与 `input_context` 写入；`__mcl*` 内部属性
  不再落到 DOM。
- **主题/a11y**：新增 `componentStyles.ts` 与 `--mcl-danger/success/warning/
  info/radius/focus-ring/overlay/shadow` token；关键组件带 role/aria/键盘行为。
- **诊断**：`MCL-COMP-001..005/007`（Warning），`text_input` 诊断改为
  `MCL-COMP-005`。
- **工具/测试**：`sdk/bench/component_audit.py`；Python 契约/诊断测试，browser
  契约/P0/P1/交互/a11y/DOM 快照测试。

### Compatibility

- 现有 Space 把 `modal`/`tabs`/`tab_item`/`toast` 当万能组件；T2 **不注册**
  这些名字，新内建使用 `dialog`/`tab_view`/`notice`，旧页面零改动。
- `text_input` 继续渲染并保留默认类，只新增废弃 Warning。
- P2（`tree`/`virtual_list`/`date_picker`）仅描述符 + 排期，不注册内建。

### Tests

- SDK `pytest` 新增契约/诊断/生成物测试；browser 新增 4 组组件测试，原有 87
  项回归全绿。`scripts/verify-runtime-v2.sh` 增加生成物 check 与组件审计。

## 0.4.0 — 2026-12-08

T1 Python 执行器：完整语义、编译执行器、宿主能力端口与资源隔离原型。契约
2.2.0；`compat` 仍是缺省，`legacy` 永久保留，现有 Space 源码零改动。

### Added

- **Flow IR v2**：`lambda`（位置参数/默认值、闭包按引用捕获）、同步 `with`、
  `raise ... from ...`、星号解包赋值、`bytes` 常量、`ord`/`chr`/`divmod`/`pow`/
  `format` 内建；名称检查按词法作用域栈，lambda 参数不会泄漏到外层。
- **编译执行器** `CompiledFlowInterpreter`：把 IR 编译成闭包/分派表，方法级
  缓存按 IR 内容哈希命中；保留树遍历解释器作为参考实现与默认引擎。
- **宿主能力端口**（`http`/`urls`/`files`/`documents`/`env`/`tasks`）：统一
  `CapabilityResult`、稳定错误码、域名/路径/键名/任务白名单、大小/超时/输出
  上限、审计日志、`GET /api/internal/mcl/capabilities`。
- **兼容 lowering**（`MCL_CAP_COMPAT_IMPORTS=1`，默认关）：把语料用到的
  `urllib.request/parse`、只读 `open`、`os.path`、`zipfile`、`xml.etree`、
  `csv`/`io`/`html`/`zlib` 映射到端口背书 façade；不绑定真实标准库。
- **资源保护**：返回值/状态补丁上限（`RESULT_TOO_LARGE` /
  `STATE_PATCH_TOO_LARGE`）、端口调用计入共享预算、worker 子进程隔离原型
  （`run_flow_in_worker`，默认不接入宿主）。
- **Traceback**：`structuredError.details.traceback` 携带方法帧（namespace/
  method/line/op）。
- **基准/审计**：`capability_audit.py --compat-imports`、
  `differential_audit.py`（静态全量 + 动态 strict/legacy 对照 + Space 源码
  SHA-256）、`runtime_bench.py --engines tree,compiled,legacy`（内存单独一轮）。

### Changed

- 契约版本 `2.2.0`（继续接受 `2.0.0`/`2.1.0`）；`runtime` 块新增
  `execution_engine` / `syntax_version` / `compat_imports` / `capability_ports`，
  `invocation` 新增 `engine`。
- 预算/超时/取消/深度改为 `ExecutionControlError`（`BaseException`），业务
  `except Exception` 不再能吞掉执行控制错误。
- `MCS-FLOW-004` 明确诊断动态执行/类/装饰器；`MCS-CAP-001` 提示方法引用的
  能力端口。
- `files`/`documents` 路径统一走根目录守卫；`docs/` 新增能力端口手册，
  契约/ADR/迁移/基线补 2.2 章节。

### Defaults / limits

- `MCL_EXEC_ENGINE=tree` 为默认：编译闭包在 kanban 链路上比树遍历慢约 10–15%
  （方法执行 9.83 → 12.03ms），基准决定先保留 tree；`compiled` 可切换。
- `MCL_CAP_COMPAT_IMPORTS=0`：默认不改变任何现有 Space 的 import 行为。
- `MCL_CAP_COMPAT_IMPORTS=1` 打开后实测 570/573 方法结构化；剩余 3 个是 docx/pdf 适配器
  与通用 subprocess 依赖。

### Tests

- 全量 `pytest sdk -q`：232 passed（新增 flow v2/编译执行器/端口/façade/契约/
  worker 用例）；`scripts/verify-runtime-v2.sh` 纳入新测试与差分审计。

## 0.2.1 — 2026-12-03

### Changed

- **零第三方依赖**：`mcl_sdk` 不再依赖 pydantic。新增 `mcl_sdk/model.py` 提供 SDK 实际用到的那一小块模型能力（字段默认值与 `default_factory`、`model_dump`、`model_validator(mode="after")`、`ConfigDict(extra=...)`、`model_copy` / `model_validate`），其余全部走标准库。
- `pyproject.toml` 的 `dependencies` 清空；`dev` 只剩 `pytest`。

### Why

嵌入式宿主需要在自己的包内直接跑 `python -m mcl_sdk.server`。带 hardened runtime 签名的桌面运行时可能拒绝加载未签名的扩展模块（例如 `pydantic_core`），所以宿主要么捆绑一个独立运行时（几十 MB），要么彻底不依赖任何 C 扩展。后者更小、更稳，也符合"参考宿主只用标准库"的原始定位。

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
