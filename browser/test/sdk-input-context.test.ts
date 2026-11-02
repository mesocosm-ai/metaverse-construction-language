import "./setup";
import { test } from "node:test";
import assert from "node:assert/strict";
import { JSDOM } from "jsdom";
import { BrowserRenderSDK } from "../src/index";
import { ServiceBridgeRequest } from "../src/types";
import { ViewStateStore } from "../src/runtime/ViewStateStore";
import { DOMRendererAdapter } from "../src/render/RendererAdapter";

const flush = () => new Promise((resolve) => setTimeout(resolve, 0));

test("iframe 跨 Window 渲染: textarea 必须同步 value property 而不只是 attribute", () => {
  const foreignDom = new JSDOM("<!DOCTYPE html><html><body></body></html>");
  const container = foreignDom.window.document.createElement("div") as unknown as HTMLElement;
  const adapter = new DOMRendererAdapter();
  adapter.mount(container, {
    tag: "textarea",
    key: "note-body",
    instanceKey: "note-body",
    componentName: "textarea",
    props: {
      id: "note_content_input",
      value: "## 标题1\n### 标题2\n正文正文",
      input_context: "## 标题1\n### 标题2\n正文正文",
      placeholder: "请输入正文",
    },
    styles: {},
    children: [],
  });

  const textarea = container.querySelector("textarea") as HTMLTextAreaElement | null;
  assert.ok(textarea);
  assert.equal(textarea.getAttribute("value"), "## 标题1\n### 标题2\n正文正文");
  assert.equal(textarea.value, "## 标题1\n### 标题2\n正文正文");
  adapter.unmount();
  foreignDom.window.close();
});

test("条件组件卸载后清理瞬时输入状态，重新挂载可加载最新服务端值", () => {
  const store = new ViewStateStore({}, "2.0.0");
  store.writeComponentState("note-body", { input_context: "旧笔记内容" }, "用户输入", "req-1");
  assert.equal(store.getComponentState("note-body").input_context, "旧笔记内容");

  store.pruneComponentState([]);

  assert.deepEqual(store.getComponentState("note-body"), {});
});

test("笔记详情切换到编辑态时，textarea 加载服务端返回的正文", async () => {
  const calls: ServiceBridgeRequest[] = [];
  const sdk = new BrowserRenderSDK({
    contractVersion: "2.0.0",
    compatibilityProfileName: "x",
    renderAdapterType: "dom",
    enableLocalExpressionEvaluation: true,
    enableFallbackSnapshot: true,
    serviceBridgeAdapter: {
      async call(request: ServiceBridgeRequest) {
        calls.push(request);
        return {
          isSuccess: true,
          returnData: {
            page: "detail",
            preview_mode: false,
            preview_label: "预览",
            preview_content: "第一行\n第二行",
            edit_content: "第一行\n第二行",
          },
          fallbackActionList: [],
        };
      },
    },
  });
  const detailEditorIr = {
    id: "root",
    type: "view",
    children: [
      {
        id: "edit_button_condition",
        type: "component",
        attributes: { expression: "{when: self.preview_mode}" },
        children: [
          {
            id: "toggle_preview_btn",
            type: "component",
            componentName: "button",
            attributes: { id: "toggle_preview_btn", text: "$self.preview_label" },
            events: { onClick: "toggle_preview" },
          },
        ],
      },
      {
        id: "edit_body_condition",
        type: "component",
        attributes: { expression: "{when: not self.preview_mode}" },
        children: [
          {
            id: "note_content_input",
            type: "component",
            componentName: "textarea",
            attributes: {
              id: "note_content_input",
              value: "$self.edit_content",
              rows: 18,
              wrap: "soft",
            },
          },
        ],
      },
      {
        id: "preview_body_condition",
        type: "component",
        attributes: { expression: "{when: self.preview_mode}" },
        children: [
          {
            id: "preview_content",
            type: "component",
            componentName: "text",
            attributes: { id: "preview_content" },
            textContent: "$self.preview_content",
          },
        ],
      },
    ],
  };
  const container = document.createElement("div");
  document.body.appendChild(container);
  await sdk.loadSource({
    mclSourceText: JSON.stringify(detailEditorIr),
    initialStateData: {
      page: "detail",
      preview_mode: true,
      preview_label: "编辑",
      preview_content: "第一行\n第二行",
      edit_content: "第一行\n第二行",
    },
  });
  await sdk.mountToContainer(container);

  assert.equal(container.querySelector("textarea"), null);
  const editButton = container.querySelector("#toggle_preview_btn") as HTMLButtonElement | null;
  assert.ok(editButton, "详情态应显示编辑按钮");
  editButton.click();
  await flush();

  assert.equal(calls.length, 1);
  const textarea = container.querySelector("#note_content_input") as HTMLTextAreaElement | null;
  assert.ok(textarea, "编辑态应挂载 textarea");
  assert.equal(textarea.value, "第一行\n第二行");
  assert.equal(sdk.getViewComponent("note_content_input")?.input_context, "第一行\n第二行");
  sdk.destroy();
});

