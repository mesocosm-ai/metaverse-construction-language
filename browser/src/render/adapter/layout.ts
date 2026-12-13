/**
 * Renderer-neutral layout for the Canvas/native adapters (T3 narrow prototype).
 *
 * Supported: block flow, flex row/column (wrap, gap, align, justify,
 * grow/shrink/basis, min/max), a deliberately tiny grid subset
 * (`repeat(N|auto-fit, minmax(x, 1fr))` equal columns + `1 / -1` spanning),
 * absolute/fixed positioning, overflow clipping/scroll and text layout.
 *
 * Not supported (reported as `MCL-RENDER-003` and approximated): sticky,
 * multi-column/auto-flow grid beyond the subset, inline formatting contexts.
 */

import type { VirtualElement, VirtualTree } from "../virtualTree";
import type { LayoutBox, RendererDiagnostic, TextRun } from "./types";
import {
  type ComputedStyle,
  type LengthContext,
  StyleSheet,
  fontSpecOf,
  parseLength,
  readBorderColor,
  readBorderRadius,
  readBorderWidth,
  readEdges,
  resolveColor,
  resolveVars,
} from "./style";
import { type TextMeasurer, wrapText } from "./text";

export interface LayoutOptions {
  viewportWidth: number;
  viewportHeight: number;
  measurer: TextMeasurer;
  stylesheet: StyleSheet;
  strategyFor?: (node: VirtualElement) => "native" | "hybrid-dom";
  scrollState?: Map<string, { top: number; left: number }>;
  fallbackHeights?: Map<string, number>;
  maxNodes?: number;
}

export interface LayoutResult {
  root: LayoutBox | null;
  boxes: LayoutBox[];
  fallbackRoots: LayoutBox[];
  diagnostics: RendererDiagnostic[];
}

interface LayoutContext {
  options: LayoutOptions;
  boxes: LayoutBox[];
  fallbackRoots: LayoutBox[];
  diagnostics: RendererDiagnostic[];
  diagnosticKeys: Set<string>;
  count: number;
  exceeded: boolean;
}

interface Edges {
  top: number;
  right: number;
  bottom: number;
  left: number;
}

interface FlowResult {
  contentHeight: number;
  contentExtentWidth: number;
  children: LayoutBox[];
  absolute: VirtualElement[];
}

const INLINE_TAGS = new Set([
  "span",
  "text",
  "a",
  "b",
  "i",
  "em",
  "strong",
  "small",
  "label",
  "code",
  "abbr",
  "time",
  "u",
  "s",
]);
const INLINE_BLOCK_TAGS = new Set(["input", "button", "select", "textarea", "img", "svg", "canvas"]);

const MAX_DEPTH = 80;

function rect(x: number, y: number, width: number, height: number) {
  return { x, y, width: Math.max(0, width), height: Math.max(0, height) };
}

function resolvePaintColor(raw: string | undefined, custom: Record<string, string>): string | undefined {
  if (!raw) return undefined;
  const value = resolveVars(raw, custom).trim();
  if (!value || value === "transparent" || value === "none") return undefined;
  return value;
}

function clamp(value: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, value));
}

function isElement(value: VirtualTree | undefined | null): value is VirtualElement {
  return Boolean(value) && typeof value === "object";
}

function isStringChild(value: VirtualTree | undefined | null): value is string | number {
  return typeof value === "string" || typeof value === "number";
}

function defaultDisplay(tag: string | undefined): string {
  const normalized = String(tag ?? "div").toLowerCase();
  if (INLINE_TAGS.has(normalized)) return "inline";
  if (INLINE_BLOCK_TAGS.has(normalized)) return "inline-block";
  return "block";
}

function splitGap(style: ComputedStyle, ctx: LengthContext): { row: number; column: number } {
  const gap = style.decl.gap;
  if (gap) {
    const parts = resolveVars(gap, style.custom).split(/\s+/).filter(Boolean);
    const values = parts.map((part) => parseLength(part, ctx, style.custom) ?? 0);
    if (values.length >= 2) return { row: values[0], column: values[1] };
    return { row: values[0] ?? 0, column: values[0] ?? 0 };
  }
  return {
    row: parseLength(style.decl["row-gap"], ctx, style.custom) ?? 0,
    column: parseLength(style.decl["column-gap"], ctx, style.custom) ?? 0,
  };
}

function lineClampOf(style: ComputedStyle): number | undefined {
  const raw = style.decl["-webkit-line-clamp"] ?? style.decl["line-clamp"];
  if (!raw) return undefined;
  const value = parseInt(raw, 10);
  return Number.isFinite(value) && value > 0 ? value : undefined;
}

function textAlignOf(style: ComputedStyle): "left" | "center" | "right" {
  const value = String(style.decl["text-align"] ?? "left").toLowerCase();
  if (value === "center") return "center";
  if (value === "right" || value === "end") return "right";
  return "left";
}

function a11yRoleFor(role: string): string {
  switch (role) {
    case "button":
      return "button";
    case "link_button":
      return "link";
    case "input":
    case "text_input":
    case "textarea":
    case "time_select":
    case "select":
      return "textbox";
    case "checkbox":
      return "checkbox";
    case "radio":
      return "radio";
    case "dialog":
      return "dialog";
    case "table":
      return "table";
    default:
      return "group";
  }
}

