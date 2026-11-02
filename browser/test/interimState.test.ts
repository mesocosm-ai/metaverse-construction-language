import "./setup";
import { test } from "node:test";
import assert from "node:assert/strict";
import { BrowserRenderSDK } from "../src/index";
import type { InterimStateEvent, ServiceBridgeResponse } from "../src/types";

const ir = {
  id: "root", type: "view",
  children: [
    { id: "run", type: "component", componentName: "button",
      attributes: { id: "run_button", text: "Run" }, events: { onClick: "load" } },
    { id: "loading", type: "component", componentName: "text",
      attributes: { id: "loading_text" }, textContent: "$loading" },
    { id: "result", type: "component", componentName: "text",
      attributes: { id: "result_text" }, textContent: "$result" },
  ],
};

test("interim state renders before the backend method completes", async () => {
  let emit!: (event: InterimStateEvent) => void;
  let finish!: (response: ServiceBridgeResponse) => void;
  const pending = new Promise<ServiceBridgeResponse>((resolve) => { finish = resolve; });
  const sdk = new BrowserRenderSDK({
    contractVersion: "2.0.0", compatibilityProfileName: "strict",
    renderAdapterType: "dom", runtimeSnapshotId: "compiled-1",
    enableLocalExpressionEvaluation: true, enableFallbackSnapshot: true,
    serviceBridgeAdapter: { call: async (_, onState) => {
      emit = onState!;
      return pending;
    } },
  });
  const container = document.createElement("div");
  document.body.appendChild(container);
  await sdk.loadSource({ mclSourceText: JSON.stringify(ir),
    initialStateData: { loading: false, result: "", form: { name: "Ada", age: 10 } } });
  await sdk.mountToContainer(container);
  const buttonKey = container.querySelector("#run_button")!.getAttribute("data-mcl-instance-key")!;
  const action = sdk.triggerAction({ componentId: buttonKey, eventName: "load" });
  emit({ requestId: "server-1", eventSequence: 1, snapshotId: "compiled-1",
    rootKey: "loading", value: true, deleted: false });
  assert.equal(container.querySelector("#loading_text")?.textContent, "true");
  assert.equal((container.querySelector("#run_button") as HTMLButtonElement).disabled, true);
  emit({ requestId: "server-1", eventSequence: 1, snapshotId: "compiled-1",
    rootKey: "loading", value: false, deleted: false });
  assert.equal(container.querySelector("#loading_text")?.textContent, "true");
  emit({ requestId: "server-1", eventSequence: 2, snapshotId: "old-snapshot",
    rootKey: "loading", value: false, deleted: false });
  assert.equal(container.querySelector("#loading_text")?.textContent, "true");
  emit({ requestId: "server-1", eventSequence: 3, snapshotId: "compiled-1",
    rootKey: "form", value: { name: "Ada" }, deleted: false });
  assert.deepEqual(sdk.getSnapshot().pageStore.pageState.form, { name: "Ada" });
  finish({ isSuccess: true, returnData: { loading: false, result: "done" },
    fallbackActionList: [], streamed: true });
  await action;
  assert.equal(container.querySelector("#loading_text")?.textContent, "false");
  assert.equal(container.querySelector("#result_text")?.textContent, "done");
  assert.equal((container.querySelector("#run_button") as HTMLButtonElement).disabled, false);
  sdk.destroy();
  container.remove();
});

test("failed streamed actions restore temporary roots", async () => {
  const sdk = new BrowserRenderSDK({
    contractVersion: "2.0.0", compatibilityProfileName: "strict",
    renderAdapterType: "dom", runtimeSnapshotId: "compiled-1",
    enableLocalExpressionEvaluation: true, enableFallbackSnapshot: true,
    serviceBridgeAdapter: { call: async (_, onState) => {
      onState?.({ requestId: "server-2", eventSequence: 1, snapshotId: "compiled-1",
        rootKey: "loading", value: true, deleted: false });
      return { isSuccess: false, returnData: {}, fallbackActionList: [],
        structuredError: { code: "FAILED", message: "Failed" }, streamed: true };
    } },
  });
  const container = document.createElement("div");
  document.body.appendChild(container);
  await sdk.loadSource({ mclSourceText: JSON.stringify(ir),
    initialStateData: { loading: false, result: "" } });
  await sdk.mountToContainer(container);
  await sdk.triggerAction({ componentId: "run_button", eventName: "load" });
  assert.equal(sdk.getSnapshot().pageStore.pageState.loading, false);
  sdk.destroy();
  container.remove();
});

test("setRuntimeSnapshotId updates interim event filtering without rebuilding", async () => {
  let emit!: (event: InterimStateEvent) => void;
  let finish!: (response: ServiceBridgeResponse) => void;
  const pending = new Promise<ServiceBridgeResponse>((resolve) => {
    finish = resolve;
  });
  const sdk = new BrowserRenderSDK({
    contractVersion: "2.0.0", compatibilityProfileName: "strict",
    renderAdapterType: "dom", runtimeSnapshotId: "compiled-1",
    enableLocalExpressionEvaluation: true, enableFallbackSnapshot: true,
    serviceBridgeAdapter: { call: async (_, onState) => {
      emit = onState!;
      return pending;
    } },
  });
  const container = document.createElement("div");
  document.body.appendChild(container);
  await sdk.loadSource({ mclSourceText: JSON.stringify(ir),
    initialStateData: { loading: false, result: "", form: { name: "Ada", age: 10 } } });
  await sdk.mountToContainer(container);

  sdk.setRuntimeSnapshotId("compiled-2");
  const action = sdk.triggerAction({ componentId: "run_button", eventName: "load" });

  emit({ requestId: "server-3", eventSequence: 1, snapshotId: "compiled-1",
    rootKey: "loading", value: true, deleted: false });
  assert.equal(container.querySelector("#loading_text")?.textContent, "false");

  emit({ requestId: "server-3", eventSequence: 2, snapshotId: "compiled-2",
    rootKey: "loading", value: true, deleted: false });
  assert.equal(container.querySelector("#loading_text")?.textContent, "true");

  finish({ isSuccess: true, returnData: { loading: false, result: "done" },
    fallbackActionList: [], streamed: true });
  await action;
  assert.equal(container.querySelector("#loading_text")?.textContent, "false");
  sdk.destroy();
  container.remove();
});

