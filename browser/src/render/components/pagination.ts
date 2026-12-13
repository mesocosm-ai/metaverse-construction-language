import { VirtualElement, VirtualTree } from "../virtualTree";
import { asNumber, asString, clampPage, el, mergeClass } from "./utilities";

function pageWindow(current: number, total: number, siblings: number): number[] {
  const windowSize = siblings * 2 + 5;
  if (total <= windowSize) return Array.from({ length: total }, (_, index) => index + 1);
  const start = Math.max(1, current - siblings - 1);
  const end = Math.min(total, start + windowSize - 1);
  const adjustedStart = Math.max(1, end - windowSize + 1);
  return Array.from({ length: end - adjustedStart + 1 }, (_, index) => adjustedStart + index);
}

export function renderPagination(virtualNode: VirtualElement, props: Record<string, any>): VirtualElement {
  const base = virtualNode.instanceKey || "pagination";
  const pages = Math.max(1, Math.trunc(asNumber(props.pages, 1)));
  const current = clampPage(props.input_context ?? props.page, pages);
  const siblings = Math.max(0, Math.trunc(asNumber(props.siblings, 1)));
  const ariaLabel = asString(props.label, "分页") || "分页";
  const emit = (next: number) => {
    if (next < 1 || next > pages || next === current) return;
    const emitter = props.__mclEmit;
    if (typeof emitter === "function") void emitter("change", { input_context: next, page: next });
  };

  const makeButton = (key: string, label: string, target: number, options: { current?: boolean; disabled?: boolean } = {}) =>
    el(
      "button",
      {
        type: "button",
        class: mergeClass("mcl-page", options.current ? "mcl-page-current" : ""),
        "aria-current": options.current ? "page" : undefined,
        "aria-label": options.current ? `第 ${target} 页，当前页` : `第 ${target} 页`,
        disabled: options.disabled,
        "data-page": target,
        onClick: () => emit(target),
      },
      [label],
      `${base}:page:${key}`,
      `${base}:page:${key}`,
    );

  const buttons: VirtualTree[] = [];
  buttons.push(makeButton("prev", "‹", current - 1, { disabled: current <= 1 }));
  const windowPages = pageWindow(current, pages, siblings);
  if (windowPages[0] > 1) {
    buttons.push(makeButton("first", "1", 1, { current: current === 1 }));
    if (windowPages[0] > 2) buttons.push(el("span", { class: "mcl-page-gap", "aria-hidden": "true" }, ["…"], `${base}:gap:start`, `${base}:gap:start`));
  }
  for (const page of windowPages) {
    buttons.push(makeButton(String(page), String(page), page, { current: page === current }));
  }
  if (windowPages[windowPages.length - 1] < pages) {
    if (windowPages[windowPages.length - 1] < pages - 1) {
      buttons.push(el("span", { class: "mcl-page-gap", "aria-hidden": "true" }, ["…"], `${base}:gap:end`, `${base}:gap:end`));
    }
    buttons.push(makeButton("last", String(pages), pages, { current: current === pages }));
  }
  buttons.push(makeButton("next", "›", current + 1, { disabled: current >= pages }));

  virtualNode.tag = "nav";
  virtualNode.props = {
    "data-mcl-instance-key": props["data-mcl-instance-key"],
    class: mergeClass("mcl-builtin-pagination", props.class),
    id: props.id,
    role: "navigation",
    "aria-label": ariaLabel,
    "data-mcl-user-styled": props["data-mcl-user-styled"],
  };
  virtualNode.children = [el("div", { class: "mcl-page-list" }, buttons, `${base}:list`, `${base}:list`)];
  return virtualNode;
}
