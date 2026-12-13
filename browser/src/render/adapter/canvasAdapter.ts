/**
 * Canvas renderer adapter (T3 narrow prototype).
 *
 * Paints the renderer-neutral virtual tree with a 2D surface.  Components the
 * prototype does not paint fall back to a DOM subtree mounted into a positioned
 * overlay (hybrid rendering), so existing pages keep working while the canvas
 * coverage grows.  Text inputs are painted as boxes plus a host `<input>`
 * overlay: IME, caret and clipboard stay host responsibilities.
 */

import type { RenderPatch } from "../../types";
import type { VirtualElement, VirtualTree } from "../virtualTree";
import { type RendererAdapter, DOMRendererAdapter } from "../RendererAdapter";
import { StyleSheet } from "./style";
import { type LayoutBox, type RendererDiagnostic, type RendererMetrics, type AdapterDebugSnapshot, type CanvasAdapterOptions } from "./types";
import { layoutVirtualTree } from "./layout";
import { paintLayout, replayPaint } from "./paint";
import { findScrollableAncestor, hitTestLayout } from "./hitTest";
import { type EventDispatchMode, dispatchEventChain, makeSyntheticEvent } from "./eventDispatch";
import { type Canvas2DSurface, DomCanvasSurface, RecordingSurface } from "./surfaces";
import { resolveCanvasStrategy } from "./capabilityMatrix.generated";

const DEFAULT_WIDTH = 1024;
const DEFAULT_HEIGHT = 768;

const now = (): number =>
  typeof performance !== "undefined" && typeof performance.now === "function"
    ? performance.now()
    : Date.now();

function canvasStrategy(node: VirtualElement): "native" | "hybrid-dom" {
  const role = String(node.renderRole ?? node.componentName ?? "");
  const name = String(node.componentName ?? "");
  const roleStrategy = resolveCanvasStrategy(role);
  if (roleStrategy !== "native") return "hybrid-dom";
  if (role && name && role !== name) {
    const nameStrategy = resolveCanvasStrategy(name);
    if (nameStrategy !== "native") return "hybrid-dom";
  }
  return "native";
}

export class CanvasRendererAdapter implements RendererAdapter {
  private readonly options: CanvasAdapterOptions;
  private container: HTMLElement | null = null;
  private wrapper: HTMLDivElement | null = null;
  private canvas: HTMLCanvasElement | null = null;
  private surface: Canvas2DSurface | null = null;
  private domFallback: DOMRendererAdapter | null = null;
  private stylesheet = new StyleSheet("", "");
  private pageNamespace = "";
  private styleText = "";
  private rootBox: LayoutBox | null = null;
  private boxes: LayoutBox[] = [];
  private diagnostics: RendererDiagnostic[] = [];
  private diagnosticKeys = new Set<string>();
  private scrollState = new Map<string, { top: number; left: number }>();
  private fallbackHeights = new Map<string, number>();
  private fallbackAdapters = new Map<string, { el: HTMLElement; adapter: DOMRendererAdapter; node: VirtualElement }>();
  private inputOverlays = new Map<string, HTMLInputElement | HTMLTextAreaElement>();
  private focusKey: string | null = null;
  private eventDispatch: EventDispatchMode = "nearest";
  private listeners: Array<{ target: EventTarget; type: string; handler: EventListener }> = [];
  private resizeObserver: ResizeObserver | null = null;
  private width = DEFAULT_WIDTH;
  private height = DEFAULT_HEIGHT;
  private dpr = 1;
  private lastTree: VirtualTree = null;
  private metrics: RendererMetrics = {
    renderer: "canvas",
    mountMs: 0,
    lastLayoutMs: 0,
    lastPaintMs: 0,
    layoutNodes: 0,
    paintOps: 0,
    fallbackNodes: 0,
    scrollFrames: 0,
    lastFrameAt: 0,
  };

  constructor(options: CanvasAdapterOptions = {}) {
    this.options = options;
  }

  public get kind(): "canvas" | "dom-fallback" {
    return this.domFallback ? "dom-fallback" : "canvas";
  }

