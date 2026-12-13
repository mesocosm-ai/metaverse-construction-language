import "./setup";
import { test } from "node:test";
import assert from "node:assert/strict";
import { BrowserRenderSDK } from "../src/index";
import { ServiceBridgeRequest } from "../src/types";

const flush = () => new Promise((resolve) => setTimeout(resolve, 0));

function createSdk(calls: ServiceBridgeRequest[]) {
  const sdk = new BrowserRenderSDK({
    contractVersion: "2.2.0",
    compatibilityProfileName: "strict",
    renderAdapterType: "dom",
    runtimeSnapshotId: "compiled-1",
    enableLocalExpressionEvaluation: true,
    enableFallbackSnapshot: true,
    serviceBridgeAdapter: {
      async call(request: ServiceBridgeRequest) {
        calls.push(request);
        return { isSuccess: true, returnData: {}, fallbackActionList: [] };
      },
    },
  });
  const container = document.createElement("div");
  document.body.appendChild(container);
  return { sdk, container };
}

function baseIr(children: any[]) {
  return { id: "root", type: "view", children };
}

async function mount(sdk: BrowserRenderSDK, container: HTMLElement, ir: any, state: Record<string, any> = {}) {
  await sdk.loadSource({ mclSourceText: JSON.stringify(ir), initialStateData: state });
  await sdk.mountToContainer(container);
}

test("table: row selection emits change with input_context", async () => {
  const calls: ServiceBridgeRequest[] = [];
  const { sdk, container } = createSdk(calls);
  await mount(sdk, container, baseIr([{
    id: "table_node",
    type: "component",
    componentName: "table",
    attributes: {
      id: "inventory",
      columns: [{ key: "name", label: "Name" }],
      rows: [{ id: "r1", name: "apple" }, { id: "r2", name: "pear" }],
      selectable: true,
      input_context: [],
    },
    events: { onChange: "select_rows" },
  }]));
  const checkboxes = container.querySelectorAll<HTMLInputElement>("tbody input[type=checkbox]");
  assert.equal(checkboxes.length, 2);
  checkboxes[0].click();
  await flush();
  assert.equal(calls.length, 1);
  assert.equal(calls[0].methodName, "select_rows");
  assert.deepEqual(calls[0].inputParameters.input_context, ["r1"]);
  const view = sdk.getViewComponent("inventory");
  assert.deepEqual((view?.state ?? view)?.input_context, ["r1"]);
  sdk.destroy();
  container.remove();
});

test("table: sort header emits sort without mutating rows locally", async () => {
  const calls: ServiceBridgeRequest[] = [];
  const { sdk, container } = createSdk(calls);
  await mount(sdk, container, baseIr([{
    id: "table_node",
    type: "component",
    componentName: "table",
    attributes: {
      id: "inventory",
      columns: [{ key: "name", label: "Name", sortable: true }],
      rows: [{ id: "r1", name: "apple" }],
      sort_by: "name",
      sort_order: "asc",
    },
    events: { onSort: "sort_rows" },
  }]));
  const sortButton = container.querySelector<HTMLButtonElement>(".mcl-table-sort");
  assert.ok(sortButton);
  sortButton!.click();
  await flush();
  assert.equal(calls.length, 1);
  assert.equal(calls[0].methodName, "sort_rows");
  assert.equal(calls[0].inputParameters.sort_by, "name");
  assert.equal(calls[0].inputParameters.sort_order, "desc");
  sdk.destroy();
  container.remove();
});

test("tab_view: click and arrow keys emit change", async () => {
  const calls: ServiceBridgeRequest[] = [];
  const { sdk, container } = createSdk(calls);
  await mount(sdk, container, baseIr([{
    id: "tabs_node",
    type: "component",
    componentName: "tab_view",
    attributes: {
      id: "tabs",
      tabs: [{ key: "a", label: "A" }, { key: "b", label: "B" }],
      active: "a",
    },
    events: { onChange: "set_tab" },
  }]));
  const buttons = container.querySelectorAll<HTMLButtonElement>('[role="tab"]');
  buttons[1].click();
  await flush();
  assert.equal(calls.length, 1);
  assert.equal(calls[0].inputParameters.input_context, "b");
  const root = container.querySelector<HTMLElement>('[role="tablist"]')!;
  buttons[0].focus();
  root.dispatchEvent(new (window as any).KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true }));
  await flush();
  assert.equal(calls.length, 2);
  // The click above made "b" active; ArrowRight wraps back to "a".
  assert.equal(calls[1].inputParameters.input_context, "a");
  sdk.destroy();
  container.remove();
});

test("dialog: focus, Escape and backdrop close", async () => {
  const calls: ServiceBridgeRequest[] = [];
  const { sdk, container } = createSdk(calls);
  await mount(sdk, container, baseIr([{
    id: "dialog_node",
    type: "component",
    componentName: "dialog",
    attributes: { id: "confirm", open: true, title: "确认", description: "说明", close_text: "关闭" },
    events: { onClose: "close_dialog", onBackdrop: "backdrop_dialog" },
  }]));
  const dialog = container.querySelector<HTMLElement>('[role="dialog"]');
  assert.ok(dialog);
  assert.ok(dialog!.contains(document.activeElement));
  dialog!.dispatchEvent(new (window as any).KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
  await flush();
  assert.equal(calls.length, 1);
  assert.equal(calls[0].methodName, "close_dialog");

  const overlay = container.querySelector<HTMLElement>(".mcl-dialog-overlay")!;
  overlay.dispatchEvent(new (window as any).MouseEvent("click", { bubbles: true }));
  await flush();
  assert.equal(calls.length, 3);
  sdk.destroy();
  container.remove();
});

test("notice: dismiss button emits close", async () => {
  const calls: ServiceBridgeRequest[] = [];
  const { sdk, container } = createSdk(calls);
  await mount(sdk, container, baseIr([{
    id: "notice_node",
    type: "component",
    componentName: "notice",
    attributes: { id: "notice", kind: "success", text: "完成", dismissible: true },
    events: { onClose: "dismiss_notice" },
  }]));
  const close = container.querySelector<HTMLButtonElement>(".mcl-notice-close");
  assert.ok(close);
  close!.click();
  await flush();
  assert.equal(calls.length, 1);
  assert.equal(calls[0].methodName, "dismiss_notice");
  sdk.destroy();
  container.remove();
});

test("form_field: label/aria wiring and validation error", async () => {
  const calls: ServiceBridgeRequest[] = [];
  const { sdk, container } = createSdk(calls);
  await mount(sdk, container, baseIr([{
    id: "field_node",
    type: "component",
    componentName: "form_field",
    attributes: {
      id: "name_field",
      label: "名称",
      hint: "必填",
      required: true,
      for: "name_input",
      value: "",
      rules: [{ type: "required", message: "名称不能为空" }],
    },
    children: [{
      id: "input_node",
      type: "component",
      componentName: "input",
      attributes: { id: "name_input", placeholder: "请输入" },
    }],
  }]));
  const label = container.querySelector<HTMLLabelElement>(".mcl-form-label");
  assert.ok(label);
  assert.equal(label!.getAttribute("for"), "name_input");
  const input = container.querySelector<HTMLInputElement>("#name_input");
  assert.ok(input);
  assert.equal(input!.getAttribute("aria-invalid"), "true");
  assert.equal(input!.getAttribute("aria-required"), "true");
  assert.ok(input!.getAttribute("aria-describedby")?.includes(":error"));
  const error = container.querySelector<HTMLElement>(".mcl-form-error");
  assert.equal(error?.textContent, "名称不能为空");
  sdk.destroy();
  container.remove();
});
