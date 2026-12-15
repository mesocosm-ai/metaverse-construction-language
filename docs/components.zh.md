# MCL 组件契约与 T2 组件库（0.5.0）

本文说明内建组件的描述符契约、P0/P1/P2 组件、命名兼容、a11y 行为与 T3
（Canvas/原生适配器）消费方式。运行时调用/状态契约仍见
[`runtime-v2-contract.zh.md`](./runtime-v2-contract.zh.md)。

## 1. 设计原则

- **单一事实来源**：`sdk/src/mcl_sdk/domain/parser/registry.py` 的
  `COMPONENT_SPECS` 是唯一来源。两个生成物提交入库：
  - `contracts/components.json`：宿主、T3、原生适配器消费；
  - `browser/src/render/componentContract.generated.ts`：浏览器类型与查表。
  改 registry 后必须执行：

  ```sh
  python scripts/generate-component-contract.py
  python scripts/generate-component-contract.py --check
  ```

- **渲染器无关**：描述符使用 `render_role` / `a11y_role` / `props` / `events` /
  `slots` / `input_context` / `fallback` / `behavior` / `renderer_support`。
  `target_tag`、`default_css_classes` 只是 DOM hint，Canvas/原生适配器可忽略。
- **受控组件**：table、tab_view、dialog、notice、pagination、menu 的活动状态
  由页面 state 控制（`active` / `open` / `selected` / `page` / `sort_by` 等），
  渲染器不藏本地状态；交互通过 `__mclEmit` 写 `input_context` 并触发 MCS。
- **不破坏现有 Space**：现有万能组件名字（`modal` / `tabs` / `tab_item` /
  `toast`）**不注册**为内建；新内建使用不同名字。旧页面零改动。

## 2. 描述符 schema

`contracts/components.json` 的每个组件包含：

| 字段 | 含义 |
| :--- | :--- |
| `name` / `display_name` / `contract_version` / `status` / `since` | 身份与状态（implemented / planned / deprecated） |
| `render_role` | 渲染语义角色（别名解析后的 canonical 名称） |
| `a11y_role` | 建议 ARIA role（DOM 适配器显式写入，T3 消费） |
| `target_tag` / `default_css_classes` | DOM 提示；非 DOM 适配器可忽略 |
| `props` | `{type, required, default, enum, description, aliases, deprecated, item_type}` |
| `events` | `{name: {payload, description}}`，payload 是字段类型映射 |
| `slots` | 命名插槽与是否必填 |
| `input_context` | `{type, default, semantics}`；交互组件如何写组件状态 |
| `theme_tokens` / `layout_props` | 使用的主题变量与结构化布局属性 |
| `behavior` | 需要宿主实现的交互行为（`dialog` / `tablist` / `menu`） |
| `renderer_support` | `dom` / `canvas` / `native` 支持级别（T3 矩阵） |
| `deprecated` / `replacement` / `aliases` | 废弃与别名 |

别名：`data_grid → table`、`dropdown → menu`。别名保留在
`data-mcl-component` 中，渲染/行为按 canonical `render_role` 分发。

## 3. P0 组件（0.5.0 实现）

### 3.1 `table` / `data_grid`

```mcl
[table]
    {
        "id": "inventory",
        "columns": [
            {"key": "name", "label": "名称", "align": "left"},
            {"key": "qty", "label": "数量", "align": "right", "sortable": true}
        ],
        "rows": "$self.rows",
        "row_key": "id",
        "empty_text": "暂无数据",
        "selectable": true,
        "sort_by": "$self.sort_by",
        "sort_order": "$self.sort_order",
        "onChange": "select_rows",
        "onSort": "sort_rows"
    }
```

- 事件：`change`（选中行 key 数组）、`sort`（`sort_by` / `sort_order`）、
  `click`（行）。
- `input_context`：选中行 key 数组；未绑定 `onChange` 时也写本地组件状态。
- a11y：`role=table`、`<th scope="col">`、`aria-sort`、`aria-selected`、
  行选择复选框 `aria-label`；空/错误/加载态有独立行。
