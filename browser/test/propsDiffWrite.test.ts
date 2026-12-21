import "./setup";
import { test } from "node:test";
import assert from "node:assert/strict";
import { BrowserRenderSDK } from "../src/index";
import type { BrowserRenderSDKConfig, ServiceBridgeResponse } from "../src/types";

const buttonIr = {
  id: "root",
  type: "view",
  children: [
    {
      id: "save_btn",
      type: "component",
      componentName: "button",
      attributes: { id: "save_btn", class: "btn primary", disabled: "$busy" },
      textContent: "$label",
      events: { onClick: "save" },
    },
  ],
};

function createSdk(overrides: Partial<BrowserRenderSDKConfig> = {}) {
  return new BrowserRenderSDK({
    contractVersion: "2.0.0",
    compatibilityProfileName: "strict",
    renderAdapterType: "dom",
    runtimeSnapshotId: "compiled-1",
    enableLocalExpressionEvaluation: true,
    enableFallbackSnapshot: true,
    autoSkeleton: false,
    serviceBridgeAdapter: {
      call: async (): Promise<ServiceBridgeResponse> => ({
        isSuccess: true,
        returnData: {},
        fallbackActionList: [],
      }),
    },
    ...overrides,
  });
}

async function mount(ir: any, state: Record<string, any>) {
  const sdk = createSdk();
  await sdk.loadSource({ mclSourceText: JSON.stringify(ir), initialStateData: state });
  const container = document.createElement("div");
  document.body.appendChild(container);
  await sdk.mountToContainer(container);
  return { sdk, container };
}

function cleanup(sdk: BrowserRenderSDK, container: HTMLElement) {
  sdk.destroy();
  container.remove();
}

test("按钮状态变化只写差异属性，不重写整份属性", async () => {
  const { sdk, container } = await mount(buttonIr, { busy: false, label: "Save" });
  try {
    const el = container.querySelector("#save_btn") as HTMLElement;
    const records: MutationRecord[] = [];
    const observer = new (window as any).MutationObserver((batch: MutationRecord[]) => {
      records.push(...batch);
    });
    observer.observe(container, { attributes: true, subtree: true, childList: true, characterData: true });

    sdk.updateState({ busy: true, label: "Saving" });
    await new Promise<void>((resolve) => setTimeout(resolve, 20));
    observer.disconnect();

    const attributeRecords = records.filter((record) => record.type === "attributes");
    assert.equal(container.querySelector("#save_btn"), el, "按钮元素应原地复用");
    assert.equal(el.hasAttribute("disabled"), true, "disabled 应被写入");
    assert.equal(el.textContent, "Saving");
    // Only the attributes that actually changed may be touched: writing the
    // toggle plus the text update, and no wholesale remove/re-add of the class
    // or another stable attribute.
    assert.ok(
      attributeRecords.every((record) => record.attributeName === "disabled"),
      `一次状态变化只应写 disabled，实际 ${JSON.stringify(attributeRecords.map((r) => r.attributeName))}`,
    );
  } finally {
    cleanup(sdk, container);
  }
});

test("属性从 props 中消失时被移除", async () => {
  const ir = {
    id: "root",
    type: "view",
    children: [
      {
        id: "tag_node",
        type: "component",
        componentName: "text",
        attributes: { id: "tag", title: "$tip" },
        textContent: "$label",
      },
    ],
  };
  const { sdk, container } = await mount(ir, { tip: "hello", label: "x" });
  try {
    const el = container.querySelector("#tag") as HTMLElement;
    assert.equal(el.getAttribute("title"), "hello");
    sdk.updateState({ tip: undefined, label: "x" });
    assert.equal(el.hasAttribute("title"), false, "消失的属性应被移除");
    assert.equal(el.getAttribute("id"), "tag", "稳定属性应保留");
  } finally {
    cleanup(sdk, container);
  }
});
