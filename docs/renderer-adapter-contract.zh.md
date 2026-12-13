# MCL 渲染器适配器契约（T3 窄原型）

本文定义渲染器无关的适配器契约、DOM / Canvas / Native 能力矩阵与混合渲染
策略。实现位于 `browser/src/render/adapter/`，能力矩阵由
`sdk/src/mcl_sdk/domain/parser/capability_export.py` 生成：

- `contracts/renderer-capability.json` — 宿主/原生壳与文档消费；
- `browser/src/render/adapter/capabilityMatrix.generated.ts` — 浏览器适配器消费。

默认渲染器仍是 DOM。`renderAdapterType: "canvas" | "native"` 只能显式开启，
现有 Space、宿主配置与响应契约不变。

## 1. 边界

本任务只承诺**语义一致**：同一份 IR + 状态补丁 + 事件绑定在 DOM 与 Canvas
下产生相同的动作、状态和可见文本集合。**不承诺像素级一致**：字体回退、
滚动条、阴影/过渡、行内格式化上下文不在窄原型范围内。

不做：完整 CSS 布局引擎、全组件复刻、替换 DOM 默认、Electron/移动壳打包、
修改现有 Space。

## 2. 虚拟树与适配器生命周期

`RenderKernel` 产出 `VirtualTree`（`browser/src/render/virtualTree.ts`）：

```ts
interface VirtualElement {
  tag: string;
  instanceKey?: string;
  componentName?: string;
  renderRole?: string;
  props: Record<string, any>;   // 事件是 props.onXxx 函数
  styles: Record<string, any>;  // kebab-case 内联样式（来自 layout 块）
  children: VirtualTree[];
  dangerouslySetInnerHTML?: string;
  chartSpec?: Record<string, any>;
}
```

适配器接口（`RendererAdapter.ts`）：

```ts
interface RendererAdapter {
  mount(container: HTMLElement, virtualTree: VirtualTree): void;
  update(virtualTree: VirtualTree, patches?: RenderPatch[]): void;
  unmount(): void;
  setEventDispatch?(mode: "nearest" | "bubble"): void;

  // T3 可选能力
  setPageStyles?(pageNamespace: string, styleText: string): void;
  getDiagnostics?(): RendererDiagnostic[];
  getMetrics?(): RendererMetrics;
  getA11yTree?(): A11yNode[];
  hitTest?(x: number, y: number): string | null;
  debugSnapshot?(): AdapterDebugSnapshot;
}
```

生命周期：`mount` → 0..N 次 `update` → `unmount`。`RenderKernel` 在
IR 引用/状态版本未变化时短路，不调用适配器；适配器不得依赖
`update` 的补丁形状来决定状态（Canvas 原型忽略 `patches`，整树重布局）。

## 3. 布局与测量

输入：已解析样式（`ComputedStyle`：kebab 声明 + 继承的 CSS 自定义属性）、
视口尺寸、`TextMeasurer`（真实 Canvas 或 recording surface）。

输出 `LayoutBox`（`adapter/types.ts`）：

```ts
interface LayoutBox {
  key: string; node: VirtualElement | null; role: string;
  border: Rect; content: Rect;            // 绝对坐标（视口坐标系）
  children: LayoutBox[]; textRuns: TextRun[];
  scrollableX: boolean; scrollableY: boolean; clip: boolean;
  scroll: { top; left; maxTop; maxLeft };
  contentWidth; contentHeight;            // 自然内容尺寸（含溢出部分）
  position: "static" | "relative" | "absolute" | "fixed" | "sticky";
  zIndex; opacity; fallback; focusable;
  a11yRole; a11yLabel;
}
```

支持的布局子集：

