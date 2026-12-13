# ADR：MCL/MCS 运行时 V2

状态：已采纳（2026-12-08）。契约细节见
[`runtime-v2-contract.zh.md`](./runtime-v2-contract.zh.md)。

## 背景

升级前的运行时有三处隐式依赖，正好对应迭代任务要消除的问题：

1. **裸名合并**：`ReferenceRuntime` 把页面脚本方法与 MCS 方法合并到一张
   `name → method` 表，同名时后合并的页面方法覆盖服务方法；`mcs.foo` 经正则
   改写后仍查同一张表。历史上 `move_task` 因此解析成调用自己，递归到线程耗尽。
2. **静默路由回退**：`execute` 的解析顺序是「路由快照 → 客户端快照 → 最新快照」，
   未打开过的子页动作会落到入口页快照，执行错页面的同名方法（例如 `init`）。
3. **执行器黑盒**：方法体是 `raw_code` 交给 `compile/exec`，没有调用深度、预算、
   超时、取消边界；执行失败只能靠 Python 异常字符串。

## 决策

### D1 命名空间隔离，按来源分派

`ExecutionIRMethod` 增加 `namespace`/`route`，快照索引改为三元组。页面内
`self.x` 只查页面方法，`mcs.x`/`self.call` 只查服务方法；同名不再覆盖，改为
编译诊断 + 运行期明确错误。

**为什么不保留「同名时页面优先」**：这正是递归问题的来源；重命名只是把坑埋
起来，新 Space 仍会踩。显式命名空间让错误在编译期可见，运行期可解释。

### D2 路由按需编译，绝不回退

页面动作按 `(space, route)` 解析；未注册时编译该页；页面不存在/编译失败直接
返回稳定错误码。服务方法不要求页面存在（路由只用于页面状态与 `self.route`），
避免「调度/工具直接调 MCS」被页面缺失拖死。

**为什么不继续回退入口快照**：错页执行比报错更难排查；任务验收明确要求
「未经预先打开的子页动作仍能按路由执行」，按需编译同时满足可用性与正确性。

### D3 三种模式：strict / compat / legacy

- `strict` 只跑结构化解释器，不支持的方法编译期报错、运行期拒绝；
- `compat` 支持的方法走解释器，其余走旧 `exec`，但**编译期诊断 + 每次调用
  回报 `execution_mode`/`legacy_reason`**；
- `legacy` 完全回退到 2.0 语义。

缺省 `compat`。这是灰度开关：老 Space 不改一行代码即可获得新契约与差异补丁，
同时能看到哪些方法还没迁完。

**为什么不做「静默 fallback」**：静默 fallback 会让「解释器覆盖度」不可观测，
也无法灰度。`compat` 的每次调用都写清楚用了哪个执行器，属于显式兼容运行时。

**为什么不在本阶段给所有能力补端口**：`urllib`/`zipfile`/`csv`/`docx`/`pdf`/
`subprocess`/`open` 属于「宿主能力」，应通过端口授权而不是把标准库或宿主进程
直接暴露给沙箱。任务范围是窄范围原型，先量出缺口（见迁移文档），下一阶段再
逐个端口化。

### D4 结构化 IR + 树遍历解释器

编译期把方法体编译成封闭的 JSON 指令树，运行期用 `FlowInterpreter` 执行；
名称/属性/导入都走白名单，dunder 一律拒绝。

**为什么不直接解析 `ast` 对象**：`ast` 对象不能 JSON 序列化、难以持久化，也
无法作为「编译产物」做能力审计。显式 IR 同时服务诊断、审计与执行。

**为什么不让解释器直接调用任意内建**：`exec` 的最大风险是可达宿主环境；
封闭名称表 + 能力模块白名单把「语言能力」与「宿主能力」分开。

### D5 状态补丁改为差异 + 删除键

2.1 响应里 `statePatch` 只含变更根，新增 `stateRemovedKeys`；`returnData` 回到
「方法返回值」语义。页面状态提交用「进入时基线 + 观察到变更的根」计算，嵌套
服务调用不再整份导出/回写页面状态。

**兼容性论证**：host 插件内嵌的渲染端（`enableStatePatches` 默认 true）按根合并
`statePatch` 并读取 `stateRemovedKeys`；`returnData` 在渲染端只用于记录
`remoteDataSnapshotMap`，无功能依赖。`legacy` 模式保留整份状态语义可完全回退。

### D6 调用事务与代际

一次最外层 invoke 一个事务，页面沙箱共享；页面→服务只传「服务实际读取的页面
根」；`runtime/start`/`runtime/page` 重置状态时递增 `state_generations`，迟到
调用不写 `memory_state` 并标 `stale`。

**为什么只传被读取的根**：整份页面状态导出在嵌套调用里是 O(state)，实测占到
`board` 调用的 60% 以上（见基线文档）；静态分析 `self.<x>` 读取后按需注入，
既不改变语义，也避免把页面状态当服务入参兜底。

### D7 UI 事件默认「最近目标」，显式 `bubble: true` 恢复冒泡

渲染器在契约 ≥ 2.1 时只把事件派发给最近的绑定元素；祖先处理器看到事件上的
`__mclHandled` 标记即跳过。`{"handler": "...", "bubble": true}` 显式恢复旧行为。

**为什么不是浏览器默认冒泡**：卡内按钮点击同时触发卡片 `onClick` 是已记录的
真实缺陷，曾迫使业务把按钮移出卡片；把「一次点击一个动作」作为默认语义，
需要父级响应时再显式声明。

### D8 迟到响应双层防护

