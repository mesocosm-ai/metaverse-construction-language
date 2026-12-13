import "./setup";
import { test } from "node:test";
import assert from "node:assert/strict";
import { NativeRendererAdapter } from "../src/render/adapter/nativeAdapter";
import { RecordingNativeSurface } from "../src/render/adapter/nativeSurface";

function node(
  id: string,
  role: string,
  children: any[] = [],
  props: Record<string, any> = {},
  styles: Record<string, any> = {},
  tag = "div",
): any {
  return { tag, instanceKey: id, componentName: role, renderRole: role, props, styles, children };
}

function text(id: string, value: string, styles: Record<string, any> = {}): any {
  return node(id, "text", [value], {}, styles, "div");
}

const clicks: Array<Record<string, any>> = [];
const inputValues: string[] = [];

function buildTree() {
  const rows = Array.from({ length: 4 }, (_, index) =>
    node(`row-${index}`, "container", [text(`row-label-${index}`, `行 ${index}`)], {}, { height: "30px" }),
  );
  return node("root", "container", [
    text("title", "原生渲染"),
    node("button", "button", [text("button-label", "点击")], {
      onClick: () => {
        clicks.push({ at: Date.now() });
      },
    }, { height: "40px", width: "120px", "background-color": "#333333" }),
    node("scroller", "container", rows, {}, {
      display: "flex",
      "flex-direction": "column",
      height: "40px",
      "overflow-y": "auto",
    }),
    node("input", "input", [], {
      value: "",
      placeholder: "备注",
      oninput: (event: any) => inputValues.push(String(event.target.value)),
    }, { height: "32px", width: "200px" }, "input"),
    node("table", "table", [text("table-text", "表格内容")], {}, { height: "28px" }),
  ], {}, { display: "flex", "flex-direction": "column", gap: "8px", width: "400px", padding: "10px" });
}

function mountNative() {
  const surface = new RecordingNativeSurface(800, 600, 1);
  const adapter = new NativeRendererAdapter({ surface, width: 800, height: 600, dpr: 1 });
  adapter.mount(document.createElement("div"), buildTree());
  return { adapter, surface };
}

test("native spike: draws text, boxes, buttons and lists", () => {
  const { surface } = mountNative();
  const texts = surface.texts.join(" | ");
  for (const expected of ["原生渲染", "点击", "行 0"]) {
    assert.ok(texts.includes(expected), `native surface missing ${expected}`);
  }
  assert.ok(surface.ops.some((op) => op.kind === "fillRect"), "boxes must be drawn");
  assert.ok(surface.a11yTree.length > 0, "an a11y tree must be published to the host");
});

test("native spike: button click dispatches once; scroll updates the viewport", () => {
  const { adapter, surface } = mountNative();
  const snapshot = adapter.debugSnapshot();
  const button = snapshot.boxes.find((box) => box.key === "button")!;
  clicks.length = 0;
  adapter.handleHostEvent({
    type: "pointer",
    x: button.border.x + button.border.width / 2,
    y: button.border.y + button.border.height / 2,
    phase: "click",
  });
  assert.equal(clicks.length, 1, "a native click must dispatch exactly one action");

  const scroller = snapshot.boxes.find((box) => box.key === "scroller")!;
  adapter.handleHostEvent({
    type: "wheel",
    x: scroller.content.x + 5,
    y: scroller.content.y + 5,
    deltaY: 40,
  });
  const scrolled = adapter.debugSnapshot().boxes.find((box) => box.key === "scroller")!;
  assert.ok(scrolled.scroll.top > 0, "wheel must move the native scroll offset");
  assert.ok(scrolled.scroll.top <= scrolled.scroll.maxTop);
  assert.ok(surface.ops.length > 0);
});

test("native spike: input editing and IME composition emit the host value", () => {
  const { adapter, surface } = mountNative();
  const input = adapter.debugSnapshot().boxes.find((box) => box.key === "input")!;
  adapter.handleHostEvent({
    type: "pointer",
    x: input.content.x + 4,
    y: input.content.y + 4,
    phase: "down",
  });
  inputValues.length = 0;
  adapter.handleHostEvent({ type: "text", text: "你" });
  adapter.handleHostEvent({ type: "composition", phase: "start" });
  adapter.handleHostEvent({ type: "composition", phase: "update", text: "好" });
  adapter.handleHostEvent({ type: "composition", phase: "end", text: "好" });
  assert.deepEqual(inputValues, ["你", "你好"]);
  const regions = surface.inputRegions;
  assert.equal(regions.length, 1);
  assert.equal(regions[0].key, "input");
  assert.equal(regions[0].value, "你好");
});

test("native spike: unsupported components become labelled placeholders", () => {
  const { adapter, surface } = mountNative();
  const diagnostics = adapter.getDiagnostics();
  assert.ok(diagnostics.some((entry) => entry.code === "MCL-RENDER-002" && entry.nodeKey === "table"));
  assert.ok(surface.texts.includes("table"), "placeholder must name the unsupported component");
  const a11y = adapter.getA11yTree();
  const roles = JSON.stringify(a11y);
  assert.ok(roles.includes("\"textbox\""));
});