  public setPageStyles(pageNamespace: string, styleText: string): void {
    const namespace = String(pageNamespace ?? "");
    const styles = String(styleText ?? "");
    if (namespace === this.pageNamespace && styles === this.styleText) return;
    this.pageNamespace = namespace;
    this.styleText = styles;
    this.stylesheet = new StyleSheet(styles, namespace);
    if (this.container && this.surface) this.render(this.lastTree, false);
  }

  public setEventDispatch(mode: "nearest" | "bubble"): void {
    this.eventDispatch = mode === "nearest" ? "nearest" : "bubble";
    for (const entry of this.fallbackAdapters.values()) entry.adapter.setEventDispatch?.(this.eventDispatch);
  }

  public mount(container: HTMLElement, virtualTree: VirtualTree): void {
    this.container = container;
    this.lastTree = virtualTree;
    const ownerWindow = container.ownerDocument?.defaultView ?? (typeof window !== "undefined" ? window : null);
    this.dpr = Number(this.options.dpr ?? ownerWindow?.devicePixelRatio ?? 1) || 1;
    this.width = Math.max(1, Number(this.options.width ?? container.clientWidth ?? DEFAULT_WIDTH) || DEFAULT_WIDTH);
    this.height = Math.max(1, Number(this.options.height ?? container.clientHeight ?? DEFAULT_HEIGHT) || DEFAULT_HEIGHT);
    try {
      this.createShell(container);
      this.surface = this.createSurface();
    } catch (error) {
      if (this.options.domFallbackOnError === false) throw error;
      this.enableDomFallback(container, virtualTree, error);
      return;
    }
    this.installListeners();
    this.observeResize();
    const started = now();
    this.render(virtualTree, false);
    this.metrics.mountMs = now() - started;
    this.metrics.lastFrameAt = Date.now();
  }

  public update(virtualTree: VirtualTree, patches?: RenderPatch[]): void {
    void patches;
    if (this.domFallback) {
      this.domFallback.update(virtualTree);
      return;
    }
    if (!this.surface) return;
    if (virtualTree === this.lastTree && this.rootBox) return;
    this.lastTree = virtualTree;
    this.render(virtualTree, false);
  }

  public unmount(): void {
    this.disposeInputOverlays();
    for (const entry of this.fallbackAdapters.values()) {
      entry.adapter.unmount();
      entry.el.remove();
    }
    this.fallbackAdapters.clear();
    this.removeListeners();
    this.resizeObserver?.disconnect();
    this.resizeObserver = null;
    if (this.domFallback) {
      this.domFallback.unmount();
      this.domFallback = null;
    }
    this.canvas = null;
    this.surface = null;
    this.wrapper?.remove();
    this.wrapper = null;
    this.rootBox = null;
    this.boxes = [];
    this.container = null;
  }

  public getDiagnostics(): RendererDiagnostic[] {
    return [...this.diagnostics];
  }

  public getMetrics(): RendererMetrics {
    return { ...this.metrics };
  }

  public getA11yTree(): AdapterDebugSnapshot["a11y"] {
    const build = (box: LayoutBox): AdapterDebugSnapshot["a11y"][number] => ({
      id: box.key,
      role: box.a11yRole,
      label: box.a11yLabel,
      value: box.node?.props?.value !== undefined ? String(box.node.props.value) : undefined,
      disabled: Boolean(box.node?.props?.disabled),
      children: box.children.map(build),
    });
    return this.rootBox ? [build(this.rootBox)] : [];
  }

  public hitTest(x: number, y: number): string | null {
    const hit = hitTestLayout(this.rootBox, x, y, { width: this.width, height: this.height });
    if (hit.blockedByFallback) return null;
    const target = hit.chain.find((box) => !box.fallback);
    return target ? target.key : null;
  }

  public debugSnapshot(): AdapterDebugSnapshot {
    return {
      root: this.rootBox,
      boxes: this.boxes,
      diagnostics: this.getDiagnostics(),
      metrics: this.getMetrics(),
      a11y: this.getA11yTree(),
    };
  }

  // -- setup ------------------------------------------------------------

