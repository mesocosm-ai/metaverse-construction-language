import "./setup";
import { test } from "node:test";
import assert from "node:assert/strict";
import { BuiltInRenderer } from "../src/render/BuiltInRenderer";
import { DOMRendererAdapter } from "../src/render/RendererAdapter";

function render(componentName: string, props: Record<string, any> = {}, children: any[] = []): any {
  const virtualNode: any = {
    tag: "div",
    key: "k",
    instanceKey: "k",
    componentName,
    props: { ...props, "data-mcl-instance-key": "k" },
    styles: {},
    children,
  };
  return BuiltInRenderer.resolve(
    { componentName, component_name: componentName, attributes: props, isBuiltIn: true },
    virtualNode,
  );
}

function normalizeDom(html: string): string {
  return html
    .replace(/data-mcl-instance-key="[^"]*"/g, 'data-mcl-instance-key="<key>"')
    .replace(/>\s+</g, "><")
    .trim();
}

test("table: renders columns, rows, sort state and a11y attributes", () => {
  const out = render("table", {
    columns: [
      { key: "name", label: "Name", align: "left" },
      { key: "qty", label: "Qty", align: "right" },
    ],
    rows: [{ id: "r1", name: "apple", qty: 3 }],
    row_key: "id",
    sort_by: "qty",
    sort_order: "desc",
    aria_label: "库存",
  });
  assert.equal(out.tag, "table");
  assert.equal(out.props.role, "table");
  assert.equal(out.props["aria-label"], "库存");
  assert.equal(out.children[0].tag, "thead");
  assert.equal(out.children[1].tag, "tbody");
  const headers = out.children[0].children[0].children;
  assert.equal(headers.length, 2);
  assert.equal(headers[1].props["aria-sort"], "descending");
  const row = out.children[1].children[0];
  assert.equal(row.tag, "tr");
  assert.equal(row.children[1].children[0], "3");
});

test("table: empty and error states", () => {
  const empty = render("table", { columns: ["name"], rows: [], empty_text: "暂无数据" });
  assert.equal(empty.children[1].children[0].children[0].children[0], "暂无数据");
  const error = render("table", { columns: ["name"], rows: [], state: "error", error_text: "失败" });
  assert.equal(error.children[1].children[0].children[0].props.role, "alert");
});

test("table: selection and sort emit through __mclEmit", () => {
  const events: any[] = [];
  const out = render("table", {
    columns: [{ key: "name", label: "Name" }],
    rows: [{ id: "r1", name: "apple" }],
    selectable: true,
    input_context: [],
    __mclEmit: (name: string, payload: any) => events.push([name, payload]),
  });
  const headerCheckbox = out.children[0].children[0].children[0].children[0];
  headerCheckbox.props.onChange({ stopPropagation() {}, target: { checked: true } });
  assert.equal(events[0][0], "change");
  assert.deepEqual(events[0][1].input_context, ["r1"]);
  const sortButton = out.children[0].children[0].children[1].children[0];
  sortButton.props.onClick();
  assert.equal(events[1][0], "sort");
  assert.deepEqual(events[1][1], { sort_by: "name", sort_order: "asc" });
});

test("tab_view: renders tablist/tab roles and emits change", () => {
  const events: any[] = [];
  const out = render("tab_view", {
    tabs: [{ key: "a", label: "A" }, { key: "b", label: "B", disabled: true }],
    active: "a",
    aria_label: "视图",
    __mclEmit: (name: string, payload: any) => events.push([name, payload]),
  });
  assert.equal(out.tag, "div");
  assert.equal(out.props.role, "tablist");
  const buttons = out.children[0].children;
  assert.equal(buttons[0].props.role, "tab");
  assert.equal(buttons[0].props["aria-selected"], true);
  assert.equal(buttons[0].props.tabindex, 0);
  assert.equal(buttons[1].props.disabled, true);
  assert.equal(buttons[1].props.tabindex, -1);
  buttons[1].props.onClick();
  assert.equal(events.length, 0);
  buttons[0].props.onClick();
  assert.equal(events.length, 0);
  const third = render("tab_view", { tabs: ["a", "b"], active: "a", __mclEmit: (n: string, p: any) => events.push([n, p]) });
  third.children[0].children[1].props.onClick();
  assert.deepEqual(events[0], ["change", { input_context: "b", value: "b" }]);
});

