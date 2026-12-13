/**
 * Render-pipeline benchmark for the MCL browser runtime.
 *
 * Fixture: ~647KB page state, ~1800 virtual nodes (6 static sections + 6 `each`
 * lists + a button). Measures the paths that dominated the original jank:
 * full-state hand-off, a burst of streaming interim state events, snapshot
 * reads, and a list insertion (structural patch).
 *
 *   cd browser
 *   npm run bench:render
 *
 * Numbers are useful for before/after comparisons on the same machine; see
 * `docs/runtime-v2-baseline.zh.md` and `docs/renderer-adapter-contract.zh.md`
 * for the recorded baselines.
 */
import "../test/setup";
import { BrowserRenderSDK } from "../src/index";
import type { InterimStateEvent } from "../src/types";

const now = () => performance.now();

function makeState(listCount: number, heavyCount: number) {
  const pad = (seed: number) => `entry-${seed}-` + "x".repeat(1900);
  const items = Array.from({ length: listCount }, (_, i) => ({
    id: `item-${i}`,
    title: `Item ${i}`,
    value: i * 3,
    text: pad(i),
    meta: { a: i, b: `b-${i}` },
  }));
  const content_entries = Array.from({ length: heavyCount }, (_, i) => ({
    id: `entry-${i}`,
    title: `Entry ${i}`,
    body: pad(i),
    tags: [`t${i % 7}`, `t${i % 11}`],
    stats: { views: i * 2, score: i / 3 },
  }));
  const reports = Array.from({ length: 60 }, (_, i) => ({ id: `r-${i}`, summary: pad(i + 1000) }));
  return {
    items,
    content_entries,
    reports,
    selected_id: "item-1",
    loading: false,
    filter: "all",
    detail: { id: "entry-1", body: pad(1) },
  };
}

function makeIr(listCount: number) {
  const staticSection = (section: number) => ({
    id: `section_${section}`,
    type: "container",
    children: [
      ...Array.from({ length: 6 }, (_, i) => ({
        id: `s${section}_title_${i}`,
        type: "component",
        componentName: "text",
        textContent: `$items.${i % listCount}.title`,
        styles: { color: "#333", "font-size": "14px" },
      })),
      ...Array.from({ length: 3 }, (_, i) => ({
        id: `s${section}_cond_${i}`,
        type: "component",
        componentName: "container",
        attributes: { expression: `{when: self.filter == 'all'}` },
        children: [
          {
            id: `s${section}_cond_${i}_text`,
            type: "component",
            componentName: "text",
            textContent: "$selected_id",
          },
        ],
      })),
    ],
  });

  const loopSection = (section: number) => ({
    id: `loop_${section}`,
    type: "component",
    componentName: "container",
    attributes: { expression: "{each: $items as item}" },
    children: [
      {
        id: `loop_${section}_row`,
        type: "container",
        children: [
          { id: `loop_${section}_title`, type: "component", componentName: "text", textContent: "$item.title" },
          { id: `loop_${section}_value`, type: "component", componentName: "text", textContent: "{{item.value}}" },
          { id: `loop_${section}_meta`, type: "component", componentName: "text", textContent: "$item.meta.b" },
        ],
      },
    ],
  });

  return {
    id: "root",
    type: "view",
    children: [
      ...Array.from({ length: 6 }, (_, i) => staticSection(i)),
      ...Array.from({ length: 6 }, (_, i) => loopSection(i)),
      {
        id: "run",
        type: "component",
        componentName: "button",
        attributes: { id: "run_button", text: "Run" },
        events: { onClick: "load" },
      },
    ],
  };
}

