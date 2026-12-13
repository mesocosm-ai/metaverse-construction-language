import "./setup";
import { test } from "node:test";
import assert from "node:assert/strict";
import { BrowserRenderSDK } from "../src/index";
import { RecordingSurface } from "../src/render/adapter/surfaces";

const IR = {
  id: "root",
  type: "view",
  children: [
    {
      id: "app",
      type: "component",
      componentName: "app",
      children: [
        {
          id: "select",
          type: "component",
          componentName: "select",
          attributes: {
            id: "picker",
            class: "field",
            options: ["选项 A", "选项 B"],
            value: "选项 A",
          },
          children: [],
        },
        {
          id: "outside",
          type: "component",
          componentName: "text",
          attributes: { class: "outside" },
          textContent: "画布文本",
          children: [],
        },
        {
          id: "button",
          type: "component",
          componentName: "button",
          attributes: { class: "btn" },
          textContent: "画布按钮",
          events: { onClick: "noop" },
          children: [],
        },
      ],
    },
  ],
};

const STYLE = `
.mcl-page-fallback [data-mcl-component="app"] { display: flex; flex-direction: column; gap: 8px; padding: 10px; }
.mcl-page-fallback .field { width: 220px; height: 32px; }
.mcl-page-fallback .outside { font-size: 14px; }
.mcl-page-fallback .btn { width: 120px; height: 36px; background-color: #333333; }
`;

function mount() {
  const surface = new RecordingSurface(800, 600, 1);
  const calls: any[] = [];
  const sdk = new BrowserRenderSDK({
    contractVersion: "2.2.0",
    compatibilityProfileName: "strict",
    renderAdapterType: "canvas",
    rendererOptions: { canvas: { width: 800, height: 600, surfaceFactory: () => surface } },
    runtimeSnapshotId: "snap-fallback",
    enableLocalExpressionEvaluation: true,
    enableFallbackSnapshot: true,
    serviceBridgeAdapter: {
      call: async (request) => {
        calls.push(request);
        return { isSuccess: true, returnData: {}, fallbackActionList: [] };
      },
    },
  });
  const container = document.createElement("div");
  Object.defineProperty(container, "clientWidth", { value: 800 });
  Object.defineProperty(container, "clientHeight", { value: 600 });
  document.body.appendChild(container);
  return { sdk, container, surface, calls };
}

test("canvas fallback: unsupported components mount a DOM subtree at their layout box", async () => {
  const { sdk, container, surface } = mount();
  try {
    await sdk.loadSource({
      mclSourceText: JSON.stringify(IR),
      initialStateData: {},
      pageNamespace: "mcl-page-fallback",
      styleText: STYLE,
    });
    await sdk.mountToContainer(container);
    const fallback = container.querySelector("[data-mcl-canvas-fallback]") as HTMLElement;
    assert.ok(fallback, "select must be mounted through the DOM fallback layer");
    assert.ok(fallback.querySelector("select"), "the fallback must contain the real select element");
    assert.equal(fallback.style.width, "220px");
    assert.equal(fallback.style.height, "32px");
    const diagnostics = sdk.getRendererDiagnostics();
    assert.ok(diagnostics.some((entry) => entry.code === "MCL-RENDER-002" && String(entry.nodeKey ?? "").includes(":select")));
    // Canvas paints the rest of the page but not the fallback subtree.
    assert.ok(surface.texts.includes("画布文本"));
    assert.ok(surface.texts.includes("画布按钮"));
    assert.ok(!surface.texts.includes("选项 A"), "fallback text must not be painted by the canvas");
    // Hit testing reports the fallback area as blocked for the canvas layer.
    const snapshot = sdk.getRendererDebugSnapshot()!;
    const selectBox = snapshot.boxes.find((box) => box.role === "select")!;
    assert.equal(
      sdk.hitTest(selectBox.border.x + 5, selectBox.border.y + 5),
      null,
      "points over a fallback belong to the DOM layer",
    );
  } finally {
    sdk.destroy();
    container.remove();
  }
});

test("canvas fallback: fallback nodes survive a state update and unmount cleanly", async () => {
  const { sdk, container } = mount();
  await sdk.loadSource({
    mclSourceText: JSON.stringify(IR),
    initialStateData: {},
    pageNamespace: "mcl-page-fallback",
    styleText: STYLE,
  });
  await sdk.mountToContainer(container);
  sdk.updateState({ ...sdk.getSnapshot().viewState, refresh: 1 });
  await new Promise((resolve) => setTimeout(resolve, 10));
  assert.equal(container.querySelectorAll("[data-mcl-canvas-fallback]").length, 1);
  sdk.destroy();
  assert.equal(container.querySelector("[data-mcl-canvas-fallback]"), null);
  container.remove();
});