服务端代际（`stale`）+ 渲染器 route/sequence/epoch 守卫。渲染器新增
`STALE_ROUTE_RESPONSE` 诊断：响应的 `route` 与当前路由不一致时丢弃页面状态，
不报成功。

## 结果

- `strict` 下 5 个本机 Space 的结构化覆盖：sample-chat 17/17、calculator 28/28、
  sample-board 171/175、sample-docs 92/102、sample-research 202/208；缺口全部
  是宿主文件/网络/进程能力与 `lambda`。
- 看板链路在同源码、同隔离数据下 strict 与 legacy 的 `methodReturnData`、最终
  看板与冲突分支一致（见基线文档）。
- 看板链路 strict p50 8.9–23.6ms、legacy 29.9–53.0ms；`init` 响应 1.1KB vs
  51.5KB。

## 被否决的方案

| 方案 | 否决理由 |
| :--- | :--- |
| 仅重命名冲突方法 | 新 Space 仍会踩坑；无法静态发现 |
| 页面动作继续回退入口快照 | 错页执行不可观测，违背验收 |
| 全局默认 `strict` | 会让 sample-docs / sample-research 的文件与网络方法直接不可用 |
| 解释器内直接 `import urllib` 等标准库 | 等于把网络/文件/进程能力暴露给沙箱 |
| 一次性替换 Python 执行器 | 任务明确不做；`compat` 已能灰度 |
| 用 `statePatch` 整份状态只换执行器 | 无法验证「状态补丁」契约，响应体积也没有收益 |

## 2.2.0 增量决策（2026-12-08）

### D9 宿主能力端口是唯一授权入口，默认关闭

新增 `http`/`urls`/`files`/`documents`/`env`/`tasks` 六个端口。每个端口默认
关闭（`urls` 与标准库文档解析除外），未配置时返回稳定
`CAPABILITY_UNAVAILABLE`；域名/根目录/环境键/任务名全部是显式白名单，端口调用
计入共享预算并受超时/取消约束。

**为什么不直接 import 标准库**：`urllib`/`open`/`zipfile`/`subprocess` 会把
网络、文件与进程能力直接交给沙箱；端口把「语言能力」与「宿主能力」分开，并让
每次调用可审计、可限额、可稳定失败。

**为什么默认关闭**：现有 Space 不应因为 SDK 升级而获得网络/文件权限；灰度时
先由宿主显式配置，错误码可观测。

### D10 兼容 lowering 是显式开关，不静默改语义

`MCL_CAP_COMPAT_IMPORTS=1` 时，编译期把语料实际使用的标准库形态映射到端口背书
的 façade：`urllib.request/parse`、只读 `open`、`os.path`、`zipfile`、
`xml.etree.ElementTree`、`csv`/`io`/`html`/`zlib`。默认关闭；关闭时这些 import
仍是 `MCS-FLOW-002`，方法留在 `compat` 的旧 `exec` 路径。

**为什么不是默认打开**：`open` 的路径范围、`urllib` 的域名范围都是策略选择；
默认打开会让现有 Space 的行为在升级后变化。开关 + 差分审计让「同一份源码在两
种模式下可对照」，验证通过后再决定是否默认打开。

**为什么不支持 `subprocess`/`sys`/`tempfile`/`docx`/`pypdf`/`fitz`**：通用进程
执行与第三方文档库不在本阶段范围；`tasks` 只接受声明式 argv，docx/pdf 需要宿主
显式注册适配器，缺失时 `CAPABILITY_ADAPTER_MISSING`。

### D11 编译执行器：先闭包分派，以基准决定默认

`CompiledFlowInterpreter` 把 IR 编译成闭包/分派表，方法级缓存按 IR 哈希命中；
树遍历解释器保留为参考实现与默认引擎。语义对齐由 `test_compiled_executor.py`
的树/编译逐项对照保证。

**为什么不直接写字节码 VM**：先用闭包验证「去 dict 分派」的收益与复杂度；基准
显示当前 kanban 链路上 compiled 约慢 10–15%（每节点 Python 函数调用开销），
因此默认 `tree`，compiled 作为可切换实现保留。这个结论是基准驱动的，不把
「换了执行器」当作达标依据。

### D12 控制类错误不可被业务异常吞掉

`EXECUTION_BUDGET_EXCEEDED` / `EXECUTION_TIMEOUT` / `EXECUTION_CANCELLED` /
`CALL_DEPTH_EXCEEDED` 抛 `ExecutionControlError`（`BaseException` 子类）。业务
`except Exception` 仍能处理普通错误，但不能把预算/取消吞掉。

**为什么现在修**：compat 语料里大量 `try/except Exception`；若预算错误仍是
`Exception`，端口超时或死循环可能被业务分支捕获后继续执行，预算形同虚设。

### 2.2.0 结果

- 默认（lowering 关）：559/573 方法结构化（5 个业务 Space + sample-lab；
  `lambda`/`ord` 关闭 6 个缺口，剩余 14 个是文件/网络/进程能力）。
- lowering 开：570/573；仅 `_docx_to_markdown`、`_pdf_to_text`、`sync_gsc_now`
  仍不可支持。
- 差分：6 个 Space（5 个业务 Space + sample-lab）静态全量 + 动态 11 个只读用例，
  strict/legacy 方法返回值、错误码、最终状态与 dataPatch 零分歧；Space 源码
  SHA-256 不变。
- 三引擎基准（10 轮/步）：tree invoke p50 25.1ms、compiled 27.6ms、legacy
  44.6ms；峰值内存 tree 1162KB、compiled 1075KB、legacy 1476KB。详见
  [`runtime-v2-baseline.zh.md`](./runtime-v2-baseline.zh.md)。
