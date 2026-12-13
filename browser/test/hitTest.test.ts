import "./setup";
import { test } from "node:test";
import assert from "node:assert/strict";
import { StyleSheet } from "../src/render/adapter/style";
import { layoutVirtualTree } from "../src/render/adapter/layout";
import { findScrollableAncestor, hitTestLayout } from "../src/render/adapter/hitTest";
import { RecordingSurface } from "../src/render/adapter/surfaces";
import { resolveCanvasStrategy } from "../src/render/adapter/capabilityMatrix.generated";

const STYLE = `
.mcl-page-hit [data-mcl-component="root"] { display: flex; flex-direction: column; padding: 10px; width: 300px; }
.mcl-page-hit [data-mcl-component="row"] { display: flex; flex-direction: row; gap: 10px; }
.mcl-page-hit .card { width: 100px; height: 60px; background-color: #333333; }
.mcl-page-hit .scroller { display: flex; flex-direction: column; gap: 0; max-height: 50px; overflow-y: auto; }
.mcl-page-hit .row-item { height: 40px; }
.mcl-page-hit .overlay { position: fixed; top: 0; left: 0; right: 0; bottom: 0; z-index: 60; background-color: rgba(0,0,0,0.4); }
.mcl-page-hit .dialog { position: absolute; left: 20px; top: 20px; width: 100px; height: 50px; }
.mcl-page-hit .fallback { width: 80px; height: 24px; }
`;

const sheet = new StyleSheet(STYLE, "mcl-page-hit");

function node(
  id: string,
  componentName: string,
  children: any[] = [],
  props: Record<string, any> = {},
  styles: Record<string, any> = {},
): any {
  return {
    tag: "div",
    instanceKey: id,
    componentName,
    renderRole: componentName,
    props,
    styles,
    children,
  };
}

function text(id: string, value: string, props: Record<string, any> = {}): any {
  return {
    tag: "div",
    instanceKey: id,
    componentName: "text",
    renderRole: "text",
    props,
    styles: {},
    children: [value],
  };
}

function runLayout(tree: any) {
  return layoutVirtualTree(tree, {
    viewportWidth: 300,
    viewportHeight: 300,
    measurer: new RecordingSurface(300, 300, 1),
    stylesheet: sheet,
    strategyFor: (item: any) => {
      if (resolveCanvasStrategy(item.renderRole ?? item.componentName) !== "native") return "hybrid-dom";
      return "native";
    },
  });
}

test("hit test: returns the deepest box and its ancestor chain", () => {
  const result = runLayout(
    node("root", "root", [
      node("a", "row", [node("card", "card", [text("label", "卡片")], { class: "card" })]),
      node("outside", "row", [text("outside-text", "外部")]),
    ]),
  );
  const card = result.boxes.find((box) => box.key === "card")!;
  const hit = hitTestLayout(result.root, card.border.x + 10, card.border.y + 10, { width: 300, height: 300 });
  assert.ok(hit.chain.some((box) => box.key === "card"), "card must be in the hit chain");
  assert.ok(hit.chain.some((box) => box.key === "root"));
  assert.equal(hit.blockedByFallback, false);
});

test("hit test: scroll offsets map points to visible rows", () => {
  const rows = Array.from({ length: 4 }, (_, index) => ({
    ...node(`row-${index}`, "row-item", [text(`label-${index}`, `行 ${index}`)], { class: "row-item" }),
    styles: { height: "40px" },
  }));
  const tree = node("root", "root", [node("scroller", "scroller", rows, { class: "scroller" })]);
  const result = runLayout(tree);
  const scroller = result.boxes.find((box) => box.key === "scroller")!;
  assert.equal(scroller.scrollableY, true);
  scroller.scroll.top = 80;
  const hit = hitTestLayout(result.root, scroller.content.x + 5, scroller.content.y + 5);
  assert.ok(!hit.chain.some((box) => box.key === "row-0"), "scrolled-away row must not be hit");
  const hit2 = hitTestLayout(result.root, scroller.content.x + 5, scroller.content.y + 15);
  assert.ok(hit2.chain.length > 0);
});

test("hit test: fixed overlay wins over the page below it", () => {
  const result = runLayout(
    node("root", "root", [
      node("card", "card", [text("label", "卡片")], { class: "card" }),
      node("overlay", "overlay", [node("dialog", "dialog", [text("title", "详情")], { class: "dialog" })], { class: "overlay" }),
    ]),
  );
  const overlay = result.boxes.find((box) => box.key === "overlay")!;
  const dialog = result.boxes.find((box) => box.key === "dialog")!;
  const hit = hitTestLayout(
    result.root,
    dialog.border.x + dialog.border.width / 2,
    dialog.border.y + dialog.border.height / 2,
    { width: 300, height: 300 },
  );
  assert.equal(hit.chain[0].key, "dialog");
});

test("hit test: DOM fallback rectangles block canvas hit testing", () => {
  const result = runLayout(
    node("root", "root", [node("select-box", "select", [text("option", "A")], { class: "fallback" })]),
  );
  const fallback = result.boxes.find((box) => box.key === "select-box")!;
  assert.equal(fallback.fallback, true);
  const hit = hitTestLayout(result.root, fallback.border.x + 5, fallback.border.y + 5);
  assert.equal(hit.blockedByFallback, true);
});

test("hit test: scrollable ancestor lookup respects the wheel axis", () => {
  const rows = Array.from({ length: 4 }, (_, index) =>
    node(`row-${index}`, "row-item", [], { class: "row-item" }),
  );
  const result = runLayout(
    node("root", "root", [node("scroller", "scroller", rows, { class: "scroller" })]),
  );
  const scroller = result.boxes.find((box) => box.key === "scroller")!;
  assert.equal(findScrollableAncestor([scroller], 0, 10)?.key, "scroller");
  assert.equal(findScrollableAncestor([scroller], 10, 0), null);
});
