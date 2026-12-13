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

async function mount(sdk: BrowserRenderSDK, container: HTMLElement, ir: any) {
  await sdk.loadSource({ mclSourceText: JSON.stringify(ir), initialStateData: {} });
  await sdk.mountToContainer(container);
}

function baseIr(children: any[]) {
  return { id: "root", type: "view", children };
}

test("menu: arrow keys move focus and Enter emits select", async () => {
  const calls: ServiceBridgeRequest[] = [];
  const { sdk, container } = createSdk(calls);
  await mount(sdk, container, baseIr([{
    id: "menu_node",
    type: "component",
    componentName: "menu",
    attributes: { id: "actions", open: true, items: [{ key: "a", label: "A" }, { key: "b", label: "B" }] },
    events: { onSelect: "pick_item" },
  }]));
  const root = container.querySelector<HTMLElement>('[role="menu"]')!;
  const items = Array.from(container.querySelectorAll<HTMLElement>('[role="menuitem"]'));
  items[0].focus();
  root.dispatchEvent(new (window as any).KeyboardEvent("keydown", { key: "ArrowDown", bubbles: true }));
  assert.equal(document.activeElement, items[1]);
  root.dispatchEvent(new (window as any).KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
  await flush();
  assert.equal(calls.length, 1);
  assert.equal(calls[0].inputParameters.input_context, "b");
  sdk.destroy();
  container.remove();
});

test("dialog: Tab trap wraps first/last focusable and Shift+Tab reverses", async () => {
  const calls: ServiceBridgeRequest[] = [];
  const { sdk, container } = createSdk(calls);
  await mount(sdk, container, baseIr([{
    id: "dialog_node",
    type: "component",
    componentName: "dialog",
    attributes: { id: "dialog", open: true, title: "确认" },
    children: [{
      id: "confirm_node",
      type: "component",
      componentName: "button",
      attributes: { id: "confirm_button", text: "确认" },
      events: { onClick: "confirm" },
    }],
  }]));
  const content = container.querySelector<HTMLElement>('[role="dialog"]')!;
  const focusables = Array.from(content.querySelectorAll<HTMLElement>("button"));
  assert.ok(focusables.length >= 2);
  const first = focusables[0];
  const last = focusables[focusables.length - 1];
  last.focus();
  content.dispatchEvent(new (window as any).KeyboardEvent("keydown", { key: "Tab", bubbles: true }));
  assert.equal(document.activeElement, first);
  first.focus();
  content.dispatchEvent(new (window as any).KeyboardEvent("keydown", { key: "Tab", shiftKey: true, bubbles: true }));
  assert.equal(document.activeElement, last);
  sdk.destroy();
  container.remove();
});

test("progress and pagination expose semantic ARIA", async () => {
  const calls: ServiceBridgeRequest[] = [];
  const { sdk, container } = createSdk(calls);
  await mount(sdk, container, baseIr([
    {
      id: "progress_node",
      type: "component",
      componentName: "progress",
      attributes: { id: "progress", value: 30, max: 100, label: "进度" },
    },
    {
      id: "pager_node",
      type: "component",
      componentName: "pagination",
      attributes: { id: "pager", page: 2, pages: 4 },
    },
  ]));
  const progress = container.querySelector<HTMLElement>('[role="progressbar"]')!;
  assert.equal(progress.getAttribute("aria-valuenow"), "30");
  assert.equal(progress.getAttribute("aria-valuemax"), "100");
  const current = container.querySelector<HTMLElement>('[aria-current="page"]')!;
  assert.equal(current.textContent, "2");
  const nav = container.querySelector<HTMLElement>('nav[role="navigation"]')!;
  assert.equal(nav.getAttribute("aria-label"), "分页");
  sdk.destroy();
  container.remove();
});