- 排序是受控的：header 点击只发 `sort`，由 MCS/页面回写 `sort_by` /
  `sort_order`；大数据集用 P2 `virtual_list`。

### 3.2 `tab_view`

```mcl
[tab_view]
    {
        "id": "tabs",
        "tabs": [{"key": "overview", "label": "概览"}, {"key": "detail", "label": "详情"}],
        "active": "$self.active_tab",
        "onChange": "set_tab"
    }
```

- 组件只渲染 `role=tablist` 的 tab 按钮；面板由页面用
  `{when: self.active_tab == "overview"}` 控制（不在组件内隐藏子节点）。
- 事件：`change`；`input_context` 为当前 tab key。
- a11y：`role=tab`、`aria-selected`、roving tabindex；方向键/Home/End 由行为层处理。

### 3.3 `dialog`

```mcl
{dialog_open}
[button]
    {"text": "打开", "onClick": "open_dialog"}
```

```mcl
[when: self.open]
[dialog]
    {
        "open": "$self.open",
        "title": "确认操作",
        "description": "此操作不可撤销",
        "close_text": "关闭",
        "close_on_backdrop": true,
        "size": "md",
        "onClose": "close_dialog"
    }
```

- 事件：`close`、`backdrop`；`open` 由页面控制。
- a11y：`role=dialog`、`aria-modal`、`aria-labelledby/describedby`；行为层
  负责打开时聚焦、Tab 焦点陷阱、Escape 关闭、关闭/卸载时恢复焦点。
- `close_on_backdrop` 为 true 时点击遮罩发 `backdrop` + `close`。

### 3.4 `notice`

```mcl
[notice]
    {
        "kind": "warning",
        "title": "注意",
        "text": "数据将在 5 分钟后过期",
        "dismissible": true,
        "onClose": "dismiss_notice"
    }
```

- `kind`：`info` / `success` / `warning` / `error`；未知值归一为 `info`。
- `error` / `warning` 使用 `role=alert`，其余 `role=status`；`aria-live`
  默认 assertive / polite，可显式覆盖。
- 不自动消失；页面/MCS 负责清理。

### 3.5 `form_field`

```mcl
[form_field]
    {
        "label": "名称",
        "hint": "2–20 个字符",
        "required": true,
        "for": "name_input",
        "value": "$self.name",
        "rules": [
            {"type": "required", "message": "名称不能为空"},
            {"type": "min_length", "value": 2}
        ],
        "error": "$self.name_error"
    }
    [input]
        {"id": "name_input", "value": "$self.name"}
```

- 组件把 `label`/`hint`/`error` 的 id 关联到第一个子控件：
  `aria-describedby`、`aria-invalid`、`aria-required`、原生 `required`。
- `rules` 支持 `required` / `min_length` / `max_length` / `pattern` / `email` /
  `url` / `number`；显式 `error` 优先，MCS 仍是业务校验权威。
- 文本由页面传入（i18n），组件不内置文案。

## 4. P1 / P2

| 级别 | 组件 | 状态 | 要点 |
| :--- | :--- | :--- | :--- |
| P1 | `badge` | implemented | `text` / `tone` / `aria_label` |
| P1 | `avatar` | implemented | `src` / `name` / `alt` / `size`，失败回退首字母 |
| P1 | `progress` | implemented | `value` / `max` / `label` / `show_value`，`role=progressbar` |
| P1 | `pagination` | implemented | `page` / `pages` / `siblings`；`change`；`aria-current` |
| P1 | `tooltip` | implemented | `content` / `placement`；`role=tooltip`；hover/focus-within 显示 |
| P1 | `popover` | implemented | `open` / `content` / `trigger`；`toggle` / `close` |
| P1 | `menu` / `dropdown` | implemented | `items` / `open` / `selected`；`select` / `close`；方向键/Enter/Escape |
| P2 | `tree` | planned | 知识库目录树；`role=tree/treeitem`，展开/选择事件；下一迭代 |
| P2 | `virtual_list` | planned | 长列表/虚拟滚动；与 T3 布局契约一起设计 |
| P2 | `date_picker` | planned | 原生 `input[type=date]` 兜底 + 日历弹层；下一迭代 |

