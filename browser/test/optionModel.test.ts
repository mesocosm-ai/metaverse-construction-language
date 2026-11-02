import "./setup";
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  normalizeOptionList,
  buildValueMap,
  sameValue,
} from "../src/render/optionModel";

test("normalizeOptionList: 字符串原语 → label = value", () => {
  assert.deepEqual(normalizeOptionList(["x", "y"]), [
    { label: "x", value: "x" },
    { label: "y", value: "y" },
  ]);
});

test("normalizeOptionList: 数字原语 → label 字符串化,value 保留数字", () => {
  assert.deepEqual(normalizeOptionList([1, 2]), [
    { label: "1", value: 1 },
    { label: "2", value: 2 },
  ]);
});

test("normalizeOptionList: {label, value} 透传,label 字符串化,value 保留原始类型", () => {
  assert.deepEqual(
    normalizeOptionList([
      { label: "全部平台", value: "" },
      { label: "X", value: "x" },
      { label: "数字项", value: 7 },
    ]),
    [
      { label: "全部平台", value: "" },
      { label: "X", value: "x" },
      { label: "数字项", value: 7 },
    ]
  );
});

test("normalizeOptionList: {code, name} 旧形态 → {label: name, value: code}", () => {
  assert.deepEqual(
    normalizeOptionList([
      { code: "account", name: "账号关注" },
      { code: "keyword", name: "话题关注" },
    ]),
    [
      { label: "账号关注", value: "account" },
      { label: "话题关注", value: "keyword" },
    ]
  );
});

test("normalizeOptionList: 非数组输入 → 空数组", () => {
  assert.deepEqual(normalizeOptionList(undefined), []);
  assert.deepEqual(normalizeOptionList("not-array"), []);
  assert.deepEqual(normalizeOptionList(null), []);
});

test("buildValueMap: String(value) → 原始 value", () => {
  const map = buildValueMap([
    { label: "A", value: 1 },
    { label: "B", value: "x" },
    { label: "C", value: "" },
  ]);
  assert.equal(map.get("1"), 1);
  assert.equal(map.get("x"), "x");
  assert.equal(map.has(""), true);
  assert.equal(map.has("missing"), false);
});

test("buildValueMap: 后插入者胜(String 键碰撞)", () => {
  const map = buildValueMap([
    { label: "A", value: 1 },
    { label: "B", value: "1" },
  ]);
  assert.equal(map.get("1"), "1");
});

test("sameValue: 跨类型字符串归一比较", () => {
  assert.equal(sameValue(1, "1"), true);
  assert.equal(sameValue("1", 1), true);
  assert.equal(sameValue("x", "x"), true);
  assert.equal(sameValue("x", "y"), false);
  assert.equal(sameValue("", ""), true);
});
