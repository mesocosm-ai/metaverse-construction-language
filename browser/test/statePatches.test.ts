import "./setup";
import { test } from "node:test";
import assert from "node:assert/strict";
import { BrowserRenderSDK } from "../src/index";
import type { ServiceBridgeResponse } from "../src/types";

const ir = {
  id: "root",
  type: "view",
  children: [
    {
      id: "run",
      type: "component",
      componentName: "button",
      attributes: { id: "run_button", text: "Run" },
      events: { onClick: "load" },
    },
    {
      id: "items",
      type: "component",
      componentName: "text",
      attributes: { id: "items_text" },
      textContent: "$items",
    },
  ],
};

function pageState(sdk: BrowserRenderSDK): Record<string, any> {
  return (sdk.getSnapshot() as any).pageStore.pageState;
}

async function createSdk(
  call: (request: any, onState?: any) => Promise<ServiceBridgeResponse>,
) {
  const sdk = new BrowserRenderSDK({
    contractVersion: "2.0.0",
    compatibilityProfileName: "strict",
    renderAdapterType: "dom",
    runtimeSnapshotId: "compiled-1",
    enableLocalExpressionEvaluation: true,
    enableFallbackSnapshot: true,
    viewIdentityKeys: ["view_mode"],
    initialDataVersion: 1,
    serviceBridgeAdapter: { call },
  });
  const container = document.createElement("div");
  document.body.appendChild(container);
  await sdk.loadSource({
    mclSourceText: JSON.stringify(ir),
    initialStateData: {
      view_mode: "list",
      items: [],
      detail: {},
      legacy: "old",
    },
    serverDataKeys: ["items"],
    initialDataVersion: 1,
  });
  await sdk.mountToContainer(container);
  return { sdk, container };
}

test("applyServerData only merges server data keys", async () => {
  const { sdk, container } = await createSdk(async () => ({
    isSuccess: true,
    returnData: {},
    fallbackActionList: [],
  }));
  sdk.updateState({ view_mode: "detail" });
  sdk.applyServerData({ view_mode: "list", items: [2], count: 2 }, 2);
  assert.equal(pageState(sdk).view_mode, "detail");
  assert.deepEqual(pageState(sdk).items, [2]);
  // version guard: an older data payload cannot overwrite newer data
  sdk.applyServerData({ items: [1] }, 1);
  assert.deepEqual(pageState(sdk).items, [2]);
  sdk.destroy();
  container.remove();
});

test("statePatch updates only changed roots and preserves view_mode", async () => {
  const { sdk, container } = await createSdk(async () => ({
    isSuccess: true,
    returnData: { view_mode: "detail", items: [1], detail: { id: "a" } },
    statePatch: { items: [1] },
    dataVersion: 2,
    fallbackActionList: [],
  }));
  await sdk.triggerAction({ componentId: "run_button", eventName: "load" });
  assert.equal(pageState(sdk).view_mode, "list");
  assert.deepEqual(pageState(sdk).items, [1]);
  sdk.destroy();
  container.remove();
});

test("streamed responses no longer replace the whole page state", async () => {
  const { sdk, container } = await createSdk(async () => ({
    isSuccess: true,
    streamed: true,
    returnData: { view_mode: "detail", items: [1] },
    statePatch: { items: [1] },
    dataVersion: 2,
    fallbackActionList: [],
  }));
  sdk.updateState({ view_mode: "detail" });
  await sdk.triggerAction({ componentId: "run_button", eventName: "load" });
  assert.equal(pageState(sdk).view_mode, "detail");
  assert.deepEqual(pageState(sdk).items, [1]);
  sdk.destroy();
  container.remove();
});

test("stateRemovedKeys deletes only named roots", async () => {
  const { sdk, container } = await createSdk(async () => ({
    isSuccess: true,
    returnData: { view_mode: "list", items: [1], legacy: null },
    statePatch: { items: [1] },
    stateRemovedKeys: ["legacy"],
    dataVersion: 2,
    fallbackActionList: [],
  }));
  await sdk.triggerAction({ componentId: "run_button", eventName: "load" });
  assert.equal(pageState(sdk).view_mode, "list");
  assert.deepEqual(pageState(sdk).items, [1]);
  assert.equal(Object.prototype.hasOwnProperty.call(pageState(sdk), "legacy"), false);
  sdk.destroy();
  container.remove();
});

test("a stale response after surface hide can refresh data but not page state", async () => {
  let finish!: (response: ServiceBridgeResponse) => void;
  const pending = new Promise<ServiceBridgeResponse>((resolve) => {
    finish = resolve;
  });
  const { sdk, container } = await createSdk(async () => pending);
  const action = sdk.triggerAction({ componentId: "run_button", eventName: "load" });
  sdk.setSurfaceActive(false);
  finish({
    isSuccess: true,
    returnData: { view_mode: "detail", items: [9] },
    statePatch: { view_mode: "detail", items: [9] },
    dataVersion: 2,
    fallbackActionList: [],
  });
  await action;
  assert.equal(pageState(sdk).view_mode, "list");
  assert.deepEqual(pageState(sdk).items, [9]);
  sdk.setSurfaceActive(true);
  assert.equal(pageState(sdk).view_mode, "list");
  sdk.destroy();
  container.remove();
});

test("a local view switch invalidates an older in-flight response", async () => {
  let finish!: (response: ServiceBridgeResponse) => void;
  const pending = new Promise<ServiceBridgeResponse>((resolve) => {
    finish = resolve;
  });
  const { sdk, container } = await createSdk(async () => pending);
  const action = sdk.triggerAction({ componentId: "run_button", eventName: "load" });
  sdk.updateState({ view_mode: "report" });
  finish({
    isSuccess: true,
    returnData: { view_mode: "detail", items: [9] },
    statePatch: { view_mode: "detail", items: [9] },
    dataVersion: 2,
    fallbackActionList: [],
  });
  await action;
  assert.equal(pageState(sdk).view_mode, "report");
  assert.deepEqual(pageState(sdk).items, [9]);
  sdk.destroy();
  container.remove();
});