function labelOf(node: VirtualElement): string {
  const props = node.props ?? {};
  const explicit = props["aria-label"] ?? props["aria_label"];
  if (explicit !== undefined && explicit !== null && explicit !== "") return String(explicit);
  if (props.placeholder !== undefined && props.placeholder !== "") return String(props.placeholder);
  if (props.text !== undefined && props.text !== "") return String(props.text);
  const strings = (node.children ?? []).filter((child) => isStringChild(child));
  if (strings.length > 0) return strings.map((child) => String(child)).join(" ").slice(0, 200);
  return "";
}

function report(
  ctx: LayoutContext,
  code: string,
  level: RendererDiagnostic["level"],
  message: string,
  nodeKey?: string,
  detail?: Record<string, unknown>,
): void {
  const key = `${code}|${nodeKey ?? ""}|${message}`;
  if (ctx.diagnosticKeys.has(key)) return;
  ctx.diagnosticKeys.add(key);
  if (ctx.diagnostics.length >= 200) return;
  ctx.diagnostics.push({ code, level, message, nodeKey, detail });
}

function makeBox(
  node: VirtualElement | null,
  key: string,
  role: string,
  border: { x: number; y: number; width: number; height: number },
): LayoutBox {
  return {
    key,
    node,
    role,
    border: { ...border },
    content: { ...border },
    children: [],
    textRuns: [],
    scrollableX: false,
    scrollableY: false,
    clip: false,
    scroll: { top: 0, left: 0, maxTop: 0, maxLeft: 0 },
    contentWidth: 0,
    contentHeight: 0,
    zIndex: 0,
    position: "static",
    opacity: 1,
    borderWidths: { top: 0, right: 0, bottom: 0, left: 0 },
    radius: 0,
    padding: { top: 0, right: 0, bottom: 0, left: 0 },
    font: { family: "system-ui, -apple-system, sans-serif", size: 14, weight: 400, lineHeight: 20 },
    textColor: "#333333",
    fallback: false,
    focusable: false,
    a11yRole: a11yRoleFor(role),
    a11yLabel: node ? labelOf(node) : "",
    parent: null,
  };
}

function translateBox(box: LayoutBox, dx: number, dy: number): void {
  if (dx === 0 && dy === 0) return;
  box.border.x += dx;
  box.border.y += dy;
  box.content.x += dx;
  box.content.y += dy;
  for (const run of box.textRuns) {
    run.x += dx;
    run.y += dy;
  }
  for (const child of box.children) translateBox(child, dx, dy);
}

function applyWidth(box: LayoutBox, width: number): void {
  const delta = width - box.border.width;
  if (delta === 0) return;
  const oldContentWidth = box.content.width;
  box.border.width = Math.max(0, width);
  box.content.width = Math.max(0, box.content.width + delta);
  for (const child of box.children) {
    if (child.position === "static") {
      if (child.border.width >= oldContentWidth - 0.5) {
        applyWidth(child, Math.max(0, child.border.width + delta));
      }
    }
  }
}

function edgeBorders(style: ComputedStyle, base: LengthContext) {
  return {
    top: readBorderWidth(style, "top", base),
    right: readBorderWidth(style, "right", base),
    bottom: readBorderWidth(style, "bottom", base),
    left: readBorderWidth(style, "left", base),
  };
}

function resolveLengthStyle(
  style: ComputedStyle,
  prop: string,
  base: LengthContext,
  fallback: number | null = null,
): number | null {
  if (style.decl[prop] === undefined) return fallback;
  const value = parseLength(style.decl[prop], base, style.custom);
  return value === null ? fallback : value;
}

function isBorderBox(style: ComputedStyle): boolean {
  return String(style.decl["box-sizing"] ?? "content-box").toLowerCase() === "border-box";
}

function contentFromBorder(width: number, style: ComputedStyle, padding: Edges, borders: Edges): number {
  return isBorderBox(style)
    ? Math.max(0, width - padding.left - padding.right - borders.left - borders.right)
    : Math.max(0, width);
}

function borderFromContent(content: number, _style: ComputedStyle, padding: Edges, borders: Edges): number {
  // The border box is always content + padding + border; `box-sizing` only
  // changes how a *specified* width maps onto the content box.
  return content + padding.left + padding.right + borders.left + borders.right;
}


function intrinsicTextWidth(
  node: VirtualElement,
  style: ComputedStyle,
  ctx: LayoutContext,
  base: LengthContext,
): number {
  const strings = (node.children ?? []).filter((child) => isStringChild(child)) as Array<string | number>;
  if (strings.length === 0) return 0;
  const font = fontSpecOf(style, base);
  const text = strings.map((child) => String(child)).join("");
  const lines = text.split("\n");
  return Math.max(...lines.map((line) => ctx.options.measurer.measure(line, font)), 0);
}

