/**
 * Deterministic kanban fixture shared by the adapter tests and the benchmark.
 *
 * The shape mirrors the real sample-board `/sub_pages/plan` page (top nav,
 * four-column grid board, task cards opening a fixed modal with an input) but
 * uses only renderer-neutral primitives and a page-scoped CSS subset, so the
 * DOM and Canvas adapters can be compared on the same IR, state and events.
 */

export interface KanbanTask {
  id: string;
  title: string;
  status: string;
  status_label: string;
  iteration_name: string;
  excerpt: string;
}

export interface KanbanColumn {
  id: string;
  label: string;
  count: number;
  tasks: KanbanTask[];
}

export interface KanbanState {
  columns: KanbanColumn[];
  modal: string;
  detail: {
    id: string;
    title: string;
    summary: string;
    status: string;
    status_label: string;
    prev_label: string;
    next_label: string;
  };
  note: string;
  loading: boolean;
}

export const KANBAN_STYLE_TEXT = `
:root {
  --kb-bg: #1e1e1e;
  --kb-surface: #262626;
  --kb-surface-hover: #2c2c2c;
  --kb-line: rgba(255, 255, 255, 0.1);
  --kb-text: #dcdcdc;
  --kb-text-muted: #a8a8a8;
  --kb-accent: #7f6df2;
  --kb-accent-soft: rgba(127, 109, 242, 0.2);
  --kb-radius: 8px;
}
.mcl-page-kanban [data-mcl-component="app"] {
  display: flex;
  flex-direction: column;
  min-height: 100vh;
  background-color: var(--kb-bg);
  color: var(--kb-text);
  font-family: system-ui, -apple-system, sans-serif;
  font-size: 13px;
  line-height: 1.5;
  box-sizing: border-box;
  padding: 12px;
}
.mcl-page-kanban [data-mcl-component="topnav"] {
  display: flex;
  align-items: center;
  gap: 8px;
  padding-bottom: 10px;
  border-bottom: 1px solid var(--kb-line);
  flex-shrink: 0;
}
.mcl-page-kanban .brand {
  font-size: 15px;
  font-weight: 700;
  letter-spacing: 0.08em;
  color: var(--kb-accent);
  flex-shrink: 0;
}
.mcl-page-kanban .nav-btn {
  padding: 5px 10px;
  border: 1px solid var(--kb-line);
  border-radius: 6px;
  background-color: transparent;
  color: var(--kb-text-muted);
  font: inherit;
  cursor: pointer;
}
.mcl-page-kanban .nav-btn:hover {
  background-color: var(--kb-surface-hover);
  color: var(--kb-text);
}
.mcl-page-kanban [data-mcl-component="main"] {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding-top: 10px;
  min-height: 0;
}
.mcl-page-kanban [data-mcl-component="page_head"] {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}
.mcl-page-kanban .page_title {
  font-size: 17px;
  font-weight: 700;
}
.mcl-page-kanban .primary {
  padding: 6px 12px;
  border: 0;
  border-radius: 6px;
  background-color: var(--kb-accent);
  color: #ffffff;
  font: inherit;
  cursor: pointer;
}
.mcl-page-kanban [data-mcl-component="board"] {
  display: grid;
  grid-template-columns: repeat(4, minmax(170px, 1fr));
  gap: 10px;
  align-items: start;
  overflow-x: auto;
  padding-bottom: 6px;
}
.mcl-page-kanban [data-mcl-component="column"] {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 0;
  padding: 10px;
  border: 1px solid var(--kb-line);
  border-radius: var(--kb-radius);
  background-color: var(--kb-surface);
  box-sizing: border-box;
}
.mcl-page-kanban [data-mcl-component="col_head"] {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
}
.mcl-page-kanban .col_label {
  font-weight: 600;
}
.mcl-page-kanban .col_count {
  color: var(--kb-text-muted);
  font-size: 12px;
}
.mcl-page-kanban [data-mcl-component="col_body"] {
  display: flex;
  flex-direction: column;
  gap: 8px;
  max-height: 210px;
  overflow-y: auto;
  min-height: 0;
}
.mcl-page-kanban [data-mcl-component="task_card"] {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 8px;
  border: 1px solid var(--kb-line);
  border-radius: 6px;
  background-color: #222222;
  color: var(--kb-text);
  text-align: left;
  cursor: pointer;
  box-sizing: border-box;
  width: 100%;
}
.mcl-page-kanban [data-mcl-component="task_card"]:hover {
  background-color: var(--kb-surface-hover);
  border-color: var(--kb-accent-soft);
}
.mcl-page-kanban [data-mcl-component="task_top"] {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
}
.mcl-page-kanban .chip {
  padding: 1px 7px;
  border-radius: 999px;
  background-color: var(--kb-accent-soft);
  color: #b3a8ff;
  font-size: 11px;
}
.mcl-page-kanban .task_iter {
  color: var(--kb-text-muted);
  font-size: 11px;
}
.mcl-page-kanban .task_title {
  font-weight: 600;
  font-size: 13px;
}
.mcl-page-kanban .task_excerpt {
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  overflow: hidden;
  color: var(--kb-text-muted);
  font-size: 12px;
  line-height: 1.45;
}
.mcl-page-kanban .task_foot {
  color: var(--kb-accent);
  font-size: 11px;
}
.mcl-page-kanban [data-mcl-component="overlay"] {
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  bottom: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  background-color: rgba(0, 0, 0, 0.55);
  z-index: 60;
}
.mcl-page-kanban [data-mcl-component="modal"] {
  display: flex;
  flex-direction: column;
  gap: 12px;
  width: 420px;
  max-width: calc(100vw - 40px);
  max-height: calc(100vh - 80px);
  overflow-y: auto;
  padding: 18px;
  border: 1px solid var(--kb-line);
  border-radius: var(--kb-radius);
  background-color: var(--kb-surface);
  box-sizing: border-box;
}
.mcl-page-kanban [data-mcl-component="modal_head"] {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
}
.mcl-page-kanban .detail_title {
  font-size: 16px;
  font-weight: 700;
}
.mcl-page-kanban .mini_close {
  padding: 2px 8px;
  border: 1px solid var(--kb-line);
  border-radius: 6px;
  background-color: transparent;
  color: var(--kb-text-muted);
  font: inherit;
  cursor: pointer;
}
.mcl-page-kanban .detail_meta {
  color: var(--kb-text-muted);
}
.mcl-page-kanban [data-mcl-component="detail_note"] {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.mcl-page-kanban .label {
  color: var(--kb-text-muted);
  font-size: 12px;
}
.mcl-page-kanban .field {
  width: 100%;
  padding: 7px 9px;
  border: 1px solid var(--kb-line);
  border-radius: 6px;
  background-color: #1a1a1a;
  color: var(--kb-text);
  font: inherit;
  box-sizing: border-box;
}
.mcl-page-kanban [data-mcl-component="modal_actions"] {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
}
.mcl-page-kanban .secondary {
  padding: 6px 10px;
  border: 1px solid var(--kb-line);
  border-radius: 6px;
  background-color: transparent;
  color: var(--kb-text);
  font: inherit;
  cursor: pointer;
}
`;