  private createShell(container: HTMLElement): void {
    const doc = container.ownerDocument;
    this.wrapper?.remove();
    const wrapper = doc.createElement("div");
    wrapper.setAttribute("data-mcl-canvas-root", "true");
    wrapper.style.position = "relative";
    wrapper.style.width = "100%";
    wrapper.style.height = "100%";
    wrapper.style.overflow = "visible";
    const canvas = doc.createElement("canvas");
    canvas.setAttribute("data-mcl-canvas", "true");
    canvas.setAttribute("aria-hidden", "true");
    canvas.style.display = "block";
    canvas.style.width = `${this.width}px`;
    canvas.style.height = `${this.height}px`;
    wrapper.appendChild(canvas);
    container.appendChild(wrapper);
    this.wrapper = wrapper;
    this.canvas = canvas;
  }

  private createSurface(): Canvas2DSurface {
    if (this.options.surfaceFactory) {
      return this.options.surfaceFactory(this.width, this.height, this.dpr);
    }
    if (!this.canvas) {
      return new RecordingSurface(this.width, this.height, this.dpr);
    }
    return new DomCanvasSurface(this.canvas, this.width, this.height, this.dpr);
  }

  private enableDomFallback(container: HTMLElement, virtualTree: VirtualTree, error: unknown): void {
    this.wrapper?.remove();
    this.wrapper = null;
    this.canvas = null;
    this.surface = null;
    this.report("MCL-RENDER-005", "warning", `Canvas surface 创建失败，已回退 DOM：${String((error as Error)?.message ?? error)}`);
    this.domFallback = new DOMRendererAdapter();
    this.domFallback.setEventDispatch?.(this.eventDispatch);
    this.domFallback.mount(container, virtualTree);
  }

  private installListeners(): void {
    if (!this.canvas) return;
    const add = (type: string, handler: EventListener) => {
      this.canvas?.addEventListener(type, handler, { passive: false });
      this.listeners.push({ target: this.canvas as EventTarget, type, handler });
    };
    add("click", (event) => this.onClick(event as MouseEvent));
    add("pointerdown", (event) => this.onPointerDown(event as PointerEvent));
    add("keydown", (event) => this.onKeyDown(event as KeyboardEvent));
    add("wheel", (event) => this.onWheel(event as WheelEvent));
  }

  private removeListeners(): void {
    for (const entry of this.listeners) {
      entry.target.removeEventListener(entry.type, entry.handler);
    }
    this.listeners = [];
  }

  private observeResize(): void {
    if (!this.container || typeof ResizeObserver === "undefined") return;
    this.resizeObserver?.disconnect();
    this.resizeObserver = new ResizeObserver(() => {
      const width = Math.max(1, this.container?.clientWidth ?? this.width);
      const height = Math.max(1, this.container?.clientHeight ?? this.height);
      if (width === this.width && height === this.height) return;
      this.width = width;
      this.height = height;
      this.surface?.setSize(width, height, this.dpr);
      this.render(this.lastTree, false);
    });
    this.resizeObserver.observe(this.container);
  }

  // -- rendering --------------------------------------------------------

  private render(tree: VirtualTree, allowReflow: boolean): void {
    if (!this.surface) return;
    const started = now();
    this.surface.setSize(this.width, this.height, this.dpr);
    const layout = layoutVirtualTree(tree, {
      viewportWidth: this.width,
      viewportHeight: this.height,
      measurer: this.surface,
      stylesheet: this.stylesheet,
      strategyFor: canvasStrategy,
      scrollState: this.scrollState,
      fallbackHeights: this.fallbackHeights,
    });
    const layoutDone = now();
    this.rootBox = layout.root;
    this.boxes = layout.boxes;
    this.diagnostics = [...layout.diagnostics];
    this.diagnosticKeys = new Set(this.diagnostics.map((entry) => `${entry.code}|${entry.nodeKey ?? ""}|${entry.message}`));
    this.paint();
    this.syncInputOverlays();
    this.mountFallbacks(layout.fallbackRoots);
    const fallbackChanged = this.measureFallbacks(layout.fallbackRoots);
    this.metrics = {
      ...this.metrics,
      lastLayoutMs: layoutDone - started,
      layoutNodes: layout.boxes.length,
      fallbackNodes: layout.fallbackRoots.length,
      lastFrameAt: Date.now(),
    };
    if (allowReflow && fallbackChanged) {
      this.render(tree, false);
    }
  }

