import "./setup";
import { test } from "node:test";
import assert from "node:assert/strict";
import { StyleSheet } from "../src/render/adapter/style";
import { layoutVirtualTree } from "../src/render/adapter/layout";
import { RecordingSurface } from "../src/render/adapter/surfaces";

const STYLE = `
:root { --line: #333333; --accent: #7f6df2; }
.mcl-page-layout [data-mcl-component="box"] {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 10px;
  width: 300px;
}
.mcl-page-layout [data-mcl-component="row"] {
  display: flex;
  flex-direction: row;
  gap: 8px;
  align-items: center;
}
.mcl-page-layout [data-mcl-component="grid"] {
  display: grid;
  grid-template-columns: repeat(2, minmax(100px, 1fr));
  gap: 10px;
  width: 300px;
}
.mcl-page-layout .label {
  font-size: 14px;
  line-height: 20px;
  color: #dddddd;
}
.mcl-page-layout .wrap {
  width: 120px;
  white-space: normal;
}
.mcl-page-layout .scroll {
  display: flex;
  flex-direction: column;
  gap: 4px;
  max-height: 60px;
  overflow-y: auto;
}
.mcl-page-layout .overlay {
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  bottom: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  background-color: rgba(0, 0, 0, 0.5);
  z-index: 60;
}
.mcl-page-layout .dialog {
  display: flex;
  flex-direction: column;
  width: 200px;
  height: 100px;
  background-color: #222222;
}
.mcl-page-layout .bar {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.mcl-page-layout .bar-child {
  height: 30px;
}
`;

function node(
  id: string,
  componentName: string,
  children: any[] = [],
  props: Record<string, any> = {},
): any {
  return {
    tag: "div",
    instanceKey: id,
    componentName,
    renderRole: componentName,
    props,
    styles: {},
    children,
  };
}

function text(id: string, value: string, options: { class?: string } = {}): any {
  return {
    tag: "div",
    instanceKey: id,
    componentName: "text",
    renderRole: "text",
    props: options.class ? { class: options.class } : {},
    styles: {},
    children: [value],
  };
}

function layout(tree: any) {
  const sheet = new StyleSheet(STYLE, "mcl-page-layout");
  return layoutVirtualTree(tree, {
    viewportWidth: 400,
    viewportHeight: 300,
    measurer: new RecordingSurface(400, 300, 1),
    stylesheet: sheet,
  });
}

test("layout: flex column with gap and padding", () => {
  const result = layout(
    node("root", "box", [text("t1", "第一行"), text("t2", "第二行")]),
  );
  const root = result.root!;
  assert.equal(root.content.width, 300);
  assert.equal(root.border.width, 320, "content-box width excludes the 10px padding");
  assert.equal(root.children.length, 2);
  const [first, second] = root.children;
  assert.equal(first.border.y, 10);
  assert.equal(second.border.y, first.border.y + first.border.height + 10);
  assert.ok(root.border.height >= 20 * 2 + 10 + 20);
});

test("layout: flex row distributes items and aligns center", () => {
  const result = layout(
    node("root", "row", [
      { ...text("a", "AAA"), props: { class: "label" } },
      { ...text("b", "BB"), props: { class: "label" } },
    ]),
  );
  const root = result.root!;
  assert.equal(root.children.length, 2);
  assert.ok(root.children[1].border.x > root.children[0].border.x);
  assert.ok(root.border.height >= 20);
});

test("layout: text wraps and clamps lines", () => {
  const long = "这是一段需要换行的很长的中文文本，用来验证换行和行数限制。";
  const wrapNode = {
    ...text("wrapped", long, { class: "wrap" }),
  };
  wrapNode.styles = { overflow: "hidden" };
  const result = layout(node("root", "box", [wrapNode]));
  const box = result.boxes.find((entry) => entry.key === "wrapped")!;
  assert.ok(box.textRuns.length >= 2, "text must wrap inside the narrow box");
  for (const run of box.textRuns) {
    assert.ok(run.width <= box.content.width + 0.5, "wrapped line exceeds content width");
  }
});

test("layout: grid places equal columns and supports spanning", () => {
  const result = layout(
    node("root", "grid", [
      node("a", "bar-child"),
      node("b", "bar-child"),
      node("c", "bar-child"),
    ]),
  );
  const root = result.root!;
  assert.equal(root.children.length, 3);
  const [a, b, c] = root.children;
  assert.equal(a.border.x, root.content.x);
  assert.ok(b.border.x > a.border.x);
  assert.equal(c.border.y, a.border.y + a.border.height + 10, "third item starts the second grid row");
  assert.equal(c.border.x, a.border.x);
});

test("layout: scrollable column exposes content extent and clamps persisted scroll", () => {
  const children = Array.from({ length: 5 }, (_, index) => {
    const item = text(`item-${index}`, `条目 ${index}`);
    item.styles = { height: "30px" };
    return item;
  });
  const tree = node("root", "box", [node("scroll", "scroll", children, { class: "scroll" })]);
  const result = layout(tree);
  const scroller = result.boxes.find((entry) => entry.key === "scroll")!;
  assert.equal(scroller.scrollableY, true);
  assert.ok(scroller.scroll.maxTop > 0);
  assert.equal(scroller.scroll.top, 0);
  const sheet = new StyleSheet(STYLE, "mcl-page-layout");
  const persisted = layoutVirtualTree(tree, {
    viewportWidth: 400,
    viewportHeight: 300,
    measurer: new RecordingSurface(400, 300, 1),
    stylesheet: sheet,
    scrollState: new Map([["scroll", { top: 9999, left: 0 }]]),
  });
  const scroller2 = persisted.boxes.find((entry) => entry.key === "scroll")!;
  assert.equal(scroller2.scroll.top, scroller2.scroll.maxTop);
});

test("layout: fixed overlay centers its dialog in the viewport", () => {
  const result = layout(
    node("root", "box", [
      node("overlay", "overlay", [node("dialog", "dialog", [text("title", "详情")], { class: "dialog" })], { class: "overlay" }),
    ]),
  );
  const overlay = result.boxes.find((entry) => entry.key === "overlay")!;
  const dialog = result.boxes.find((entry) => entry.key === "dialog")!;
  assert.equal(overlay.position, "fixed");
  assert.equal(overlay.border.x, 0);
  assert.equal(overlay.border.y, 0);
  assert.equal(overlay.border.width, 400);
  assert.equal(overlay.border.height, 300);
  assert.equal(Math.round(dialog.border.x + dialog.border.width / 2), 200);
  assert.equal(Math.round(dialog.border.y + dialog.border.height / 2), 150);
});

test("layout: display none takes no space", () => {
  const hidden = text("hidden", "不可见", { class: "hidden" });
  hidden.styles = { display: "none" };
  const result = layout(node("root", "box", [hidden, text("visible", "可见")]));
  const root = result.root!;
  assert.equal(root.children.length, 1, "display:none children are removed from flow");
  assert.equal(root.children[0].border.y, 10);
});

test("layout: loop wrappers with display contents join the parent flex row", () => {
  const wrapper = {
    tag: "div",
    instanceKey: "loop",
    componentName: "loop",
    props: {},
    styles: { display: "contents" },
    children: [text("a", "A"), text("b", "B")],
  };
  const result = layout(node("root", "row", [wrapper]));
  const root = result.root!;
  assert.equal(root.children.length, 2, "contents wrapper must be flattened");
});