async function run(label: string) {
  const state = makeState(30, 240);
  const stateBytes = JSON.stringify(state).length;
  const ir = makeIr(30);
  let emit: ((event: InterimStateEvent) => void) | null = null;

  const sdk = new BrowserRenderSDK({
    contractVersion: "2.0.0",
    compatibilityProfileName: "strict",
    renderAdapterType: "dom",
    runtimeSnapshotId: "snap-1",
    enableLocalExpressionEvaluation: true,
    enableFallbackSnapshot: true,
    serviceBridgeAdapter: {
      call: async (_request, onState) => {
        emit = onState ?? null;
        return new Promise((resolve) => {
          setTimeout(() => resolve({
            isSuccess: true,
            returnData: { ...state, loading: false },
            fallbackActionList: [],
            streamed: true,
          }), 0);
        });
      },
    },
  });

  const container = document.createElement("div");
  document.body.appendChild(container);

  const t0 = now();
  await sdk.loadSource({ mclSourceText: JSON.stringify(ir), initialStateData: state });
  await sdk.mountToContainer(container);
  const mountMs = now() - t0;

  // 1) full-state updates (data refresh path)
  const fullUpdates = 30;
  const updateSamples: number[] = [];
  for (let i = 0; i < fullUpdates; i += 1) {
    const next = { ...state, selected_id: `item-${i}`, detail: { id: `entry-${i}`, body: "y".repeat(1900) } };
    const started = now();
    sdk.updateState(next);
    updateSamples.push(now() - started);
  }
  updateSamples.sort((a, b) => a - b);
  const updateMs = updateSamples[Math.floor(updateSamples.length / 2)];

  // 2) streaming interim burst inside one action
  const buttonKey = container.querySelector("#run_button")!.getAttribute("data-mcl-instance-key")!;
  const action = sdk.triggerAction({ componentId: buttonKey, eventName: "load" });
  const burst = 40;
  const t2 = now();
  for (let i = 0; i < burst; i += 1) {
    emit?.({
      requestId: "r1",
      eventSequence: i + 1,
      snapshotId: "snap-1",
      rootKey: i % 2 === 0 ? "content_entries" : "items",
      value: i % 2 === 0 ? state.content_entries : state.items,
      deleted: false,
    });
  }
  const burstMs = (now() - t2) / burst;
  await action;

  // 3) structural change: insert one list item (this used to rebuild the whole tree)
  const observerRecords = { added: 0, removed: 0 };
  const observer = new (window as any).MutationObserver((records: any[]) => {
    for (const record of records) {
      observerRecords.added += record.addedNodes.length;
      observerRecords.removed += record.removedNodes.length;
    }
  });
  observer.observe(container, { childList: true, subtree: true });
  const insertSamples: number[] = [];
  for (let i = 0; i < 5; i += 1) {
    const started = now();
    sdk.updateState({
      ...state,
      items: [
        ...state.items,
        { id: `item-new-${i}`, title: `New ${i}`, value: i, text: "n", meta: { a: i, b: "b" } },
      ],
    });
    insertSamples.push(now() - started);
  }
  insertSamples.sort((a, b) => a - b);
  const listInsertMs = insertSamples[2];
  await new Promise<void>((resolve) => setTimeout(resolve, 0));
  observer.disconnect();

  // 4) readers
  const snapProbe = sdk.getSnapshot();
  const snapshotBytes = JSON.stringify(snapProbe.pageStore.pageState).length;
  const t3 = now();
  for (let i = 0; i < 20; i += 1) sdk.getSnapshot();
  const snapshotMs = (now() - t3) / 20;

  sdk.destroy();
  container.remove();

  console.log(
    JSON.stringify({
      label,
      stateKB: Math.round(stateBytes / 1024),
      nodes: JSON.stringify(ir).length,
      mountMs: +mountMs.toFixed(1),
      updateMsPerOp: +updateMs.toFixed(2),
      interimBurstMsPerEvent: +burstMs.toFixed(2),
      snapshotMsPerCall: +snapshotMs.toFixed(2),
      snapshotKB: Math.round(snapshotBytes / 1024),
      listInsertMs: +listInsertMs.toFixed(2),
      mutationsAdded: observerRecords.added,
      mutationsRemoved: observerRecords.removed,
    }),
  );
}

run("bench").then(() => process.exit(0)).catch((error) => {
  console.error(error);
  process.exit(1);
});
