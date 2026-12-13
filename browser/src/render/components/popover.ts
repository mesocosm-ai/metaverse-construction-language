import { VirtualElement } from "../virtualTree";
import { asBoolean, asString, el, mergeClass } from "./utilities";

export function renderPopover(virtualNode: VirtualElement, props: Record<string, any>): VirtualElement {
  const base = virtualNode.instanceKey || "popover";
  const open = asBoolean(props.open, false);
  const content = asString(props.content);
  const contentId = asString(props.content_id) || `${base}:content`;
  const placement = ["top", "bottom", "left", "right"].includes(asString(props.placement))
    ? asString(props.placement)
    : "bottom";
  const emit = (eventName: string, payload: Record<string, any>) => {
    const emitter = props.__mclEmit;
    if (typeof emitter === "function") void emitter(eventName, payload);
  };
  const trigger = el(
    "span",
    {
      class: "mcl-popover-trigger",
      tabindex: 0,
      "aria-expanded": open ? "true" : "false",
      "aria-controls": contentId,
      onClick: () => emit("toggle", { open: !open }),
      onKeyDown: (event: KeyboardEvent) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          emit("toggle", { open: !open });
        } else if (event.key === "Escape" && open) {
          emit("close", {});
        }
      },
    },
    (virtualNode.children || []) as any[],
    `${base}:trigger`,
    `${base}:trigger`,
  );
  const popup = el(
    "span",
    {
      id: contentId,
      class: "mcl-popover-content",
      role: "dialog",
      hidden: open ? undefined : true,
    },
    [content],
    `${base}:content`,
    `${base}:content`,
  );
  virtualNode.tag = "span";
  virtualNode.props = {
    "data-mcl-instance-key": props["data-mcl-instance-key"],
    class: mergeClass("mcl-builtin-popover", `mcl-popover-${placement}`, props.class),
    id: props.id,
    "data-mcl-user-styled": props["data-mcl-user-styled"],
  };
  virtualNode.children = [trigger, popup];
  return virtualNode;
}
