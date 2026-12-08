import "./setup";
import { test } from "node:test";
import assert from "node:assert/strict";
import { BrowserRenderSDK } from "../src/index";

/**
 * Click-level kanban PoC. Requires a running reference host that serves the
 * PoC Space (see `sdk/bench/kanban_poc.py --serve`):
 *
 *   MCL_POC_BASE_URL=http://127.0.0.1:8799 \
 *   MCL_POC_SPACE_ID=kanban-poc \
 *   node --require ts-node/register/transpile-only --test test/pocKanban.test.ts
 *
 * The test is skipped when no base URL is configured.
 */
const BASE_URL = process.env.MCL_POC_BASE_URL ?? "";
const SPACE_ID = process.env.MCL_POC_SPACE_ID ?? "kanban-poc";
const ROUTE = "/sub_pages/plan";

const flush = () => new Promise((resolve) => setTimeout(resolve, 0));

async function waitFor<T>(read: () => T | null | undefined, timeoutMs = 2000): Promise<T> {
  const started = Date.now();
  for (;;) {
    const value = read();
    if (value) return value;
    if (Date.now() - started > timeoutMs) {
      throw new Error("timed out waiting for DOM condition");
    }
    await new Promise((resolve) => setTimeout(resolve, 10));
  }
}

test(
  "kanban: click card opens detail and advancing refreshes the board",
  { skip: BASE_URL === "" },
  async () => {
    const start = await (await fetch(`${BASE_URL}/api/space/spaces/${SPACE_ID}/runtime/start?route=${encodeURIComponent(ROUTE)}`)).json();
    const page = await (await fetch(`${BASE_URL}/api/space/spaces/${SPACE_ID}/runtime/page?route=${encodeURIComponent(ROUTE)}`)).json();
    assert.equal(page.found, true);
    const artifact = page.artifact;

    const invocations: Array<Record<string, any>> = [];
    const sdk = new BrowserRenderSDK({
      contractVersion: start.contract_version,
      compatibilityProfileName: start.profile_name,
      renderAdapterType: "dom",
      runtimeSnapshotId: page.artifact ? start.snapshot_id : start.snapshot_id,
      enableLocalExpressionEvaluation: true,
      enableFallbackSnapshot: true,
      initialDataVersion: start.dataVersion,
      initialRoutePath: ROUTE,
      serviceBridgeAdapter: {
        call: async (request: any) => {
          invocations.push(request);
          const response = await fetch(`${BASE_URL}/api/space/spaces/${SPACE_ID}/runtime/invoke`, {
            method: "POST",
            headers: { "content-type": "application/json" },
            body: JSON.stringify({
              spaceId: SPACE_ID,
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
    document.body.appendChild(container);
    await sdk.loadSource({
      mclSourceText: JSON.stringify(artifact.ir),
      initialStateData: { ...(start.initial_state ?? {}), ...(artifact.initial_state ?? {}) },
      pageNamespace: artifact.page_namespace,
      styleText: artifact.style_text || start.style_text || "",
      serverDataKeys: start.data_keys ?? [],
      initialDataVersion: start.dataVersion,
    });
    await sdk.mountToContainer(container);
    await sdk.triggerAction({ componentId: "__page_init__", eventName: "init" });
    await flush();

    const cards = () => Array.from(container.querySelectorAll('[data-mcl-component="task_card"]')) as HTMLElement[];
    await waitFor(() => cards().length > 0);
    const card = cards()[0];
    const before = invocations.length;
    card.dispatchEvent(new Event("click", { bubbles: true, cancelable: true }));
    await waitFor(() => container.querySelector("#task_detail_modal"));
    assert.equal(invocations.length, before + 1, "card click must dispatch exactly one action");

    const nextButton = (await waitFor(() =>
      container.querySelector("#detail_task_next_btn"),
    )) as HTMLElement;
    const nextLabel = (nextButton.textContent ?? "").replace("→", "").trim();
    assert.ok(nextLabel.length > 0);
    const statusChip = () =>
      Array.from(
        container.querySelectorAll("#task_detail_modal [class]"),
      ).find((element) => String(element.className).includes("chip")) as HTMLElement | undefined;
    assert.ok(statusChip(), "detail modal must render a status chip");

    const beforeAdvance = invocations.length;
    nextButton.dispatchEvent(new Event("click", { bubbles: true, cancelable: true }));
    await flush();
    assert.equal(invocations.length, beforeAdvance + 1, "advance click must dispatch exactly one action");
    // The detail modal re-renders with the new status label.
    await waitFor(() => (statusChip()?.textContent ?? "").includes(nextLabel));

    sdk.destroy();
    container.remove();
  },
);
