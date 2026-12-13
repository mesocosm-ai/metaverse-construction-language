import { VirtualElement } from "../virtualTree";
import { asString, el, mergeClass } from "./utilities";

export function renderAvatar(virtualNode: VirtualElement, props: Record<string, any>): VirtualElement {
  const base = virtualNode.instanceKey || "avatar";
  const src = asString(props.src);
  const name = asString(props.name);
  const alt = asString(props.alt) || name || "头像";
  const size = ["sm", "md", "lg"].includes(asString(props.size)) ? asString(props.size) : "md";
  const initials = name
    .trim()
    .split(/\s+/)
    .slice(0, 2)
    .map((part) => part.slice(0, 1).toUpperCase())
    .join("") || "?";
  virtualNode.tag = "span";
  virtualNode.props = {
    "data-mcl-instance-key": props["data-mcl-instance-key"],
    class: mergeClass("mcl-builtin-avatar", `mcl-avatar-${size}`, props.class),
    id: props.id,
    role: "img",
    "aria-label": alt,
    "data-mcl-user-styled": props["data-mcl-user-styled"],
  };
  virtualNode.children = src
    ? [el("img", { class: "mcl-avatar-image", src, alt }, [], `${base}:image`, `${base}:image`)]
    : [el("span", { class: "mcl-avatar-initials", "aria-hidden": "true" }, [initials], `${base}:initials`, `${base}:initials`)];
  return virtualNode;
}
