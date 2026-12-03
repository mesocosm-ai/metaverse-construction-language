import "./setup";
import { test } from "node:test";
import assert from "node:assert/strict";
import { BrowserRenderSDK } from "../src/index";
import type {
  BrowserRenderSDKConfig,
  ServiceBridgeResponse,
} from "../src/types";

const staticButton = {
  id: "static_btn_node",
  type: "component",
  componentName: "button",
  attributes: { id: "static_btn", text: "Refresh" },
  events: { onClick: "refresh" },
};

const baseIr = {
  id: "root",
  type: "view",
  children: [
    staticButton,
    {
      id: "kpi_value_node",
      type: "component",
      componentName: "text",
      isBuiltIn: false,
      attributes: { id: "kpi_value" },
      textContent: "$kpi.x",
    },
    {
      id: "status_node",
      type: "component",
      componentName: "text",
      isBuiltIn: false,
      attributes: { id: "status_text" },
      textContent: "$error_text",
    },
    {
      id: "rows_loop",
      type: "loop",
      attributes: { expression: "{each: self.rows as row}" },
      children: [
        {
          id: "row_cell",
          type: "component",
          componentName: "text",
          isBuiltIn: false,
          attributes: { class: "cell" },
          textContent: "$row.name",
        },
      ],
    },
    {
      id: "chart_node",
      type: "component",
      componentName: "chart",
      attributes: { id: "chart", type: "line", data: "$chart" },
      extensions: { chart: { chart_type: "line" } },
    },
  ],
};

const baseState = {
  kpi: {},
  rows: [],
  chart: { labels: [], series: [] },
  error_text: "",
  loading: false,
  store_text: "",
};

function createSdk(overrides: Partial<BrowserRenderSDKConfig> = {}) {
  const sdk = new BrowserRenderSDK({
    contractVersion: "2.0.0",
    compatibilityProfileName: "strict",
    renderAdapterType: "dom",
    runtimeSnapshotId: "compiled-1",
    enableLocalExpressionEvaluation: true,
    enableFallbackSnapshot: true,
    viewIdentityKeys: ["view_mode"],
    initialDataVersion: 1,
    autoSkeleton: true,
    skeletonTimeoutMs: 0,
    serviceBridgeAdapter: {
      call: async (): Promise<ServiceBridgeResponse> => ({
        isSuccess: true,
        returnData: {},
        fallbackActionList: [],
      }),
    },
    ...overrides,
  });
  const container = document.createElement("div");
  document.body.appendChild(container);
  return { sdk, container };
}

async function mountBase(
  overrides: Partial<BrowserRenderSDKConfig> = {},
  ir: any = baseIr,
  state: Record<string, any> = baseState,
) {
  const { sdk, container } = createSdk(overrides);
  const loaded = await sdk.loadSource({
    mclSourceText: JSON.stringify(ir),
    initialStateData: state,
  });
  assert.equal(loaded._status, "Ideal");
  await sdk.mountToContainer(container);
  return { sdk, container };
}

function cleanup(sdk: BrowserRenderSDK, container: HTMLElement) {
  sdk.destroy();
  container.remove();
}

test("首帧渲染静态结构并为未就绪数据生成占位", async () => {
  const { sdk, container } = await mountBase();
  try {
    assert.ok(container.querySelector("#static_btn"), "静态按钮应出现在首帧");
    assert.ok(
      container.querySelector('#kpi_value [data-mcl-skeleton="text"]'),
      "未就绪的 Dict 文本应生成文本占位",
    );
    assert.equal(
      container.querySelector('#status_text [data-mcl-skeleton]'),
      null,
      "标量状态文本不应生成占位",
    );
    assert.equal(
      container.querySelectorAll('[data-mcl-skeleton="row"]').length,
      5,
      "空列表默认生成 5 行占位",
    );
    assert.ok(
      container.querySelector('[data-mcl-skeleton="chart"]'),
      "空 chart data 应生成图表占位",
    );
    assert.equal(sdk.getDataPhase(), "loading");
    assert.equal(container.getAttribute("aria-busy"), "true");
    assert.ok(container.hasAttribute("inert"));
  } finally {
    cleanup(sdk, container);
  }
});

