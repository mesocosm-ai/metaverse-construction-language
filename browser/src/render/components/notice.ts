import { VirtualElement, VirtualTree } from "../virtualTree";
import { asBoolean, asString, el, mergeClass, part } from "./utilities";

const KINDS = new Set(["info", "success", "warning", "error"]);

export function renderNotice(virtualNode: VirtualElement, props: Record<string, any>): VirtualElement {
  const base = virtualNode.instanceKey || "notice";
  const kindValue = asString(props.kind, "info");
  const kind = KINDS.has(kindValue) ? kindValue : "info";
  const title = asString(props.title);
  const text = asString(props.text);
  const dismissible = asBoolean(props.dismissible, false);
  const closeText = asString(props.close_text, "关闭");
  const live = asString(props.aria_live) || (kind === "error" || kind === "warning" ? "assertive" : "polite");
  const role = kind === "error" || kind === "warning" ? "alert" : "status";
  const emit = (eventName: string, payload: Record<string, any>) => {
    const emitter = props.__mclEmit;
    if (typeof emitter === "function") void emitter(eventName, payload);
  };

  const content: VirtualTree[] = [];
  if (title) {
    content.push(el("strong", { class: "mcl-notice-title" }, [title], `${base}:title`, `${base}:title`));
  }
  if (text) {
    content.push(el("span", { class: "mcl-notice-text" }, [text], `${base}:text`, `${base}:text`));
  }
  if (dismissible) {
    content.push(
      el(
        "button",
        {
          type: "button",
          class: "mcl-notice-close",
          "aria-label": closeText,
          onClick: () => emit("close", {}),
        },
        ["×"],
        `${base}:close`,
        `${base}:close`,
      ),
    );
  }

  virtualNode.tag = "div";
  virtualNode.props = {
    "data-mcl-instance-key": props["data-mcl-instance-key"],
    class: mergeClass("mcl-builtin-notice", `mcl-notice-${kind}`, props.class),
    id: props.id,
    role,
    "aria-live": live,
    "aria-atomic": "true",
    "data-mcl-notice-kind": kind,
    "data-mcl-user-styled": props["data-mcl-user-styled"],
  };
  virtualNode.children = [
    el("div", { class: "mcl-notice-content" }, content, part(base, "content"), part(base, "content")),
  ];
  return virtualNode;
}
