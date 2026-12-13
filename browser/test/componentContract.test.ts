import "./setup";
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  COMPONENT_ALIASES,
  COMPONENT_CONTRACT_VERSION,
  COMPONENT_CONTRACTS,
  componentInputContextDefault,
  componentSupportsEvent,
  getComponentDescriptor,
  isImplementedComponent,
  resolveRenderRole,
} from "../src/render/componentContract.generated";

test("component contract: P0 descriptors are complete", () => {
  for (const name of ["table", "tab_view", "dialog", "notice", "form_field"]) {
    const descriptor = getComponentDescriptor(name);
    assert.ok(descriptor, name);
    assert.equal(descriptor!.status, "implemented", name);
    assert.ok(descriptor!.render_role, name);
    assert.ok(descriptor!.a11y_role, name);
    assert.ok(Object.keys(descriptor!.props).length > 0, name);
    assert.ok(descriptor!.renderer_support?.dom, name);
    assert.ok(descriptor!.theme_tokens?.length, name);
    assert.ok(descriptor!.layout_props?.includes("layout"), name);
  }
  assert.equal(COMPONENT_CONTRACT_VERSION, 1);
  assert.ok(Object.keys(COMPONENT_CONTRACTS).length >= 20);
});

test("component contract: aliases resolve to canonical render roles", () => {
  assert.equal(COMPONENT_ALIASES.data_grid, "table");
  assert.equal(COMPONENT_ALIASES.dropdown, "menu");
  assert.equal(resolveRenderRole("data_grid"), "table");
  assert.equal(resolveRenderRole("dropdown"), "menu");
  assert.equal(getComponentDescriptor("data_grid")?.name, "table");
  assert.equal(isImplementedComponent("data_grid"), true);
});

test("component contract: planned components stay non-builtin", () => {
  for (const name of ["tree", "virtual_list", "date_picker"]) {
    const descriptor = getComponentDescriptor(name);
    assert.equal(descriptor?.status, "planned", name);
    assert.equal(isImplementedComponent(name), false, name);
  }
});

test("component contract: events and input-context defaults are queryable", () => {
  assert.equal(componentInputContextDefault("input"), "");
  assert.deepEqual(componentInputContextDefault("checkbox"), []);
  assert.deepEqual(componentInputContextDefault("table"), []);
  assert.equal(componentInputContextDefault("pagination"), 1);
  assert.equal(componentInputContextDefault("dialog"), undefined);
  assert.equal(componentSupportsEvent("table", "onChange"), true);
  assert.equal(componentSupportsEvent("table", "sort"), true);
  assert.equal(componentSupportsEvent("table", "onTap"), false);
});
