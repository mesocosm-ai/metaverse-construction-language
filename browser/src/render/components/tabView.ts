import { VirtualElement, VirtualTree } from "../virtualTree";
import { asString, el, mergeClass, normalizeTabs, part } from "./utilities";

export function renderTabView(virtualNode: VirtualElement, props: Record<string, any>): VirtualElement {
  const base = virtualNode.instanceKey || "tabs";
  const tabs = normalizeTabs(props.tabs);
  const active = asString(props.input_context) || asString(props.active) || (tabs[0]?.key ?? "");
  const ariaLabel = asString(props.aria_label);
  const emit = (eventName: string, payload: Record<string, any>) => {
    const emitter = props.__mclEmit;
    if (typeof emitter === "function") void emitter(eventName, payload);
  };

  const buttons: VirtualTree[] = tabs.map((tab) => {
    const selected = tab.key === active;
    return el(
      "button",
      {
        type: "button",
        role: "tab",
        id: `${base}:tab:${tab.key}`,
        class: mergeClass("mcl-tab", selected ? "mcl-tab-active" : ""),
        "data-tab-key": tab.key,
        "aria-selected": selected,
        "aria-controls": tab.panelId || undefined,
        tabindex: selected ? 0 : -1,
        disabled: tab.disabled,
        onClick: () => {
          if (tab.disabled || tab.key === active) return;
          emit("change", { input_context: tab.key, value: tab.key });
        },
      },
      [tab.label],
      part(base, `tab:${tab.key}`),
      part(base, `tab:${tab.key}`),
    );
  });

  virtualNode.tag = "div";
  virtualNode.props = {
    "data-mcl-instance-key": props["data-mcl-instance-key"],
    class: mergeClass("mcl-builtin-tab_view", props.class),
    id: props.id,
    role: "tablist",
    "aria-label": ariaLabel || undefined,
    "aria-orientation": "horizontal",
    "data-mcl-user-styled": props["data-mcl-user-styled"],
  };
  virtualNode.children = [
    el("div", { class: "mcl-tab-list" }, buttons, part(base, "list"), part(base, "list")),
  ];
  return virtualNode;
}
