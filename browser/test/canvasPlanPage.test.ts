import "./setup";
import { test } from "node:test";
import assert from "node:assert/strict";
import { BrowserRenderSDK } from "../src/index";
import { RecordingSurface } from "../src/render/adapter/surfaces";

/**
 * Real-page smoke for the Canvas adapter.
 *
 *   MCL_CANVAS_SMOKE_BASE_URL=http://127.0.0.1:8765 \
 *   MCL_CANVAS_SMOKE_SPACE=sample-board \
 *   MCL_CANVAS_SMOKE_ROUTE=/sub_pages/plan \
 *   node --require ts-node/register/transpile-only --test test/canvasPlanPage.test.ts
 *
 * The test is read-only: it opens the task-detail modal and closes it, which
 * never writes Space data.  Skipped when no reference host is configured.
 */
const BASE_URL = process.env.MCL_CANVAS_SMOKE_BASE_URL ?? "";
const SPACE = process.env.MCL_CANVAS_SMOKE_SPACE ?? "sample-board";
const ROUTE = process.env.MCL_CANVAS_SMOKE_ROUTE ?? "/sub_pages/plan";

const flush = () => new Promise((resolve) => setTimeout(resolve, 30));

async function waitFor<T>(read: () => T | null | undefined, timeoutMs = 3000): Promise<T> {
  const started = Date.now();
  for (;;) {
    const value = read();
    if (value) return value;
    if (Date.now() - started > timeoutMs) throw new Error("timed out waiting for canvas condition");
    await new Promise((resolve) => setTimeout(resolve, 20));
  }
}