function intrinsicElementWidth(
  node: VirtualElement,
  style: ComputedStyle,
  ctx: LayoutContext,
  base: LengthContext,
  depth = 0,
): number {
  if (depth > 12) return 0;
  const padding = readEdges(style, "padding", base);
  const borders = edgeBorders(style, base);
  const textWidth = intrinsicTextWidth(node, style, ctx, base);
  const children = (node.children ?? []).filter(isElement);
  const display = String(style.decl.display ?? defaultDisplay(node.tag)).toLowerCase();
  let content = textWidth;
  if (children.length === 0) {
    return content + padding.left + padding.right + borders.left + borders.right;
  }
  const gap = splitGap(style, base);
  if (display === "flex" || display === "inline-flex") {
    const isRow = String(style.decl["flex-direction"] ?? "row").toLowerCase().startsWith("row");
    let total = 0;
    let maxChild = 0;
    for (const child of children) {
      const childStyle = ctx.options.stylesheet.resolve(child, [...[], node], style, {});
      const margin = readEdges(childStyle, "margin", base);
      const childWidth = intrinsicElementWidth(child, childStyle, ctx, base, depth + 1) + margin.left + margin.right;
      total += childWidth;
      maxChild = Math.max(maxChild, childWidth);
    }
    content = Math.max(content, isRow ? total + gap.column * Math.max(0, children.length - 1) : maxChild);
  } else if (display === "grid") {
    const template = parseGridColumns(style.decl["grid-template-columns"]);
    if (template && template.count > 0) {
      const childWidth = children.reduce(
        (max, child) => {
          const childStyle = ctx.options.stylesheet.resolve(child, [...[], node], style, {});
          return Math.max(max, intrinsicElementWidth(child, childStyle, ctx, base, depth + 1));
        },
        0,
      );
      content = Math.max(content, childWidth * template.count + gap.column * Math.max(0, template.count - 1));
    } else {
      content = Math.max(
        content,
        children.reduce((max, child) => {
          const childStyle = ctx.options.stylesheet.resolve(child, [...[], node], style, {});
          return Math.max(max, intrinsicElementWidth(child, childStyle, ctx, base, depth + 1));
        }, 0),
      );
    }
  } else {
    for (const child of children) {
      const childStyle = ctx.options.stylesheet.resolve(child, [...[], node], style, {});
      content = Math.max(content, intrinsicElementWidth(child, childStyle, ctx, base, depth + 1));
    }
  }
  return content + padding.left + padding.right + borders.left + borders.right;
}

function buildTextRuns(
  node: VirtualElement,
  style: ComputedStyle,
  ctx: LayoutContext,
  contentWidth: number,
  base: LengthContext,
): { runs: TextRun[]; width: number; height: number } {
  const strings = (node.children ?? []).filter((child) => isStringChild(child)) as Array<string | number>;
  if (strings.length === 0) return { runs: [], width: 0, height: 0 };
  const role = String(node.renderRole ?? node.componentName ?? "");
  if (role === "input" || role === "text_input" || role === "textarea") {
    // The host input overlay paints editable text/caret.
    return { runs: [], width: 0, height: 0 };
  }
  const text = strings.map((child) => String(child)).join("");
  if (!text) return { runs: [], width: 0, height: 0 };
  const font = fontSpecOf(style, base);
  const color = resolveColor(style.decl.color, style.custom, "#333333");
  const maxLines = lineClampOf(style);
  const whiteSpace = style.decl["white-space"];
  const nowrap = /nowrap/.test(String(whiteSpace ?? ""));
  const maxWidth = nowrap ? Number.POSITIVE_INFINITY : Math.max(1, contentWidth);
  const wrapped = wrapText(text, font, { maxWidth, maxLines, nowrap, whiteSpace }, ctx.options.measurer);
  const align = textAlignOf(style);
  const runs: TextRun[] = [];
  let lineMaxWidth = 0;
  wrapped.lines.forEach((line, index) => {
    const width = wrapped.widths[index] ?? 0;
    lineMaxWidth = Math.max(lineMaxWidth, width);
    let x = 0;
    if (align === "center") x = Math.max(0, (contentWidth - width) / 2);
    if (align === "right") x = Math.max(0, contentWidth - width);
    runs.push({
      text: line,
      x,
      y: index * font.lineHeight,
      width,
      height: font.lineHeight,
      ellipsis: wrapped.ellipsis && index === wrapped.lines.length - 1,
      font,
      color,
    });
  });
  return { runs, width: lineMaxWidth, height: runs.length * font.lineHeight };
}

function elementChildren(
  node: VirtualElement,
  ctx: LayoutContext,
  parents: VirtualElement[],
  style: ComputedStyle,
): VirtualElement[] {
  const out: VirtualElement[] = [];
  for (const child of (node.children ?? []).filter(isElement)) {
    const childStyle = ctx.options.stylesheet.resolve(child, [...parents, node], style, {});
    if (String(childStyle.decl.display ?? "").toLowerCase() === "contents") {
      out.push(...elementChildren(child, ctx, [...parents, node, child], style));
    } else {
      out.push(child);
    }
  }
  return out;
}

function layoutChildrenBlock(
  node: VirtualElement,
  style: ComputedStyle,
  ctx: LayoutContext,
  parents: VirtualElement[],
  contentX: number,
  contentY: number,
  contentWidth: number,
  base: LengthContext,
  depth: number,
): FlowResult {
  let cursorY = contentY;
  let extent = 0;
  const absolute: VirtualElement[] = [];
  const children: LayoutBox[] = [];
  for (const child of elementChildren(node, ctx, parents, style)) {
    const childStyle = ctx.options.stylesheet.resolve(child, [...parents, node], style, {});
    const position = String(childStyle.decl.position ?? "static").toLowerCase();
    if (position === "absolute" || position === "fixed") {
      absolute.push(child);
      continue;
    }
    if (String(childStyle.decl.display ?? "").toLowerCase() === "none") continue;
    const margin = readEdges(childStyle, "margin", base);
    const childBox = layoutNode(
      child,
      contentX + margin.left,
      cursorY + margin.top,
      Math.max(0, contentWidth - margin.left - margin.right),
      ctx,
      [...parents, node],
      style,
      undefined,
      depth + 1,
    );
    children.push(childBox);
    cursorY = childBox.border.y + childBox.border.height + margin.bottom;
    extent = Math.max(extent, childBox.border.x + childBox.border.width - contentX);
  }
  return { contentHeight: Math.max(0, cursorY - contentY), contentExtentWidth: extent, children, absolute };
}

