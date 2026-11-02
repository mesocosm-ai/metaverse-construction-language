import "./setup";
import { test } from "node:test";
import assert from "node:assert/strict";
import { BuiltInRenderer } from "../src/render/BuiltInRenderer";

interface VirtualNode {
  tag: string;
  key: string;
  instanceKey: string;
  componentName?: string;
  props: Record<string, any>;
  styles: Record<string, any>;
  children: any[];
}

function render(componentName: string, props: Record<string, any>): VirtualNode {
  const virtualNode: VirtualNode = {
    tag: "div",
    key: "k",
    instanceKey: "k",
    componentName,
    props: { ...props, "data-mcl-instance-key": "k" },
    styles: {},
    children: [],
  };
  return BuiltInRenderer.resolve(
    { componentName, component_name: componentName, attributes: props, isBuiltIn: true },
    virtualNode
  ) as VirtualNode;
}

test("select: 渲染归一化 {label, value} 为 option,value 用 String", () => {
  const out = render("select", {
    id: "sel",
    input_context: "x",
    options: [
      { label: "全部平台", value: "" },
      { label: "X", value: "x" },
    ],
  });
  assert.equal(out.tag, "select");
  assert.equal(out.children.length, 2);
  const [first, second] = out.children as any[];
  assert.equal(first.props.value, "");
  assert.equal(first.children[0], "全部平台");
  assert.equal(first.props.selected, false);
  assert.equal(second.props.value, "x");
  assert.equal(second.children[0], "X");
  assert.equal(second.props.selected, true);
});

test("select: 纯字符串 options 兼容,label=value", () => {
  const out = render("select", { input_context: "a", options: ["a", "b"] });
  assert.equal(out.children.length, 2);
  assert.equal(out.children[0].props.value, "a");
  assert.equal(out.children[0].children[0], "a");
  assert.equal(out.children[0].props.selected, true);
});

test("input: 使用行业标准组件名渲染原生单行输入", () => {
  const out = render("input", {
    id: "keyword",
    value: "MCL",
    placeholder: "请输入关键词",
  });
  assert.equal(out.tag, "input");
  assert.equal(out.props.type, "text");
  assert.equal(out.props.value, "MCL");
  assert.match(out.props.className, /mcl-builtin-input/);
});

test("text_input: 兼容旧组件名", () => {
  const out = render("text_input", { id: "legacy", value: "legacy" });
  assert.equal(out.tag, "input");
  assert.equal(out.props.value, "legacy");
  assert.match(out.props.className, /mcl-builtin-text_input/);
});

test("textarea: 渲染为原生多行输入并保留配置", () => {
  const out = render("textarea", {
    id: "body",
    value: "第一行\n第二行",
    rows: 8,
    wrap: "soft",
  });
  assert.equal(out.tag, "textarea");
  assert.equal(out.props.value, "第一行\n第二行");
  assert.equal(out.props.rows, 8);
  assert.equal(out.props.wrap, "soft");
  assert.match(out.props.className, /mcl-builtin-textarea/);
});

test("radio: value 用 String,展示 label,onChange 闭包传原始 value", () => {
  const captured: any[] = [];
  const out = render("radio", {
    id: "rd",
    input_context: "b",
    options: [
      { label: "A", value: "a" },
      { label: "B", value: "b" },
    ],
    __onInputContextChange: (v: any) => captured.push(v),
  });
  const [first, second] = out.children as any[];
  const firstInput = first.children[0];
  assert.equal(firstInput.props.type, "radio");
  assert.equal(firstInput.props.value, "a");
  assert.equal(firstInput.props.checked, false);
  assert.equal(first.children[1], "A");
  const secondInput = second.children[0];
  assert.equal(secondInput.props.value, "b");
  assert.equal(secondInput.props.checked, true);
  firstInput.props.onChange();
  assert.deepEqual(captured, ["a"]);
});

test("radio: 数字 value 原样传给 __onInputContextChange(不 String 化)", () => {
  const captured: any[] = [];
  const out = render("radio", {
    id: "rd",
    input_context: 2,
    options: [
      { label: "一", value: 1 },
      { label: "二", value: 2 },
    ],
    __onInputContextChange: (v: any) => captured.push(v),
  });
  const [first] = out.children as any[];
  assert.equal(first.children[0].props.checked, false);
  assert.equal(out.children[1].children[0].props.checked, true);
  first.children[0].props.onChange();
  assert.deepEqual(captured, [1]);
});

test("checkbox: 选中态用 sameValue 判断,onChange 传原始 value + checked", () => {
  const captured: any[] = [];
  const out = render("checkbox", {
    id: "cb",
    input_context: [10, 20],
    options: [
      { label: "X", value: 10 },
      { label: "Y", value: 20 },
      { label: "Z", value: 30 },
    ],
    __onInputContextChange: (v: any, c: boolean) => captured.push([v, c]),
  });
  const [x, y, z] = out.children as any[];
  assert.equal(x.children[0].props.checked, true);
  assert.equal(y.children[0].props.checked, true);
  assert.equal(z.children[0].props.checked, false);
  z.children[0].props.onChange({ target: { checked: true } });
  assert.deepEqual(captured, [[30, true]]);
});
