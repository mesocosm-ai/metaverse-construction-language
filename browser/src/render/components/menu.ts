import { VirtualElement, VirtualTree } from "../virtualTree";
import { asBoolean, asString, el, mergeClass, normalizeMenuItems } from "./utilities";

export function renderMenu(virtualNode: VirtualElement, props: Record<string, any>): VirtualElement {
  const base = virtualNode.instanceKey || "menu";
  const items = normalizeMenuItems(props.items);
  const open = asBoolean(props.open, true);
  const selected = asString(props.input_context ?? props.selected);
  const ariaLabel = asString(props.aria_label);
  const emit = (eventName: string, payload: Record<string, any>) => {
    const emitter = props.__mclEmit;
    if (typeof emitter === "function") void emitter(eventName, payload);
  };

  const buttons: VirtualTree[] = items.map((item) => {
    const isSelected = item.key === selected;
    return el(
      "button",
      {
        type: "button",
        role: "menuitem",
        class: mergeClass("mcl-menu-item", isSelected ? "mcl-menu-item-selected" : ""),
        tabindex: -1,
        disabled: item.disabled,
        "data-menu-key": item.key,
        "aria-disabled": item.disabled ? "true" : undefined,
        onClick: () => {
          if (item.disabled) return;
          emit("select", { input_context: item.key, value: item.key });
        },
      },
      [item.icon ? el("span", { class: "mcl-menu-icon", "aria-hidden": "true" }, [item.icon], `${base}:icon:${item.key}`, `${base}:icon:${item.key}`) : "", item.label],
      `${base}:item:${item.key}`,
      `${base}:item:${item.key}`,
    );
  });

  virtualNode.tag = "div";
  virtualNode.props = {
    "data-mcl-instance-key": props["data-mcl-instance-key"],
    class: mergeClass("mcl-builtin-menu", props.class),
    id: props.id,
    role: "menu",
    hidden: open ? undefined : true,
    "aria-label": ariaLabel || undefined,
    "data-mcl-user-styled": props["data-mcl-user-styled"],
  };
  virtualNode.children = [
    el("div", { class: "mcl-menu-list" }, buttons, `${base}:list`, `${base}:list`),
  ];
  return virtualNode;
}
