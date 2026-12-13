/**
 * Renderer-neutral adapter contract (T3).
 *
 * `VirtualTree` is already DOM-free: the adapter receives layout boxes, text
 * runs and paint commands, never DOM nodes.  DOM is one implementation; the
 * Canvas prototype and a native surface consume the same shapes.
 *
 * Keep this module dependency-free (types only) so the contract can be imported
 * by hosts and by the native adapter without pulling browser code in.
 */

import type { VirtualElement } from "../virtualTree";

export type RendererKind = "dom" | "canvas" | "native";

export interface AdapterPageStyles {
  pageNamespace: string;
  styleText: string;
}

export type RendererDiagnosticLevel = "info" | "warning" | "error";

export interface RendererDiagnostic {
  code: string;
  level: RendererDiagnosticLevel;
  message: string;
  nodeKey?: string;
  detail?: Record<string, unknown>;
}

export interface RendererMetrics {
  renderer: RendererKind;
  mountMs: number;
  lastLayoutMs: number;
  lastPaintMs: number;
  layoutNodes: number;
  paintOps: number;
  fallbackNodes: number;
  scrollFrames: number;
  lastFrameAt: number;
}

export interface A11yNode {
  id: string;
  role: string;
  label: string;
  value?: string;
  disabled?: boolean;
  children: A11yNode[];
}

export interface Rect {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface FontSpec {
  family: string;
  size: number;
  weight: number;
  lineHeight: number;
}

export interface TextRun {
  text: string;
  x: number;
  y: number;
  width: number;
  height: number;
  ellipsis: boolean;
  font: FontSpec;
  color: string;
}

export interface ScrollState {
  top: number;
  left: number;
  maxTop: number;
  maxLeft: number;
}

export interface BoxEdges {
  top: number;
  right: number;
  bottom: number;
  left: number;
}

/**
 * One laid-out node.
 *
 * Coordinates are absolute in the adapter viewport.  Scrolling is not baked in:
 * paint and hit-test subtract the accumulated scroll of scrollable ancestors, so
 * a scroll only needs a repaint, not a re-layout.
 */
export interface LayoutBox {
  key: string;
  node: VirtualElement | null;
  role: string;
  border: Rect;
  content: Rect;
  children: LayoutBox[];
  textRuns: TextRun[];
  scrollableX: boolean;
  scrollableY: boolean;
  /** True when overflow hides content (clip even without scrolling). */
  clip: boolean;
  scroll: ScrollState;
  contentWidth: number;
  contentHeight: number;
  zIndex: number;
  position: "static" | "relative" | "absolute" | "fixed" | "sticky";
  opacity: number;
  background?: string;
  borderColor?: string;
  borderWidths: BoxEdges;
  radius: number;
  padding: BoxEdges;
  font: FontSpec;
  textColor: string;
  fallback: boolean;
  focusable: boolean;
  a11yRole: string;
  a11yLabel: string;
  parent: LayoutBox | null;
}

export interface AdapterDebugSnapshot {
  root: LayoutBox | null;
  boxes: LayoutBox[];
  diagnostics: RendererDiagnostic[];
  metrics: RendererMetrics | null;
  a11y: A11yNode[];
}

export interface CanvasAdapterOptions {
  width?: number;
  height?: number;
  dpr?: number;
  /** Inject a surface for tests / headless benchmarks. */
  surfaceFactory?: (width: number, height: number, dpr: number) => import("./surfaces").Canvas2DSurface;
  /** Fall back to the DOM adapter when a 2D surface cannot be created. */
  domFallbackOnError?: boolean;
}

export interface NativeSurfaceOptions {
  surface: import("./nativeSurface").NativeSurface;
  width?: number;
  height?: number;
  dpr?: number;
}
