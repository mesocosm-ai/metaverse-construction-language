import "./setup";
import { test } from "node:test";
import assert from "node:assert/strict";
import { BrowserRenderSDK } from "../src/index";

test("BrowserRenderSDK: SVG content from compiled IR replaces the default icon", async () => {
  const container = document.createElement("div");
  document.body.appendChild(container);

  const sdk = new BrowserRenderSDK({
    contractVersion: "2.0.0",
    compatibilityProfileName: "strict",
    enableLocalExpressionEvaluation: true,
    renderAdapterType: "dom",
  });
  await sdk.loadSource({
    mclSourceText: JSON.stringify({
      node_id: "root",
      node_type: "container",
      children: [
        {
          node_id: "status_icon",
          node_type: "component",
          component_name: "svg",
          attributes: { id: "status_icon", class: "icon" },
          svgContent: '<svg viewBox="0 0 24 24"><path d="M5 12l4 4L19 6"/></svg>',
        },
      ],
    }),
    pageNamespace: "mcl-test",
    styleText: ".mcl-test #status_icon { width: 24px; height: 24px; }",
  });
  await sdk.mountToContainer(container);

  const svg = container.querySelector("svg");
  assert.ok(svg, "compiled SVG markup should be mounted");
  assert.equal(container.textContent?.includes("💠"), false);

  sdk.destroy();
  container.remove();
});

test("BrowserRenderSDK: legacy snake_case SVG content also replaces the default icon", async () => {
  const container = document.createElement("div");
  document.body.appendChild(container);

  const sdk = new BrowserRenderSDK({
    contractVersion: "2.0.0",
    compatibilityProfileName: "strict",
    enableLocalExpressionEvaluation: true,
    renderAdapterType: "dom",
  });
  await sdk.loadSource({
    mclSourceText: JSON.stringify({
      node_id: "root",
      node_type: "container",
      children: [{
        node_id: "legacy_icon",
        node_type: "component",
        component_name: "svg",
        attributes: { id: "legacy_icon" },
        svg_content: '<svg viewBox="0 0 1 1"><circle cx="0.5" cy="0.5" r="0.5"/></svg>',
      }],
    }),
  });
  await sdk.mountToContainer(container);

  assert.ok(container.querySelector("svg"));
  assert.equal(container.textContent?.includes("💠"), false);

  sdk.destroy();
  container.remove();
});

test("BrowserRenderSDK: SVG icons can be used as clickable buttons", async () => {
  const container = document.createElement("div");
  document.body.appendChild(container);
  const calls: string[] = [];

  const sdk = new BrowserRenderSDK({
    contractVersion: "2.0.0",
    compatibilityProfileName: "strict",
    enableLocalExpressionEvaluation: true,
    renderAdapterType: "dom",
    serviceBridgeAdapter: {
      async call(request) {
        calls.push(request.methodName);
        return { isSuccess: true, returnData: {}, fallbackActionList: [] };
      },
    },
  });
  await sdk.loadSource({
    mclSourceText: JSON.stringify({
      node_id: "root",
      node_type: "container",
      children: [
        {
          node_id: "action_icon",
          node_type: "component",
          component_name: "svg",
          attributes: { id: "action_icon", class: "icon-btn" },
          events: { onClick: "open_detail" },
          svgContent: '<svg viewBox="0 0 24 24"><path d="M5 12l4 4L19 6"/></svg>',
        },
      ],
    }),
    pageNamespace: "mcl-test",
  });
  await sdk.mountToContainer(container);

  const icon = container.querySelector("svg");
  assert.ok(icon, "compiled SVG markup should be mounted");
  icon!.dispatchEvent(new Event("click", { bubbles: true }));
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.deepEqual(calls, ["open_detail"]);

  sdk.destroy();
  container.remove();
});
