import "./setup";
import { test } from "node:test";
import assert from "node:assert/strict";
import { BrowserRenderSDK } from "../src/index";
import { RecordingSurface } from "../src/render/adapter/surfaces";
import { KANBAN_IR, KANBAN_STYLE_TEXT, createKanbanBridge, createKanbanState } from "../bench/fixtures/kanban";

type Kind = "dom" | "canvas";

async function mount(kind: Kind) {
  const stateRef = { current: createKanbanState() };
  const calls: Array<Record<string, any>> = [];
  const surface = kind === "canvas" ? new RecordingSurface(1024, 900, 1) : null;
  const config: any = {
    contractVersion: "2.2.0",
    compatibilityProfileName: "strict",
    renderAdapterType: kind,
    runtimeSnapshotId: "snap-parity",
    enableLocalExpressionEvaluation: true,
    enableFallbackSnapshot: true,
    serviceBridgeAdapter: createKanbanBridge(stateRef, calls),
  };
  if (surface) {
    config.rendererOptions = { canvas: { width: 1024, height: 900, surfaceFactory: () => surface } };
  }
  const sdk = new BrowserRenderSDK(config);
  const container = document.createElement("div");
  Object.defineProperty(container, "clientWidth", { value: 1024, configurable: true });
  Object.defineProperty(container, "clientHeight", { value: 900, configurable: true });
  document.body.appendChild(container);
  await sdk.loadSource({
    mclSourceText: JSON.stringify(KANBAN_IR),
    initialStateData: stateRef.current,
    pageNamespace: "mcl-page-kanban",
    styleText: KANBAN_STYLE_TEXT,
  });
  await sdk.mountToContainer(container);
  return { sdk, container, stateRef, calls, surface };
}

function clickCard(kind: Kind, ctx: Awaited<ReturnType<typeof mount>>): void {
  if (kind === "dom") {
    const card = ctx.container.querySelector('[data-mcl-component="task_card"]') as HTMLElement;
    assert.ok(card, "DOM task card must exist");
    card.dispatchEvent(new (window as any).MouseEvent("click", { bubbles: true, cancelable: true }));
    return;
  }
  const box = ctx.sdk.getRendererDebugSnapshot()!.boxes.find((entry) => entry.role === "task_card")!;
  const canvas = ctx.container.querySelector("canvas")!;
  canvas.dispatchEvent(new (window as any).MouseEvent("click", {
    clientX: box.border.x + box.border.width / 2,
    clientY: box.border.y + box.border.height / 2,
    bubbles: true,
    cancelable: true,
  }));
}

function clickByLabel(kind: Kind, ctx: Awaited<ReturnType<typeof mount>>, label: string): void {
  if (kind === "dom") {
    const buttons = Array.from(ctx.container.querySelectorAll('[data-mcl-component="button"]')) as HTMLElement[];
    const target = buttons.find((button) => (button.textContent ?? "").includes(label));
    assert.ok(target, `DOM button ${label} must exist`);
    target.dispatchEvent(new (window as any).MouseEvent("click", { bubbles: true, cancelable: true }));
    return;
  }
  const box = ctx.sdk
    .getRendererDebugSnapshot()!
    .boxes.find((entry) => entry.role === "button" && entry.a11yLabel.includes(label))!;
  assert.ok(box, `canvas button ${label} must exist`);
  const canvas = ctx.container.querySelector("canvas")!;
  canvas.dispatchEvent(new (window as any).MouseEvent("click", {
    clientX: box.border.x + box.border.width / 2,
    clientY: box.border.y + box.border.height / 2,
    bubbles: true,
    cancelable: true,
  }));
}

function normalizedPatches(sdk: BrowserRenderSDK) {
  const patches = sdk.getSnapshot().latestRenderPatchList ?? [];
  return patches
    .map((patch) => JSON.stringify({
      operationType: patch.operationType,
      target: patch.targetComponentInstanceKey,
      payload: patch.payload,
    }))
    .sort();
}

test("parity: DOM and Canvas share IR, state patches and event semantics", async () => {
  const dom = await mount("dom");
  const canvas = await mount("canvas");
  try {
    assert.ok(canvas.surface, "canvas surface must exist");
    assert.deepEqual(normalizedPatches(dom.sdk), normalizedPatches(canvas.sdk), "mount patches must match");

    const domText = dom.container.textContent ?? "";
    for (const expected of ["迭代计划", "待排期", "接入 Canvas 布局子集", "查看详情 ›"]) {
      assert.ok(domText.includes(expected), `DOM view missing ${expected}`);
    }
    const canvasText = (canvas.surface!.texts ?? []).join(" ");
    for (const expected of ["迭代计划", "待排期", "接入 Canvas 布局子集", "查看详情 ›"]) {
      assert.ok(canvasText.includes(expected), `Canvas view missing ${expected}`);
    }

    clickCard("dom", dom);
    clickCard("canvas", canvas);
    await new Promise((resolve) => setTimeout(resolve, 20));
    assert.deepEqual(
      dom.calls.map((call) => call.methodName),
      canvas.calls.map((call) => call.methodName),
      "both adapters must dispatch the same actions",
    );
    assert.equal(dom.calls.length, 1);
    assert.equal(canvas.calls.length, 1);
    assert.equal(dom.stateRef.current.modal, "task_detail");
    assert.equal(canvas.stateRef.current.modal, "task_detail");
    assert.deepEqual(normalizedPatches(dom.sdk), normalizedPatches(canvas.sdk), "open-detail patches must match");
    assert.ok((dom.container.textContent ?? "").includes("备注"));
    assert.ok((canvas.surface!.texts ?? []).join(" ").includes("备注"));

    clickByLabel("dom", dom, "×");
    clickByLabel("canvas", canvas, "×");
    await new Promise((resolve) => setTimeout(resolve, 20));
    assert.equal(dom.stateRef.current.modal, "");
    assert.equal(canvas.stateRef.current.modal, "");
    assert.ok(!(dom.container.textContent ?? "").includes("备注"));
    assert.ok(!(canvas.surface!.texts ?? []).join(" ").includes("备注"));

    // The rendered instance keys are a subset relation: Canvas flattens
    // display:contents loop wrappers, the DOM keeps them as elements.
    const canvasKeys = new Set(canvas.sdk.getRendererDebugSnapshot()!.boxes.map((box) => box.key));
    const domKeys = new Set(
      Array.from(dom.container.querySelectorAll("[data-mcl-instance-key]")).map((element) =>
        element.getAttribute("data-mcl-instance-key"),
      ),
    );
    for (const key of canvasKeys) {
      assert.ok(domKeys.has(key), `Canvas instance key ${key} must also exist in DOM`);
    }
  } finally {
    dom.sdk.destroy();
    dom.container.remove();
    canvas.sdk.destroy();
    canvas.container.remove();
  }
});