function measureFlexItemWidth(
  child: VirtualElement,
  childStyle: ComputedStyle,
  ctx: LayoutContext,
  base: LengthContext,
  availableWidth: number,
): number {
  const margin = readEdges(childStyle, "margin", base);
  const padding = readEdges(childStyle, "padding", base);
  const borders = edgeBorders(childStyle, base);
  const specified = parseLength(childStyle.decl.width, { ...base, percentBasis: availableWidth }, childStyle.custom);
  if (specified !== null) {
    return isBorderBox(childStyle)
      ? specified + margin.left + margin.right
      : specified + padding.left + padding.right + borders.left + borders.right + margin.left + margin.right;
  }
  const basis = parseLength(childStyle.decl["flex-basis"], { ...base, percentBasis: availableWidth }, childStyle.custom);
  if (basis !== null) {
    return basis + padding.left + padding.right + borders.left + borders.right + margin.left + margin.right;
  }
  const flexShorthand = String(childStyle.decl.flex ?? "");
  const grow = Number(childStyle.decl["flex-grow"] ?? (flexShorthand ? flexShorthand.split(/\s+/)[0] : 0)) || 0;
  if (grow > 0 && childStyle.decl.width === undefined && childStyle.decl["flex-basis"] === undefined) {
    return margin.left + margin.right;
  }
  const intrinsic = intrinsicElementWidth(child, childStyle, ctx, base);
  const content = intrinsic > 0 ? Math.min(availableWidth, intrinsic) : 0;
  return content + margin.left + margin.right;
}

function layoutFlex(
  node: VirtualElement,
  style: ComputedStyle,
  ctx: LayoutContext,
  parents: VirtualElement[],
  contentX: number,
  contentY: number,
  contentWidth: number,
  base: LengthContext,
  depth: number,
  knownContentHeight: number | null = null,
): FlowResult {
  const absolute: VirtualElement[] = [];
  const items: Array<{
    child: VirtualElement;
    style: ComputedStyle;
    margin: Edges;
    width: number;
    grow: number;
    shrink: number;
  }> = [];
  for (const child of elementChildren(node, ctx, parents, style)) {
    const childStyle = ctx.options.stylesheet.resolve(child, [...parents, node], style, {});
    const position = String(childStyle.decl.position ?? "static").toLowerCase();
    if (position === "absolute" || position === "fixed") {
      absolute.push(child);
      continue;
    }
    if (String(childStyle.decl.display ?? "").toLowerCase() === "none") continue;
    const margin = readEdges(childStyle, "margin", base);
    const grow = Number(childStyle.decl["flex-grow"] ?? 0) || 0;
    const shrinkValue = childStyle.decl["flex-shrink"] !== undefined ? Number(childStyle.decl["flex-shrink"]) : 1;
    items.push({
      child,
      style: childStyle,
      margin,
      width: measureFlexItemWidth(child, childStyle, ctx, base, contentWidth),
      grow,
      shrink: Number.isFinite(shrinkValue) ? shrinkValue : 1,
    });
  }
  if (items.length === 0) {
    return { contentHeight: 0, contentExtentWidth: 0, children: [], absolute };
  }
  const direction = String(style.decl["flex-direction"] ?? "row").toLowerCase();
  const isRow = direction.startsWith("row");
  const wrap = String(style.decl["flex-wrap"] ?? "nowrap").toLowerCase().includes("wrap");
  const gap = splitGap(style, base);
  const align = String(style.decl["align-items"] ?? "stretch").toLowerCase();
  const justify = String(style.decl["justify-content"] ?? "flex-start").toLowerCase();
  const mainSize = contentWidth;
  const gapSize = isRow ? gap.column : gap.row;

  const lines: Array<typeof items> = [];
  if (isRow && wrap) {
    let current: typeof items = [];
    let used = 0;
    for (const item of items) {
      if (current.length > 0 && used + gapSize + item.width > mainSize) {
        lines.push(current);
        current = [];
        used = 0;
      }
      current.push(item);
      used += item.width + (current.length > 1 ? gapSize : 0);
    }
    if (current.length > 0) lines.push(current);
  } else {
    lines.push(items);
  }

  let cursor = contentY;
  let extent = 0;
  const outChildren: LayoutBox[] = [];
  lines.forEach((line, lineIndex) => {
    const intrinsic = line.reduce((sum, item) => sum + item.width, 0) + gapSize * Math.max(0, line.length - 1);
    const free = Math.max(0, mainSize - intrinsic);
    const growTotal = line.reduce((sum, item) => sum + Math.max(0, item.grow), 0);
    const adjusted = line.map((item) => ({ ...item }));
    // Width distribution only runs on the row main axis.  In a column the main
    // axis is vertical, so shrinking item widths against the column width would
    // collapse every card (that was the "49px card" bug).
    if (isRow) {
      if (growTotal > 0) {
        for (const item of adjusted) item.width += (Math.max(0, item.grow) / growTotal) * free;
      } else if (intrinsic > mainSize) {
        const shrinkTotal = adjusted.reduce((sum, item) => sum + Math.max(0, item.shrink), 0);
        const overflow = intrinsic - mainSize;
        if (shrinkTotal > 0) {
          for (const item of adjusted) item.width = Math.max(0, item.width - (item.shrink / shrinkTotal) * overflow);
        }
      }
    }
    const entries: Array<{ item: (typeof adjusted)[number]; box: LayoutBox; cross: number }> = [];
    for (const item of adjusted) {
      const explicitWidth = item.style.decl.width !== undefined || item.style.decl["flex-basis"] !== undefined;
      const forced = isRow || explicitWidth
        ? Math.max(0, item.width - item.margin.left - item.margin.right)
        : undefined;
      const box = layoutNode(
        item.child,
        isRow ? contentX : contentX + item.margin.left,
        cursor + item.margin.top,
        forced !== undefined ? forced : Math.max(0, contentWidth - item.margin.left - item.margin.right),
        ctx,
        [...parents, node],
        style,
        forced,
        depth + 1,
      );
      entries.push({ item, box, cross: box.border.height + item.margin.top + item.margin.bottom });
    }
    const itemsCross = Math.max(...entries.map((entry) => entry.cross), 0);
    // A single flex line stretches to the container's inner cross size
    // (align-content: stretch), which is what centers a modal in an overlay.
    const lineCross = isRow && knownContentHeight !== null
      ? Math.max(itemsCross, knownContentHeight)
      : itemsCross;
    const totalWidth = entries.reduce(
      (sum, entry, index) =>
        sum + entry.box.border.width + entry.item.margin.left + entry.item.margin.right + (index > 0 ? gapSize : 0),
      0,
    );
    const leftover = Math.max(0, contentWidth - totalWidth);
    let justifyOffset = 0;
    let justifyGap = 0;
    if (isRow) {
      if (justify.includes("center")) justifyOffset = leftover / 2;
      else if (justify.includes("flex-end") || justify.includes("end")) justifyOffset = leftover;
      else if (justify.includes("space-between") && entries.length > 1) justifyGap = leftover / (entries.length - 1);
      else if (justify.includes("space-around") && entries.length > 0) {
        justifyGap = leftover / entries.length;
        justifyOffset = justifyGap / 2;
      } else if (justify.includes("space-evenly") && entries.length > 0) {
        justifyGap = leftover / (entries.length + 1);
        justifyOffset = justifyGap;
      }
    }
    let x = contentX + justifyOffset;
    let columnCursor = cursor;
    for (const entry of entries) {
      if (isRow) {
        const desiredX = x + entry.item.margin.left;
        translateBox(entry.box, desiredX - entry.box.border.x, 0);
        let offsetY = 0;
        if (align.includes("center")) offsetY = (lineCross - entry.cross) / 2;
        else if (align.includes("flex-end") || align.includes("end")) offsetY = lineCross - entry.cross;
        if (offsetY !== 0) translateBox(entry.box, 0, offsetY);
        x += entry.box.border.width + entry.item.margin.left + entry.item.margin.right + gapSize + justifyGap;
      } else {
        const desiredY = columnCursor + entry.item.margin.top;
        translateBox(entry.box, 0, desiredY - entry.box.border.y);
        if (align === "stretch" && entry.item.style.decl.width === undefined && entry.item.style.decl["flex-basis"] === undefined) {
          applyWidth(entry.box, Math.max(0, contentWidth - entry.item.margin.left - entry.item.margin.right));
        }
        columnCursor = entry.box.border.y + entry.box.border.height + entry.item.margin.bottom + gap.row;
      }
      outChildren.push(entry.box);
      extent = Math.max(extent, entry.box.border.x + entry.box.border.width - contentX);
    }
    if (isRow) cursor += lineCross + (lineIndex < lines.length - 1 ? gap.row : 0);
    else cursor = columnCursor;
  });
  return { contentHeight: Math.max(0, cursor - contentY), contentExtentWidth: extent, children: outChildren, absolute };
}