test("数据返回后占位替换为真实内容且静态 DOM 引用不变", async () => {
  const { sdk, container } = await mountBase();
  try {
    const staticButtonEl = container.querySelector("#static_btn");
    assert.ok(staticButtonEl);
    sdk.updateState({
      kpi: { x: "42" },
      rows: [{ name: "A" }, { name: "B" }],
      chart: { labels: ["Mon"], series: [{ name: "clicks", values: [3] }] },
    });
    assert.equal(container.querySelector("#static_btn"), staticButtonEl, "静态节点应复用");
    assert.equal(
      container.querySelector('#kpi_value [data-mcl-skeleton]'),
      null,
      "真实值到达后文本占位应消失",
    );
    assert.equal(container.querySelector("#kpi_value")?.textContent, "42");
    assert.equal(container.querySelectorAll('[data-mcl-skeleton="row"]').length, 0);
    assert.equal(container.querySelectorAll(".cell").length, 2);
    assert.equal(
      container.querySelector('[data-mcl-skeleton="chart"]'),
      null,
      "chart 占位应消失",
    );
    assert.equal(container.querySelector("#chart")?.getAttribute("data-mcl-chart"), "true");
  } finally {
    cleanup(sdk, container);
  }
});

test("列表行数与骨架开关支持显式覆盖", async () => {
  const ir = {
    id: "root",
    type: "view",
    children: [
      {
        id: "rows_loop",
        type: "loop",
        attributes: { expression: "{each: self.rows as row}", skeleton_rows: 2 },
        children: [
          {
            id: "row_cell",
            type: "component",
            componentName: "text",
            isBuiltIn: false,
            attributes: { class: "cell" },
            textContent: "$row.name",
          },
        ],
      },
      {
        id: "off_node",
        type: "component",
        componentName: "text",
        isBuiltIn: false,
        attributes: { id: "off_text", skeleton: "off" },
        textContent: "$kpi.x",
      },
      {
        id: "forced_node",
        type: "component",
        componentName: "text",
        isBuiltIn: false,
        attributes: { id: "forced_text", skeleton: "text" },
        textContent: "$store_text",
      },
    ],
  };
  const { sdk, container } = await mountBase({}, ir);
  try {
    assert.equal(container.querySelectorAll('[data-mcl-skeleton="row"]').length, 2);
    assert.equal(
      container.querySelector('#off_text [data-mcl-skeleton]'),
      null,
      "skeleton: off 应关闭占位",
    );
    assert.ok(
      container.querySelector('#forced_text [data-mcl-skeleton="text"]'),
      "skeleton: text 应强制标量占位",
    );
    assert.equal(
      JSON.stringify(container.innerHTML).includes("skeleton_rows"),
      false,
      "保留属性不应进入 DOM",
    );
  } finally {
    cleanup(sdk, container);
  }
});

test("媒体绑定未就绪时显示媒体占位，URL 到达后升级为 img", async () => {
  const ir = {
    id: "root",
    type: "view",
    children: [
      {
        id: "photo_node",
        type: "component",
        componentName: "img",
        attributes: { id: "photo", url: "$photo" },
      },
    ],
  };
  const { sdk, container } = await mountBase({}, ir, { photo: "" });
  try {
    assert.ok(container.querySelector('[data-mcl-skeleton="media"]'));
    sdk.updateState({ photo: "https://example.com/a.png" });
    assert.equal(container.querySelector('[data-mcl-skeleton="media"]'), null);
    assert.equal(container.querySelector("#photo")?.tagName, "IMG");
  } finally {
    cleanup(sdk, container);
  }
});

test("init 成功结束后自动进入 ready 并移除加载属性", async () => {
  const bridge = {
    call: async (): Promise<ServiceBridgeResponse> => ({
      isSuccess: true,
      returnData: { kpi: { x: "9" } },
      fallbackActionList: [],
    }),
  };
  const { sdk, container } = await mountBase({ serviceBridgeAdapter: bridge });
  try {
    assert.equal(sdk.getDataPhase(), "loading");
    const result = await sdk.triggerAction({
      componentId: "__page_init__",
      eventName: "init",
    });
    assert.equal(result._error, undefined);
    assert.equal(sdk.getDataPhase(), "ready");
    assert.equal(container.hasAttribute("inert"), false);
    assert.equal(container.getAttribute("aria-busy"), null);
    assert.equal(container.querySelector("#kpi_value")?.textContent, "9");
    assert.equal(container.querySelector('[data-mcl-skeleton="text"]'), null);
  } finally {
    cleanup(sdk, container);
  }
});

