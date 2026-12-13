/**
 * Renderer adapter benchmark (T3).
 *
 *   npm run bench:adapter
 *
 * Runs the same kanban fixture through the DOM adapter and the Canvas prototype
 * (with the deterministic recording surface) and prints one JSON line per
 * adapter.  Numbers are jsdom + recording-surface numbers: useful for relative
 * comparisons and attribution, NOT a claim about a real browser's p95.
 */

import "../test/setup";
import { BrowserRenderSDK } from "../src/index";
import { RecordingSurface } from "../src/render/adapter/surfaces";
import { KANBAN_IR, KANBAN_STYLE_TEXT, createKanbanBridge, createKanbanState } from "./fixtures/kanban";

const now = () => performance.now();

function percentile(samples: number[], ratio: number): number {
  if (samples.length === 0) return 0;
  const sorted = [...samples].sort((a, b) => a - b);
  return sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * ratio))];
}

function heapMB(): number {
  if (typeof process === "undefined" || typeof process.memoryUsage !== "function") return 0;
  const usage = process.memoryUsage();
  return Math.round((usage.heapUsed / 1024 / 1024) * 10) / 10;
}

function forceGc(): void {
  const gc = (globalThis as any).gc;
  if (typeof gc === "function") gc();
}

async function run(kind: "dom" | "canvas") {
  const stateRef = { current: createKanbanState() };
  const calls: Array<Record<string, any>> = [];
  const surface = kind === "canvas" ? new RecordingSurface(1024, 900, 1) : null;
  const config: any = {
    contractVersion: "2.2.0",
    compatibilityProfileName: "strict",
    renderAdapterType: kind,
    runtimeSnapshotId: `bench-${kind}`,
    enableLocalExpressionEvaluation: true,
    enableFallbackSnapshot: true,
    serviceBridgeAdapter: createKanbanBridge(stateRef, calls),
  };
  if (surface) {
    config.rendererOptions = { canvas: { width: 1024, height: 900, surfaceFactory: () => surface } };
  }
  const container = document.createElement("div");
  Object.defineProperty(container, "clientWidth", { value: 1024, configurable: true });
  Object.defineProperty(container, "clientHeight", { value: 900, configurable: true });
  document.body.appendChild(container);
  forceGc();
  const heapBefore = heapMB();
  const sdk = new BrowserRenderSDK(config);
  await sdk.loadSource({
    mclSourceText: JSON.stringify(KANBAN_IR),
    initialStateData: stateRef.current,
    pageNamespace: "mcl-page-kanban",
    styleText: KANBAN_STYLE_TEXT,
  });
  const mountStart = now();
  await sdk.mountToContainer(container);
  const mountMs = now() - mountStart;

  const updateSamples: number[] = [];
  for (let index = 0; index < 24; index += 1) {
    const started = now();
    sdk.updateState({ ...stateRef.current, note: `备注 ${index}` });
    updateSamples.push(now() - started);
  }
  const structuralSamples: number[] = [];
  for (let index = 0; index < 6; index += 1) {
    const started = now();
    sdk.updateState({
      ...stateRef.current,
      columns: stateRef.current.columns.map((column, columnIndex) =>
        columnIndex === 0
          ? {
              ...column,
              tasks: [
                ...column.tasks,
                {
                  id: `t-new-${index}`,
                  title: `新增任务 ${index}`,
                  status: "backlog",
                  status_label: "待排期",
                  iteration_name: "bench",
                  excerpt: "基准插入",
                },
              ],
            }
          : column,
      ),
    });
    structuralSamples.push(now() - started);
  }

  const scrollSamples: number[] = [];
  const canvas = container.querySelector("canvas");
  if (kind === "canvas" && canvas) {
    const scroller = sdk.getRendererDebugSnapshot()!.boxes.find((box) => box.scrollableY);
    for (let index = 0; index < 24 && scroller; index += 1) {
      const started = now();
      canvas.dispatchEvent(new (window as any).WheelEvent("wheel", {
        clientX: scroller.content.x + 5,
        clientY: scroller.content.y + 5,
        deltaY: 40,
        bubbles: true,
        cancelable: true,
      }));
      scrollSamples.push(now() - started);
    }
  }

  const snapshot = kind === "canvas" ? sdk.getRendererDebugSnapshot() : null;
  const metrics = sdk.getRendererMetrics();
  const domElements = container.querySelectorAll("*").length;
  const heapAfter = heapMB();
  sdk.destroy();
  container.remove();
  return {
    adapter: kind,
    mountMs: +mountMs.toFixed(2),
    updateP50: +percentile(updateSamples, 0.5).toFixed(2),
    updateP95: +percentile(updateSamples, 0.95).toFixed(2),
    structuralP50: +percentile(structuralSamples, 0.5).toFixed(2),
    structuralP95: +percentile(structuralSamples, 0.95).toFixed(2),
    scrollP50: scrollSamples.length ? +percentile(scrollSamples, 0.5).toFixed(2) : null,
    scrollP95: scrollSamples.length ? +percentile(scrollSamples, 0.95).toFixed(2) : null,
    layoutNodes: metrics?.layoutNodes ?? snapshot?.metrics?.layoutNodes ?? 0,
    paintOps: metrics?.paintOps ?? 0,
    fallbackNodes: metrics?.fallbackNodes ?? 0,
    domElements,
    heapDeltaMB: +(heapAfter - heapBefore).toFixed(1),
  };
}

async function main() {
  const dom = await run("dom");
  const canvas = await run("canvas");
  const output = {
    fixture: { stateKB: Math.round(JSON.stringify(createKanbanState()).length / 1024), nodes: JSON.stringify(KANBAN_IR).length },
    environment: { runtime: "jsdom", node: process.version, surface: "RecordingSurface", note: "jsdom + recording surface, not a real browser" },
    results: [dom, canvas],
  };
  console.log(JSON.stringify(output));
}

main().then(() => process.exit(0)).catch((error) => {
  console.error(error);
  process.exit(1);
});
