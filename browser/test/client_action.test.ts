import assert from "node:assert/strict";
import test from "node:test";

import { EventBridge } from "../src/runtime/EventBridge";
import { ViewStateStore } from "../src/runtime/ViewStateStore";
import { RenderKernel } from "../src/render/RenderKernel";
import { ExpressionEngine } from "../src/runtime/ExpressionEngine";
import type { ClientAction, ServiceBridgeAdapter } from "../src/types";


const oauthAction: ClientAction = {
  type: "START_MAIL_OAUTH",
  attemptId: "attempt-1",
  provider: "gmail",
  authorizationUrl: "https://accounts.google.com/o/oauth2/v2/auth?state=opaque",
  expiresAt: "2026-08-26T15:30:00Z",
};

const serviceBridge: ServiceBridgeAdapter = {
  call: async () => ({
    isSuccess: true,
    returnData: { oauth_status: "waiting_for_authorization" },
    fallbackActionList: [],
    clientActionList: [oauthAction],
  }),
};

test("OAuth actions never execute, including with an explicit user gesture", async () => {
  const executed: ClientAction[] = [];
  const bridge = new EventBridge(
    new ViewStateStore({}, "2.0.0"),
    "space-1",
    "2.0.0",
    () => "snapshot-1",
    serviceBridge,
    { execute: async (action) => { executed.push(action); } },
  );

  const backgroundResult = await bridge.triggerAction("poll:mail", "authorize_gmail", {}, {}, "req-bg", false);
  assert.equal(backgroundResult.isSuccess, false);
  assert.equal(backgroundResult.structuredError?.code, "MCP_AUTH_UI_REQUIRED");
  assert.equal(executed.length, 0);

  const clickResult = await bridge.triggerAction("authorize_gmail_button", "authorize_gmail", {}, {}, "req-click", true);
  assert.equal(clickResult.isSuccess, false);
  assert.equal(clickResult.structuredError?.code, "MCP_AUTH_UI_REQUIRED");
  assert.deepEqual(executed, []);
});

test("visible mail action fails closed when the host adapter is missing", async () => {
  const bridge = new EventBridge(
    new ViewStateStore({}, "2.0.0"),
    "space-1",
    "2.0.0",
    () => "snapshot-1",
    serviceBridge,
  );
  const result = await bridge.triggerAction("authorize_gmail_button", "authorize_gmail", {}, {}, "req-click", true);
  assert.equal(result.isSuccess, false);
  assert.equal(result.structuredError?.code, "MCP_AUTH_UI_REQUIRED");
});

test("credential forms are denied with either gesture value", async () => {
  for (const gesture of [false, true]) {
    const bridge = new EventBridge(new ViewStateStore({}, "2.0.0"), "s", "2.0.0", () => "snap", {
      call: async () => ({ isSuccess: true, returnData: {}, fallbackActionList: [], clientActionList: [
        { type: "OPEN_MAIL_CREDENTIAL_FORM", connectionAttemptId: "a", provider: "netease_163" },
      ] }),
    }, { execute: async () => { assert.fail("credential adapter must never execute"); } });
    const result = await bridge.triggerAction("button", "connect", {}, {}, "req", gesture);
    assert.equal(result.structuredError?.code, "MCP_AUTH_UI_REQUIRED");
    assert.equal(result.structuredError?.manage_path, "/plugins");
  }
});

test("ordinary business events retain data updates and gesture provenance", async () => {
  for (const gesture of [false, true]) {
    const bridge = new EventBridge(new ViewStateStore({}, "2.0.0"), "s", "2.0.0", () => "snap", {
      call: async (request) => {
        assert.equal(request.originatedFromUserGesture, gesture);
        return { isSuccess: true, returnData: { messages: ["hello"] }, fallbackActionList: [] };
      },
    });
    const result = await bridge.triggerAction("button", "search_messages", {}, {}, "req", gesture);
    assert.equal(result.isSuccess, true);
    assert.deepEqual(result.stateUpdate, { messages: ["hello"] });
  }
});

test("rendered events use event trust and missing events default to false", async () => {
  const gestures: boolean[] = [];
  const kernel = new RenderKernel(
    {} as any, new ViewStateStore({}, "2.0.0"), new ExpressionEngine(true),
    async (action) => { gestures.push(action.originatedFromUserGesture === true); return {}; },
  );
  const { virtualTree } = (kernel as any).renderTree({
    id: "search", type: "Component", componentName: "button", events: { onclick: "search_messages" },
  });
  await virtualTree.props.onclick(new Event("click"));
  await virtualTree.props.onclick();
  // Unit-test the trusted branch; real trusted events can only be created by the browser.
  await virtualTree.props.onclick({ isTrusted: true });
  assert.deepEqual(gestures, [false, false, true]);
});