const irTree = {
  id: "root",
  type: "view",
  children: [
    {
      id: "keyword",
      type: "component",
      componentName: "input",
      attributes: {
        id: "keyword",
        value: "$self.keyword_value",
        placeholder: "请输入关键词",
      },
      events: { onInput: "capture" },
    },
    {
      id: "sel",
      type: "component",
      componentName: "select",
      attributes: {
        id: "sel",
        options: [
          { label: "全部平台", value: "" },
          { label: "X", value: "x" },
        ],
        value: "$self.sel_value",
      },
      events: { onChange: "capture" },
    },
    {
      id: "rd",
      type: "component",
      componentName: "radio",
      attributes: {
        id: "rd",
        options: [
          { label: "A", value: 1 },
          { label: "B", value: 2 },
        ],
        "默认选中项": 2,
      },
      events: { onChange: "capture" },
    },
    {
      id: "cb",
      type: "component",
      componentName: "checkbox",
      attributes: {
        id: "cb",
        options: [
          { label: "X", value: 10 },
          { label: "Y", value: 20 },
        ],
        "默认选中项": [10],
      },
      events: { onChange: "capture" },
    },
    {
      id: "body",
      type: "component",
      componentName: "textarea",
      attributes: {
        id: "body",
        value: "$self.body_value",
        rows: 8,
        wrap: "soft",
      },
      events: { onInput: "capture" },
    },
    {
      id: "save",
      type: "component",
      componentName: "button",
      attributes: {
        id: "save",
        text: "保存",
      },
      events: { onClick: "save_form" },
    },
  ],
};

