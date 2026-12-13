import "./setup";
import { test } from "node:test";
import assert from "node:assert/strict";
import { BrowserRenderSDK } from "../src/index";
import { RecordingSurface } from "../src/render/adapter/surfaces";
import { KANBAN_IR, KANBAN_STYLE_TEXT, createKanbanBridge, createKanbanState } from "../bench/fixtures/kanban";

async function mountCanvas(width = 1024, height = 900) {
  const stateRef = { current: createKanbanState() };
  const calls: Array<Record<string, any>> = [];
  const bridge = createKanbanBridge(stateRef, calls);
  const surface = new RecordingSurface(width, height, 1);
  const sdk = new BrowserRenderSDK({
    contractVersion: "2.2.0",
    compatibilityProfileName: "strict",
    renderAdapterType: "canvas",
    rendererOptions: {
      canvas: { width, height, dpr: 1, surfaceFactory: () => surface },
    },
    runtimeSnapshotId: "snap-kanban",
    enableLocalExpressionEvaluation: true,
    enableFallbackSnapshot: true,
    serviceBridgeAdapter: bridge,
  });
  const container = document.createElement("div");
  Object.defineProperty(container, "clientWidth", { value: width, configurable: true });
  Object.defineProperty(container, "clientHeight", { value: height, configurable: true });
  document.body.appendChild(container);
  const diagnostics = await sdk.loadSource({
    mclSourceText: JSON.stringify(KANBAN_IR),
    initialStateData: stateRef.current,
    pageNamespace: "mcl-page-kanban",
    styleText: KANBAN_STYLE_TEXT,
  });
  await sdk.mountToContainer(container);
  return { sdk, container, surface, stateRef, calls, diagnostics };
}

function clickAt(container: HTMLElement, x: number, y: number): void {
  const canvas = container.querySelector("canvas")!;
  const MouseEventCtor = (window as any).MouseEvent;
  canvas.dispatchEvent(new MouseEventCtor("click", { clientX: x, clientY: y, bubbles: true, cancelable: true }));
}

function wheelAt(container: HTMLElement, x: number, y: number, deltaY: number): void {
  const canvas = container.querySelector("canvas")!;
  const WheelEventCtor = (window as any).WheelEvent;
  canvas.dispatchEvent(new WheelEventCtor("wheel", { clientX: x, clientY: y, deltaY, bubbles: true, cancelable: true }));
}

function boxCenter(box: { border: { x: number; y: number; width: number; height: number } }) {
  return { x: box.border.x + box.border.width / 2, y: box.border.y + box.border.height / 2 };
}

test("canvas adapter mounts and paints the kanban fixture", async () => {
  const { sdk, container, surface } = await mountCanvas();
  try {
    assert.ok(container.querySelector("canvas"), "canvas element must be mounted");
    const snapshot = sdk.getRendererDebugSnapshot();
    assert.ok(snapshot, "adapter must expose a debug snapshot");
    assert.ok((snapshot?.metrics?.layoutNodes ?? 0) > 20, "layout should contain the whole board");
    const texts = surface.texts.join(" | ");
    for (const expected of ["KANBAN", "待排期", "进行中", "接入 Canvas 布局子集", "查看详情 ›"]) {
      assert.ok(texts.includes(expected), `paint output missing ${expected}`);
    }
    assert.ok(surface.fillCount > 5, "boxes must be painted");
    const diagnostics = sdk.getRendererDiagnostics();
    assert.equal(diagnostics.filter((entry) => entry.code === "MCL-RENDER-005").length, 0);
    const a11y = sdk.getA11yTree();
    assert.ok(a11y.length > 0);
  } finally {
    sdk.destroy();
    container.remove();
  }
});

test("canvas adapter: clicking a task card dispatches exactly one action and opens the modal", async () => {
  const { sdk, container, surface, calls } = await mountCanvas();
  try {
    const snapshot = sdk.getRendererDebugSnapshot();
    const card = snapshot!.boxes.find((box) => box.role === "task_card" && box.border.width > 0);
    assert.ok(card, "task card box must exist");
    const before = calls.length;
    clickAt(container, ...(Object.values(boxCenter(card!)) as [number, number]));
    await new Promise((resolve) => setTimeout(resolve, 20));
    assert.equal(calls.length, before + 1, "a card click must dispatch exactly one action");
    assert.equal(calls[0].methodName, "open_task_detail");
    assert.ok(surface.texts.join(" | ").includes("接入 Canvas 布局子集"));
    assert.ok(surface.texts.join(" | ").includes("备注"));
    assert.ok(container.querySelector('input[data-mcl-canvas-input]'), "modal input overlay must be mounted");
  } finally {
    sdk.destroy();
    container.remove();
  }
});

test("canvas adapter: scrolling a column only repaints and clamps to content", async () => {
  const { sdk, container, surface } = await mountCanvas(1024, 900);
  try {
    const snapshot = sdk.getRendererDebugSnapshot();
    const scroller = snapshot!.boxes.find((box) => box.scrollableY && box.content.height > 0);
    assert.ok(scroller, "fixture must expose a vertically scrollable box");
    const center = boxCenter(scroller!);
    wheelAt(container, center.x, center.y, 80);
    const after = sdk.getRendererDebugSnapshot();
    const afterScroller = after!.boxes.find((box) => box.key === scroller!.key)!;
    assert.ok(afterScroller.scroll.top > 0, "wheel must move the scroll offset");
    assert.ok(afterScroller.scroll.top <= afterScroller.scroll.maxTop);
    assert.ok((after!.metrics?.paintOps ?? 0) > 0, "scroll must repaint");
    assert.equal(after!.metrics?.scrollFrames, 1);
  } finally {
    sdk.destroy();
    container.remove();
  }
});

test("canvas adapter: input overlay accepts typing and emits an input action", async () => {
  const { sdk, container, calls } = await mountCanvas();
  try {
    const snapshot = sdk.getRendererDebugSnapshot();
    const card = snapshot!.boxes.find((box) => box.role === "task_card" && box.border.width > 0);
    clickAt(container, ...(Object.values(boxCenter(card!)) as [number, number]));
    await new Promise((resolve) => setTimeout(resolve, 20));
    const input = container.querySelector('input[data-mcl-canvas-input]') as HTMLInputElement;
    assert.ok(input, "input overlay must exist");
    input.focus();
    input.value = "先做 Canvas";
    input.dispatchEvent(new (window as any).Event("input", { bubbles: true }));
    await new Promise((resolve) => setTimeout(resolve, 20));
    assert.ok(calls.some((call) => call.methodName === "update_note"), "typing must dispatch the bound action");
    assert.equal(calls[calls.length - 1].inputParameters.value, "先做 Canvas");
  } finally {
    sdk.destroy();
    container.remove();
  }
});

test("canvas adapter: unmount removes canvas, overlays and listeners", async () => {
  const { sdk, container } = await mountCanvas();
  sdk.destroy();
  assert.equal(container.querySelector("canvas"), null);
  assert.equal(container.querySelector('input[data-mcl-canvas-input]'), null);
  container.remove();
});
