import "./setup";
import { test } from "node:test";
import assert from "node:assert/strict";
import { ThemeInjector } from "../src/render/ThemeInjector";
import { BuiltInRenderer } from "../src/render/BuiltInRenderer";
import { StyleRuntime } from "../src/render/StyleRuntime";

test("ThemeInjector: 默认样式用 :not([data-mcl-user-styled]) 门控", () => {
  const container = document.createElement("div");
  document.body.appendChild(container);
  ThemeInjector.inject(container);
  const styleEl = document.getElementById("mcl-v2-theme-vars");
  assert.ok(styleEl, "主题样式应注入");
  const css = styleEl!.textContent || "";
  assert.match(css, /:where\(.mcl-builtin-chart-container:not\(\[data-mcl-user-styled\]\)\)/);
  assert.match(css, /:where\(.mcl-builtin-button:not\(\[data-mcl-user-styled\]\)\)/);
  // 不应存在未门控的 chart 容器默认
  assert.doesNotMatch(css, /:where\(.mcl-builtin-chart-container\)\s*\{/);
  // markdown 内层排版（表格框线/标题层级/代码/链接）是结构化内容默认，不应被门控
  assert.match(css, /:where\(.mcl-markdown-container th\)/);
  assert.match(css, /:where\(.mcl-markdown-container td\)/);
  assert.doesNotMatch(css, /:where\(.mcl-markdown-container:not\(\[data-mcl-user-styled\]\) th\)/);
  container.remove();
});

test("BuiltInRenderer: chart 带用户样式时不注入 240px 兜底", () => {
  const virtualNode: any = {
    tag: "div",
    key: "k",
    instanceKey: "k",
    componentName: "chart",
    props: {
      id: "c",
      type: "candlestick",
      data: { labels: ["a"], candles: [{ open_price: 1, close_price: 2, lowest_price: 1, highest_price: 2 }] },
    },
    styles: { height: "320px", "min-height": "320px" },
    children: [],
  };
  const out = BuiltInRenderer.resolve(
    { componentName: "chart", attributes: virtualNode.props, extensions: { chart: { chart_type: "candlestick" } } },
    virtualNode
  ) as any;
  assert.equal(out.styles.height, "320px");
  assert.equal(out.styles["min-height"], "320px");
  assert.ok(!Object.values(out.styles).includes("240px"), "不应出现 240px 兜底");
});

test("StyleRuntime.applyStyles: 有自定义样式时丢弃 SDK 默认", () => {
  const rt = new StyleRuntime();
  const out = rt.applyStyles("button", { color: "red" });
  assert.deepEqual(out, { color: "red" });
  const fallback = rt.applyStyles("button", {});
  assert.ok(Object.keys(fallback).length > 0);
  assert.equal(fallback.color, "#fff");
});
