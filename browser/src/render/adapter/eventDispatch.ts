/**
 * Renderer-neutral event dispatch.
 *
 * `DOMRendererAdapter` implements the same semantics with DOM listeners: the
 * innermost bound element handles the click, ancestors are skipped, and a
 * handler declared with `bubble: true` opts back into legacy bubbling.  Canvas
 * and native adapters reuse this module so the semantics cannot drift.
 */

import type { VirtualElement } from "../virtualTree";

export type EventDispatchMode = "nearest" | "bubble";

export interface DispatchTarget {
  node: VirtualElement | null;
  key: string;
}

export interface SyntheticEventLike {
  type: string;
  target: any;
  currentTarget: any;
  isTrusted: boolean;
  preventDefault(): void;
  stopPropagation(): void;
}

export interface DispatchOptions {
  mode: EventDispatchMode;
  eventName: string;
  targets: DispatchTarget[];
  makeEvent: (target: DispatchTarget) => SyntheticEventLike;
}

const EVENT_ACTION_FLAG = "__mclEventAction";
const EVENT_BUBBLE_FLAG = "__mclBubble";

/** The handler bound to one event name on a node, if any. */
export function findEventHandlers(node: VirtualElement | null, eventName: string): Array<(...args: any[]) => any> {
  if (!node || !node.props) return [];
  const candidates = [node.props[eventName], node.props[eventName.toLowerCase()]];
  const handler = candidates.find((value) => typeof value === "function");
  return handler ? [handler as (...args: any[]) => any] : [];
}

/**
 * Dispatch an event to a chain of boxes ordered nearest → outermost.
 *
 * Returns how many handlers ran (0 means nothing was bound).  The caller still
 * owns focus/scroll side effects.
 */
export function dispatchEventChain(options: DispatchOptions): number {
  const { mode, eventName, targets, makeEvent } = options;
  let invoked = 0;
  let handled = false;
  for (const target of targets) {
    const handlers = findEventHandlers(target.node, eventName);
    if (handlers.length === 0) continue;
    const handler = handlers[0];
    const isAction = (handler as any)[EVENT_ACTION_FLAG] === true;
    const bubbles = (handler as any)[EVENT_BUBBLE_FLAG] === true;
    if (handled) {
      // Only explicit bubble handlers may still run after a nearest handler.
      if (!(isAction && bubbles)) continue;
    }
    const event = makeEvent(target);
    handler(event);
    invoked += 1;
    if (mode === "nearest" && !(isAction && bubbles)) {
      handled = true;
    }
  }
  return invoked;
}

export function makeSyntheticEvent(
  type: string,
  target: any,
  currentTarget: any = target,
): SyntheticEventLike {
  return {
    type,
    target,
    currentTarget,
    isTrusted: true,
    preventDefault() {
      /* no-op: adapters do not own browser defaults */
    },
    stopPropagation() {
      /* no-op: chain dispatch already stops at the nearest handler */
    },
  };
}
