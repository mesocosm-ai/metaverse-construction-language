import "./setup";
import { test } from "node:test";
import assert from "node:assert/strict";
import { BrowserRenderSDK } from "../src/index";
import { ServiceBridgeRequest } from "../src/types";

const flush = () => new Promise((resolve) => setTimeout(resolve, 0));

function universalButtonIr(attributes: Record<string, any> = {}) {
  return {
    id: "root",
    type: "view",
    children: [
      {
        id: "semantic-action-node",
        type: "component",
        componentName: "semantic_action",
        render_role: "button",
        isBuiltIn: false,
        attributes: {
          id: "semantic_action_id",
          text: "运行",
          ...attributes,
        },
        events: { onClick: "handle_click" },
      },
    ],
  };
}

test("万能组件按钮角色: 渲染原生 button 并保留原组件身份", async () => {
  const calls: ServiceBridgeRequest[] = [];
  const sdk = new BrowserRenderSDK({
    contractVersion: "2.0.0",
    compatibilityProfileName: "strict",
    renderAdapterType: "dom",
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

  await sdk.loadSource({ mclSourceText: JSON.stringify(universalButtonIr()) });
  await sdk.mountToContainer(container);

  const button = container.querySelector("#semantic_action_id") as HTMLButtonElement | null;
  assert.ok(button);
  assert.equal(button.tagName, "BUTTON");
  assert.equal(button.type, "button");
  assert.equal(button.getAttribute("data-mcl-component"), "semantic_action");
  assert.match(button.className, /mcl-builtin-button/);
  assert.equal(sdk.getViewComponent("semantic_action_id")?.component_name, "semantic_action");

  button.click();
  await flush();
  assert.equal(calls.length, 1);
  sdk.destroy();
  container.remove();
});

test("万能组件按钮角色: 用户样式标记保留并关闭默认样式入口", async () => {
  const sdk = new BrowserRenderSDK({
    contractVersion: "2.0.0",
    compatibilityProfileName: "strict",
    renderAdapterType: "dom",
    enableLocalExpressionEvaluation: true,
    enableFallbackSnapshot: true,
  });
  const container = document.createElement("div");
  document.body.appendChild(container);

  await sdk.loadSource({
    mclSourceText: JSON.stringify(
      universalButtonIr({ "data-mcl-user-styled": "true" })
    ),
  });
  await sdk.mountToContainer(container);

  const button = container.querySelector("#semantic_action_id") as HTMLButtonElement | null;
  assert.ok(button);
  assert.equal(button.getAttribute("data-mcl-user-styled"), "true");
  assert.match(button.className, /mcl-builtin-button/);

  const injectedTheme = Array.from(container.ownerDocument.querySelectorAll("style"))
    .map((style) => style.textContent || "")
    .join("\n");
  assert.match(
    injectedTheme,
    /\.mcl-builtin-button:not\(\[data-mcl-user-styled\]\)/
  );
  sdk.destroy();
  container.remove();
});

test("万能组件按钮角色: 执行期间禁用、防重复点击并在完成后恢复", async () => {
  let callCount = 0;
  let releaseCall!: (value: any) => void;
  const pendingResult = new Promise<any>((resolve) => {
    releaseCall = resolve;
  });
  const sdk = new BrowserRenderSDK({
    contractVersion: "2.0.0",
    compatibilityProfileName: "strict",
    renderAdapterType: "dom",
    enableLocalExpressionEvaluation: true,
    enableFallbackSnapshot: true,
    serviceBridgeAdapter: {
      async call() {
        callCount += 1;
        return pendingResult;
      },
    },
  });
  const container = document.createElement("div");
  document.body.appendChild(container);

  await sdk.loadSource({ mclSourceText: JSON.stringify(universalButtonIr()) });
  await sdk.mountToContainer(container);

  const firstButton = container.querySelector("#semantic_action_id") as HTMLButtonElement;
  firstButton.click();
  await flush();

  const executingButton = container.querySelector("#semantic_action_id") as HTMLButtonElement;
  assert.equal(callCount, 1);
  assert.equal(executingButton.disabled, true);
  assert.equal(executingButton.getAttribute("aria-busy"), "true");

  const instanceKey = sdk.getViewComponent("semantic_action_id")?.instance_key;
  assert.ok(instanceKey);
  const blocked = await sdk.triggerAction({
    componentId: instanceKey,
    eventName: "handle_click",
  });
  assert.equal(blocked._error?.code, "MCL-BUTTON-LOCKED");
  assert.equal(callCount, 1);

  releaseCall({ isSuccess: true, returnData: {}, fallbackActionList: [] });
  await flush();
  await flush();

  const restoredButton = container.querySelector("#semantic_action_id") as HTMLButtonElement;
  assert.equal(restoredButton.disabled, false);
  assert.equal(restoredButton.getAttribute("aria-busy"), "false");
  sdk.destroy();
  container.remove();
});

test("万能组件按钮角色: 动作失败后也恢复可点击状态", async () => {
  const sdk = new BrowserRenderSDK({
    contractVersion: "2.0.0",
    compatibilityProfileName: "strict",
    renderAdapterType: "dom",
    enableLocalExpressionEvaluation: true,
    enableFallbackSnapshot: true,
    serviceBridgeAdapter: {
      async call() {
        return {
          isSuccess: false,
          structuredError: { code: "ACTION_FAILED", message: "执行失败" },
          fallbackActionList: [],
        };
      },
    },
  });
  const container = document.createElement("div");
  document.body.appendChild(container);

  await sdk.loadSource({ mclSourceText: JSON.stringify(universalButtonIr()) });
  await sdk.mountToContainer(container);
  const instanceKey = sdk.getViewComponent("semantic_action_id")?.instance_key;
  assert.ok(instanceKey);

  const result = await sdk.triggerAction({
    componentId: instanceKey,
    eventName: "handle_click",
  });

  assert.equal(result._error?.code, "ACTION_FAILED");
  const restoredButton = container.querySelector("#semantic_action_id") as HTMLButtonElement;
  assert.ok(restoredButton);
  assert.equal(restoredButton.disabled, false);
  assert.equal(restoredButton.getAttribute("aria-busy"), "false");
  sdk.destroy();
  container.remove();
});

test("无按钮角色的万能组件继续渲染为 div", async () => {
  const sdk = new BrowserRenderSDK({
    contractVersion: "2.0.0",
    compatibilityProfileName: "strict",
    renderAdapterType: "dom",
    enableLocalExpressionEvaluation: true,
    enableFallbackSnapshot: true,
  });
  const container = document.createElement("div");
  document.body.appendChild(container);
  const ir = universalButtonIr();
  delete (ir.children[0] as any).render_role;
  delete (ir.children[0] as any).events;

  await sdk.loadSource({ mclSourceText: JSON.stringify(ir) });
  await sdk.mountToContainer(container);

  const element = container.querySelector("#semantic_action_id") as HTMLElement | null;
  assert.ok(element);
  assert.equal(element.tagName, "DIV");
  assert.equal(element.getAttribute("data-mcl-component"), "semantic_action");
  sdk.destroy();
  container.remove();
});

test("旧 action 响应不会覆盖最新的乐观选择状态", async () => {
  const pending: Array<(value: any) => void> = [];
  const sdk = new BrowserRenderSDK({
    contractVersion: "2.0.0",
    compatibilityProfileName: "strict",
    renderAdapterType: "dom",
    enableLocalExpressionEvaluation: true,
    enableFallbackSnapshot: true,
    serviceBridgeAdapter: {
      async call() {
        return new Promise((resolve) => pending.push(resolve));
      },
    },
  });

  await sdk.loadSource({
    mclSourceText: JSON.stringify({ id: "root", type: "view", children: [] }),
    initialStateData: {
      selected_monitor_id: "old",
      detail_loading: false,
      detail_error: "",
    },
  });

  const first = sdk.triggerAction({
    componentId: "target-old",
    eventName: "select_monitor",
    parameters: {
      __mclOptimisticState: {
        selected_monitor_id: "target-a",
        detail_loading: true,
        detail_error: "",
      },
    },
  });
  const second = sdk.triggerAction({
    componentId: "target-new",
    eventName: "select_monitor",
    parameters: {
      __mclOptimisticState: {
        selected_monitor_id: "target-b",
        detail_loading: true,
        detail_error: "",
      },
    },
  });

  assert.equal(pending.length, 2);
  pending[1]({
    isSuccess: true,
    returnData: {
      selected_monitor_id: "target-b",
      detail_loading: false,
      detail_error: "",
      detail_loaded: true,
    },
    fallbackActionList: [],
  });
  await second;

  pending[0]({
    isSuccess: true,
    returnData: {
      selected_monitor_id: "target-a",
      detail_loading: false,
      detail_error: "",
      detail_loaded: true,
    },
    fallbackActionList: [],
  });
  await first;

  assert.equal(sdk.getSnapshot().viewState.selected_monitor_id, "target-b");
  assert.equal(sdk.getSnapshot().viewState.detail_loading, false);
  sdk.destroy();
});

test("带乐观状态的 action 失败后会回滚并结束详情 Loading", async () => {
  const sdk = new BrowserRenderSDK({
    contractVersion: "2.0.0",
    compatibilityProfileName: "strict",
    renderAdapterType: "dom",
    enableLocalExpressionEvaluation: true,
    enableFallbackSnapshot: true,
    serviceBridgeAdapter: {
      async call() {
        return {
          isSuccess: false,
          structuredError: {
            code: "ACTION_FAILED",
            message: "Monitor target does not exist",
          },
          fallbackActionList: [],
        };
      },
    },
  });

  await sdk.loadSource({
    mclSourceText: JSON.stringify({ id: "root", type: "view", children: [] }),
    initialStateData: {
      selected_monitor_id: "old",
      detail_loading: false,
      detail_error: "",
    },
  });

  const result = await sdk.triggerAction({
    componentId: "target-new",
    eventName: "select_monitor",
    parameters: {
      __mclOptimisticState: {
        selected_monitor_id: "missing-target",
        detail_loading: true,
        detail_error: "",
      },
    },
  });

  assert.equal(result._error?.message, "Monitor target does not exist");
  assert.equal(sdk.getSnapshot().viewState.selected_monitor_id, "old");
  assert.equal(sdk.getSnapshot().viewState.detail_loading, false);
  assert.equal(sdk.getSnapshot().viewState.detail_error, "Monitor target does not exist");
  sdk.destroy();
});
