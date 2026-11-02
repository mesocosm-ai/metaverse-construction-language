import "./setup";
import { test } from "node:test";
import assert from "node:assert/strict";
import { serializeStableViewToMcl } from "../src/index";

test("稳态视图确定性序列化为 MCL 并剥离内部属性", () => {
  const rendered = serializeStableViewToMcl({
    status: "Ideal",
    snapshot_id: "snap-1",
    stripped_fields: ["class"],
    component_context_map: {},
    view_tree: {
      component_type: "panel",
      id: "root",
      text: "已加载",
      rendered_attributes: {
        class: "secret",
        "data-mcl-path": "internal",
        zeta: 2,
        alpha: 1,
      },
      child_nodes: [{
        component_type: "input",
        id: "keyword",
        input_context: "当前输入",
        rendered_attributes: { id: "keyword" },
        child_nodes: [],
      }],
    },
  });

  assert.match(rendered, /^<view>/);
  assert.match(rendered, /\[panel\]/);
  assert.match(rendered, /"input_context": "当前输入"/);
  assert.ok(rendered.indexOf('"alpha"') < rendered.indexOf('"zeta"'));
  assert.doesNotMatch(rendered, /class|data-mcl/);
  assert.match(rendered, /<\/view>$/);
});