test("dialog: closed placeholder and open dialog semantics", () => {
  const closed = render("dialog", { open: false, title: "T" });
  assert.equal(closed.props.hidden, true);
  assert.equal(closed.children.length, 0);

  const events: any[] = [];
  const open = render("dialog", {
    open: true,
    title: "确认",
    description: "说明",
    size: "lg",
    __mclEmit: (name: string, payload: any) => events.push([name, payload]),
  });
  assert.equal(open.props["data-mcl-dialog-open"], "true");
  const overlay = open.children[0];
  const content = overlay.children[0];
  assert.equal(content.props.role, "dialog");
  assert.equal(content.props["aria-modal"], "true");
  assert.ok(content.props["aria-labelledby"]);
  assert.ok(content.props["aria-describedby"]);
  const close = content.children[0].children[1];
  close.props.onClick();
  assert.deepEqual(events[0], ["close", {}]);
  overlay.props.onClick({ target: overlay, currentTarget: overlay });
  assert.deepEqual(events[1], ["backdrop", {}]);
  assert.deepEqual(events[2], ["close", {}]);
});

test("notice: role/alert semantics and dismiss", () => {
  const error = render("notice", { kind: "error", title: "失败", text: "重试", dismissible: true });
  assert.equal(error.props.role, "alert");
  assert.equal(error.props["aria-live"], "assertive");
  const info = render("notice", { kind: "info", text: "提示" });
  assert.equal(info.props.role, "status");
  assert.equal(info.props["aria-live"], "polite");
  const events: any[] = [];
  const dismissible = render("notice", { kind: "info", text: "x", dismissible: true, __mclEmit: (n: string, p: any) => events.push([n, p]) });
  dismissible.children[0].children[1].props.onClick();
  assert.deepEqual(events[0], ["close", {}]);
});

test("form_field: label/hint/error ids and child aria wiring", () => {
  const input = {
    tag: "input",
    key: "k:input",
    instanceKey: "k:input",
    props: { id: "name", value: "" },
    styles: {},
    children: [],
  };
  const out = render(
    "form_field",
    { label: "名称", hint: "必填", error: "不能为空", required: true, for: "name" },
    [input],
  );
  assert.equal(out.tag, "div");
  const label = out.children[0];
  assert.equal(label.tag, "label");
  assert.equal(label.props.for, "name");
  const controlWrapper = out.children[1];
  const wired = controlWrapper.children[0];
  assert.equal(wired.props["aria-invalid"], "true");
  assert.equal(wired.props["aria-required"], "true");
  assert.ok(String(wired.props["aria-describedby"]).includes(":error"));
  assert.equal(out.children[2].props.id.endsWith(":hint"), true);
  assert.equal(out.children[3].props.role, "alert");
});

test("P0 DOM snapshot: table renders a canonical DOM structure", () => {
  const out = render("table", {
    columns: ["Name", "Qty"],
    rows: [{ id: "r1", Name: "apple", Qty: 3 }],
    row_key: "id",
    aria_label: "库存",
  });
  const container = document.createElement("div");
  document.body.appendChild(container);
  new DOMRendererAdapter().mount(container, out);
  const html = normalizeDom(container.innerHTML);
  assert.equal(
    html,
    '<table data-mcl-instance-key="<key>" data-mcl-component="table" class="mcl-builtin-table" role="table" aria-label="库存" data-mcl-state="default"><thead data-mcl-instance-key="<key>"><tr data-mcl-instance-key="<key>"><th data-mcl-instance-key="<key>" style="text-align: left;" scope="col" aria-sort="none"><button data-mcl-instance-key="<key>" type="button" class="mcl-table-sort">Name</button></th><th data-mcl-instance-key="<key>" style="text-align: left;" scope="col" aria-sort="none"><button data-mcl-instance-key="<key>" type="button" class="mcl-table-sort">Qty</button></th></tr></thead><tbody data-mcl-instance-key="<key>"><tr data-mcl-instance-key="<key>" class="mcl-table-row" data-row-key="r1"><td data-mcl-instance-key="<key>" style="text-align: left;" data-column="Name">apple</td><td data-mcl-instance-key="<key>" style="text-align: left;" data-column="Qty">3</td></tr></tbody></table>',
  );
  container.remove();
});
