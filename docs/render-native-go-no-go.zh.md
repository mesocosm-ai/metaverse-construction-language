# T3 原生渲染 Go/No-Go 报告（2026-12-09）

结论先行：**默认继续使用 DOM；Canvas 不作为默认渲染器**。窄原型已经证明
「同一份 IR + 状态 + 事件语义」可以在 Canvas 上跑通看板链路，但当前证据
不足以支撑替换 DOM：真实浏览器性能未测、a11y/选择/IME 仍有缺口、CSS
布局子集只覆盖了受控语料。

本报告与 [`renderer-adapter-contract.zh.md`](./renderer-adapter-contract.zh.md)
配套；能力矩阵见 `contracts/renderer-capability.json`。

## 1. 环境与方法

- 机器：本机 macOS（Apple Silicon），Node v22.23.3，jsdom 29。
- 基准 fixture：`browser/bench/fixtures/kanban.ts`（4 列看板、任务卡、详情
  弹窗、输入框；同一 IR/状态/事件供 DOM 与 Canvas 使用）。
- 基准入口：`npm run bench:adapter`（`browser/bench/render-adapter-bench.ts`）；
  原始数据 `sdk/bench/results/render-adapter-20261209.json`。
- 真实页冒烟：`browser/test/canvasPlanPage.test.ts`，从参考宿主读取
  sample-board `/sub_pages/plan` 的编译产物（126KB IR、30KB CSS、约 800 个
  布局节点），只读操作：打开任务详情 → 关闭 → 打开新建任务表单。
- **口径说明**：Canvas 使用 `RecordingSurface`（无真实 2D context），因此
  下面的「绘制耗时」是布局 + 命令生成 + 记录开销，不含 GPU/光栅化；
  jsdom 的 DOM 构建成本明显高于真实浏览器，**数字只可用于相对归因**。

## 2. 基准结果

同机、同进程、同一 fixture；每项 24 次采样取 p50/p95（毫秒）。

| 指标 | DOM | Canvas | 说明 |
| :--- | ---: | ---: | :--- |
| 首屏 mount | 47.24 | 13.70 | jsdom 建 DOM 很慢；不代表真实浏览器 |
| 更新 p50 / p95 | 0.62 / 1.41 | 3.04 / 4.60 | Canvas 每次整树重布局；DOM 走增量补丁 |
| 结构变化 p50 / p95（插入任务） | 4.28 / 8.20 | 3.09 / 3.44 | Canvas 重排后重绘，无 DOM 节点 churn |
| 滚动单帧（Canvas） | 不适用 | 0.07 / 0.19 | wheel → clamp → 重绘；DOM 滚动由浏览器原生处理 |
| 布局节点数 | — | 108 | fixture 的布局盒数量 |
| 绘制命令数 | — | 54 | 单帧 paint ops |
| DOM 元素数 | 139 | 2（canvas + 根） | Canvas 只保留两个宿主元素 |
| heap 增量（MB，粗略） | +9.8 | +8.2 | GC 噪声大，仅作数量级参考 |

代码体积：`tsc` 产物中 `dist/render/adapter/*.js` 约 125KB（未压缩，
其中 layout 41KB / style 25KB / canvasAdapter 24KB / 能力矩阵 17KB），
`dist` 总量约 912KB。Canvas/Native 目前是静态导入，因此会进入浏览器半包；
若长期保留，应改为按 `renderAdapterType` 动态加载，避免 DOM 默认路径多付
这份体积。

归因：

- **首屏**：jsdom 创建 139 个元素比 JS 布局 + 少量绘制贵，所以 Canvas 更快；
  真实浏览器中 DOM 创建是原生的，这项优势很可能消失甚至反转。
- **更新**：DOM 复用增量补丁；Canvas 每次全量重布局 + 重绘（原型未做增量
  布局），因此在频繁小更新下更慢。这是原型最明确的优化方向。
- **结构变化**：Canvas 少 DOM 节点增删/样式计算，表现不差。
- **滚动**：Canvas 只需要重绘（0.07ms p50，recording 口径），真实光栅化成本
  未计入；DOM 滚动是原生合成器能力。

## 3. 真实看板页证据

`/sub_pages/plan` 在 Canvas 下：

- 布局节点 806，首屏 paint ops 693；一次卡片点击只派发一次
  `open_task_detail`；关闭按钮、滚动区域、表单输入覆盖层均工作。
- **Canvas 原生覆盖**：看板主体（topnav、迭代条、4 列 board、任务卡、详情
  overlay/modal、按钮、输入框）全部由 Canvas 绘制，fallback 0。
- **fallback 占比**：打开「新建任务」表单后 3 个 fallback 节点（select /
  textarea 等），约占 806 的 0.4%；任务详情打开时 fallback 0。
