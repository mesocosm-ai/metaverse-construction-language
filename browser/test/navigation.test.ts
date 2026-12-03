import "./setup";
import { test } from "node:test";
import assert from "node:assert/strict";
import { BrowserRenderSDK } from "../src/index";
import { isInternalHref, resolveInternalHref } from "../src/runtime/internalLink";
import type { NavigationTarget } from "../src/types";

function pageIr(href: string) {
  return {
    id: "root",
    type: "view",
    children: [
      {
        id: "open-kb",
        type: "component",
        componentName: "link_button",
        attributes: { id: "open-kb", href, text: "打开知识库" },
      },
    ],
  };
}

function makeSdk(navigations: NavigationTarget[]) {
  return new BrowserRenderSDK({
    contractVersion: "2.0.0",
    compatibilityProfileName: "strict",
    renderAdapterType: "dom",
    enableLocalExpressionEvaluation: true,
    enableFallbackSnapshot: true,
    initialRoutePath: "/sub_pages/kb",
    initialRouteQuery: { id: "n1" },
    navigationAdapter: {
      navigate(target: NavigationTarget) {
        navigations.push(target);
      },
    },
  });
}

test("内部链接被宿主拦截为页面导航", async () => {
  const navigations: NavigationTarget[] = [];
  const sdk = makeSdk(navigations);
  const container = document.createElement("div");
  document.body.appendChild(container);
  await sdk.loadSource({ mclSourceText: JSON.stringify(pageIr("/sub_pages/kb/detail?id=n2")) });
  await sdk.mountToContainer(container);

  const anchor = container.querySelector("a") as HTMLAnchorElement;
  assert.ok(anchor);
  assert.equal(anchor.getAttribute("data-mcl-link"), "internal");
  anchor.dispatchEvent(new Event("click", { bubbles: true, cancelable: true }));

  assert.deepEqual(navigations, [{ path: "/sub_pages/kb/detail", query: { id: "n2" }, replace: false }]);
});

test("外链不经过页面导航适配器", async () => {
  const navigations: NavigationTarget[] = [];
  const sdk = makeSdk(navigations);
  const container = document.createElement("div");
  document.body.appendChild(container);
  await sdk.loadSource({ mclSourceText: JSON.stringify(pageIr("https://example.com/docs")) });
  await sdk.mountToContainer(container);

  const anchor = container.querySelector("a") as HTMLAnchorElement;
  assert.equal(anchor.getAttribute("data-mcl-link"), "external");
  anchor.dispatchEvent(new Event("click", { bubbles: true, cancelable: true }));
  assert.deepEqual(navigations, []);
});

test("route 与 navigate/back 共享宿主适配器", async () => {
  const navigations: NavigationTarget[] = [];
  const sdk = makeSdk(navigations);
  assert.deepEqual(sdk.getRoute(), { path: "/sub_pages/kb", query: { id: "n1" } });
  sdk.setRoute("/reports/monthly", { month: "2026-01" });
  assert.deepEqual(sdk.getRoute(), { path: "/reports/monthly", query: { month: "2026-01" } });
  sdk.navigate("/sub_pages/kb", { id: "n9" }, true);
  sdk.goBack();
  assert.deepEqual(navigations, [
    { path: "/sub_pages/kb", query: { id: "n9" }, replace: true },
    { path: "/reports/monthly", back: true },
  ]);
});

test("链接解析工具区分内部与外链", () => {
  assert.equal(isInternalHref("/sub_pages/kb"), true);
  assert.equal(isInternalHref("//cdn.example.com/x"), false);
  assert.equal(isInternalHref("mailto:a@b.c"), false);
  assert.equal(isInternalHref("./relative"), false);
  assert.deepEqual(resolveInternalHref("/a/b?x=1&y=%E4%B8%AD"), {
    path: "/a/b",
    query: { x: "1", y: "中" },
  });
  assert.equal(resolveInternalHref("https://example.com"), null);
});

test("方法返回的 navigate 客户端动作交给宿主执行", async () => {
  const navigations: NavigationTarget[] = [];
  const sdk = new BrowserRenderSDK({
    contractVersion: "2.0.0",
    compatibilityProfileName: "strict",
    renderAdapterType: "dom",
    enableLocalExpressionEvaluation: true,
    enableFallbackSnapshot: true,
    initialRoutePath: "/sub_pages/kb",
    navigationAdapter: {
      navigate(target: NavigationTarget) {
        navigations.push(target);
      },
    },
    serviceBridgeAdapter: {
      async call() {
        return {
          isSuccess: true,
          returnData: {},
          fallbackActionList: [],
          clientActionList: [
            { type: "navigate", path: "/sub_pages/kb/detail", query: { id: "n7" }, replace: false },
          ],
        } as any;
      },
    },
  });
  const container = document.createElement("div");
  document.body.appendChild(container);
  await sdk.loadSource({ mclSourceText: JSON.stringify(pageIr("/sub_pages/kb")) });
  await sdk.mountToContainer(container);

  const result = await sdk.triggerAction({
    componentId: "open-kb",
    eventName: "open_detail",
  } as any);
  assert.deepEqual(navigations, [{ path: "/sub_pages/kb/detail", query: { id: "n7" }, replace: false }]);
  assert.equal(result._error, undefined);
});

test("授权类客户端动作仍然交给 MCP 授权流程", async () => {
  const sdk = new BrowserRenderSDK({
    contractVersion: "2.0.0",
    compatibilityProfileName: "strict",
    renderAdapterType: "dom",
    enableLocalExpressionEvaluation: true,
    enableFallbackSnapshot: true,
    serviceBridgeAdapter: {
      async call() {
        return {
          isSuccess: true,
          returnData: {},
          fallbackActionList: [],
          clientActionList: [
            { type: "START_MAIL_OAUTH", attemptId: "a1", provider: "gmail", authorizationUrl: "https://x", expiresAt: "" },
          ],
        } as any;
      },
    },
  });
  const container = document.createElement("div");
  document.body.appendChild(container);
  await sdk.loadSource({ mclSourceText: JSON.stringify(pageIr("/sub_pages/kb")) });
  await sdk.mountToContainer(container);

  const result = await sdk.triggerAction({ componentId: "open-kb", eventName: "open_detail" } as any);
  assert.equal((result._error as any)?.code, "MCP_AUTH_UI_REQUIRED");
});
