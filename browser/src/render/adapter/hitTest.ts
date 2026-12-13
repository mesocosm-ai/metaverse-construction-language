/**
 * Hit testing for the Canvas/native adapters.
 *
 * Walks the same paint order as `paint.ts` (positioned children last, higher
 * z-index on top) and returns the chain from the innermost box to the root.
 * Scroll offsets are subtracted exactly like paint, so a scrolled list still
 * maps a point to the visible row.
 */

import type { LayoutBox, Rect } from "./types";

export interface HitTestResult {
  chain: LayoutBox[];
  /** True when the point is covered by a DOM fallback subtree. */
  blockedByFallback: boolean;
}

function contains(rect: Rect, x: number, y: number): boolean {
  return x >= rect.x && x <= rect.x + rect.width && y >= rect.y && y <= rect.y + rect.height;
}

function intersect(a: Rect, b: Rect): Rect {
  const x = Math.max(a.x, b.x);
  const y = Math.max(a.y, b.y);
  const right = Math.min(a.x + a.width, b.x + b.width);
  const bottom = Math.min(a.y + a.height, b.y + b.height);
  return { x, y, width: Math.max(0, right - x), height: Math.max(0, bottom - y) };
}

function orderedChildren(box: LayoutBox): LayoutBox[] {
  return [...box.children]
    .map((child, index) => ({ child, index }))
    .sort((a, b) => {
      const az = a.child.position === "static" ? 0 : a.child.zIndex;
      const bz = b.child.position === "static" ? 0 : b.child.zIndex;
      return az - bz || a.index - b.index;
    })
    .map((entry) => entry.child);
}

function walk(
  box: LayoutBox,
  offsetX: number,
  offsetY: number,
  clip: Rect,
  x: number,
  y: number,
  chain: LayoutBox[],
): boolean {
  const paintRect: Rect = {
    x: box.border.x - offsetX,
    y: box.border.y - offsetY,
    width: box.border.width,
    height: box.border.height,
  };
  const visible = intersect(clip, paintRect);
  if (visible.width <= 0.01 || visible.height <= 0.01) return false;
  if (!contains(clip, x, y)) return false;

  if (box.fallback) {
    if (contains(paintRect, x, y)) {
      chain.push(box);
      return true;
    }
    return false;
  }

  let childClip = clip;
  if (box.clip || box.scrollableX || box.scrollableY) {
    childClip = intersect(clip, {
      x: box.content.x - offsetX + (box.scrollableX ? box.scroll.left : 0),
      y: box.content.y - offsetY + (box.scrollableY ? box.scroll.top : 0),
      width: box.content.width,
      height: box.content.height,
    });
  }
  const nextOffsetX = offsetX + (box.scrollableX ? box.scroll.left : 0);
  const nextOffsetY = offsetY + (box.scrollableY ? box.scroll.top : 0);
  for (const child of [...orderedChildren(box)].reverse()) {
    if (walk(child, nextOffsetX, nextOffsetY, childClip, x, y, chain)) {
      chain.push(box);
      return true;
    }
  }
  if (contains(paintRect, x, y)) {
    chain.push(box);
    return true;
  }
  return false;
}

export interface HitTestViewport {
  width: number;
  height: number;
}

export function hitTestLayout(
  root: LayoutBox | null,
  x: number,
  y: number,
  viewport?: HitTestViewport,
): HitTestResult {
  const chain: LayoutBox[] = [];
  if (!root) return { chain, blockedByFallback: false };
  const clip: Rect = {
    x: 0,
    y: 0,
    width: Math.max(viewport?.width ?? root.border.width, 1),
    height: Math.max(viewport?.height ?? root.border.height, 1),
  };
  const hit = walk(root, 0, 0, clip, x, y, chain);
  const blockedByFallback = hit && chain.length > 0 && chain[0].fallback === true;
  return { chain, blockedByFallback };
}

/** Nearest scrollable ancestor for a wheel event, if any. */
export function findScrollableAncestor(chain: LayoutBox[], deltaX: number, deltaY: number): LayoutBox | null {
  for (const box of chain) {
    if (deltaY !== 0 && box.scrollableY) return box;
    if (deltaX !== 0 && box.scrollableX) return box;
  }
  return null;
}