function task(id: string, title: string, status: string, statusLabel: string, iteration: string, excerpt: string): KanbanTask {
  return { id, title, status, status_label: statusLabel, iteration_name: iteration, excerpt };
}

export function createKanbanState(): KanbanState {
  return {
    columns: [
      {
        id: "backlog",
        label: "待排期",
        count: 4,
        tasks: [
          task("t-1", "接入 Canvas 布局子集", "backlog", "待排期", "MCL SDK 下一阶段", "实现 flex 子集、文本换行与滚动裁剪。"),
          task("t-2", "记录能力矩阵", "backlog", "待排期", "MCL SDK 下一阶段", "组件在 DOM / Canvas / Native 下的 fallback。"),
          task("t-3", "整理 Go/No-Go 证据", "backlog", "待排期", "MCL SDK 下一阶段", "首屏、更新、滚动与内存对照。"),
          task("t-4", "评审原生 surface 契约", "backlog", "待排期", "原生渲染", "宿主负责窗口/IME/剪贴板。"),
        ],
      },
      {
        id: "doing",
        label: "进行中",
        count: 3,
        tasks: [
          task("t-5", "Canvas 看板原型", "doing", "进行中", "MCL SDK 下一阶段", "容器、文本、按钮、输入、列表、弹窗。"),
          task("t-6", "命中测试与滚动", "doing", "进行中", "MCL SDK 下一阶段", "点中卡片只触发一次动作。"),
          task("t-7", "DOM 混合 fallback", "doing", "进行中", "MCL SDK 下一阶段", "表格/选择器暂用 DOM 子树。"),
        ],
      },
      {
        id: "review",
        label: "待复核",
        count: 2,
        tasks: [
          task("t-8", "适配器契约文档", "review", "待复核", "MCL SDK 下一阶段", "布局/绘制/事件/宿主职责。"),
          task("t-9", "能力矩阵生成", "review", "待复核", "MCL SDK 下一阶段", "registry 单一来源。"),
        ],
      },
      {
        id: "done",
        label: "已完成",
        count: 1,
        tasks: [
          task("t-10", "T2 组件契约", "done", "已完成", "MCL SDK 下一阶段", "P0/P1 组件与 a11y。"),
        ],
      },
    ],
    modal: "",
    detail: { id: "", title: "", summary: "", status: "", status_label: "", prev_label: "", next_label: "" },
    note: "",
    loading: false,
  };
}

