import { VirtualElement } from "../virtualTree";
import { asString, el, mergeClass } from "./utilities";

const TONES = new Set(["neutral", "info", "success", "warning", "danger"]);

export function renderBadge(virtualNode: VirtualElement, props: Record<string, any>): VirtualElement {
  const toneValue = asString(props.tone, "neutral");
  const tone = TONES.has(toneValue) ? toneValue : "neutral";
  const text = asString(props.text);
  const label = asString(props.aria_label);
  virtualNode.tag = "span";
  virtualNode.props = {
    "data-mcl-instance-key": props["data-mcl-instance-key"],
    class: mergeClass("mcl-builtin-badge", `mcl-badge-${tone}`, props.class),
    id: props.id,
    role: "status",
    "aria-label": label || undefined,
    "data-mcl-user-styled": props["data-mcl-user-styled"],
  };
  virtualNode.children = [el("span", { class: "mcl-badge-text" }, [text], `${virtualNode.instanceKey}:text`, `${virtualNode.instanceKey}:text`)];
  return virtualNode;
}
