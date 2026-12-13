/**
 * Imperative behaviours for composite components (dialog, tablist, menu, ...).
 *
 * Renderers stay pure; the DOM adapter calls attach/update/detach around a
 * mounted element.  The same `behavior` list is part of the component
 * descriptor so a Canvas/native adapter (T3) can implement the equivalent host
 * hooks instead of relying on DOM listeners.
 */

import { getComponentDescriptor } from "./componentContract.generated";
import { focusableElements } from "./components/utilities";

interface BehaviorState {
  role: string;
  props: Record<string, any>;
  cleanup: () => void;
  update: (props: Record<string, any>) => void;
}

const BEHAVIORS = new WeakMap<HTMLElement, BehaviorState>();

function emit(props: Record<string, any>, eventName: string, payload: Record<string, any> = {}): void {
  const emitter = props?.__mclEmit;
  if (typeof emitter === "function") void emitter(eventName, payload);
}

function behaviorList(name: string): string[] {
  const descriptor = getComponentDescriptor(name);
  return Array.isArray(descriptor?.behavior) ? descriptor!.behavior : [];
}

function setupDialog(element: HTMLElement, initialState: Record<string, any>): BehaviorState {
  const state: BehaviorState = {
    role: "dialog",
    props: { ...initialState },
    cleanup: () => undefined,
    update: () => undefined,
  };
  const ownerDocument = element.ownerDocument;
  const ownerWindow = ownerDocument?.defaultView ?? null;
  let previousFocus = ownerDocument?.activeElement as HTMLElement | null;
  const readOpen = (props: Record<string, any>): boolean =>
    props.open !== undefined
      ? Boolean(props.open)
      : element.getAttribute("data-mcl-dialog-open") === "true";
  let wasOpen = readOpen(state.props);

  const focusInitial = () => {
    const focusable = focusableElements(element);
    const target = focusable[0] ?? element;
    try {
      target.focus();
    } catch {
      // jsdom/iframe restrictions are non-fatal.
    }
  };
  if (wasOpen) focusInitial();

  const onKeyDown = (event: KeyboardEvent) => {
    if (event.key === "Escape") {
      event.preventDefault();
      emit(state.props, "close", {});
      return;
    }
    if (event.key !== "Tab") return;
    const focusable = focusableElements(element);
    if (focusable.length === 0) {
      event.preventDefault();
      element.focus();
      return;
    }
    const first = focusable[0];
    const last = focusable[focusable.length - 1];
    const active = ownerDocument?.activeElement as HTMLElement | null;
    if (event.shiftKey && (active === first || active === element)) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && active === last) {
      event.preventDefault();
      first.focus();
    }
  };
  element.addEventListener("keydown", onKeyDown);

  state.update = (next: Record<string, any>) => {
    state.props = { ...next };
    const open = readOpen(next);
    if (open && !wasOpen) {
      previousFocus = ownerDocument?.activeElement as HTMLElement | null;
      focusInitial();
    } else if (!open && wasOpen) {
      try {
        previousFocus?.focus();
      } catch {
        // ignore
      }
    }
    wasOpen = open;
  };
  state.cleanup = () => {
    element.removeEventListener("keydown", onKeyDown);
    if (wasOpen) {
      try {
        previousFocus?.focus();
      } catch {
        // ignore
      }
    }
    void ownerWindow;
  };
  return state;
}

function setupTablist(element: HTMLElement, initialState: Record<string, any>): BehaviorState {
  const state: BehaviorState = {
    role: "tablist",
    props: { ...initialState },
    cleanup: () => undefined,
    update: (next) => {
      state.props = { ...next };
    },
  };
  const onKeyDown = (event: KeyboardEvent) => {
    const tabs = Array.from(element.querySelectorAll<HTMLElement>('[role="tab"]:not([disabled])'));
    if (tabs.length === 0) return;
    const selectedTab = element.querySelector<HTMLElement>('[role="tab"][aria-selected="true"]');
    const activeKey = String(
      state.props.input_context
        ?? state.props.active
        ?? selectedTab?.getAttribute("data-tab-key")
        ?? "",
    );
    const activeIndex = Math.max(0, tabs.findIndex((tab) => tab.getAttribute("data-tab-key") === activeKey));
    let nextIndex = activeIndex;
    if (event.key === "ArrowRight") nextIndex = (activeIndex + 1) % tabs.length;
    else if (event.key === "ArrowLeft") nextIndex = (activeIndex - 1 + tabs.length) % tabs.length;
    else if (event.key === "Home") nextIndex = 0;
    else if (event.key === "End") nextIndex = tabs.length - 1;
    else return;
    event.preventDefault();
    const next = tabs[nextIndex];
    next.focus();
    const key = next.getAttribute("data-tab-key") ?? "";
    if (key) emit(state.props, "change", { input_context: key, value: key });
  };
  element.addEventListener("keydown", onKeyDown);
  state.cleanup = () => element.removeEventListener("keydown", onKeyDown);
  return state;
}

function setupMenu(element: HTMLElement, initialState: Record<string, any>): BehaviorState {
  const state: BehaviorState = {
    role: "menu",
    props: { ...initialState },
    cleanup: () => undefined,
    update: (next) => {
      state.props = { ...next };
    },
  };
  const items = () => Array.from(element.querySelectorAll<HTMLElement>('[role="menuitem"]:not([disabled])'));
  const onKeyDown = (event: KeyboardEvent) => {
    const nodes = items();
    if (nodes.length === 0) return;
    const active = element.ownerDocument?.activeElement as HTMLElement | null;
    const index = Math.max(0, nodes.indexOf(active as HTMLElement));
    if (event.key === "ArrowDown") {
      event.preventDefault();
      nodes[(index + 1) % nodes.length].focus();
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      nodes[(index - 1 + nodes.length) % nodes.length].focus();
    } else if (event.key === "Home") {
      event.preventDefault();
      nodes[0].focus();
    } else if (event.key === "End") {
      event.preventDefault();
      nodes[nodes.length - 1].focus();
    } else if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      const key = (active as HTMLElement | null)?.getAttribute("data-menu-key") ?? "";
      if (key) emit(state.props, "select", { input_context: key, value: key });
    } else if (event.key === "Escape") {
      event.preventDefault();
      emit(state.props, "close", {});
    }
  };
  element.addEventListener("keydown", onKeyDown);
  state.cleanup = () => element.removeEventListener("keydown", onKeyDown);
  return state;
}

export function attachComponentBehavior(element: HTMLElement, roleOrName: string, props: Record<string, any> = {}): void {
  const role = String(roleOrName || "");
  if (!role) return;
  const existing = BEHAVIORS.get(element);
  if (existing) {
    existing.update(props);
    return;
  }
  const behaviors = behaviorList(role);
  let state: BehaviorState | null = null;
  if (behaviors.includes("dialog")) state = setupDialog(element, props);
  else if (behaviors.includes("tablist")) state = setupTablist(element, props);
  else if (behaviors.includes("menu")) state = setupMenu(element, props);
  if (state) BEHAVIORS.set(element, state);
}

export function updateComponentBehavior(element: HTMLElement, props: Record<string, any> = {}): void {
  const state = BEHAVIORS.get(element);
  if (state) state.update(props);
}

export function detachComponentBehavior(element: HTMLElement): void {
  const state = BEHAVIORS.get(element);
  if (!state) return;
  state.cleanup();
  BEHAVIORS.delete(element);
}

export function hasComponentBehavior(element: HTMLElement): boolean {
  return BEHAVIORS.has(element);
}