function text(component: string, id: string, options: { class?: string; text?: string; bind?: string } = {}) {
  return {
    id,
    type: "component",
    componentName: component,
    attributes: {
      ...(options.class ? { class: options.class } : {}),
    },
    textContent: options.bind ?? options.text ?? "",
    children: [],
  };
}

function button(component: string, id: string, options: { class?: string; text?: string; onClick?: string } = {}) {
  return {
    id,
    type: "component",
    componentName: component,
    attributes: {
      ...(options.class ? { class: options.class } : {}),
    },
    textContent: options.text ?? "",
    events: options.onClick ? { onClick: options.onClick } : {},
    children: [],
  };
}

export const KANBAN_IR = {
  id: "kanban_root",
  type: "view",
  children: [
    {
      id: "app",
      type: "component",
      componentName: "app",
      children: [
        {
          id: "topnav",
          type: "component",
          componentName: "topnav",
          children: [
            text("text", "brand", { class: "brand", text: "KANBAN" }),
            button("button", "nav_overview", { class: "nav-btn", text: "概览", onClick: "noop" }),
            button("button", "nav_plan", { class: "nav-btn", text: "迭代计划", onClick: "noop" }),
          ],
        },
        {
          id: "main",
          type: "component",
          componentName: "main",
          children: [
            {
              id: "page_head",
              type: "component",
              componentName: "page_head",
              children: [
                text("text", "page_title", { class: "page_title", text: "迭代计划" }),
                button("button", "new_task", { class: "primary", text: "＋ 新建任务", onClick: "noop" }),
              ],
            },
            {
              id: "board",
              type: "component",
              componentName: "board",
              children: [
                {
                  id: "board_loop",
                  type: "loop",
                  attributes: { expression: "{each: $columns as col}" },
                  children: [
                    {
                      id: "column",
                      type: "component",
                      componentName: "column",
                      children: [
                        {
                          id: "col_head",
                          type: "component",
                          componentName: "col_head",
                          children: [
                            text("text", "col_label", { class: "col_label", bind: "$col.label" }),
                            text("text", "col_count", { class: "col_count", bind: "$col.count" }),
                          ],
                        },
                        {
                          id: "col_body",
                          type: "component",
                          componentName: "col_body",
                          children: [
                            {
                              id: "col_body_loop",
                              type: "loop",
                              attributes: { expression: "{each: col.tasks as t}" },
                              children: [
                                {
                                  id: "task_card",
                                  type: "component",
                                  componentName: "task_card",
                                  events: { onClick: "open_task_detail" },
                                  children: [
                                    {
                                      id: "task_top",
                                      type: "component",
                                      componentName: "task_top",
                                      children: [
                                        text("text", "task_chip", { class: "chip", bind: "$t.status_label" }),
                                        text("text", "task_iter", { class: "task_iter", bind: "$t.iteration_name" }),
                                      ],
                                    },
                                    text("text", "task_title", { class: "task_title", bind: "$t.title" }),
                                    {
                                      id: "task_excerpt_cond",
                                      type: "condition",
                                      attributes: { expression: "{when: t.excerpt != ''}" },
                                      children: [
                                        text("text", "task_excerpt", { class: "task_excerpt", bind: "$t.excerpt" }),
                                      ],
                                    },
                                    text("text", "task_foot", { class: "task_foot", text: "查看详情 ›" }),
                                  ],
                                },
                              ],
                            },
                          ],
                        },
                      ],
                    },
                  ],
                },
              ],
            },
            {
              id: "detail_cond",
              type: "condition",
              attributes: { expression: "{when: modal == 'task_detail'}" },
              children: [
                {
                  id: "overlay",
                  type: "component",
                  componentName: "overlay",
                  children: [
                    {
                      id: "modal",
                      type: "component",
                      componentName: "modal",
                      children: [
                        {
                          id: "modal_head",
                          type: "component",
                          componentName: "modal_head",
                          children: [
                            text("text", "detail_title", { class: "detail_title", bind: "$detail.title" }),
                            button("button", "close_modal_btn", { class: "mini_close", text: "×", onClick: "close_modal" }),
                          ],
                        },
                        text("text", "detail_meta", { class: "detail_meta", bind: "$detail.summary" }),
                        {
                          id: "detail_note",
                          type: "component",
                          componentName: "detail_note",
                          children: [
                            text("text", "note_label", { class: "label", text: "备注" }),
                            {
                              id: "note_input",
                              type: "component",
                              componentName: "input",
                              attributes: { class: "field", placeholder: "输入备注", value: "$note" },
                              events: { oninput: "update_note" },
                              children: [],
                            },
                          ],
                        },
                        {
                          id: "modal_actions",
                          type: "component",
                          componentName: "modal_actions",
                          children: [
                            button("button", "prev_btn", { class: "secondary", text: "← 上一列", onClick: "advance_task" }),
                            button("button", "next_btn", { class: "secondary", text: "下一列 →", onClick: "advance_task" }),
                            button("button", "close_btn", { class: "secondary", text: "关闭", onClick: "close_modal" }),
                          ],
                        },
                      ],
                    },
                  ],
                },
              ],
            },
          ],
        },
      ],
    },
  ],
};

