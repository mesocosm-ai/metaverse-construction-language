import "./setup";
import { test } from "node:test";
import assert from "node:assert/strict";
import { BrowserRenderSDK } from "../src/index";

const ir = {
  id: "root",
  type: "view",
  children: [
    {
      id: "list",
      type: "container",
      attributes: { expression: "{each: $items as item}" },
      children: [
        {
          id: "row",
          type: "container",
          children: [
            {
              id: "label",
              type: "component",
              componentName: "text",
              textContent: "$item.title",
            },
            {
              id: "input",
              type: "component",
              componentName: "input",
              attributes: { id: "$item.id", value: "$item.title" },
            },
          ],
        },
      ],
    },
    {
      id: "detail",
      type: "container",
      attributes: { expression: "{when: self.show_detail}" },
      children: [
        { id: "detail_text", type: "component", componentName: "text", textContent: "detail" },
      ],
    },
    { id: "status", type: "component", componentName: "text", textContent: "$status" },
  ],
};

const items = (...titles: string[]) =>
  titles.map((title) => ({ id: title, title }));

async function mountSdk(initial: Record<string, any>) {
  const sdk = new BrowserRenderSDK({
    contractVersion: "2.0.0",
    compatibilityProfileName: "strict",
    renderAdapterType: "dom",
    runtimeSnapshotId: "snap-1",
    enableLocalExpressionEvaluation: true,
    enableFallbackSnapshot: true,
  });
  const container = document.createElement("div");
  document.body.appendChild(container);
  await sdk.loadSource({ mclSourceText: JSON.stringify(ir), initialStateData: initial });
  await sdk.mountToContainer(container);
  return { sdk, container };
}


test("inserting a list row keeps existing DOM nodes and focus", async () => {
  const { sdk, container } = await mountSdk({ items: items("a", "b", "c"), show_detail: false, status: "ready" });

  const inputB = container.querySelector("#b") as HTMLInputElement | null;
  assert.ok(inputB, "row b input must be mounted");
  inputB.focus();
  assert.equal(document.activeElement, inputB);

  sdk.updateState({ items: items("a", "x", "b", "c"), show_detail: false, status: "ready" });

  const rows = Array.from(container.querySelectorAll("input"));
  assert.equal(rows.length, 4, "one row was inserted");
  assert.equal(rows[0].id, "a");
  assert.equal(rows[1].id, "x");
  assert.equal(rows[2].id, "b");
  assert.equal(rows[3].id, "c");
  // The reused element is the very same DOM node, so focus/selection survived.
  assert.equal(rows[2], inputB);
  assert.equal(document.activeElement, inputB);

  sdk.destroy();
  container.remove();
});

test("removing a list row only detaches that row", async () => {
  const { sdk, container } = await mountSdk({ items: items("a", "b", "c"), show_detail: false, status: "ready" });

  const rowA = container.querySelector("#a") as HTMLElement;
  const rowC = container.querySelector("#c") as HTMLElement;

  sdk.updateState({ items: items("a", "c"), show_detail: false, status: "ready" });

  assert.equal(container.querySelector("#b"), null);
  assert.equal(container.querySelector("#a"), rowA);
  assert.equal(container.querySelector("#c"), rowC);

  sdk.destroy();
  container.remove();
});

test("toggling a conditional block reuses the surrounding tree", async () => {
  const { sdk, container } = await mountSdk({ items: items("a"), show_detail: false, status: "ready" });

  const inputA = container.querySelector("#a") as HTMLInputElement;
  assert.ok(inputA);

  sdk.updateState({ items: items("a"), show_detail: true, status: "ready" });
  assert.ok(container.textContent?.includes("detail"));

  sdk.updateState({ items: items("a"), show_detail: false, status: "ready" });
  assert.ok(!container.textContent?.includes("detail"));
  // The unrelated list subtree is preserved across the structural change.
  assert.equal(container.querySelector("#a"), inputA);

  sdk.destroy();
  container.remove();
});

test("text-only updates rewrite the text node in place", async () => {
  const { sdk, container } = await mountSdk({ items: items("a"), show_detail: false, status: "ready" });

  sdk.updateState({ items: items("a"), show_detail: false, status: "done" });

  assert.ok(container.textContent?.includes("done"));
  assert.ok(!container.textContent?.includes("ready"));

  sdk.destroy();
  container.remove();
});

test("replacing a keyless fallback UI with a real tree removes the stale DOM", async () => {
  const sdk = new BrowserRenderSDK({
    contractVersion: "2.0.0",
    compatibilityProfileName: "strict",
    renderAdapterType: "dom",
    runtimeSnapshotId: "snap-1",
    enableLocalExpressionEvaluation: true,
    enableFallbackSnapshot: true,
  });
  const container = document.createElement("div");
  document.body.appendChild(container);

  // Compiling invalid MCL leaves the runtime in the Error state and mounts a
  // keyless fallback tree (the real compiler error path).
  await sdk.loadSource({ mclSourceText: "not-json", initialStateData: {} });
  await sdk.mountToContainer(container);
  assert.ok(container.textContent?.includes("Rendering Error"));

  await sdk.loadSource({
    mclSourceText: JSON.stringify(ir),
    initialStateData: { items: items("a"), show_detail: false, status: "ready" },
  });

  assert.ok(!container.textContent?.includes("Rendering Error"), "fallback DOM must be removed");
  assert.equal(container.querySelector("#a")?.getAttribute("id"), "a");

  sdk.destroy();
  container.remove();
});
