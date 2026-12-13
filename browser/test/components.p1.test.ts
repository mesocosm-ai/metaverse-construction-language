import "./setup";
import { test } from "node:test";
import assert from "node:assert/strict";
import { BuiltInRenderer } from "../src/render/BuiltInRenderer";

function render(componentName: string, props: Record<string, any> = {}, children: any[] = []): any {
  const virtualNode: any = {
    tag: "div",
    key: "k",
    instanceKey: "k",
    componentName,
    props: { ...props, "data-mcl-instance-key": "k" },
    styles: {},
    children,
  };
  return BuiltInRenderer.resolve({ componentName, component_name: componentName, attributes: props, isBuiltIn: true }, virtualNode);
}

test("badge: tone class and optional aria label", () => {
  const out = render("badge", { text: "NEW", tone: "success", aria_label: "新" });
  assert.equal(out.tag, "span");
  assert.match(out.props.class, /mcl-badge-success/);
  assert.equal(out.props.role, "status");
  assert.equal(out.props["aria-label"], "新");
  assert.equal(out.children[0].children[0], "NEW");
});

test("avatar: image with alt and initials fallback", () => {
  const image = render("avatar", { src: "/a.png", name: "Ada Lovelace", size: "lg" });
  assert.equal(image.props.role, "img");
  assert.equal(image.props["aria-label"], "Ada Lovelace");
  assert.match(image.props.class, /mcl-avatar-lg/);
  assert.equal(image.children[0].tag, "img");
  assert.equal(image.children[0].props.alt, "Ada Lovelace");
  const fallback = render("avatar", { name: "Grace Hopper" });
  assert.equal(fallback.children[0].children[0], "GH");
});

test("progress: role and aria values", () => {
  const out = render("progress", { value: 42, max: 100, label: "完成", show_value: true });
  assert.equal(out.props.role, "progressbar");
  assert.equal(out.props["aria-valuenow"], 42);
  assert.equal(out.props["aria-valuemax"], 100);
  assert.match(out.props["aria-valuetext"], /42%/);
  assert.match(out.children[1].children[0], /42%/);
});

test("pagination: aria-current and change event", () => {
  const events: any[] = [];
  const out = render("pagination", {
    page: 2,
    pages: 5,
    __mclEmit: (name: string, payload: any) => events.push([name, payload]),
  });
  assert.equal(out.tag, "nav");
  assert.equal(out.props.role, "navigation");
  assert.equal(out.props["aria-label"], "分页");
  const buttons = out.children[0].children;
  const current = buttons.find((button: any) => button.props["aria-current"] === "page");
  assert.ok(current);
  const next = buttons[buttons.length - 1];
  next.props.onClick();
  assert.deepEqual(events[0], ["change", { input_context: 3, page: 3 }]);
});

test("tooltip: trigger describedby and tooltip role", () => {
  const trigger = { tag: "span", key: "k:t", instanceKey: "k:t", props: {}, styles: {}, children: ["?"] };
  const out = render("tooltip", { content: "帮助", placement: "bottom" }, [trigger]);
  assert.equal(out.tag, "span");
  const triggerOut = out.children[0];
  const popup = out.children[1];
  assert.equal(triggerOut.props["aria-describedby"], popup.props.id);
  assert.equal(popup.props.role, "tooltip");
  assert.equal(popup.children[0], "帮助");
});

test("popover: open/closed and toggle event", () => {
  const events: any[] = [];
  const open = render("popover", {
    open: true,
    content: "内容",
    __mclEmit: (name: string, payload: any) => events.push([name, payload]),
  }, [{ tag: "span", key: "k:t", instanceKey: "k:t", props: {}, styles: {}, children: ["打开"] }]);
  assert.equal(open.children[0].props["aria-expanded"], "true");
  assert.equal(open.children[1].props.hidden, undefined);
  open.children[0].props.onClick();
  assert.deepEqual(events[0], ["toggle", { open: false }]);
  const closed = render("popover", { open: false, content: "内容" }, [{ tag: "span", key: "k:t", instanceKey: "k:t", props: {}, styles: {}, children: ["打开"] }]);
  assert.equal(closed.children[1].props.hidden, true);
});

test("menu: roles, selected item and select event", () => {
  const events: any[] = [];
  const out = render("menu", {
    open: true,
    selected: "b",
    items: [{ key: "a", label: "A" }, { key: "b", label: "B", disabled: true }],
    aria_label: "操作",
    __mclEmit: (name: string, payload: any) => events.push([name, payload]),
  });
  assert.equal(out.props.role, "menu");
  assert.equal(out.props["aria-label"], "操作");
  const buttons = out.children[0].children;
  assert.equal(buttons[0].props.role, "menuitem");
  assert.match(buttons[1].props.class, /mcl-menu-item-selected/);
  buttons[1].props.onClick();
  assert.equal(events.length, 0);
  buttons[0].props.onClick();
  assert.deepEqual(events[0], ["select", { input_context: "a", value: "a" }]);
});