function parseGridColumns(raw: string | undefined): { count: number; minWidth: number; autoFit: boolean } | null {
  if (!raw) return null;
  const repeat = /repeat\(\s*([^,]+?)\s*,\s*minmax\(\s*([^,]+?)\s*,\s*1fr\s*\)\s*\)/i.exec(raw);
  if (repeat) {
    const countText = repeat[1].trim().toLowerCase();
    const minWidth = parseFloat(repeat[2]);
    if (countText.startsWith("auto-fit") || countText.startsWith("auto-fill")) {
      return { count: 0, minWidth: Number.isFinite(minWidth) ? minWidth : 0, autoFit: true };
    }
    const count = parseInt(countText, 10);
    if (Number.isFinite(count) && count > 0) {
      return { count, minWidth: Number.isFinite(minWidth) ? minWidth : 0, autoFit: false };
    }
  }
  const fractions = raw.split(/\s+/).filter((part) => part.toLowerCase().includes("fr"));
  if (fractions.length > 0) return { count: fractions.length, minWidth: 0, autoFit: false };
  return null;
}

function layoutGrid(
  node: VirtualElement,
  style: ComputedStyle,
  ctx: LayoutContext,
  parents: VirtualElement[],
  contentX: number,
  contentY: number,
  contentWidth: number,
  base: LengthContext,
  depth: number,
): FlowResult {
  const template = parseGridColumns(style.decl["grid-template-columns"]);
  const gap = splitGap(style, base);
  if (!template) {
    report(ctx, "MCL-RENDER-003", "info", "grid-template-columns 超出子集，按单列布局", node.instanceKey);
    return layoutChildrenBlock(node, style, ctx, parents, contentX, contentY, contentWidth, base, depth);
  }
  let columnCount = template.count;
  if (template.autoFit) {
    const min = Math.max(1, template.minWidth);
    columnCount = Math.max(1, Math.floor((contentWidth + gap.column) / (min + gap.column)));
  }
  columnCount = Math.max(1, columnCount);
  const available = contentWidth - gap.column * (columnCount - 1);
  const columnWidth = Math.max(template.minWidth, available / columnCount);
  const columnX = (index: number): number => contentX + index * (columnWidth + gap.column);

  const absolute: VirtualElement[] = [];
  const rows: Array<Array<{ child: VirtualElement; x: number; width: number }>> = [];
  let currentRow: Array<{ child: VirtualElement; x: number; width: number }> = [];
  let column = 0;
  const flushRow = () => {
    if (currentRow.length > 0) {
      rows.push(currentRow);
      currentRow = [];
    }
    column = 0;
  };
  for (const child of elementChildren(node, ctx, parents, style)) {
    const childStyle = ctx.options.stylesheet.resolve(child, [...parents, node], style, {});
    const position = String(childStyle.decl.position ?? "static").toLowerCase();
    if (position === "absolute" || position === "fixed") {
      absolute.push(child);
      continue;
    }
    if (String(childStyle.decl.display ?? "").toLowerCase() === "none") continue;
    const spanRaw = String(childStyle.decl["grid-column"] ?? "");
    const spanMatch = /^(\d+)\s*\/\s*(?:-1|span\s+(\d+))/.exec(spanRaw);
    let span = 1;
    if (spanMatch) {
      span = spanMatch[2] ? parseInt(spanMatch[2], 10) : columnCount;
      if (span > columnCount) span = columnCount;
    }
    if (span === columnCount) {
      flushRow();
      const fullWidth = columnWidth * columnCount + gap.column * (columnCount - 1);
      currentRow.push({ child, x: contentX, width: fullWidth });
      flushRow();
      continue;
    }
    if (column + span > columnCount) flushRow();
    const width = columnWidth * span + gap.column * (span - 1);
    currentRow.push({ child, x: columnX(column), width });
    column += span;
    if (column >= columnCount) flushRow();
  }
  flushRow();

  let cursorY = contentY;
  const children: LayoutBox[] = [];
  let extent = 0;
  rows.forEach((row, rowIndex) => {
    const entries = row.map((entry) => ({
      entry,
      box: layoutNode(
        entry.child,
        entry.x,
        cursorY,
        entry.width,
        ctx,
        [...parents, node],
        style,
        entry.width,
        depth + 1,
      ),
    }));
    const rowHeight = Math.max(...entries.map((item) => item.box.border.height), 0);
    for (const item of entries) {
      children.push(item.box);
      extent = Math.max(extent, item.box.border.x + item.box.border.width - contentX);
    }
    cursorY += rowHeight + (rowIndex < rows.length - 1 ? gap.row : 0);
  });
  return { contentHeight: Math.max(0, cursorY - contentY), contentExtentWidth: extent, children, absolute };
}

