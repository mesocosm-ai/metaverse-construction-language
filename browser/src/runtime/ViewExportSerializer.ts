import type { StableViewSnapshot, ViewExportNode } from "../types";

const cleanValue = (value: any): any => {
  if (Array.isArray(value)) return value.map(cleanValue);
  if (value && typeof value === "object") {
    return Object.keys(value).sort().reduce<Record<string, any>>((result, key) => {
      const item = value[key];
      if (key === "class" || key.startsWith("data-mcl-") || typeof item === "function" || item === undefined) {
        return result;
      }
      result[key] = cleanValue(item);
      return result;
    }, {});
  }
  return value;
};

const nodeProperties = (node: ViewExportNode): Record<string, any> => {
  const attributes = cleanValue(node.rendered_attributes ?? {});
  const result: Record<string, any> = {};
  if (node.id !== undefined) result.id = node.id;
  if (node.text !== undefined && node.text !== "") result.text = node.text;
  if (node.input_context !== undefined) result.input_context = cleanValue(node.input_context);
  for (const key of Object.keys(attributes).sort()) {
    if (key === "id" || key === "text" || key === "input_context") continue;
    result[key] = attributes[key];
  }
  return result;
};

const indentJson = (value: Record<string, any>, indent: string): string[] => {
  const json = JSON.stringify(value, null, 4);
  return json.split("\n").map((line) => `${indent}${line}`);
};

const serializeNode = (node: ViewExportNode, depth: number): string[] => {
  const indent = "    ".repeat(depth);
  const componentType = String(node.component_type || "component").replace(/[^a-zA-Z0-9_-]/g, "_");
  const properties = nodeProperties(node);
  const lines = [`${indent}[${componentType}]`];
  if (Object.keys(properties).length > 0) {
    lines.push(...indentJson(properties, indent));
  }
  for (const child of node.child_nodes ?? []) {
    lines.push(...serializeNode(child, depth + 1));
  }
  return lines;
};

export const serializeStableViewToMcl = (snapshot?: StableViewSnapshot): string => {
  const lines = ["<view>"];
  if (snapshot?.view_tree) {
    lines.push(...serializeNode(snapshot.view_tree, 1));
  }
  lines.push("</view>");
  return lines.join("\n");
};

