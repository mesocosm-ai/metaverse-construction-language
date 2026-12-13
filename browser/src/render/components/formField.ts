import { VirtualElement, VirtualTree } from "../virtualTree";
import { validateField } from "../validation";
import { asBoolean, asString, el, mergeClass } from "./utilities";

function findControl(nodes: VirtualTree[]): VirtualElement | null {
  for (const node of nodes) {
    if (!node || typeof node !== "object") continue;
    const element = node as VirtualElement;
    const tag = String(element.tag || "").toLowerCase();
    if (tag === "input" || tag === "textarea" || tag === "select") return element;
    const nested = findControl(Array.isArray(element.children) ? element.children : []);
    if (nested) return nested;
  }
  return null;
}

export function renderFormField(virtualNode: VirtualElement, props: Record<string, any>): VirtualElement {
  const base = virtualNode.instanceKey || "form-field";
  const label = asString(props.label);
  const hint = asString(props.hint);
  const explicitError = asString(props.error);
  const required = asBoolean(props.required, false);
  const state = ["default", "error", "disabled"].includes(asString(props.state))
    ? asString(props.state)
    : "default";
  const error = explicitError || validateField(props.value, props.rules);
  const control = findControl((virtualNode.children || []) as VirtualTree[]);
  const controlId = asString(props.for) || asString(control?.props?.id) || `${base}:control`;
  const hintId = `${base}:hint`;
  const errorId = `${base}:error`;

  if (control) {
    const childProps = control.props || {};
    if (!childProps.id) childProps.id = controlId;
    const describedBy = [hint ? hintId : "", error ? errorId : ""].filter(Boolean).join(" ");
    if (describedBy) childProps["aria-describedby"] = describedBy;
    if (error) childProps["aria-invalid"] = "true";
    if (required) {
      childProps["aria-required"] = "true";
      if (["input", "textarea", "select"].includes(String(control.tag).toLowerCase())) {
        childProps.required = true;
      }
    }
    if (state === "disabled") childProps.disabled = true;
    control.props = childProps;
  }

  const labelChildren: VirtualTree[] = [];
  if (label) {
    labelChildren.push(label);
    if (required) labelChildren.push(el("span", { class: "mcl-form-required", "aria-hidden": "true" }, [" *"], `${base}:required`, `${base}:required`));
  }

  const parts: VirtualTree[] = [];
  if (label) {
    parts.push(
      el(
        "label",
        { class: "mcl-form-label", for: control ? controlId : undefined },
        labelChildren,
        `${base}:label`,
        `${base}:label`,
      ),
    );
  }
  parts.push(
    el(
      "div",
      { class: "mcl-form-control" },
      (virtualNode.children || []) as VirtualTree[],
      `${base}:control`,
      `${base}:control`,
    ),
  );
  if (hint) {
    parts.push(el("div", { id: hintId, class: "mcl-form-hint" }, [hint], `${base}:hint`, `${base}:hint`));
  }
  if (error) {
    parts.push(
      el(
        "div",
        { id: errorId, class: "mcl-form-error", role: "alert" },
        [error],
        `${base}:error`,
        `${base}:error`,
      ),
    );
  }

  virtualNode.tag = "div";
  virtualNode.props = {
    "data-mcl-instance-key": props["data-mcl-instance-key"],
    class: mergeClass("mcl-builtin-form_field", `mcl-form-field-${state}`, props.class),
    id: props.id,
    "data-mcl-form-field": "true",
    "data-mcl-state": error ? "error" : state,
    "data-mcl-user-styled": props["data-mcl-user-styled"],
  };
  virtualNode.children = parts;
  return virtualNode;
}