test("METHOD_NOT_FOUND 也会结束 skeleton 阶段", async () => {
  const bridge = {
    call: async (): Promise<ServiceBridgeResponse> => ({
      isSuccess: false,
      structuredError: { code: "METHOD_NOT_FOUND", message: "Method not found" },
      fallbackActionList: [],
    }),
  };
  const { sdk, container } = await mountBase({ serviceBridgeAdapter: bridge });
  try {
    const result = await sdk.triggerAction({
      componentId: "__page_init__",
      eventName: "init",
    });
    assert.equal(result._error?.code, "METHOD_NOT_FOUND");
    assert.equal(sdk.getDataPhase(), "ready");
    assert.equal(container.querySelector('[data-mcl-skeleton]'), null);
  } finally {
    cleanup(sdk, container);
  }
});

test("skeletonTimeoutMs 超时后强制结束 skeleton 阶段", async () => {
  const { sdk, container } = await mountBase({ skeletonTimeoutMs: 25 });
  try {
    assert.equal(sdk.getDataPhase(), "loading");
    await new Promise<void>((resolve) => setTimeout(resolve, 80));
    assert.equal(sdk.getDataPhase(), "ready");
    assert.equal(container.hasAttribute("inert"), false);
    assert.equal(container.querySelector('[data-mcl-skeleton]'), null);
  } finally {
    cleanup(sdk, container);
  }
});

test("autoSkeleton 默认关闭时不产生占位", async () => {
  const { sdk, container } = await mountBase({ autoSkeleton: false });
  try {
    assert.equal(sdk.getDataPhase(), "ready");
    assert.equal(container.querySelector('[data-mcl-skeleton]'), null);
  } finally {
    cleanup(sdk, container);
  }
});

test("onFirstRender 在首个元素挂载后触发一次并按 loadSource 周期重置", async () => {
  let calls = 0;
  const { sdk, container } = createSdk({ onFirstRender: () => { calls += 1; } });
  try {
    assert.equal(calls, 0, "挂载前不应触发");
    await sdk.loadSource({
      mclSourceText: JSON.stringify(baseIr),
      initialStateData: baseState,
    });
    assert.equal(calls, 0, "无容器时 loadSource 不应触发");
    await sdk.mountToContainer(container);
    assert.equal(calls, 1, "首个元素挂载后应触发一次");
    await sdk.loadSource({
      mclSourceText: JSON.stringify(baseIr),
      initialStateData: baseState,
    });
    assert.equal(calls, 2, "新的 loadSource 周期应再次触发");
  } finally {
    cleanup(sdk, container);
  }
});

test("尚未编译时挂载 Loading 兜底不会触发 onFirstRender", async () => {
  let calls = 0;
  const { sdk, container } = createSdk({ onFirstRender: () => { calls += 1; } });
  try {
    await sdk.mountToContainer(container);
    assert.equal(calls, 0);
    assert.match(container.innerHTML, /Loading/);
  } finally {
    cleanup(sdk, container);
  }
});

test("loading 阶段的 Agent 视图导出不包含骨架节点", async () => {
  const { sdk, container } = await mountBase();
  try {
    const exported = JSON.stringify(sdk.getSnapshot().viewExport);
    assert.equal(exported.includes("mcl-skeleton"), false);
  } finally {
    cleanup(sdk, container);
  }
});

test("ThemeInjector 注入独立的骨架样式", async () => {
  const { sdk, container } = await mountBase();
  try {
    const style = document.getElementById("mcl-v2-skeleton-styles");
    assert.ok(style);
    assert.match(style?.textContent ?? "", /\.mcl-skeleton/);
    assert.match(style?.textContent ?? "", /prefers-reduced-motion/);
  } finally {
    cleanup(sdk, container);
  }
});