  private paint(): void {
    if (!this.surface) return;
    const started = now();
    const painted = paintLayout(this.rootBox, {
      viewportWidth: this.width,
      viewportHeight: this.height,
    });
    this.surface.clear();
    const ops = replayPaint(painted.commands, this.surface);
    this.drawFocusRing();
    this.metrics = { ...this.metrics, paintOps: ops, lastPaintMs: now() - started };
  }

  private drawFocusRing(): void {
    if (!this.focusKey || !this.surface) return;
    const box = this.boxes.find((entry) => entry.key === this.focusKey);
    if (!box || box.fallback) return;
    const offset = this.offsetOf(box);
    this.surface.strokeRect(
      {
        x: box.border.x - offset.x,
        y: box.border.y - offset.y,
        width: box.border.width,
        height: box.border.height,
      },
      "#b3a8ff",
      2,
      box.radius,
      1,
    );
  }

  private repaint(): void {
    this.paint();
    this.syncInputOverlays();
    this.metrics.scrollFrames += 1;
    this.metrics.lastFrameAt = Date.now();
  }

  private report(code: string, level: RendererDiagnostic["level"], message: string, nodeKey?: string): void {
    const key = `${code}|${nodeKey ?? ""}|${message}`;
    if (this.diagnosticKeys.has(key)) return;
    this.diagnosticKeys.add(key);
    if (this.diagnostics.length >= 200) return;
    this.diagnostics.push({ code, level, message, nodeKey });
  }

  // -- DOM fallback -----------------------------------------------------

  private mountFallbacks(roots: LayoutBox[]): void {
    const seen = new Set<string>();
    for (const box of roots) {
      const node = box.node;
      if (!node || !this.wrapper) continue;
      seen.add(box.key);
      let entry = this.fallbackAdapters.get(box.key);
      if (!entry) {
        const el = this.wrapper.ownerDocument.createElement("div");
        el.setAttribute("data-mcl-canvas-fallback", box.key);
        el.style.position = "absolute";
        el.style.boxSizing = "border-box";
        el.style.overflow = "visible";
        this.wrapper.appendChild(el);
        const adapter = new DOMRendererAdapter();
        adapter.setEventDispatch?.(this.eventDispatch);
        adapter.mount(el, node);
        entry = { el, adapter, node };
        this.fallbackAdapters.set(box.key, entry);
      } else if (entry.node !== node) {
        entry.adapter.update(node);
        entry.node = node;
      }
      // Re-report every render: diagnostics are rebuilt from the layout pass
      // and the fallback decision is part of the adapter's observable state.
      this.report("MCL-RENDER-002", "info", `组件 ${box.role} 通过 DOM 混合渲染`, box.key);
      this.positionFallback(box, entry.el);
    }
    for (const [key, entry] of Array.from(this.fallbackAdapters.entries())) {
      if (seen.has(key)) continue;
      entry.adapter.unmount();
      entry.el.remove();
      this.fallbackAdapters.delete(key);
    }
  }

  private positionFallback(box: LayoutBox, el: HTMLElement): void {
    const offset = this.offsetOf(box);
    el.style.left = `${box.border.x - offset.x}px`;
    el.style.top = `${box.border.y - offset.y}px`;
    el.style.width = `${box.border.width}px`;
    el.style.height = `${box.border.height}px`;
    el.style.zIndex = `${10 + box.zIndex}`;
  }

  private measureFallbacks(roots: LayoutBox[]): boolean {
    let changed = false;
    for (const box of roots) {
      const entry = this.fallbackAdapters.get(box.key);
      if (!entry) continue;
      const measured = Math.max(0, entry.el.scrollHeight);
      if (measured > 1 && Math.abs(measured - box.border.height) > 2) {
        const next = measured;
        if (this.fallbackHeights.get(box.key) !== next) {
          this.fallbackHeights.set(box.key, next);
          changed = true;
        }
      }
    }
    return changed;
  }

