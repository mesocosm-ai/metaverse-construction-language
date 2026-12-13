/**
 * Layout → paint commands.  The Canvas and native adapters both consume this
 * list; keeping it separate from a 2D context means the same scene can be
 * replayed by a recording surface in tests and by a native host.
 */

import type { FontSpec, LayoutBox, Rect } from "./types";

export type PaintCommand =
  | { type: "save" }
  | { type: "restore" }
  | { type: "clip"; rect: Rect }
  | {
      type: "rect";
      rect: Rect;
      fill?: string;
      stroke?: string;
      lineWidth: number;
      radius: number;
      alpha: number;
    }
  | {
      type: "text";
      text: string;
      x: number;
      y: number;
      font: FontSpec;
      color: string;
      alpha: number;
    };

export interface PaintOptions {
  viewportWidth: number;
  viewportHeight: number;
}

export interface PaintResult {
  commands: PaintCommand[];
  opCount: number;
}

function intersect(a: Rect, b: Rect): Rect {
  const x = Math.max(a.x, b.x);
  const y = Math.max(a.y, b.y);
  const right = Math.min(a.x + a.width, b.x + b.width);
  const bottom = Math.min(a.y + a.height, b.y + b.height);
  return {
    x,
    y,
    width: Math.max(0, right - x),
    height: Math.max(0, bottom - y),
  };
}

function isEmpty(rect: Rect): boolean {
  return rect.width <= 0.01 || rect.height <= 0.01;
}

function paintOrder(box: LayoutBox): LayoutBox[] {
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
  commands: PaintCommand[],
): void {
  if (box.fallback) {
    // The DOM fallback layer paints (and hits) this subtree.
    return;
  }
  const x = box.border.x - offsetX;
  const y = box.border.y - offsetY;
  const paintRect: Rect = { x, y, width: box.border.width, height: box.border.height };
  const visible = intersect(clip, paintRect);
  if (isEmpty(visible)) return;

  if (box.background || box.borderColor) {
    commands.push({
      type: "rect",
      rect: paintRect,
      fill: box.background,
      stroke: box.borderColor,
      lineWidth: Math.max(
        box.borderWidths.top,
        box.borderWidths.right,
        box.borderWidths.bottom,
        box.borderWidths.left,
      ),
      radius: box.radius,
      alpha: box.opacity,
    });
  }
  for (const run of box.textRuns) {
    commands.push({
      type: "text",
      text: run.text,
      x: run.x - offsetX,
      y: run.y - offsetY,
      font: run.font,
      color: run.color,
      alpha: box.opacity,
    });
  }

  let childClip = clip;
  let clipPushed = false;
  if (box.clip || box.scrollableX || box.scrollableY) {
    childClip = intersect(clip, {
      x: box.content.x - offsetX + (box.scrollableX ? box.scroll.left : 0),
      y: box.content.y - offsetY + (box.scrollableY ? box.scroll.top : 0),
      width: box.content.width,
      height: box.content.height,
    });
    commands.push({ type: "save" });
    commands.push({ type: "clip", rect: childClip });
    clipPushed = true;
  }
  const nextOffsetX = offsetX + (box.scrollableX ? box.scroll.left : 0);
  const nextOffsetY = offsetY + (box.scrollableY ? box.scroll.top : 0);
  for (const child of paintOrder(box)) {
    walk(child, nextOffsetX, nextOffsetY, childClip, commands);
  }
  if (clipPushed) commands.push({ type: "restore" });
}

export function paintLayout(root: LayoutBox | null, options: PaintOptions): PaintResult {
  const commands: PaintCommand[] = [];
  if (root) {
    const viewport: Rect = { x: 0, y: 0, width: options.viewportWidth, height: options.viewportHeight };
    commands.push({ type: "save" });
    commands.push({ type: "clip", rect: viewport });
    walk(root, 0, 0, viewport, commands);
    commands.push({ type: "restore" });
  }
  return { commands, opCount: commands.length };
}

/** Replay paint commands into a minimal surface (used by Canvas and tests). */
export interface PaintSurface {
  save(): void;
  restore(): void;
  clipRect(rect: Rect): void;
  fillRect(rect: Rect, color: string, radius: number, alpha: number): void;
  strokeRect(rect: Rect, color: string, lineWidth: number, radius: number, alpha: number): void;
  fillText(text: string, x: number, y: number, font: FontSpec, color: string, alpha: number): void;
}

export function replayPaint(commands: PaintCommand[], surface: PaintSurface): number {
  let ops = 0;
  for (const command of commands) {
    switch (command.type) {
      case "save":
        surface.save();
        break;
      case "restore":
        surface.restore();
        break;
      case "clip":
        surface.clipRect(command.rect);
        break;
      case "rect":
        if (command.fill) surface.fillRect(command.rect, command.fill, command.radius, command.alpha);
        if (command.stroke && command.lineWidth > 0) {
          surface.strokeRect(command.rect, command.stroke, command.lineWidth, command.radius, command.alpha);
        }
        ops += 1;
        break;
      case "text":
        surface.fillText(command.text, command.x, command.y, command.font, command.color, command.alpha);
        ops += 1;
        break;
      default:
        break;
    }
  }
  return ops;
}
