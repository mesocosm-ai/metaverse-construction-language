import { VirtualElement, VirtualTree } from "../virtualTree";
import { asBoolean, asString, el, mergeClass } from "./utilities";

export function renderDialog(virtualNode: VirtualElement, props: Record<string, any>): VirtualElement {
  const base = virtualNode.instanceKey || "dialog";
  const open = asBoolean(props.open, false);
  const title = asString(props.title);
  const description = asString(props.description);
  const closeText = asString(props.close_text, "关闭");
  const size = ["sm", "md", "lg"].includes(asString(props.size)) ? asString(props.size) : "md";
  const ariaLabel = asString(props.aria_label);
  const closeOnBackdrop = asBoolean(props.close_on_backdrop, true);
  const titleId = `${base}:title`;
  const descriptionId = `${base}:description`;
  const emit = (eventName: string, payload: Record<string, any>) => {
    const emitter = props.__mclEmit;
    if (typeof emitter === "function") void emitter(eventName, payload);
  };

  const rootProps: Record<string, any> = {
    "data-mcl-instance-key": props["data-mcl-instance-key"],
    class: mergeClass("mcl-builtin-dialog", `mcl-dialog-${size}`, props.class),
    id: props.id,
    "data-mcl-dialog": "true",
    "data-mcl-dialog-open": open ? "true" : "false",
    "data-mcl-dialog-size": size,
    "data-mcl-user-styled": props["data-mcl-user-styled"],
  };

  if (!open) {
    virtualNode.tag = "div";
    virtualNode.props = { ...rootProps, hidden: true };
    virtualNode.children = [];
    return virtualNode;
  }

  const headerChildren: VirtualTree[] = [];
  if (title) {
    headerChildren.push(el("h2", { id: titleId, class: "mcl-dialog-title" }, [title], `${base}:title`, `${base}:title`));
  }
  headerChildren.push(
    el(
      "button",
      {
        type: "button",
        class: "mcl-dialog-close",
        "aria-label": closeText,
        onClick: () => emit("close", {}),
      },
      ["×"],
      `${base}:close`,
      `${base}:close`,
    ),
  );

  const bodyChildren: VirtualTree[] = [];
  if (description) {
    bodyChildren.push(
      el(
        "p",
        { id: descriptionId, class: "mcl-dialog-description" },
        [description],
        `${base}:description`,
        `${base}:description`,
      ),
    );
  }
  bodyChildren.push(...(virtualNode.children as VirtualTree[]));

  const dialog = el(
    "div",
    {
      class: "mcl-dialog",
      role: "dialog",
      "aria-modal": "true",
      "aria-label": !title && !description ? ariaLabel || undefined : undefined,
      "aria-labelledby": title ? titleId : undefined,
      "aria-describedby": description ? descriptionId : undefined,
      tabindex: -1,
      "data-mcl-dialog-content": "true",
    },
    [
      el("div", { class: "mcl-dialog-head" }, headerChildren, `${base}:head`, `${base}:head`),
      el("div", { class: "mcl-dialog-body" }, bodyChildren, `${base}:body`, `${base}:body`),
    ],
    `${base}:content`,
    `${base}:content`,
  );

  const overlay = el(
    "div",
    {
      class: "mcl-dialog-overlay",
      "data-mcl-dialog-overlay": "true",
      onClick: (event: Event) => {
        if (!closeOnBackdrop) return;
        if (event.target !== event.currentTarget) return;
        emit("backdrop", {});
        emit("close", {});
      },
    },
    [dialog],
    `${base}:overlay`,
    `${base}:overlay`,
  );

  virtualNode.tag = "div";
  virtualNode.props = rootProps;
  virtualNode.children = [overlay];
  return virtualNode;
}