| 能力 | 支持级别 | 说明 |
| :--- | :--- | :--- |
| block flow | 完整 | 子节点纵向堆叠，margin/padding/border |
| flex row/column | 子集 | wrap、gap、align-items、justify-content、grow/shrink/basis、min/max |
| grid | 极窄子集 | `repeat(N\|auto-fit, minmax(x, 1fr))` 等宽列 + `grid-column: 1 / -1` |
| inline / inline-block | 近似 | 文本宽度 fit-content；无行内格式化上下文 |
| absolute / fixed | 支持 | 含 `top/right/bottom/left` 拉伸；fixed 相对视口 |
| sticky | 近似 | 按 relative 处理并记 `MCL-RENDER-003` |
| overflow | 支持 | `hidden` 裁剪；`auto/scroll` 裁剪 + 滚动状态 |
| 文本 | 支持 | 测量、换行、CJK 断行、省略号、`-webkit-line-clamp` |

滚动状态按 `instanceKey` 持久化并在内容变短时 clamp；滚动只触发重绘，
不重新布局。

## 4. 绘制

`paint.ts` 把 `LayoutBox` 翻译为渲染器无关的命令：

```ts
type PaintCommand =
  | { type: "save" } | { type: "restore" } | { type: "clip"; rect: Rect }
  | { type: "rect"; rect; fill?; stroke?; lineWidth; radius; alpha }
  | { type: "text"; text; x; y; font; color; alpha };
```

绘制顺序：flow 子节点 → positioned 子节点（按 z-index 稳定排序）；滚动容器
先 push clip，子节点偏移其 scroll。`replayPaint` 可重放到任意
`PaintSurface`（Canvas 2D、recording、原生 surface）。

## 5. 命中测试与事件分派

`hitTest.ts` 按与绘制相同的顺序（反向）遍历，扣除祖先滚动偏移，返回
**由内到外**的命中链。Canvas/Native 用 `eventDispatch.ts` 复用 DOM 的
「最近目标」语义：

- 最内层绑定 handler 处理一次，祖先默认跳过；
- handler 标记 `bubble: true` 时继续向上冒泡；
- 未绑定 handler 的中间节点不中断链路；
- DOM fallback 覆盖的区域由 DOM 层处理，canvas 返回 `null`（不重复派发）。

`click` 使用合成事件（`isTrusted: true`），`input` 使用真实 `<input>` 覆盖层
事件，因此 `RenderKernel` 的 `extractEventPayload` 与 action 参数保持不变。

## 6. 滚动与视口

视口由宿主容器尺寸（或 `rendererOptions.canvas.width/height`）决定，
`ResizeObserver` 变化时重新布局。wheel 命中最近的 `scrollableY/X` 祖先，
更新 `scroll.top/left` 并 clamp，再重绘。`maxTop/maxLeft` 来自自然内容尺寸
与 content box 的差。

## 7. 焦点、键盘、IME、剪贴板、文件选择

| 能力 | 契约 | Canvas 原型 | Native spike |
| :--- | :--- | :--- | :--- |
| 焦点 | `focusable` 盒 + 焦点环 | Tab 循环、Enter/Space 激活按钮、Escape 失焦 | 同左，宿主聚焦 |
| 文本输入 | 宿主输入层优先 | 覆盖 `<input>`（透明底/边框），复用原生光标/选区 | `setInputRegions`，宿主负责 IME/光标 |
| IME | 宿主职责 | 原生 input 组合输入 | `composition start/update/end` 事件 |
| 剪贴板 | 宿主职责 | 输入框内原生复制/粘贴；画布文本未实现 | 宿主职责，未实现 |
| 文件选择 | 宿主职责 | upload 组件走 DOM fallback | 宿主职责 |
| 键盘快捷键 | 宿主/页面绑定 | 仅 Tab/Enter/Space/Escape | 同左 |

画布级 a11y 屏幕阅读器桥、跨组件文本选择、拖拽选择不在窄原型内。

## 8. A11y 树

适配器从布局盒推导 `A11yNode{id, role, label, value?, disabled?, children}`，
可经 `getA11yTree()` 读取；Native 适配器通过 `surface.setA11yTree()` 交给
原生无障碍桥。Canvas 原型**没有** DOM 镜像，屏幕阅读器不会朗读画布内容
——这是 Go/No-Go 报告中的明确缺口，需要宿主 a11y 桥才能上线。

## 9. 资源与动画

- 图片/视频/SVG/markdown/图表：Canvas 矩阵为 `hybrid-dom`，走 DOM 子树；
  Native 为 `placeholder`。
