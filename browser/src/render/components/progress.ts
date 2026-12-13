import { VirtualElement } from "../virtualTree";
import { asBoolean, asNumber, asString, el, mergeClass } from "./utilities";

export function renderProgress(virtualNode: VirtualElement, props: Record<string, any>): VirtualElement {
  const base = virtualNode.instanceKey || "progress";
  const max = Math.max(1, asNumber(props.max, 100));
  const value = Math.min(max, Math.max(0, asNumber(props.value, 0)));
  const percent = Math.round((value / max) * 1000) / 10;
  const label = asString(props.label);
  const showValue = asBoolean(props.show_value, false);
  virtualNode.tag = "div";
  virtualNode.props = {
    "data-mcl-instance-key": props["data-mcl-instance-key"],
    class: mergeClass("mcl-builtin-progress", props.class),
    id: props.id,
    role: "progressbar",
    "aria-valuemin": 0,
    "aria-valuemax": max,
    "aria-valuenow": value,
    "aria-valuetext": label ? `${label} ${percent}%` : `${percent}%`,
    "aria-label": label || undefined,
    "data-mcl-user-styled": props["data-mcl-user-styled"],
  };
  const track = el("div", { class: "mcl-progress-track" }, [], `${base}:track`, `${base}:track`);
  const fill = el("div", { class: "mcl-progress-fill" }, [], `${base}:fill`, `${base}:fill`);
  fill.styles = { width: `${percent}%` };
  track.children = [fill];
  const children: any[] = [track];
  if (label || showValue) {
    children.push(
      el(
        "span",
        { class: "mcl-progress-label" },
        [label ? `${label}${showValue ? ` · ${percent}%` : ""}` : `${percent}%`],
        `${base}:label`,
        `${base}:label`,
      ),
    );
  }
  virtualNode.children = children;
  return virtualNode;
}
