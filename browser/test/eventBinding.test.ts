import "./setup";
import { test } from "node:test";
import assert from "node:assert/strict";
import { BrowserRenderSDK } from "../src/index";
import { ServiceBridgeRequest } from "../src/types";

const flush = () => new Promise((resolve) => setTimeout(resolve, 0));

function contactLoopIr() {
  return {
    id: "root",
    type: "view",
    children: [
      {
        id: "contact-loop",
        type: "control",
        attributes: { expression: "{each: self.contact_list as contact}" },
        children: [
          {
            id: "contact-actions",
            type: "component",
            componentName: "button",
            attributes: { id: "view-contact", text: "View Emails" },
            events: {
              onClick: "handle_view_contact_emails($contact.id)",
            },
          },
        ],
      },
    ],
  };
}

test("循环事件绑定: 点击时使用对应循环项的 $contact.id 上下文", async () => {
  const calls: ServiceBridgeRequest[] = [];
  const sdk = new BrowserRenderSDK({
    contractVersion: "2.0.0",
    compatibilityProfileName: "strict",
    renderAdapterType: "dom",
    enableLocalExpressionEvaluation: true,
    enableFallbackSnapshot: true,
    serviceBridgeAdapter: {
      async call(request: ServiceBridgeRequest) {
        calls.push(request);
        return { isSuccess: true, returnData: {}, fallbackActionList: [] };
      },
    },
  });
  const container = document.createElement("div");
  document.body.appendChild(container);

  const contacts = [
    { id: "contact-1", name: "Ada" },
    { id: "contact-2", name: "Grace" },
  ];
  await sdk.loadSource({
    mclSourceText: JSON.stringify(contactLoopIr()),
    initialStateData: { contact_list: contacts },
  });
  await sdk.mountToContainer(container);

  const buttons = Array.from(container.querySelectorAll("button"));
  assert.equal(buttons.length, 2);

  buttons[0].click();
  await flush();
  buttons[1].click();
  await flush();

  assert.equal(calls.length, 2);
  assert.equal(calls[0].methodName, "handle_view_contact_emails($contact.id)");
  assert.deepEqual(calls[0].inputParameters.contact, contacts[0]);
  assert.equal(calls[1].methodName, "handle_view_contact_emails($contact.id)");
  assert.deepEqual(calls[1].inputParameters.contact, contacts[1]);

  sdk.destroy();
  container.remove();
});