P2 名称只落描述符，不注册为内建；使用时会得到 `MCL-COMP-007` Warning 并按
万能组件渲染。

## 5. 命名兼容（重要）

现有 Space 已把以下名字当万能组件使用，因此**不能**注册为内建：

| 现有名字 | 使用量 | 新内建替代 |
| :--- | ---: | :--- |
| `modal` | 81 | `dialog` |
| `tabs` | 4 | `tab_view` |
| `tab_item` | 14 | `tab_view` 的 `tabs` 配置 |
| `toast` | 3 | `notice` |

迁移现有页面到新内建是后续 Space 任务；T2 不修改任何 Space。

## 6. 编译诊断

| 码 | 级别 | 触发 |
| :--- | :--- | :--- |
| `MCL-COMP-001` | Warning | 内建组件未知 prop |
| `MCL-COMP-002` | Warning | 内建组件不支持的事件 |
| `MCL-COMP-003` | Warning | 缺少必填 prop |
| `MCL-COMP-004` | Warning | 静态值类型/枚举不符（绑定值跳过） |
| `MCL-COMP-005` | Warning | 废弃组件（`text_input` → `input`） |
| `MCL-COMP-007` | Warning | 使用 planned 组件 |
| `MCL-COMP-008` | Warning | 组件名形如 `[class: x]` / `[id: x]`（不是身份绑定） |
| `MCL-STYLE-002` | Warning | class/id 规则匹配不到任何节点（聚合报告） |

全部为 Warning：现有页面零改动仍可编译/渲染；`text_input` 继续渲染为原生
`input`（保留 `mcl-builtin-text_input` 类）。

## 7. 主题与样式

新组件 CSS 在 `browser/src/render/componentStyles.ts`，由 `ThemeInjector`
追加；沿用 `--mcl-*` token 与零特异性 `:where(...:not([data-mcl-user-styled]))`
模式。新增默认 token：

`--mcl-danger` / `--mcl-success` / `--mcl-warning` / `--mcl-info` /
`--mcl-radius` / `--mcl-focus-ring` / `--mcl-overlay` / `--mcl-shadow` /
`--mcl-z-overlay` / `--mcl-z-tooltip`。

用户给节点加任意样式时仍通过 `data-mcl-user-styled` 关闭该组件默认外观；
`layout` 属性块继续由编译器转内联样式。

## 8. T3 适配器消费方式

Canvas/原生适配器只需消费：

1. `contracts/components.json` 的 `render_role` / `a11y_role` / `props` /
   `events` / `slots` / `input_context` / `behavior` / `renderer_support`；
2. 节点 IR（`componentName` / `renderRole` / `attributes` / `events` /
   `textContent` / `children`）；
3. 行为语义：dialog 焦点陷阱/Escape、tablist 方向键、menu 键盘、tooltip
   focus/hover。

适配器不依赖 `BuiltInRenderer` 的 DOM 分支；`renderer_support` 是能力矩阵的
数据源。T3 已实现渲染器无关契约、Canvas 窄原型与能力矩阵，详见
[`renderer-adapter-contract.zh.md`](./renderer-adapter-contract.zh.md)；矩阵
生成物为 `contracts/renderer-capability.json`，Go/No-Go 结论见
[`render-native-go-no-go.zh.md`](./render-native-go-no-go.zh.md)。默认渲染器
仍是 DOM，`canvas`/`native` 只能显式开启。

## 9. 测试

- `sdk/tests/test_component_contract.py`：生成物一致性、P0/P1/P2 状态、别名。
- `sdk/tests/test_component_diagnostics.py`：`MCL-COMP-*` 正/反例与现有 Space 零新增诊断。
- `browser/test/componentContract.test.ts`：浏览器契约表。
- `browser/test/components.p0.test.ts` / `components.p1.test.ts`：结构与 DOM 快照。
- `browser/test/components.interaction.test.ts`：选择/排序/tab/关闭/校验事件。
- `browser/test/components.a11y.test.ts`：焦点、键盘、ARIA。
- `sdk/bench/component_audit.py`：对 `--spaces-root` 下的 Space 做组件使用与诊断审计。