function createSdk(): { sdk: BrowserRenderSDK; calls: ServiceBridgeRequest[] } {
  const calls: ServiceBridgeRequest[] = [];
  const sdk = new BrowserRenderSDK({
    contractVersion: "2.0.0",
    compatibilityProfileName: "x",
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
  return { sdk, calls };
}

test("input: 首屏值与输入事件通过 input_context 同步", async () => {
  const { sdk, calls } = createSdk();
  const container = document.createElement("div");
  document.body.appendChild(container);
  await sdk.loadSource({
    mclSourceText: JSON.stringify(irTree),
    initialStateData: { keyword_value: "初始关键词" },
  });
  await sdk.mountToContainer(container);

  const input = container.querySelector('input[data-mcl-component="input"]') as HTMLInputElement | null;
  assert.ok(input, "input 应渲染为原生单行输入");
  assert.equal(input.value, "初始关键词");

  input.value = "更新关键词";
  input.dispatchEvent(new window.Event("input", { bubbles: true }));
  await flush();

  assert.equal(calls.length, 1);
  const request = calls[0];
  assert.equal(request.methodName, "capture");
  assert.equal(request.componentContextMap["keyword"].input_context, "更新关键词");
  assert.equal(request.inputParameters.input_context, "更新关键词");
  assert.equal(sdk.getViewComponent("keyword")?.value, "更新关键词");
  sdk.destroy();
});

test("外部保存按钮: 未编辑的 input/textarea 也提交当前可见初始值", async () => {
  const { sdk, calls } = createSdk();
  const container = document.createElement("div");
  document.body.appendChild(container);
  await sdk.loadSource({
    mclSourceText: JSON.stringify(irTree),
    initialStateData: {
      keyword_value: "未编辑标题",
      body_value: "第一行\n第二行",
    },
  });
  await sdk.mountToContainer(container);

  const button = container.querySelector("#save") as HTMLButtonElement | null;
  assert.ok(button, "保存按钮应渲染");
  button.click();
  await flush();

  assert.equal(calls.length, 1);
  const request = calls[0];
  assert.equal(request.methodName, "save_form");
  assert.equal(request.componentContextMap["keyword"].input_context, "未编辑标题");
  assert.equal(request.componentContextMap["body"].input_context, "第一行\n第二行");
  sdk.destroy();
});

test("首屏: select 初始选中态正确(option.selected)", async () => {
  const { sdk } = createSdk();
  const container = document.createElement("div");
  document.body.appendChild(container);
  await sdk.loadSource({
    mclSourceText: JSON.stringify(irTree),
    initialStateData: { sel_value: "x" },
  });
  await sdk.mountToContainer(container);
  const select = container.querySelector("select") as HTMLSelectElement | null;
  assert.ok(select, "select 应渲染");
  assert.equal(select.value, "x");
  sdk.destroy();
});

test("onChange 提交: select 的 input_context/parameters 是原始 value(字符串)", async () => {
  const { sdk, calls } = createSdk();
  const container = document.createElement("div");
  document.body.appendChild(container);
  await sdk.loadSource({ mclSourceText: JSON.stringify(irTree) });
  await sdk.mountToContainer(container);
  const select = container.querySelector("select") as HTMLSelectElement;
  select.value = "x";
  select.dispatchEvent(new window.Event("change", { bubbles: true }));
  await flush();

  assert.equal(calls.length, 1);
  const request = calls[0];
  assert.equal(request.methodName, "capture");
  assert.equal(request.componentContextMap["sel"].input_context, "x");
  assert.equal(request.inputParameters.input_context, "x");
  assert.equal(sdk.getViewComponent("sel")?.value, "x");
  sdk.destroy();
});

test("onChange 提交: radio 的 input_context 是原始 value(数字 1)", async () => {
  const { sdk, calls } = createSdk();
  const container = document.createElement("div");
  document.body.appendChild(container);
  await sdk.loadSource({ mclSourceText: JSON.stringify(irTree) });
  await sdk.mountToContainer(container);
  const radios = container.querySelectorAll('input[type="radio"]');
  assert.equal(radios.length, 2);
  // 默认选中值为数字 2,点击第一个(数字 1)
  assert.equal((radios[1] as HTMLInputElement).checked, true);
  (radios[0] as HTMLInputElement).checked = true;
  (radios[0] as HTMLInputElement).dispatchEvent(new window.Event("change", { bubbles: true }));
  await flush();

  assert.equal(calls.length, 1);
  const request = calls[0];
  assert.equal(request.componentContextMap["rd"].input_context, 1);
  assert.equal(request.inputParameters.input_context, 1);
  assert.equal(sdk.getViewComponent("rd")?.value, 1);
  sdk.destroy();
});

test("onChange 提交: checkbox 多选的 input_context 是 list", async () => {
  const { sdk, calls } = createSdk();
  const container = document.createElement("div");
  document.body.appendChild(container);
  await sdk.loadSource({ mclSourceText: JSON.stringify(irTree) });
  await sdk.mountToContainer(container);
  const checkboxes = container.querySelectorAll('input[type="checkbox"]');
  assert.equal(checkboxes.length, 2);
  // 默认选中 [10],再勾选第二个(20)
  assert.equal((checkboxes[0] as HTMLInputElement).checked, true);
  (checkboxes[1] as HTMLInputElement).checked = true;
  (checkboxes[1] as HTMLInputElement).dispatchEvent(new window.Event("change", { bubbles: true }));
  await flush();

  assert.equal(calls.length, 1);
  const request = calls[0];
  assert.deepEqual(request.componentContextMap["cb"].input_context, [10, 20]);
  assert.deepEqual(request.inputParameters.input_context, [10, 20]);
  assert.deepEqual(sdk.getViewComponent("cb")?.value, [10, 20]);
  sdk.destroy();
});

test("onChange 提交: checkbox 取消勾选从 list 中移除", async () => {
  const { sdk, calls } = createSdk();
  const container = document.createElement("div");
  document.body.appendChild(container);
  await sdk.loadSource({ mclSourceText: JSON.stringify(irTree) });
  await sdk.mountToContainer(container);
  const checkboxes = container.querySelectorAll('input[type="checkbox"]');
  // 默认选中 [10],取消第一个
  (checkboxes[0] as HTMLInputElement).checked = false;
  (checkboxes[0] as HTMLInputElement).dispatchEvent(new window.Event("change", { bubbles: true }));
  await flush();

  assert.equal(calls.length, 1);
  const request = calls[0];
  assert.deepEqual(request.componentContextMap["cb"].input_context, []);
  assert.deepEqual(request.inputParameters.input_context, []);
  sdk.destroy();
});

test("textarea: 首屏保留换行并在输入时同步完整 input_context", async () => {
  const { sdk, calls } = createSdk();
  const container = document.createElement("div");
  document.body.appendChild(container);
  await sdk.loadSource({
    mclSourceText: JSON.stringify(irTree),
    initialStateData: { body_value: "第一行\n第二行" },
  });
  await sdk.mountToContainer(container);

  const textarea = container.querySelector("textarea") as HTMLTextAreaElement | null;
  assert.ok(textarea, "textarea 应渲染为原生多行输入");
  assert.equal(textarea.value, "第一行\n第二行");
  assert.equal(textarea.rows, 8);
  assert.equal(textarea.wrap, "soft");

  textarea.value = "更新一\n更新二\n更新三";
  textarea.dispatchEvent(new window.Event("input", { bubbles: true }));
  await flush();

  assert.equal(calls.length, 1);
  const request = calls[0];
  assert.equal(request.methodName, "capture");
  assert.equal(request.componentContextMap["body"].input_context, "更新一\n更新二\n更新三");
  assert.equal(request.inputParameters.input_context, "更新一\n更新二\n更新三");
  assert.equal(sdk.getViewComponent("body")?.value, "更新一\n更新二\n更新三");
  sdk.destroy();
});

test("textarea: Tab 键插入缩进并同步 input_context", async () => {
  const { sdk, calls } = createSdk();
  const container = document.createElement("div");
  document.body.appendChild(container);
  await sdk.loadSource({
    mclSourceText: JSON.stringify(irTree),
    initialStateData: { body_value: "第一行\n第二行" },
  });
  await sdk.mountToContainer(container);

  const textarea = container.querySelector("textarea") as HTMLTextAreaElement | null;
  assert.ok(textarea);
  textarea.setSelectionRange("第一行\n".length, "第一行\n".length);

  const tabEvent = new window.KeyboardEvent("keydown", {
    key: "Tab",
    bubbles: true,
    cancelable: true,
  });
  textarea.dispatchEvent(tabEvent);
  await flush();

  assert.equal(tabEvent.defaultPrevented, true);
  assert.equal(textarea.value, "第一行\n\t第二行");
  assert.equal(textarea.selectionStart, "第一行\n\t".length);
  assert.equal(textarea.selectionEnd, "第一行\n\t".length);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].componentContextMap["body"].input_context, "第一行\n\t第二行");
  assert.equal(sdk.getViewComponent("body")?.value, "第一行\n\t第二行");
  sdk.destroy();
});

