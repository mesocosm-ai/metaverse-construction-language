import "./setup";
import { test } from "node:test";
import assert from "node:assert/strict";
import { BrowserRenderSDK } from "../src/index";

/**
 * Renders a real compiled page end to end: a reference host compiles the
 * committed `examples/hello` Space, this package renders the returned IR into
 * jsdom, and a click is dispatched back through the host's invoke endpoint.
 *
 * The unit suite feeds hand-written IR, so this is the only test that proves
 * the renderer still speaks the contract the SDK actually emits. It needs a
 * running host and is skipped without one; `scripts/run_page_smoke.sh` starts
 * the host, exports `MCL_SMOKE_BASE_URL`, and runs this file.
 *
 *   scripts/run_page_smoke.sh
 */
const BASE_URL = process.env.MCL_SMOKE_BASE_URL ?? "";
const SPACE_ID = process.env.MCL_SMOKE_SPACE_ID ?? "hello";
const ROUTE = process.env.MCL_SMOKE_ROUTE ?? "/";

const flush = () => new Promise((resolve) => setTimeout(resolve, 0));

async function waitFor<T>(read: () => T | null | undefined, timeoutMs = 4000): Promise<T> {
  const started = Date.now();
  for (;;) {
    const value = read();
    if (value) return value;
    if (Date.now() - started > timeoutMs) {
      throw new Error("timed out waiting for a DOM condition");
    }
    await new Promise((resolve) => setTimeout(resolve, 10));
  }
}

test(
  "smoke: a compiled Space page renders and its button calls the host",
  { skip: BASE_URL === "" },
  async () => {
    const start = await (
      await fetch(`${BASE_URL}/api/space/spaces/${SPACE_ID}/runtime/start?route=${encodeURIComponent(ROUTE)}`)
    ).json();
    const page = await (
      await fetch(`${BASE_URL}/api/space/spaces/${SPACE_ID}/runtime/page?route=${encodeURIComponent(ROUTE)}`)
    ).json();
    assert.equal(page.found, true, "the host must compile the page");
    const artifact = page.artifact;
    assert.ok(artifact?.ir, "the compiled page must carry IR");

    const invocations: Array<Record<string, unknown>> = [];
    const sdk = new BrowserRenderSDK({
      contractVersion: start.contract_version,
      compatibilityProfileName: start.profile_name,
      renderAdapterType: "dom",
      runtimeSnapshotId: start.snapshot_id,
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

    // The heading and the initial state text come from the compiled page, so a
    // contract change that drops or renames a node fails here.
    const text = () => container.textContent ?? "";
    await waitFor(() => text().includes("Hello MCL"));
    await waitFor(() => text().includes("Ready"));

    // The button is the innermost element carrying the label; selecting by text
    // on the container would match the page wrapper, which has no handler.
    const button = (await waitFor(() =>
      Array.from(container.querySelectorAll("button")).find((element) =>
        (element.textContent ?? "").includes("Say hello"),
      ),
    )) as HTMLElement;

    const before = invocations.length;
    button.dispatchEvent(new Event("click", { bubbles: true, cancelable: true }));
    await waitFor(() => invocations.length === before + 1);
    assert.equal(invocations.length, before + 1, "the click must dispatch exactly one action");
    assert.equal(invocations[before].methodName, "say_hello");

    // The host's MCS method returns "Hello, MCL from MCS"; the page state picks
    // that up through the returned state patch.
    await waitFor(() => text().includes("Hello, MCL from MCS"));

    sdk.destroy();
    container.remove();
  },
);
