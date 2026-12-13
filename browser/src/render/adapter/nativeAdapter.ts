/**
 * Native renderer adapter spike (T3).
 *
 * Reuses the renderer-neutral layout/paint/hit-test modules and paints into a
 * host-provided `NativeSurface`.  There is no DOM and no WebView: unsupported
 * components become labelled placeholders (the native fallback policy), and
 * editable inputs are exposed as host input regions so the shell owns the IME,
 * caret and clipboard.
 */

import type { RenderPatch } from "../../types";
import type { VirtualElement, VirtualTree } from "../virtualTree";
import type { RendererAdapter } from "../RendererAdapter";
import { StyleSheet } from "./style";
import type {
  A11yNode,
  AdapterDebugSnapshot,
  LayoutBox,
  NativeSurfaceOptions,
  RendererDiagnostic,
  RendererMetrics,
} from "./types";
import { layoutVirtualTree } from "./layout";
import { paintLayout, replayPaint } from "./paint";
import { findScrollableAncestor, hitTestLayout } from "./hitTest";
import { type EventDispatchMode, dispatchEventChain, makeSyntheticEvent } from "./eventDispatch";
import { resolveNativeStrategy } from "./capabilityMatrix.generated";
import type { HostInputEvent, NativeInputRegion, NativeSurface } from "./nativeSurface";

const DEFAULT_WIDTH = 1024;
const DEFAULT_HEIGHT = 768;

function nativeStrategy(node: VirtualElement): "native" | "hybrid-dom" {
  const role = String(node.renderRole ?? node.componentName ?? "");
  const name = String(node.componentName ?? "");
  const roleStrategy = resolveNativeStrategy(role);
  if (roleStrategy !== "native") return "hybrid-dom";
  if (role && name && role !== name && resolveNativeStrategy(name) !== "native") return "hybrid-dom";
  return "native";
}

export class NativeRendererAdapter implements RendererAdapter {
  private readonly surface: NativeSurface;
  private stylesheet = new StyleSheet("", "");
  private pageNamespace = "";
  private styleText = "";
  private rootBox: LayoutBox | null = null;
  private boxes: LayoutBox[] = [];
  private diagnostics: RendererDiagnostic[] = [];
  private diagnosticKeys = new Set<string>();
  private scrollState = new Map<string, { top: number; left: number }>();
  private fallbackHeights = new Map<string, number>();
  private focusKey: string | null = null;
  private editingKey: string | null = null;
  private editingValue = "";
  private composing = "";
  private eventDispatch: EventDispatchMode = "nearest";
  private width: number;
  private height: number;
  private dpr: number;
  private lastTree: VirtualTree = null;
  private metrics: RendererMetrics = {
    renderer: "native",
    mountMs: 0,
    lastLayoutMs: 0,
    lastPaintMs: 0,
    layoutNodes: 0,
    paintOps: 0,
    fallbackNodes: 0,
    scrollFrames: 0,
    lastFrameAt: 0,
  };

  constructor(options: NativeSurfaceOptions) {
    this.surface = options.surface;
    this.width = options.width ?? DEFAULT_WIDTH;
    this.height = options.height ?? DEFAULT_HEIGHT;
    this.dpr = options.dpr ?? 1;
  }

  public mount(_container: HTMLElement, virtualTree: VirtualTree): void {
    const started = Date.now();
    this.lastTree = virtualTree;
    this.surface.setSize(this.width, this.height, this.dpr);
    this.render(virtualTree);
    this.metrics.mountMs = Date.now() - started;
  }

  public update(virtualTree: VirtualTree, patches?: RenderPatch[]): void {
    void patches;
    if (virtualTree === this.lastTree && this.rootBox) return;
    this.lastTree = virtualTree;
    this.render(virtualTree);
  }

  public unmount(): void {
    this.surface.beginFrame();
    this.surface.endFrame();
    this.rootBox = null;
    this.boxes = [];
    this.lastTree = null;
  }

  public setPageStyles(pageNamespace: string, styleText: string): void {
    const namespace = String(pageNamespace ?? "");
    const styles = String(styleText ?? "");
    if (namespace === this.pageNamespace && styles === this.styleText) return;
    this.pageNamespace = namespace;
    this.styleText = styles;
    this.stylesheet = new StyleSheet(styles, namespace);
    if (this.lastTree) this.render(this.lastTree);
  }

  public setEventDispatch(mode: "nearest" | "bubble"): void {
    this.eventDispatch = mode === "nearest" ? "nearest" : "bubble";
  }