test(
  "canvas adapter renders the real sample-board plan page",
  { skip: BASE_URL === "" },
  async () => {
    const start = await (await fetch(`${BASE_URL}/api/space/spaces/${SPACE}/runtime/start`)).json();
    const page = await (
      await fetch(`${BASE_URL}/api/space/spaces/${SPACE}/runtime/page?route=${encodeURIComponent(ROUTE)}`)
    ).json();
    assert.equal(page.found, true);
    const artifact = page.artifact;
    const surface = new RecordingSurface(1280, 5000, 1);
    const invocations: Array<Record<string, any>> = [];
    const sdk = new BrowserRenderSDK({
      contractVersion: start.contract_version,
      compatibilityProfileName: start.profile_name,
      renderAdapterType: "canvas",
      rendererOptions: { canvas: { width: 1280, height: 5000, dpr: 1, surfaceFactory: () => surface } },
      runtimeSnapshotId: start.snapshot_id,
      enableLocalExpressionEvaluation: true,
      enableFallbackSnapshot: true,
      initialDataVersion: start.dataVersion,
      initialRoutePath: ROUTE,
      serviceBridgeAdapter: {
        call: async (request: any) => {
          invocations.push(request);
          const response = await fetch(`${BASE_URL}/api/space/spaces/${SPACE}/runtime/invoke`, {
            method: "POST",
            headers: { "content-type": "application/json" },
            body: JSON.stringify({
              spaceId: SPACE,
              methodName: request.methodName,
              inputParameters: request.inputParameters ?? {},
              currentComponentId: request.currentComponentId,
              componentContextMap: request.componentContextMap ?? {},
              route: ROUTE,
            }),
          });
          return await response.json();
        },
      },
    });
    const container = document.createElement("div");
    Object.defineProperty(container, "clientWidth", { value: 1280, configurable: true });
    Object.defineProperty(container, "clientHeight", { value: 5000, configurable: true });
    document.body.appendChild(container);
    try {
      await sdk.loadSource({
        mclSourceText: JSON.stringify(artifact.ir),
        initialStateData: { ...(start.initial_state ?? {}), ...(artifact.initial_state ?? {}) },
        pageNamespace: artifact.page_namespace,
        styleText: artifact.style_text || start.style_text || "",
        serverDataKeys: start.data_keys ?? [],
        initialDataVersion: start.dataVersion,
      });
      await sdk.mountToContainer(container);
      assert.ok(container.querySelector("canvas"), "canvas must be mounted");
      // The plan page loads its board through `init`; without it the loops are
      // empty and there is nothing meaningful to lay out.
      await sdk.triggerAction({ componentId: "__page_init__", eventName: "init" });
      await flush();
      const snapshot = await waitFor(() => sdk.getRendererDebugSnapshot());
      assert.ok((snapshot.metrics?.layoutNodes ?? 0) > 50, "layout should cover the plan page");
      const diagnostics = sdk.getRendererDiagnostics();
      assert.equal(diagnostics.filter((entry) => entry.code === "MCL-RENDER-005").length, 0);
      const modal = await waitFor(() =>
        sdk.getRendererDebugSnapshot()!.boxes.find((box) => box.node?.componentName === "task_card"),
      );
      const before = invocations.length;
      const canvas = container.querySelector("canvas")!;
      canvas.dispatchEvent(new (window as any).MouseEvent("click", {
        clientX: modal.border.x + modal.border.width / 2,
        clientY: modal.border.y + modal.border.height / 2,
        bubbles: true,
        cancelable: true,
      }));
      await flush();
      assert.equal(invocations.length, before + 1, "a card click must dispatch exactly one action");
      assert.ok(String(invocations[invocations.length - 1].methodName).startsWith("open_task_detail"));
      const fallbackAfterCard = sdk.getRendererMetrics()?.fallbackNodes ?? 0;
      const close = await waitFor(() =>
        sdk.getRendererDebugSnapshot()!.boxes.find((box) => box.role === "button" && box.a11yLabel === "×"),
      );
      canvas.dispatchEvent(new (window as any).MouseEvent("click", {
        clientX: close.border.x + close.border.width / 2,
        clientY: close.border.y + close.border.height / 2,
        bubbles: true,
        cancelable: true,
      }));
      await waitFor(() => ((sdk.getSnapshot().viewState as any).modal ?? "") === "");
      // The input/form modal proves the host input overlay on a real page.
      const newTask = sdk
        .getRendererDebugSnapshot()!
        .boxes.find((box) => box.role === "button" && box.a11yLabel.includes("新建任务"));
      assert.ok(newTask, "the plan page must expose the new-task button");
      canvas.dispatchEvent(new (window as any).MouseEvent("click", {
        clientX: newTask!.border.x + newTask!.border.width / 2,
        clientY: newTask!.border.y + newTask!.border.height / 2,
        bubbles: true,
        cancelable: true,
      }));
      await waitFor(() => (sdk.getSnapshot().viewState as any).modal === "task");
      const input = await waitFor(() => container.querySelector("input[data-mcl-canvas-input]"));
      assert.ok(input, "the form modal must mount the canvas input overlay");
      const fallbackAfterModal = sdk.getRendererMetrics()?.fallbackNodes ?? 0;
      assert.ok(fallbackAfterModal >= 1, "the task form uses hybrid DOM for select/textarea");
      const scroller = sdk.getRendererDebugSnapshot()!.boxes.find((box) => box.scrollableY);
      if (scroller) {
        canvas.dispatchEvent(new (window as any).WheelEvent("wheel", {
          clientX: scroller.content.x + 5,
          clientY: scroller.content.y + 5,
          deltaY: 60,
          bubbles: true,
          cancelable: true,
        }));
        const scrolled = sdk.getRendererDebugSnapshot()!.boxes.find((box) => box.key === scroller.key)!;
        assert.ok(scrolled.scroll.top >= 0);
      }
      const fallback = sdk.getRendererDebugSnapshot()!.metrics?.fallbackNodes ?? 0;
      console.log(JSON.stringify({
        layoutNodes: snapshot.metrics?.layoutNodes,
        fallbackNodes: fallback,
        fallbackAfterCard,
        fallbackAfterModal,
        paintOps: sdk.getRendererMetrics()?.paintOps,
        diagnostics: diagnostics.map((entry) => entry.code),
      }));
    } finally {
      sdk.destroy();
      container.remove();
    }
  },
);