  private offsetOf(box: LayoutBox): { x: number; y: number } {
    let x = 0;
    let y = 0;
    let parent = box.parent;
    while (parent) {
      if (parent.scrollableX) x += parent.scroll.left;
      if (parent.scrollableY) y += parent.scroll.top;
      parent = parent.parent;
    }
    return { x, y };
  }

  // -- input overlays ---------------------------------------------------

  private syncInputOverlays(): void {
    if (!this.wrapper) return;
    const seen = new Set<string>();
    for (const box of this.boxes) {
      if (box.fallback) continue;
      const node = box.node;
      if (!node) continue;
      const role = box.role;
      if (!/^(input|text_input)$/.test(role)) continue;
      const tag = String(node.tag ?? "").toLowerCase();
      if (tag !== "input") continue;
      seen.add(box.key);
      const doc = this.wrapper.ownerDocument;
      let el = this.inputOverlays.get(box.key);
      if (!el) {
        el = doc.createElement("input");
        el.setAttribute("data-mcl-canvas-input", box.key);
        el.style.position = "absolute";
        el.style.border = "0";
        el.style.outline = "none";
        el.style.background = "transparent";
        el.style.boxSizing = "border-box";
        el.style.margin = "0";
        el.addEventListener("focus", () => {
          this.focusKey = box.key;
          this.repaintFocus();
        });
        el.addEventListener("blur", () => {
          if (this.focusKey === box.key) this.focusKey = null;
          this.repaintFocus();
        });
        this.wrapper.appendChild(el);
        this.inputOverlays.set(box.key, el);
      }
      el.oninput = (event: Event) => {
        const handler = node.props?.oninput ?? node.props?.onInput;
        if (typeof handler === "function") handler(event);
      };
      el.onchange = (event: Event) => {
        const handler = node.props?.onchange ?? node.props?.onChange;
        if (typeof handler === "function") handler(event);
      };
      el.onkeydown = (event: KeyboardEvent) => {
        if (event.key === "Escape") (el as HTMLInputElement).blur();
      };
      const offset = this.offsetOf(box);
      el.style.left = `${box.content.x - offset.x}px`;
      el.style.top = `${box.content.y - offset.y}px`;
      el.style.width = `${box.content.width}px`;
      el.style.height = `${box.content.height}px`;
      el.style.padding = `${box.padding.top}px ${box.padding.right}px ${box.padding.bottom}px ${box.padding.left}px`;
      el.style.font = `${box.font.weight} ${box.font.size}px ${box.font.family}`;
      el.style.color = box.textColor;
      el.style.lineHeight = `${box.font.lineHeight}px`;
      el.style.zIndex = "20";
      const inputEl = el as HTMLInputElement;
      inputEl.disabled = Boolean(node.props?.disabled);
      inputEl.readOnly = Boolean(node.props?.readonly);
      const type = String(node.props?.type ?? "text");
      if (inputEl.type !== type && ["text", "search", "email", "password", "number", "tel", "url", "date", "time"].includes(type)) {
        inputEl.type = type;
      }
      if (typeof node.props?.placeholder === "string") el.placeholder = node.props.placeholder;
      if (typeof node.props?.["aria-label"] === "string") el.setAttribute("aria-label", node.props["aria-label"]);
      if (doc.activeElement !== el) {
        const value = node.props?.value ?? node.props?.input_context ?? "";
        if (String(el.value) !== String(value ?? "")) el.value = String(value ?? "");
      }
    }
    for (const [key, el] of Array.from(this.inputOverlays.entries())) {
      if (seen.has(key)) continue;
      el.remove();
      this.inputOverlays.delete(key);
    }
  }

  private disposeInputOverlays(): void {
    for (const el of this.inputOverlays.values()) el.remove();
    this.inputOverlays.clear();
  }

  private repaintFocus(): void {
    if (this.focusKey) this.repaint();
  }

  // -- events -----------------------------------------------------------