export interface KanbanBridge {
  call: (request: any) => Promise<Record<string, any>>;
}

export function createKanbanBridge(
  stateRef: { current: KanbanState },
  calls: Array<Record<string, any>>,
): KanbanBridge {
  const nextStatus: Record<string, string> = { backlog: "doing", doing: "review", review: "done", done: "done" };
  const prevStatus: Record<string, string> = { backlog: "backlog", doing: "backlog", review: "doing", done: "review" };
  const labels: Record<string, string> = { backlog: "待排期", doing: "进行中", review: "待复核", done: "已完成" };
  return {
    call: async (request: any) => {
      calls.push(request);
      const state = stateRef.current;
      const method = String(request.methodName ?? "");
      const params = request.inputParameters ?? {};
      if (method === "open_task_detail") {
        const taskId = String(params.t?.id ?? params.id ?? "");
        const row = state.columns.flatMap((column) => column.tasks).find((item) => item.id === taskId);
        stateRef.current = {
          ...state,
          modal: "task_detail",
          detail: row
            ? {
                id: row.id,
                title: row.title,
                summary: `${row.iteration_name} · ${row.status_label}`,
                status: row.status,
                status_label: row.status_label,
                prev_label: labels[prevStatus[row.status] ?? "backlog"],
                next_label: labels[nextStatus[row.status] ?? "done"],
              }
            : state.detail,
        };
      } else if (method === "close_modal") {
        stateRef.current = { ...state, modal: "" };
      } else if (method === "advance_task") {
        const target = String(params.task_detail?.id ?? state.detail.id ?? "");
        const direction = String(params.task_detail?.next_status ?? "");
        const row = state.columns.flatMap((column) => column.tasks).find((item) => item.id === target);
        if (row) {
          const status = direction || nextStatus[row.status] || "done";
          const updated: KanbanTask = { ...row, status, status_label: labels[status] ?? status };
          stateRef.current = {
            ...state,
            columns: state.columns.map((column) => ({
              ...column,
              tasks: column.tasks.map((item) => (item.id === target ? updated : item)),
            })),
            detail: {
              ...state.detail,
              status: updated.status,
              status_label: updated.status_label,
              prev_label: labels[prevStatus[updated.status] ?? "backlog"],
              next_label: labels[nextStatus[updated.status] ?? "done"],
            },
          };
        }
      } else if (method === "update_note") {
        stateRef.current = { ...state, note: String(params.value ?? params.input_context ?? "") };
      }
      return {
        isSuccess: true,
        returnData: stateRef.current,
        fallbackActionList: [],
        streamed: false,
      };
    },
  };
}
