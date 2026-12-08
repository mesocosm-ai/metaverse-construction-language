import "./setup";
import { test } from "node:test";
import assert from "node:assert/strict";
import { BrowserRenderSDK } from "../src/index";
import type { ServiceBridgeResponse } from "../src/types";

const cardTree = {
  id: "root",
  type: "view",
  children: [
    {
      id: "card",
      type: "container",
      attributes: { id: "card" },
      events: { onClick: "open_card" },
      children: [
        {
          id: "card_text",
          type: "component",
          componentName: "text",
          textContent: "card",
        },
        {
          id: "inner_button",
          type: "component",
          componentName: "button",
          attributes: { id: "inner_button", text: "inner" },
          events: { onClick: "inner_action" },
        },
      ],
    },
  ],
};

const bubbleCardTree = {
  id: "root",
  type: "view",
  children: [
    {
      id: "card",
      type: "container",
      attributes: { id: "card" },
      events: { onClick: { handler: "open_card", bubble: true } },
      children: [
        {
          id: "inner_button",
          type: "component",
          componentName: "button",
          attributes: { id: "inner_button", text: "inner" },
          events: { onClick: "inner_action" },
        },
      ],
    },
  ],
};

async function mount(
  tree: any,
  call: (request: any, onState?: any) => Promise<ServiceBridgeResponse>,
  contractVersion = "2.1.0",
) {
  const sdk = new BrowserRenderSDK({
    contractVersion,
    compatibilityProfileName: "strict",
    renderAdapterType: "dom",
    runtimeSnapshotId: "compiled-1",
    enableLocalExpressionEvaluation: true,
    enableFallbackSnapshot: true,
    initialDataVersion: 1,
    serviceBridgeAdapter: { call },
  });
  const container = document.createElement("div");
  document.body.appendChild(container);
  await sdk.loadSource({
    mclSourceText: JSON.stringify(tree),
    initialStateData: { items: [], removed: "present" },
  });
  await sdk.mountToContainer(container);
  return { sdk, container };
}

const flush = () => new Promise((resolve) => setTimeout(resolve, 0));

test("nearest dispatch: clicking the inner button does not also open the card", async () => {
  const calls: string[] = [];
  const { sdk, container } = await mount(cardTree, async (request) => {
    calls.push(request.methodName);
    return { isSuccess: true, returnData: {}, fallbackActionList: [] };
  });
  const button = container.querySelector("#inner_button") as HTMLElement | null;
  assert.ok(button);
  button!.dispatchEvent(new Event("click", { bubbles: true, cancelable: true }));
  await flush();
  assert.deepEqual(calls, ["inner_action"]);
  sdk.destroy();
  container.remove();
});

test("bubble contract (2.0) keeps the legacy double dispatch", async () => {
  const calls: string[] = [];
  const { sdk, container } = await mount(
    cardTree,
    async (request) => {
      calls.push(request.methodName);
      return { isSuccess: true, returnData: {}, fallbackActionList: [] };
    },
    "2.0.0",
  );
  const button = container.querySelector("#inner_button") as HTMLElement | null;
  button!.dispatchEvent(new Event("click", { bubbles: true, cancelable: true }));
  await flush();
  assert.deepEqual(calls, ["inner_action", "open_card"]);
  sdk.destroy();
  container.remove();
});

test("explicit bubble: true lets the ancestor handler run as well", async () => {
  const calls: string[] = [];
  const { sdk, container } = await mount(bubbleCardTree, async (request) => {
    calls.push(request.methodName);
    return { isSuccess: true, returnData: {}, fallbackActionList: [] };
  });
  const button = container.querySelector("#inner_button") as HTMLElement | null;
  button!.dispatchEvent(new Event("click", { bubbles: true, cancelable: true }));
  await flush();
  assert.deepEqual(calls, ["inner_action", "open_card"]);
  sdk.destroy();
  container.remove();
});

test("a late response for another route is dropped", async () => {
  let release: ((value: ServiceBridgeResponse) => void) | null = null;
  const pending = new Promise<ServiceBridgeResponse>((resolve) => {
    release = resolve;
  });
  const { sdk, container } = await mount(cardTree, async () => pending);
  sdk.setRoute("/sub_pages/other");
  const button = container.querySelector("#inner_button") as HTMLElement | null;
  button!.dispatchEvent(new Event("click", { bubbles: true, cancelable: true }));
  await flush();
  release!({
    isSuccess: true,
    returnData: { items: ["stale"], removed: undefined },
    statePatch: { items: ["stale"] },
    stateRemovedKeys: ["removed"],
    route: "/",
    fallbackActionList: [],
  } as ServiceBridgeResponse);
  await flush();
  const state = (sdk.getSnapshot() as any).pageStore.pageState;
  assert.deepEqual(state.items, []);
  assert.equal(state.removed, "present");
  const diagnostics = sdk.getDiagnosticsList();
  assert.ok(diagnostics.some((item) => item.code === "STALE_ROUTE_RESPONSE"));
  sdk.destroy();
  container.remove();
});

test("runtime 2.1 applies diff patches and state removals", async () => {
  const { sdk, container } = await mount(cardTree, async () => ({
    isSuccess: true,
    returnData: { items: ["fresh"] },
    statePatch: { items: ["fresh"] },
    stateRemovedKeys: ["removed"],
    route: "/",
    stateVersion: 2,
    fallbackActionList: [],
  }));
  await sdk.triggerAction({ componentId: "inner_button", eventName: "inner_action" });
  const state = (sdk.getSnapshot() as any).pageStore.pageState;
  assert.deepEqual(state.items, ["fresh"]);
  assert.equal("removed" in state, false);
  sdk.destroy();
  container.remove();
});