- 诊断：仅 1 条 `MCL-RENDER-003`（`position: sticky` 按 relative 近似），
  无 `MCL-RENDER-005`（surface 创建失败）或布局致命错误。
- 对照 DOM：同一页面的 IR、`latestRenderPatchList`、动作序列与最终状态一致
  （`browser/test/kanbanParity.test.ts`）。

这说明「窄组件集 + 受控 CSS 子集」足以覆盖当前的看板页面，但不等于覆盖
全部 Space：markdown、表格、树、日期选择、图片/视频、动画等仍依赖 DOM 或
原生桥。

## 4. 覆盖与缺口

| 维度 | 结论 | 证据/缺口 |
| :--- | :--- | :--- |
| 看板链路功能 | 通过 | 渲染/点击/输入/滚动/弹窗；DOM/Canvas 补丁与动作一致 |
| CSS 子集 | 够用但有边界 | 163 条页面规则中仅 sticky 近似；无 @media/@keyframes |
| 布局子集 | 够用 | flex 全子集 + 等宽 grid；行内格式化、复杂 grid 未支持 |
| 更新性能 | 劣于 DOM | 全量重布局；需要增量布局/脏区重绘才能翻转结论 |
| 真实浏览器 p95 | **未验证** | 无浏览器打包链；jsdom 不能作为切换依据 |
| a11y | **缺口** | 有 a11y 树，但无 DOM 镜像/屏幕阅读器桥 |
| 文本选择/复制 | **缺口** | 画布文本不可选择；输入框内原生复制粘贴可用 |
| IME/光标 | 输入框通过 | 覆盖 `<input>`；画布内富文本编辑未做 |
| 文件/资源/动画 | 依赖 fallback/宿主 | upload 走 DOM；图片/视频/图表均为 hybrid-dom |

## 5. 决策

### 5.1 预登记判定标准与结果

| 标准 | 目标 | 结果 |
| :--- | :--- | :--- |
| 功能语义一致 | 看板链路全通过 | ✅ |
| 真实页原生覆盖 | ≥ 85% 节点 | ✅ 看板主体 0 fallback；表单 3/806 |
| 更新性能 | 不劣于 DOM | ❌ Canvas 更新 p50 约为 DOM 的 5 倍（jsdom 口径） |
| 首屏性能 | 有明确收益 | ⚠️ jsdom 有，真实浏览器未知 |
| 生产风险 | a11y/选择/IME 可接受 | ❌ 屏幕阅读器与文本选择缺口 |
| 产品需求 | 存在离开 WebView 的明确场景 | ❌ 当前 5 个 Space 均由 WebView/DOM 承载 |

### 5.2 决定

1. **默认保持 DOM**，`renderAdapterType` 缺省不变；现有 Space 零改动。
2. **Canvas 保留为显式可选适配器**（`renderAdapterType: "canvas"`），定位为
   实验/嵌入展示面，不进入默认路径。
3. **Native 只锁契约**：`NativeSurface` + recording spike 证明最小闭环；
   真实 Skia/CoreGraphics 实现不在本任务（需要原生构建链与签名产物）。
4. 不把 Canvas 纳入 host 插件/客户端默认发布，不重建渲染包。

### 5.3 何时重访（Go 条件）

满足以下任意组合再考虑 Canvas 默认或产品化：

- 出现**没有 DOM/WebView** 的宿主（原生壳、嵌入式面板、离线设备），且
  Canvas/原生绘制是唯一选择；
- 有**真实浏览器**的基线：同一看板页 DOM vs Canvas 的首屏、更新 p95、滚动
  帧率、内存，且 Canvas 更新不劣于 DOM；
- 补齐 a11y 桥（DOM 镜像或原生无障碍树）、文本选择/复制、焦点/IME 语义；
- Canvas 布局改为**增量布局 + 脏区重绘**，把更新 p50 拉回 DOM 水平；
- 产品明确接受「每新增 CSS 能力都要维护一份解析器」的长期成本。

否则继续 DOM + 现有增量补丁路径。

## 6. 复现

```sh
cd browser && npm test                      # 153 项（151 pass + 2 环境跳过）
npm run bench:adapter                       # 输出 JSON
../scripts/render-adapter-bench.sh          # 写入带日期证据
# 真实页冒烟（参考宿主在 8765）
MCL_CANVAS_SMOKE_BASE_URL=http://127.0.0.1:8765 \
MCL_CANVAS_SMOKE_SPACE=sample-board \
MCL_CANVAS_SMOKE_ROUTE=/sub_pages/plan \
node --require ts-node/register/transpile-only --test test/canvasPlanPage.test.ts
```