const uploadIrTree = {
  id: "root",
  type: "container",
  children: [
    {
      id: "document-upload",
      type: "component",
      componentName: "upload",
      attributes: {
        id: "document-upload",
        "接收文件类型": ".txt",
        "最大文件大小": 16,
      },
      events: { onChange: "capture" },
    },
  ],
};

test("upload: 托管成功后再把绝对路径写入 input_context 并触发 change", async () => {
  const calls: ServiceBridgeRequest[] = [];
  const uploads: Array<{ componentId: string; runtimeSnapshotId: string; maxFileSize: number }> = [];
  const sdk = new BrowserRenderSDK({
    contractVersion: "2.0.0",
    compatibilityProfileName: "x",
    renderAdapterType: "dom",
    enableLocalExpressionEvaluation: true,
    enableFallbackSnapshot: true,
    runtimeSnapshotId: "snapshot-1",
    fileUploadAdapter: {
      async upload(request) {
        uploads.push(request);
        return {
          file_name: request.file.name,
          file_size: request.file.size,
          file_type: request.file.type,
          file_path: "C:\\runtime\\snapshot-1\\document.txt",
        };
      },
    },
    serviceBridgeAdapter: {
      async call(request) {
        calls.push(request);
        return { isSuccess: true, returnData: {}, fallbackActionList: [] };
      },
    },
  });
  const container = document.createElement("div");
  document.body.appendChild(container);
  await sdk.loadSource({ mclSourceText: JSON.stringify(uploadIrTree) });
  await sdk.mountToContainer(container);

  const input = container.querySelector('input[type="file"]') as HTMLInputElement;
  const file = new window.File(["hello"], "document.txt", { type: "text/plain" });
  Object.defineProperty(input, "files", { configurable: true, value: [file] });
  input.dispatchEvent(new window.Event("change", { bubbles: true }));
  await flush();
  await flush();

  assert.deepEqual(uploads, [{
    file,
    componentId: "document-upload",
    runtimeSnapshotId: "snapshot-1",
    maxFileSize: 16,
  }]);
  assert.equal(calls.length, 1);
  assert.equal(
    calls[0].componentContextMap?.["document-upload"].input_context[0].file_path,
    "C:\\runtime\\snapshot-1\\document.txt",
  );
  assert.equal(calls[0].inputParameters.input_context[0].file_name, "document.txt");
  assert.equal(container.querySelector("[data-mcl-upload-status]")?.textContent, "已上传：document.txt");
  sdk.destroy();
});