- `background-color`、`border`、`border-radius`、`color`、`font-*`、
  `line-height`、`letter-spacing`（近似）、`opacity` 参与绘制。
- `box-shadow`、`outline`、`transition`、`cursor`、`-webkit-font-smoothing`
  等非视觉/装饰属性忽略并记 `MCL-RENDER-001`（info）。
- 动画：契约保留帧调度，窄原型不做过渡动画。

## 10. 宿主职责 vs SDK 职责

| 宿主（Electron/a host/浏览器壳） | SDK（适配器） |
| :--- | :--- |
| 窗口、DPR、resize、帧调度 | 布局、绘制命令、命中测试 |
| 输入法、光标、选区、剪贴板 | 事件语义（最近目标/冒泡）、焦点模型 |
| 文件选择、权限 | 组件 fallback 决策、诊断与指标 |
| 无障碍桥、语音/屏幕阅读器 | a11y 树生成 |
| 资源解码（图片/视频/字体） | 资源占位与 fallback 策略 |

## 11. 能力矩阵与 fallback

生成物中每个组件一行：

```json
{
  "name": "table", "kind": "component",
  "dom": "full", "canvas": "planned", "native": "planned",
  "canvas_strategy": "hybrid-dom", "native_strategy": "placeholder",
  "canvas_fallback": "hybrid-dom", "native_fallback": "placeholder",
  "fallback_strategy": "render-empty-table"
}
```

策略取值：`native` / `native-partial` / `hybrid-dom` / `placeholder`。
`registry.py` 的 `renderer_support` 是组件级唯一来源；未注册的结构节点
（页面块、循环/条件包装）与 `container/text/list/conditional/modal/scroll`
六个原语由矩阵单独列出，Canvas/Native 均按 `native` 处理。

T3 窄原型画布原生集合：`button`、`input` 两个组件 + 全部结构原语。
其余组件：Canvas 走 `hybrid-dom`（按布局盒挂 DOM 子树），Native 画
带组件名的占位框并记 `MCL-RENDER-002`。

fallback 子树挂载后量一次 `scrollHeight`，与估计高度差 >2px 时重排一次
（最多一轮），避免表格/markdown 等高度不可预知的组件压住后续内容。

## 12. 诊断码

| 码 | 级别 | 含义 |
| :--- | :--- | :--- |
| `MCL-RENDER-001` | info | CSS 属性超出绘制子集，近似/忽略 |
| `MCL-RENDER-002` | info | 组件通过 DOM 混合渲染（Canvas）或占位（Native） |
| `MCL-RENDER-003` | info | 布局特性近似（sticky、非子集 grid 等） |
| `MCL-RENDER-004` | error | `renderAdapterType: "native"` 缺少宿主 surface |
| `MCL-RENDER-005` | warning | 2D surface 创建失败，回退 DOM |
| `MCL-RENDER-006` | warning | 布局节点数超限/深度超限 |

诊断去重并限流（最多 200 条），通过 `sdk.getRendererDiagnostics()` 读取。

## 13. 测试

- `browser/test/rendererContract.test.ts` — 生成矩阵一致性、覆盖、factory。
- `browser/test/styleSubset.test.ts` — 选择器/级联/变量/calc/clamp/伪类。
- `browser/test/layout.test.ts` — flex/grid/文本/滚动/fixed overlay。
- `browser/test/hitTest.test.ts` — 深层命中、滚动、z 序、fallback 排除。
- `browser/test/canvasAdapter.test.ts` — 挂载/点击/输入/滚动/卸载。
- `browser/test/canvasFallback.test.ts` — DOM 混合渲染与矩形。
- `browser/test/nativeSurface.test.ts` — 原生最小闭环（含 IME）。
- `browser/test/kanbanParity.test.ts` — DOM/Canvas 的 IR、补丁、事件对照。
- `browser/test/canvasPlanPage.test.ts` — 真实看板页冒烟（需宿主环境变量）。
- `sdk/tests/test_renderer_capability.py` — 生成物与矩阵策略。
