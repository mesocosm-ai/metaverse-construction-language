import "./setup";
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import {
  RENDERER_CAPABILITY_MATRIX,
  RENDERER_PRIMITIVES,
  getRendererCapability,
  resolveCanvasStrategy,
  resolveNativeStrategy,
} from "../src/render/adapter/capabilityMatrix.generated";
import { COMPONENT_CONTRACTS } from "../src/render/componentContract.generated";
import { createRendererAdapter } from "../src/render/adapter/factory";
import { DOMRendererAdapter } from "../src/render/RendererAdapter";
import { CanvasRendererAdapter } from "../src/render/adapter/canvasAdapter";
import { NativeRendererAdapter } from "../src/render/adapter/nativeAdapter";
import { RecordingNativeSurface } from "../src/render/adapter/nativeSurface";
import { RecordingSurface } from "../src/render/adapter/surfaces";

function baseConfig(overrides: Record<string, any> = {}) {
  return {
    contractVersion: "2.2.0",
    compatibilityProfileName: "strict",
    renderAdapterType: "dom",
    enableLocalExpressionEvaluation: true,
    enableFallbackSnapshot: true,
    ...overrides,
  } as any;
}

test("capability matrix: generated TS matches the committed JSON", () => {
  const file = resolve(__dirname, "..", "..", "contracts", "renderer-capability.json");
  const payload = JSON.parse(readFileSync(file, "utf-8"));
  assert.equal(payload.version, 1);
  assert.deepEqual(payload.primitives.map((row: any) => row.name).sort(), RENDERER_PRIMITIVES.map((row) => row.name).sort());
  for (const [name, row] of Object.entries(payload.components) as Array<[string, any]>) {
    const generated = RENDERER_CAPABILITY_MATRIX[name];
    assert.ok(generated, `matrix row missing for ${name}`);
    assert.equal(generated.canvas_strategy, row.canvas_strategy);
    assert.equal(generated.native_strategy, row.native_strategy);
    assert.equal(generated.dom, row.dom);
  }
});

test("capability matrix: every component and structural primitive is covered", () => {
  for (const name of Object.keys(COMPONENT_CONTRACTS)) {
    assert.ok(getRendererCapability(name), `no matrix row for ${name}`);
  }
  for (const name of ["container", "text", "list", "conditional", "modal", "scroll"]) {
    const row = getRendererCapability(name);
    assert.ok(row, `no structural primitive ${name}`);
    assert.equal(row!.canvas_strategy, "native");
    assert.equal(row!.native_strategy, "native");
  }
});

test("capability matrix: narrow prototype components are native, others fall back", () => {
  assert.equal(resolveCanvasStrategy("button"), "native");
  assert.equal(resolveCanvasStrategy("input"), "native");
  assert.equal(resolveCanvasStrategy("table"), "hybrid-dom");
  assert.equal(resolveCanvasStrategy("markdown"), "hybrid-dom");
  assert.equal(resolveNativeStrategy("table"), "placeholder");
  // Unknown structural nodes are painted as boxes.
  assert.equal(resolveCanvasStrategy("some_page_block"), "native");
});

test("adapter factory: DOM is the default and native needs a host surface", () => {
  const dom = createRendererAdapter(baseConfig());
  assert.ok(dom instanceof DOMRendererAdapter);
  const canvas = createRendererAdapter(
    baseConfig({ renderAdapterType: "canvas", rendererOptions: { canvas: { width: 100, height: 100, surfaceFactory: () => new RecordingSurface(100, 100, 1) } } }),
  );
  assert.ok(canvas instanceof CanvasRendererAdapter);
  assert.throws(
    () => createRendererAdapter(baseConfig({ renderAdapterType: "native" })),
    /MCL-RENDER-004/,
  );
  const native = createRendererAdapter(
    baseConfig({ renderAdapterType: "native", rendererOptions: { native: { surface: new RecordingNativeSurface(100, 100, 1) } } }),
  );
  assert.ok(native instanceof NativeRendererAdapter);
});

test("adapter contract: optional capabilities are exposed by non-DOM adapters", () => {
  const dom = createRendererAdapter(baseConfig());
  assert.equal((dom as any).getMetrics, undefined);
  const canvas = createRendererAdapter(
    baseConfig({ renderAdapterType: "canvas", rendererOptions: { canvas: { surfaceFactory: () => new RecordingSurface(100, 100, 1) } } }),
  );
  assert.equal(typeof canvas.setPageStyles, "function");
  assert.equal(typeof canvas.getDiagnostics, "function");
  assert.equal(typeof canvas.getMetrics, "function");
  assert.equal(typeof canvas.hitTest, "function");
  assert.equal(typeof canvas.debugSnapshot, "function");
});