function layoutOutOfFlow(
  box: LayoutBox,
  absoluteChildren: VirtualElement[],
  style: ComputedStyle,
  ctx: LayoutContext,
  parents: VirtualElement[],
  base: LengthContext,
  depth: number,
): void {
  for (const child of absoluteChildren) {
    const childStyle = ctx.options.stylesheet.resolve(child, [...parents, box.node].filter(Boolean) as VirtualElement[], style, {});
    const childBase: LengthContext = { ...base, percentBasis: box.content.width };
    const left = resolveLengthStyle(childStyle, "left", childBase, null);
    const right = resolveLengthStyle(childStyle, "right", childBase, null);
    const top = resolveLengthStyle(childStyle, "top", childBase, null);
    const bottom = resolveLengthStyle(childStyle, "bottom", childBase, null);
    const fixed = String(childStyle.decl.position ?? "").toLowerCase() === "fixed";
    const containing = fixed
      ? rect(0, 0, ctx.options.viewportWidth, ctx.options.viewportHeight)
      : rect(box.content.x, box.content.y, box.content.width, Math.max(0, box.content.height));
    const declaredWidth = parseLength(childStyle.decl.width, { ...childBase, percentBasis: containing.width }, childStyle.custom);
    const declaredHeight = parseLength(childStyle.decl.height, { ...childBase, percentBasis: containing.height }, childStyle.custom);
    let targetWidth = declaredWidth;
    if (targetWidth === null && left !== null && right !== null) targetWidth = containing.width - left - right;
    if (targetWidth === null) targetWidth = intrinsicTextWidth(child, childStyle, ctx, childBase) || containing.width;
    let targetHeight = declaredHeight;
    if (targetHeight === null && top !== null && bottom !== null) targetHeight = containing.height - top - bottom;
    const targetX = left !== null ? containing.x + left : right !== null ? containing.x + containing.width - right - targetWidth : containing.x;
    const targetY = top !== null ? containing.y + top : bottom !== null ? containing.y + containing.height - bottom - (targetHeight ?? 0) : containing.y;
    const childBox = layoutNode(
      child,
      targetX,
      targetY,
      targetWidth,
      ctx,
      [...parents, box.node].filter(Boolean) as VirtualElement[],
      style,
      targetWidth,
      depth + 1,
      targetHeight ?? undefined,
    );
    childBox.position = fixed ? "fixed" : "absolute";
    childBox.parent = box;
    box.children.push(childBox);
  }
}