  public getDiagnostics(): RendererDiagnostic[] {
    return [...this.diagnostics];
  }

  public getMetrics(): RendererMetrics {
    return { ...this.metrics };
  }

  public getA11yTree(): A11yNode[] {
    const build = (box: LayoutBox): A11yNode => ({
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

  /** Host input entry point (pointer/keyboard/text/IME/resize). */
  public handleHostEvent(event: HostInputEvent): void {
    switch (event.type) {
      case "pointer":
        this.handlePointer(event.x, event.y, event.phase);
        break;
      case "wheel":
        this.handleWheel(event.x, event.y, event.deltaX ?? 0, event.deltaY);
        break;
      case "key":
        this.handleKey(event.key, event.shift === true);
        break;
      case "text":
        this.handleText(event.text);
        break;
      case "composition":
        this.handleComposition(event.phase, event.text ?? "");
        break;
      case "resize":
        this.width = Math.max(1, event.width);
        this.height = Math.max(1, event.height);
        this.surface.setSize(this.width, this.height, this.dpr);
        if (this.lastTree) this.render(this.lastTree);
        break;
      default:
        break;
    }
  }

  // -- render -----------------------------------------------------------

  private render(tree: VirtualTree): void {
    const started = Date.now();
    const layout = layoutVirtualTree(tree, {
      viewportWidth: this.width,
      viewportHeight: this.height,
      measurer: { measure: (text: string, font: import("./types").FontSpec) => this.surface.measureText(text, font) },
      stylesheet: this.stylesheet,
      strategyFor: nativeStrategy,
      scrollState: this.scrollState,
      fallbackHeights: this.fallbackHeights,
    });
    this.rootBox = layout.root;
    this.boxes = layout.boxes;
    this.diagnostics = [...layout.diagnostics];
    this.diagnosticKeys = new Set(this.diagnostics.map((entry) => `${entry.code}|${entry.nodeKey ?? ""}|${entry.message}`));
    const painted = paintLayout(layout.root, { viewportWidth: this.width, viewportHeight: this.height });
    this.surface.beginFrame();
    const ops = replayPaint(painted.commands, this.surface);
    for (const box of layout.fallbackRoots) {
      this.report("MCL-RENDER-002", "info", `组件 ${box.role} 在原生适配器下为占位符`, box.key);
      this.paintPlaceholder(box);
    }
    this.surface.setInputRegions(this.collectInputRegions());
    this.surface.setA11yTree(this.getA11yTree());
    if (this.focusKey) {
      const focused = layout.boxes.find((box) => box.key === this.focusKey && !box.fallback);
      if (focused) {
        this.surface.strokeRect(
          { x: focused.border.x, y: focused.border.y, width: focused.border.width, height: focused.border.height },
          "#b3a8ff",
          2,
          0,
          1,
        );
      }
    }
    this.surface.endFrame();
    this.metrics = {
      ...this.metrics,
      lastLayoutMs: Date.now() - started,
      layoutNodes: layout.boxes.length,
      paintOps: ops,
      fallbackNodes: layout.fallbackRoots.length,
      lastFrameAt: Date.now(),
    };
  }

  private paintPlaceholder(box: LayoutBox): void {
    const rect = { x: box.border.x, y: box.border.y, width: box.border.width, height: box.border.height };
    this.surface.fillRect(rect, "#f2f2f2", 0, 1);
    this.surface.strokeRect(rect, "#cccccc", 1, 0, 1);
    this.surface.fillText(`${box.role}`, rect.x + 8, rect.y + 8, box.font, "#666666", 1);
  }

  private collectInputRegions(): NativeInputRegion[] {
    const regions: NativeInputRegion[] = [];
    for (const box of this.boxes) {
      if (box.fallback) continue;
      if (!/^(input|text_input|textarea)$/.test(box.role)) continue;
      const node = box.node;
      if (!node) continue;
      const value = this.editingKey === box.key
        ? this.editingValue
        : String(node.props?.value ?? node.props?.input_context ?? "");
      regions.push({
        key: box.key,
        rect: { x: box.content.x, y: box.content.y, width: box.content.width, height: box.content.height },
        value,
        placeholder: String(node.props?.placeholder ?? ""),
        disabled: Boolean(node.props?.disabled),
        multiline: box.role === "textarea",
      });
    }
    return regions;
  }

  private report(code: string, level: RendererDiagnostic["level"], message: string, nodeKey?: string): void {
    const key = `${code}|${nodeKey ?? ""}|${message}`;
    if (this.diagnosticKeys.has(key)) return;
    this.diagnosticKeys.add(key);
    if (this.diagnostics.length >= 200) return;
    this.diagnostics.push({ code, level, message, nodeKey });
  }

  // -- input ------------------------------------------------------------

  private handlePointer(x: number, y: number, phase: "down" | "up" | "click"): void {
    const hit = hitTestLayout(this.rootBox, x, y, { width: this.width, height: this.height });
    if (hit.blockedByFallback) return;
    if (phase === "down") {
      const focusable = hit.chain.find((box) => box.focusable && !box.fallback);
      if (focusable) {
        this.focusKey = focusable.key;
        if (/^(input|text_input|textarea)$/.test(focusable.role)) {
          this.editingKey = focusable.key;
          this.editingValue = String(focusable.node?.props?.value ?? focusable.node?.props?.input_context ?? "");
          this.surface.setInputRegions(this.collectInputRegions());
        }
      }
      return;
    }
    const handlerBox = hit.chain.find(
      (box) => !box.fallback && Boolean(box.node?.props?.onClick ?? box.node?.props?.onclick),
    );
    if (handlerBox?.node?.props?.disabled) return;
    const targets = hit.chain
      .filter((box) => !box.fallback)
      .map((box) => ({ node: box.node, key: box.key }));
    dispatchEventChain({
      mode: this.eventDispatch,
      eventName: "onClick",
      targets,
      makeEvent: (target) => makeSyntheticEvent("click", { ...(target.node?.props ?? {}) }),
    });
  }

  private handleWheel(x: number, y: number, deltaX: number, deltaY: number): void {
    const hit = hitTestLayout(this.rootBox, x, y, { width: this.width, height: this.height });
    if (hit.blockedByFallback) return;
    const target = findScrollableAncestor(hit.chain, deltaX, deltaY);
    if (!target) return;
    target.scroll.top = Math.max(0, Math.min(target.scroll.maxTop, target.scroll.top + deltaY));
    target.scroll.left = Math.max(0, Math.min(target.scroll.maxLeft, target.scroll.left + deltaX));
    this.scrollState.set(target.key, { top: target.scroll.top, left: target.scroll.left });
    this.render(this.lastTree);
    this.metrics.scrollFrames += 1;
  }

  private handleKey(key: string, shift: boolean): void {
    if (key === "Escape") {
      this.focusKey = null;
      this.editingKey = null;
      this.editingValue = "";
      this.surface.setInputRegions(this.collectInputRegions());
      return;
    }
    if ((key === "Enter" || key === " " || key === "Space") && this.focusKey) {
      const box = this.boxes.find((entry) => entry.key === this.focusKey);
      if (box && box.role === "button") {
        const targets = [{ node: box.node, key: box.key }];
        dispatchEventChain({
          mode: this.eventDispatch,
          eventName: "onClick",
          targets,
          makeEvent: (target) => makeSyntheticEvent("click", { ...(target.node?.props ?? {}) }),
        });
      }
      return;
    }
    if (key === "Tab") {
      const focusables = this.boxes.filter((box) => box.focusable && !box.fallback);
      if (focusables.length === 0) return;
      const index = this.focusKey ? focusables.findIndex((box) => box.key === this.focusKey) : -1;
      const next = focusables[(index + (shift ? focusables.length - 1 : 1)) % focusables.length];
      this.focusKey = next.key;
      return;
    }
    if (key === "Backspace" && this.editingKey) {
      this.editingValue = this.editingValue.slice(0, -1);
      this.dispatchInput();
    }
  }

  private handleText(text: string): void {
    if (!this.editingKey) return;
    this.editingValue += text;
    this.dispatchInput();
  }

  private handleComposition(phase: "start" | "update" | "end", text: string): void {
    if (!this.editingKey) return;
    if (phase === "start") {
      this.composing = "";
      return;
    }
    if (phase === "update") {
      this.composing = text;
      return;
    }
    const committed = this.composing || text;
    this.composing = "";
    if (committed) {
      this.editingValue += committed;
      this.dispatchInput();
    }
  }

  private dispatchInput(): void {
    const box = this.boxes.find((entry) => entry.key === this.editingKey);
    if (!box) return;
    const node = box.node;
    const handler = node?.props?.oninput ?? node?.props?.onInput;
    if (typeof handler === "function") {
      handler(makeSyntheticEvent("input", { value: this.editingValue, input_context: this.editingValue }));
    }
    this.surface.setInputRegions(this.collectInputRegions());
  }
}

export { nativeStrategy };