  private pointOf(event: MouseEvent | PointerEvent | WheelEvent): { x: number; y: number } {
    const rect = this.canvas?.getBoundingClientRect?.();
    const left = rect?.left ?? 0;
    const top = rect?.top ?? 0;
    const clientX = Number.isFinite(event.clientX) ? event.clientX : 0;
    const clientY = Number.isFinite(event.clientY) ? event.clientY : 0;
    return { x: clientX - left, y: clientY - top };
  }

  private dispatchClickAt(x: number, y: number): number {
    const hit = hitTestLayout(this.rootBox, x, y, { width: this.width, height: this.height });
    if (hit.blockedByFallback) return 0;
    const handlerBox = hit.chain.find(
      (box) => !box.fallback && Boolean(box.node?.props?.onClick ?? box.node?.props?.onclick),
    );
    if (handlerBox?.node?.props?.disabled) return 0;
    const targets = hit.chain
      .filter((box) => !box.fallback)
      .map((box) => ({ node: box.node, key: box.key }));
    return dispatchEventChain({
      mode: this.eventDispatch,
      eventName: "onClick",
      targets,
      makeEvent: (target) =>
        makeSyntheticEvent("click", { ...(target.node?.props ?? {}), value: target.node?.props?.value }),
    });
  }

  private onClick(event: MouseEvent): void {
    event.preventDefault();
    const point = this.pointOf(event);
    this.dispatchClickAt(point.x, point.y);
  }

  private onPointerDown(event: PointerEvent): void {
    const point = this.pointOf(event);
    const hit = hitTestLayout(this.rootBox, point.x, point.y, { width: this.width, height: this.height });
    if (hit.blockedByFallback) return;
    const focusable = hit.chain.find((box) => box.focusable && !box.fallback);
    if (focusable) {
      this.focusKey = focusable.key;
      const overlay = this.inputOverlays.get(focusable.key);
      overlay?.focus();
      this.repaintFocus();
    }
  }

  private onKeyDown(event: KeyboardEvent): void {
    if (event.key === "Tab") {
      const boxes = this.focusableBoxes();
      if (boxes.length === 0) return;
      event.preventDefault();
      const index = this.focusKey ? boxes.findIndex((box) => box.key === this.focusKey) : -1;
      const next = boxes[(index + (event.shiftKey ? boxes.length - 1 : 1)) % boxes.length];
      this.focusKey = next.key;
      const overlay = this.inputOverlays.get(next.key);
      if (overlay) overlay.focus();
      else this.canvas?.focus?.();
      this.repaintFocus();
      return;
    }
    if (event.key === "Escape") {
      this.focusKey = null;
      this.repaintFocus();
      return;
    }
    if ((event.key === "Enter" || event.key === " ") && this.focusKey) {
      const box = this.boxes.find((entry) => entry.key === this.focusKey);
      if (box && box.role === "button") {
        event.preventDefault();
        this.dispatchClickAt(box.border.x + box.border.width / 2, box.border.y + box.border.height / 2);
      }
    }
  }

  private onWheel(event: WheelEvent): void {
    const point = this.pointOf(event);
    const hit = hitTestLayout(this.rootBox, point.x, point.y, { width: this.width, height: this.height });
    if (hit.blockedByFallback) return;
    const target = findScrollableAncestor(hit.chain, event.deltaX, event.deltaY);
    if (!target) return;
    event.preventDefault();
    const nextTop = Math.max(0, Math.min(target.scroll.maxTop, target.scroll.top + event.deltaY));
    const nextLeft = Math.max(0, Math.min(target.scroll.maxLeft, target.scroll.left + event.deltaX));
    if (nextTop === target.scroll.top && nextLeft === target.scroll.left) return;
    target.scroll.top = nextTop;
    target.scroll.left = nextLeft;
    this.scrollState.set(target.key, { top: nextTop, left: nextLeft });
    this.repaint();
  }

  private focusableBoxes(): LayoutBox[] {
    return this.boxes
      .filter((box) => box.focusable && !box.fallback && box.border.width > 0 && box.border.height > 0)
      .sort((a, b) => a.border.y - b.border.y || a.border.x - b.border.x);
  }
}

export { canvasStrategy };