function layoutNode(
  node: VirtualElement,
  x: number,
  y: number,
  availableWidth: number,
  ctx: LayoutContext,
  parents: VirtualElement[],
  parentStyle: ComputedStyle | null,
  forcedWidth: number | undefined,
  depth: number,
  forcedHeight?: number,
): LayoutBox {
  const options = ctx.options;
  const key = String(node.instanceKey ?? node.key ?? node.componentName ?? "node");
  const role = String(node.renderRole ?? node.componentName ?? "container");
  const style = options.stylesheet.resolve(node, parents, parentStyle, {});
  const tag = String(node.tag ?? "div").toLowerCase();
  const display = String(style.decl.display ?? defaultDisplay(tag)).toLowerCase();
  const base: LengthContext = {
    fontSize: 14,
    rootFontSize: 16,
    viewportWidth: options.viewportWidth,
    viewportHeight: options.viewportHeight,
    percentBasis: availableWidth,
  };
  const padding = readEdges(style, "padding", base);
  const borders = edgeBorders(style, base);
  const position = String(style.decl.position ?? "static").toLowerCase() as LayoutBox["position"];
  const box = makeBox(node, key, role, rect(x, y, 0, 0));
  box.position = position;
  box.zIndex = Number(style.decl["z-index"] ?? 0) || 0;
  box.opacity = clamp(Number(style.decl.opacity ?? 1) || 1, 0, 1);
  box.borderWidths = borders;
  box.padding = padding;
  box.font = fontSpecOf(style, base);
  box.textColor = resolveColor(style.decl.color, style.custom, "#333333");
  box.background = resolvePaintColor(style.decl["background-color"] ?? style.decl.background, style.custom);
  box.borderColor = resolvePaintColor(readBorderColor(style, "top") ?? style.decl.border?.split(" ").find((part) => /^#|^rgb|^hsl|^var\(/.test(part)), style.custom);
  box.radius = readBorderRadius(style, base);
  box.focusable = /^(button|input|text_input|link_button|select|textarea)$/.test(role) || node.props?.tabindex !== undefined;
  if (display === "none") return box;
  if (position === "sticky") report(ctx, "MCL-RENDER-003", "info", "position:sticky 按 relative 近似", key);

  if (depth > MAX_DEPTH) {
    report(ctx, "MCL-RENDER-003", "warning", "布局深度超过上限", key);
    return box;
  }

  const strategy = options.strategyFor ? options.strategyFor(node) : "native";
  if (strategy === "hybrid-dom") {
    const declaredWidth = forcedWidth !== undefined ? forcedWidth : undefined;
    const specifiedHeight = resolveLengthStyle(style, "height", { ...base, percentBasis: options.viewportHeight }, null);
    const estimated = specifiedHeight ?? options.fallbackHeights?.get(key) ?? 34;
    const borderWidth = declaredWidth !== undefined ? declaredWidth : availableWidth;
    const borderHeight = specifiedHeight !== null
      ? (isBorderBox(style) ? specifiedHeight : specifiedHeight + padding.top + padding.bottom + borders.top + borders.bottom)
      : estimated;
    box.border = rect(x, y, borderWidth, borderHeight);
    box.content = rect(
      x + borders.left + padding.left,
      y + borders.top + padding.top,
      Math.max(0, borderWidth - borders.left - borders.right - padding.left - padding.right),
      Math.max(0, borderHeight - borders.top - borders.bottom - padding.top - padding.bottom),
    );
    box.fallback = true;
    box.contentWidth = box.content.width;
    box.contentHeight = box.content.height;
    ctx.fallbackRoots.push(box);
    ctx.boxes.push(box);
    return box;
  }

  const declaredRaw = parseLength(style.decl.width, { ...base, percentBasis: availableWidth }, style.custom);
  let contentWidth: number;
  let borderWidth: number;
  if (forcedWidth !== undefined) {
    borderWidth = Math.max(0, forcedWidth);
    contentWidth = contentFromBorder(borderWidth, style, padding, borders);
  } else if (declaredRaw !== null) {
    if (isBorderBox(style)) {
      borderWidth = Math.max(0, declaredRaw);
      contentWidth = contentFromBorder(borderWidth, style, padding, borders);
    } else {
      contentWidth = Math.max(0, declaredRaw);
      borderWidth = borderFromContent(contentWidth, style, padding, borders);
    }
  } else if (display === "inline" || display === "inline-block") {
    const intrinsic = intrinsicTextWidth(node, style, ctx, base);
    contentWidth = intrinsic > 0 ? Math.min(intrinsic, Math.max(0, availableWidth)) : 0;
    borderWidth = borderFromContent(contentWidth, style, padding, borders);
  } else {
    borderWidth = Math.max(0, availableWidth);
    contentWidth = contentFromBorder(borderWidth, style, padding, borders);
  }
  const minWidth = resolveLengthStyle(style, "min-width", { ...base, percentBasis: availableWidth }, null);
  const maxWidth = resolveLengthStyle(style, "max-width", { ...base, percentBasis: availableWidth }, null);
  let widthClamped = false;
  if (minWidth !== null && contentWidth < minWidth) {
    contentWidth = minWidth;
    widthClamped = true;
  }
  if (maxWidth !== null && contentWidth > maxWidth) {
    contentWidth = maxWidth;
    widthClamped = true;
  }
  contentWidth = Math.max(0, contentWidth);
  if (widthClamped) borderWidth = borderFromContent(contentWidth, style, padding, borders);
  const contentX = x + borders.left + padding.left;
  const contentY = y + borders.top + padding.top;
  const font = fontSpecOf(style, base);
  const contentBase: LengthContext = { ...base, percentBasis: contentWidth, fontSize: font.size };
  const text = buildTextRuns(node, style, ctx, contentWidth, contentBase);

  const heightRaw = forcedHeight !== undefined
    ? forcedHeight
    : resolveLengthStyle(style, "height", { ...base, percentBasis: options.viewportHeight }, null);
  const knownContentHeight = heightRaw !== null
    ? (forcedHeight !== undefined
        ? contentFromBorder(heightRaw, style, padding, borders)
        : isBorderBox(style)
          ? Math.max(0, heightRaw - padding.top - padding.bottom - borders.top - borders.bottom)
          : Math.max(0, heightRaw))
    : null;
  let flow: FlowResult;
  if (display === "flex" || display === "inline-flex") {
    flow = layoutFlex(node, style, ctx, parents, contentX, contentY, contentWidth, contentBase, depth, knownContentHeight);
  } else if (display === "grid") {
    flow = layoutGrid(node, style, ctx, parents, contentX, contentY, contentWidth, contentBase, depth);
  } else {
    flow = layoutChildrenBlock(node, style, ctx, parents, contentX, contentY, contentWidth, contentBase, depth);
  }
  let contentHeight = flow.contentHeight;
  if (text.runs.length > 0) {
    contentHeight += text.height;
    flow.contentExtentWidth = Math.max(flow.contentExtentWidth, text.width);
  }
  const specifiedHeight = forcedHeight !== undefined
    ? forcedHeight
    : resolveLengthStyle(style, "height", { ...base, percentBasis: options.viewportHeight }, null);
  if (specifiedHeight !== null) {
    contentHeight = forcedHeight !== undefined
      ? contentFromBorder(forcedHeight, style, padding, borders)
      : isBorderBox(style)
        ? Math.max(0, specifiedHeight - padding.top - padding.bottom - borders.top - borders.bottom)
        : Math.max(0, specifiedHeight);
  }
  const minHeight = resolveLengthStyle(style, "min-height", { ...base, percentBasis: options.viewportHeight }, null);
  const maxHeight = resolveLengthStyle(style, "max-height", { ...base, percentBasis: options.viewportHeight }, null);
  if (minHeight !== null) contentHeight = Math.max(contentHeight, minHeight);
  if (maxHeight !== null) contentHeight = Math.min(contentHeight, maxHeight);
  for (const run of text.runs) {
    run.x += contentX;
    run.y += contentY;
  }
  const borderHeight = forcedHeight !== undefined
    ? forcedHeight
    : borderFromContent(contentHeight, style, padding, borders);
  box.border = rect(x, y, borderWidth, borderHeight);
  box.content = rect(contentX, contentY, contentWidth, contentHeight);
  box.textRuns = text.runs;
  box.children = flow.children;
  for (const child of box.children) child.parent = box;

  const overflowY = String(style.decl["overflow-y"] ?? style.decl.overflow ?? "visible").toLowerCase();
  const overflowX = String(style.decl["overflow-x"] ?? style.decl.overflow ?? "visible").toLowerCase();
  const naturalWidth = Math.max(contentWidth, flow.contentExtentWidth);
  const naturalHeight = Math.max(contentHeight, flow.contentHeight + text.height);
  box.contentWidth = naturalWidth;
  box.contentHeight = naturalHeight;
  box.clip = /auto|scroll|hidden/.test(overflowY) || /auto|scroll|hidden/.test(overflowX);
  box.scrollableY = /auto|scroll/.test(overflowY) && naturalHeight > contentHeight + 0.5;
  box.scrollableX = /auto|scroll/.test(overflowX) && naturalWidth > contentWidth + 0.5;
  const persisted = options.scrollState?.get(key);
  box.scroll.maxTop = Math.max(0, naturalHeight - contentHeight);
  box.scroll.maxLeft = Math.max(0, naturalWidth - contentWidth);
  box.scroll.top = clamp(persisted?.top ?? 0, 0, box.scroll.maxTop);
  box.scroll.left = clamp(persisted?.left ?? 0, 0, box.scroll.maxLeft);

  layoutOutOfFlow(box, flow.absolute, style, ctx, parents, contentBase, depth);

  ctx.boxes.push(box);
  ctx.count += 1;
  if (ctx.count > (options.maxNodes ?? 8000) && !ctx.exceeded) {
    ctx.exceeded = true;
    report(ctx, "MCL-RENDER-006", "warning", "布局节点数超过上限，已截断", key);
  }
  return box;
}

export function layoutVirtualTree(tree: VirtualTree, options: LayoutOptions): LayoutResult {
  const ctx: LayoutContext = {
    options,
    boxes: [],
    fallbackRoots: [],
    diagnostics: [],
    diagnosticKeys: new Set(),
    count: 0,
    exceeded: false,
  };
  let root: LayoutBox | null = null;
  if (isElement(tree)) {
    root = layoutNode(tree, 0, 0, options.viewportWidth, ctx, [], null, undefined, 0);
  } else if (isStringChild(tree)) {
    const synthetic: VirtualElement = {
      tag: "div",
      instanceKey: "root:text",
      props: {},
      styles: {},
      children: [String(tree)],
    };
    root = layoutNode(synthetic, 0, 0, options.viewportWidth, ctx, [], null, undefined, 0);
  }
  return { root, boxes: ctx.boxes, fallbackRoots: ctx.fallbackRoots, diagnostics: ctx.diagnostics };
}

export { MAX_DEPTH };