test("upload: 超限或未配置适配器时不产生伪文件上下文", async () => {
  let uploadCalls = 0;
  const sdk = new BrowserRenderSDK({
    contractVersion: "2.0.0",
    compatibilityProfileName: "x",
    renderAdapterType: "dom",
    enableLocalExpressionEvaluation: true,
    enableFallbackSnapshot: true,
    runtimeSnapshotId: "snapshot-1",
    fileUploadAdapter: {
      async upload() {
        uploadCalls += 1;
        throw new Error("不应调用上传适配器");
      },
    },
  });
  const container = document.createElement("div");
  document.body.appendChild(container);
  await sdk.loadSource({ mclSourceText: JSON.stringify(uploadIrTree) });
  await sdk.mountToContainer(container);
  const input = container.querySelector('input[type="file"]') as HTMLInputElement;
  const file = new window.File(["0123456789abcdefg"], "too-large.txt", { type: "text/plain" });
  Object.defineProperty(input, "files", { configurable: true, value: [file] });
  input.dispatchEvent(new window.Event("change", { bubbles: true }));
  await flush();

  assert.equal(uploadCalls, 0);
  assert.deepEqual(sdk.getViewComponent("document-upload")?.input_context, []);
  assert.match(container.querySelector("[data-mcl-upload-status]")?.textContent ?? "", /超过限制/);
  sdk.destroy();

  const failedSdk = new BrowserRenderSDK({
    contractVersion: "2.0.0",
    compatibilityProfileName: "x",
    renderAdapterType: "dom",
    enableLocalExpressionEvaluation: true,
    enableFallbackSnapshot: true,
    runtimeSnapshotId: "snapshot-1",
    fileUploadAdapter: {
      async upload() {
        throw new Error("local 服务写入失败");
      },
    },
  });
  const failedContainer = document.createElement("div");
  await failedSdk.loadSource({ mclSourceText: JSON.stringify(uploadIrTree) });
  await failedSdk.mountToContainer(failedContainer);
  const failedInput = failedContainer.querySelector('input[type="file"]') as HTMLInputElement;
  Object.defineProperty(failedInput, "files", {
    configurable: true,
    value: [new window.File(["ok"], "failed.txt", { type: "text/plain" })],
  });
  failedInput.dispatchEvent(new window.Event("change", { bubbles: true }));
  await flush();
  assert.deepEqual(failedSdk.getViewComponent("document-upload")?.input_context, []);
  assert.match(failedContainer.textContent ?? "", /local 服务写入失败/);
  failedSdk.destroy();

  const unavailableSdk = new BrowserRenderSDK({
    contractVersion: "2.0.0",
    compatibilityProfileName: "x",
    renderAdapterType: "dom",
    enableLocalExpressionEvaluation: true,
    enableFallbackSnapshot: true,
    runtimeSnapshotId: "snapshot-1",
  });
  const unavailableContainer = document.createElement("div");
  await unavailableSdk.loadSource({ mclSourceText: JSON.stringify(uploadIrTree) });
  await unavailableSdk.mountToContainer(unavailableContainer);
  assert.equal((unavailableContainer.querySelector('input[type="file"]') as HTMLInputElement).disabled, true);
  assert.match(unavailableContainer.textContent ?? "", /未配置文件上传服务/);
  unavailableSdk.destroy();
});
