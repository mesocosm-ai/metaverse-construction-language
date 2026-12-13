import "./setup";
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  StyleSheet,
  fontSpecOf,
  parseLength,
  readBorderWidth,
  readEdges,
  resolveColor,
  resolveVars,
} from "../src/render/adapter/style";

const PAGE = "mcl-page-test";
const STYLE = `
:root {
  --brand: #7f6df2;
  --muted: #a8a8a8;
  --radius: 6px;
}
.mcl-page-test [data-mcl-component="app"] {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 12px 16px;
  background-color: var(--brand);
  color: #dddddd;
  font-size: 13px;
  line-height: 1.5;
}
.mcl-page-test .title {
  font-size: 18px;
  font-weight: 700;
}
.mcl-page-test #special {
  color: #ff0000;
}
.mcl-page-test .btn {
  padding: 6px 10px;
  border: 1px solid var(--muted);
  border-radius: var(--radius);
  width: calc(100% - 20px);
  max-width: clamp(120px, 40vw, 360px);
}
.mcl-page-test .btn:hover {
  background-color: #333333;
}
.mcl-page-test .btn:disabled {
  color: #666666;
}
.mcl-page-test .hidden {
  display: none;
}
`;

function element(
  componentName: string,
  props: Record<string, any> = {},
  styles: Record<string, any> = {},
): any {
  return {
    tag: "div",
    componentName,
    renderRole: componentName,
    props,
    styles,
    children: [],
  };
}

const BASE = { fontSize: 13, viewportWidth: 1000, viewportHeight: 800, percentBasis: 1000 };

test("style subset: component rules resolve after the page namespace", () => {
  const sheet = new StyleSheet(STYLE, PAGE);
  const app = element("app");
  const style = sheet.resolve(app, [], null, {});
  assert.equal(style.decl.display, "flex");
  assert.equal(style.decl["flex-direction"], "column");
  assert.equal(style.decl.padding, "12px 16px");
  assert.equal(resolveVars(style.decl["background-color"], style.custom), "#7f6df2");
  assert.equal(style.decl.color, "#dddddd");
  assert.equal(fontSpecOf(style, BASE).size, 13);
});

test("style subset: cascade order, specificity and inline overrides", () => {
  const sheet = new StyleSheet(STYLE, PAGE);
  const parent = element("app");
  const parentStyle = sheet.resolve(parent, [], null, {});
  const title = element("text", { id: "special", class: "title" });
  const style = sheet.resolve(title, [parent], parentStyle, {});
  // #special (0,1,0) beats .title (0,1,0) only by source order; the id rule is later.
  assert.equal(style.decl.color, "#ff0000");
  const inline = element("text", { class: "title" }, { color: "#00ff00" });
  const inlineStyle = sheet.resolve(inline, [parent], parentStyle, {});
  assert.equal(inlineStyle.decl.color, "#00ff00");
});

test("style subset: custom properties inherit and var() falls back", () => {
  const sheet = new StyleSheet(STYLE, PAGE);
  const app = element("app");
  const appStyle = sheet.resolve(app, [], null, {});
  const child = element("button", { class: "btn" });
  const style = sheet.resolve(child, [app], appStyle, {});
  assert.equal(style.custom["--brand"], "#7f6df2");
  assert.equal(resolveVars("var(--muted)", style.custom), "#a8a8a8");
  assert.equal(resolveVars("var(--missing, #123456)", style.custom), "#123456");
  assert.equal(resolveVars("var(--missing)", style.custom), "");
});

test("style subset: calc, clamp and percentage lengths", () => {
  const ctx = { ...BASE, percentBasis: 300 };
  assert.equal(parseLength("calc(100% - 20px)", ctx), 280);
  assert.equal(parseLength("clamp(120px, 40vw, 360px)", ctx), 360);
  assert.equal(parseLength("clamp(120px, 10vw, 360px)", ctx), 120);
  assert.equal(parseLength("min(40px, 10vw)", ctx), 40);
  assert.equal(parseLength("auto", ctx), null);
  assert.equal(parseLength("50%", ctx), 150);
});

test("style subset: pseudo classes and disabled state", () => {
  const sheet = new StyleSheet(STYLE, PAGE);
  const app = element("app");
  const appStyle = sheet.resolve(app, [], null, {});
  const button = element("button", { class: "btn" });
  assert.equal(sheet.resolve(button, [app], appStyle, { hover: true }).decl["background-color"], "#333333");
  assert.equal(sheet.resolve(button, [app], appStyle, { hover: false }).decl["background-color"], undefined);
  const disabled = element("button", { class: "btn", disabled: true });
  assert.equal(sheet.resolve(disabled, [app], appStyle, {}).decl.color, "#666666");
});

test("style subset: edges, borders and display none", () => {
  const sheet = new StyleSheet(STYLE, PAGE);
  const app = element("app");
  const style = sheet.resolve(app, [], null, {});
  assert.deepEqual(readEdges(style, "padding", BASE), { top: 12, right: 16, bottom: 12, left: 16 });
  const button = element("button", { class: "btn" });
  const buttonStyle = sheet.resolve(button, [app], style, {});
  assert.equal(readBorderWidth(buttonStyle, "top", BASE), 1);
  const hidden = element("div", { class: "hidden" });
  assert.equal(sheet.resolve(hidden, [app], style, {}).decl.display, "none");
});

test("style subset: colors resolve vars and inherit text props", () => {
  const sheet = new StyleSheet(STYLE, PAGE);
  const app = element("app");
  const appStyle = sheet.resolve(app, [], null, {});
  const label = element("text");
  const style = sheet.resolve(label, [app], appStyle, {});
  assert.equal(resolveColor(style.decl.color, style.custom), "#dddddd");
  assert.equal(fontSpecOf(style, BASE).size, 13);
  assert.equal(fontSpecOf(style, BASE).weight, 400);
});
