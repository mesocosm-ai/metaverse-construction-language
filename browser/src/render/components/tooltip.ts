import { VirtualElement } from "../virtualTree";
import { asString, el, mergeClass } from "./utilities";

export function renderTooltip(virtualNode: VirtualElement, props: Record<string, any>): VirtualElement {
  const base = virtualNode.instanceKey || "tooltip";
  const content = asString(props.content);
  const contentId = asString(props.content_id) || `${base}:content`;
  const placement = ["top", "bottom", "left", "right"].includes(asString(props.placement))
    ? asString(props.placement)
    : "top";
  const trigger = el(
    "span",
    { class: "mcl-tooltip-trigger", tabindex: 0, "aria-describedby": contentId },
    (virtualNode.children || []) as any[],
    `${base}:trigger`,
    `${base}:trigger`,
  );
  const popup = el(
    "span",
    { id: contentId, class: "mcl-tooltip-content", role: "tooltip" },
    [content],
    `${base}:content`,
    `${base}:content`,
  );
  virtualNode.tag = "span";
  virtualNode.props = {
    "data-mcl-instance-key": props["data-mcl-instance-key"],
    class: mergeClass("mcl-builtin-tooltip", `mcl-tooltip-${placement}`, props.class),
    id: props.id,
    "data-mcl-user-styled": props["data-mcl-user-styled"],
  };
  virtualNode.children = [trigger, popup];
  return virtualNode;
}
