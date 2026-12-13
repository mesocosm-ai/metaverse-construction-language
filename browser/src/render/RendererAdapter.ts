import { buildChartRenderModel } from "./ChartRuntime";
import { RenderPatch } from "../types";
import {
  attachComponentBehavior,
  detachComponentBehavior,
  hasComponentBehavior,
  updateComponentBehavior,
} from "./componentBehavior";
import type {
  A11yNode,
  AdapterDebugSnapshot,
  RendererDiagnostic,
  RendererMetrics,
} from "./adapter/types";

/**
 * ECharts is only needed once a Space actually mounts a chart, but it used to be
 * a static import at the top of this module, which put the whole ECharts bundle
 * into the application entry chunk (imported through the Space workbench).
 * It is now loaded on first use; chart renders queue behind the load promise.
 */
type EchartsNamespace = typeof import("echarts");
let echartsModule: EchartsNamespace | null = null;
let echartsLoading: Promise<void> | null = null;

const ensureEcharts = (): Promise<void> => {
  if (echartsModule) {
    return Promise.resolve();
  }
  if (!echartsLoading) {
    echartsLoading = import("echarts")
      .then((module) => {
        echartsModule = ((module as unknown as { default?: EchartsNamespace }).default
          ?? module) as EchartsNamespace;
      })
      .catch((error) => {
        echartsLoading = null;
        throw error;
      });
  }
  return echartsLoading;
};

const currentEcharts = (): EchartsNamespace | null => echartsModule;

const BOOLEAN_DOM_ATTRIBUTES = new Set([
  "disabled",
  "readonly",
  "required",
  "multiple",
  "selected",
  "autoplay",
  "controls",
  "muted",
]);

export interface RendererAdapter {
  mount(container: HTMLElement, virtualTree: any): void;
  update(virtualTree: any, patches?: RenderPatch[]): void;
  unmount(): void;
  setEventDispatch?(mode: "nearest" | "bubble"): void;
  /** T3: give adapters that own style resolution the compiled page stylesheet. */
  setPageStyles?(pageNamespace: string, styleText: string): void;
  getDiagnostics?(): RendererDiagnostic[];
  getMetrics?(): RendererMetrics;
  getA11yTree?(): A11yNode[];
  hitTest?(x: number, y: number): string | null;
  debugSnapshot?(): AdapterDebugSnapshot;
}

export class DOMRendererAdapter implements RendererAdapter {
  private container: HTMLElement | null = null;
  private chartResizeObserver: ResizeObserver | null = null;
  private observedChartElements = new Set<HTMLElement>();
  private pendingChartRenders = new Map<HTMLElement, number[]>();
  // 记录就地更新时为元素注册的事件监听器，供增量更新时先移除再重挂，避免重复触发
  private registeredListeners = new Map<HTMLElement, Map<string, EventListener>>();
  // 实例键 -> 元素索引：增量补丁定位目标时避免每次 querySelector 全树扫描
  private instanceIndex = new Map<string, HTMLElement>();
  // 挂载时子树会先渲染到尚未连接的父节点；行为层必须等整棵树接上 DOM 后再初始化焦点/监听。
  private pendingBehaviors: Array<{ element: HTMLElement; role: string; props: Record<string, any> }> = [];
  // Runtime V2 event dispatch: `nearest` runs only the closest bound element
  // (declared with `bubble: true` to opt back into bubbling); `bubble` is the
  // pre-v2 behaviour where every ancestor handler also fires.
  private eventDispatch: "nearest" | "bubble" = "bubble";

  public setEventDispatch(mode: "nearest" | "bubble"): void {
    this.eventDispatch = mode === "nearest" ? "nearest" : "bubble";
  }

  public mount(container: HTMLElement, virtualTree: any): void {
    this.container = container;
    this.registeredListeners.clear();
    this.instanceIndex.clear();
    this.renderNode(virtualTree, this.container);
    this.flushPendingBehaviors();
    this.observeContainerCharts();
  }

  public update(virtualTree: any, patches?: RenderPatch[]): void {
    if (!this.container) return;
    // patches 缺省：调用方未提供差异信息，保持旧行为全量重建
    if (patches === undefined) {
      this.fullRebuild(virtualTree);
      return;
    }
    // 无实质变化：0 次 DOM 写入
    if (patches.length === 0) {
      return;
    }
    const structural = patches.some(
      (patch) => patch.operationType !== "update-props" && patch.operationType !== "update-text",
    );
    try {
      if (structural) {
        // Keyed reconciliation reuses every untouched element instead of
        // tearing the whole tree down. It keeps focus, scroll position and
        // ECharts instances alive across list inserts/removes.
        this.reconcileStructure(virtualTree);
      }
      this.applyIncrementalPatches(
        structural
          ? patches.filter(
              (patch) => patch.operationType === "update-props" || patch.operationType === "update-text",
            )
          : patches,
      );
    } catch (error) {
      console.error("[DOMRendererAdapter] Incremental update failed, falling back to full rebuild:", error);
      this.fullRebuild(virtualTree);
    }
  }

  public unmount(): void {
    if (this.container) {
      this.disposeCharts(this.container);
      this.container.innerHTML = "";
      this.registeredListeners.clear();
      this.instanceIndex.clear();
      this.pendingBehaviors = [];
      this.container = null;
    }
  }

  private fullRebuild(virtualTree: any): void {
    if (!this.container) return;
    this.disposeCharts(this.container);
    this.container.innerHTML = "";
    this.registeredListeners.clear();
    this.instanceIndex.clear();
    this.renderNode(virtualTree, this.container);
    this.flushPendingBehaviors();
    this.observeContainerCharts();
  }

  /**
   * Reconcile the existing DOM with the new virtual tree without recreating it.
   *
   * Strategy: index every mounted element by its stable MCL instance key, then
   * walk the virtual tree in document order. Elements whose key, tag and parent
   * still match are reused in place (children reconciled recursively); anything
   * else is created/moved/removed individually. Only genuine structure changes
   * reach this method, so the common attribute/text update path stays cheap.
   */
  private reconcileStructure(virtualTree: any): void {
    if (!this.container) return;
    const existing = new Map<string, HTMLElement>();
    const mounted = this.container.querySelectorAll<HTMLElement>("[data-mcl-instance-key]");
    for (const element of Array.from(mounted)) {
      const key = element.getAttribute("data-mcl-instance-key");
      if (key && !existing.has(key)) {
        existing.set(key, element);
      }
    }
    const kept = new Set<Node>();
    // Elements whose inner DOM is owned by `dangerouslySetInnerHTML`
    // (markdown / svg). Their children are never part of the virtual tree.
    const opaque = new Set<Node>();
    this.reconcileChildren([virtualTree], this.container, existing, kept, opaque);
    this.removeStrayNodes(this.container, kept, opaque);
    this.flushPendingBehaviors();
  }

  /**
   * Remove DOM that is no longer produced by the virtual tree.
   *
   * Key-based cleanup alone is not enough: a mounted tree can contain keyless
   * nodes (error/empty fallback UIs, or nodes written through innerHTML), and
   * leaving them behind would duplicate content.
   */
  private removeStrayNodes(parent: Node, kept: Set<Node>, opaque: Set<Node>): void {
    for (const child of Array.from(parent.childNodes)) {
      if (!kept.has(child)) {
        if (child.nodeType === Node.ELEMENT_NODE) {
          this.destroySubtree(child as HTMLElement);
        } else {
          parent.removeChild(child);
        }
        continue;
      }
      if (child.nodeType === Node.ELEMENT_NODE && !opaque.has(child)) {
        this.removeStrayNodes(child, kept, opaque);
      }
    }
  }

  private reconcileChildren(
    children: any[],
    parent: HTMLElement,
    existing: Map<string, HTMLElement>,
    kept: Set<Node>,
    opaque: Set<Node>,
  ): void {
    const desired = (Array.isArray(children) ? children : []).filter(
      (child) => child !== null && child !== undefined,
    );
    const ownerDocument = parent.ownerDocument;
    for (let index = 0; index < desired.length; index += 1) {
      const child = desired[index];
      const current = parent.childNodes[index] ?? null;
      if (typeof child === "string" || typeof child === "number") {
        const text = String(child);
        if (current && current.nodeType === Node.TEXT_NODE) {
          if (current.nodeValue !== text) {
            current.nodeValue = text;
          }
          kept.add(current);
          continue;
        }
        const textNode = ownerDocument.createTextNode(text);
        parent.insertBefore(textNode, current);
        kept.add(textNode);
        continue;
      }
      if (!child || typeof child !== "object") {
        continue;
      }
      const key = child.instanceKey ? String(child.instanceKey) : "";
      let element = key ? existing.get(key) ?? null : null;
      if (element) {
        const tag = String(child.tag || "div").toLowerCase();
        const reusable = element.parentElement === parent && element.tagName.toLowerCase() === tag;
        existing.delete(key);
        if (!reusable) {
          this.destroySubtree(element);
          element = null;
        }
      }
      if (!element) {
        this.renderNode(child, parent, current, kept, opaque);
        continue;
      }
      if (current !== element) {
        parent.insertBefore(element, current);
      }
      kept.add(element);
      this.syncChartAttribute(element, child);
      if (child.dangerouslySetInnerHTML !== undefined) {
        // Inner HTML is owned by the innerHTML write, never by our children walk.
        opaque.add(element);
        continue;
      }
      this.reconcileChildren(
        Array.isArray(child.children) ? child.children : [],
        element,
        existing,
        kept,
        opaque,
      );
    }
    while (parent.childNodes.length > desired.length) {
      const extra = parent.lastChild;
      if (!extra) break;
      if (extra.nodeType === Node.ELEMENT_NODE) {
        this.destroySubtree(extra as HTMLElement);
      } else {
        parent.removeChild(extra);
      }
    }
  }

  private syncChartAttribute(element: HTMLElement, node: any): void {
    if (node.chartSpec) {
      if (!element.hasAttribute("data-mcl-chart")) {
        element.setAttribute("data-mcl-chart", "true");
        this.renderChart(element, node.chartSpec);
      }
      return;
    }
    if (element.hasAttribute("data-mcl-chart")) {
      this.disposeChartElement(element);
      element.removeAttribute("data-mcl-chart");
      element.removeAttribute("data-mcl-chart-state");
      element.innerHTML = "";
    }
  }

  private destroySubtree(root: HTMLElement): void {
    const charts: HTMLElement[] = [];
    if (root.hasAttribute("data-mcl-chart")) {
      charts.push(root);
    }
    for (const element of Array.from(root.querySelectorAll<HTMLElement>("[data-mcl-chart='true']"))) {
      charts.push(element);
    }
    for (const element of charts) {
      this.disposeChartElement(element);
    }
    const ownKey = root.getAttribute("data-mcl-instance-key");
    if (ownKey) {
      this.instanceIndex.delete(ownKey);
    }
    for (const element of Array.from(root.querySelectorAll<HTMLElement>("[data-mcl-instance-key]"))) {
      const key = element.getAttribute("data-mcl-instance-key");
      if (key) this.instanceIndex.delete(key);
      this.removeRegisteredListeners(element);
    }
    this.removeRegisteredListeners(root);
    detachComponentBehavior(root);
    for (const element of Array.from(root.querySelectorAll<HTMLElement>("[data-mcl-component]"))) {
      detachComponentBehavior(element);
    }
    root.remove();
  }

  private disposeChartElement(element: HTMLElement): void {
    this.cancelPendingChartRender(element);
    if (this.chartResizeObserver && this.observedChartElements.has(element)) {
      this.chartResizeObserver.unobserve(element);
      this.observedChartElements.delete(element);
    }
    currentEcharts()?.getInstanceByDom(element)?.dispose();
  }

  private applyIncrementalPatches(patches: RenderPatch[]): void {
    for (const patch of patches) {
      if (patch.operationType === "update-props") {
        this.applyPropsPatch(patch);
      } else if (patch.operationType === "update-text") {
        this.applyTextPatch(patch);
      }
    }
  }

  private applyPropsPatch(patch: RenderPatch): void {
    const el = this.findElementByInstanceKey(patch.targetComponentInstanceKey);
    if (!el) {
      throw new Error(`[DOMRendererAdapter] update-props target not found: ${patch.targetComponentInstanceKey}`);
    }
    const payload = patch.payload ?? {};
    this.clearAppliedDomProps(el);
    if (payload.props) {
      this.applyDomProps(el, payload.props);
    }
    if (payload.styles) {
      Object.assign(el.style, payload.styles);
    }
    if (payload.dangerouslySetInnerHTML !== undefined && el.innerHTML !== payload.dangerouslySetInnerHTML) {
      el.innerHTML = payload.dangerouslySetInnerHTML;
    }
    if (payload.chartSpec !== undefined) {
      // A skeleton div can be upgraded in place into a chart container: the
      // old condition required data-mcl-chart to exist already, so a chart
      // that finished loading never mounted from its placeholder.
      this.syncChartAttribute(el, { chartSpec: payload.chartSpec });
    }
    const componentName = el.getAttribute("data-mcl-component") ?? "";
    if (componentName) {
      if (hasComponentBehavior(el)) updateComponentBehavior(el, payload.props ?? {});
      else attachComponentBehavior(el, componentName, payload.props ?? {});
    }
  }

  private applyTextPatch(patch: RenderPatch): void {
    // update-text 的 target 形如 `<父实例键>:<子序号>`；最后一个冒号后为序号
    const targetKey = patch.targetComponentInstanceKey;
    const lastColon = targetKey.lastIndexOf(":");
    if (lastColon <= 0) {
      throw new Error(`[DOMRendererAdapter] update-text target not resolvable: ${targetKey}`);
    }
    const parentKey = targetKey.slice(0, lastColon);
    const indexStr = targetKey.slice(lastColon + 1);
    if (!/^\d+$/.test(indexStr)) {
      throw new Error(`[DOMRendererAdapter] update-text index not numeric: ${targetKey}`);
    }
    const parentEl =
      parentKey === "root" ? this.container : this.findElementByInstanceKey(parentKey);
    if (!parentEl) {
      throw new Error(`[DOMRendererAdapter] update-text parent not found: ${parentKey}`);
    }
    const childNode = parentEl.childNodes[Number(indexStr)];
    if (!childNode || childNode.nodeType !== Node.TEXT_NODE) {
      throw new Error(`[DOMRendererAdapter] update-text node not a text node: ${targetKey}`);
    }
    const next = patch.payload?.next;
    const nextText = String(next ?? "");
    if (childNode.nodeValue !== nextText) {
      childNode.nodeValue = nextText;
    }
  }

  private clearAppliedDomProps(el: HTMLElement): void {
    const preserved = new Set(["data-mcl-instance-key", "data-mcl-component", "data-mcl-chart", "data-mcl-user-styled"]);
    for (const attr of Array.from(el.attributes)) {
      if (!preserved.has(attr.name)) {
        el.removeAttribute(attr.name);
      }
    }
    el.style.cssText = "";
    this.removeRegisteredListeners(el);
  }

  private findElementByInstanceKey(instanceKey: string): HTMLElement | null {
    if (!this.container || !instanceKey) {
      return null;
    }
    const indexed = this.instanceIndex.get(instanceKey);
    if (indexed && indexed.isConnected) {
      return indexed;
    }
    const selector = `[data-mcl-instance-key="${this.cssEscape(instanceKey)}"]`;
    const found = this.container.querySelector(selector) as HTMLElement | null;
    if (found) {
      this.instanceIndex.set(instanceKey, found);
    }
    return found;
  }

  private cssEscape(value: string): string {
    if (typeof CSS !== "undefined" && typeof CSS.escape === "function") {
      return CSS.escape(value);
    }
    return value.replace(/([\\"])/g, "\\$1");
  }

  private registerListener(el: HTMLElement, eventType: string, listener: EventListener): void {
    let typeMap = this.registeredListeners.get(el);
    if (!typeMap) {
      typeMap = new Map();
      this.registeredListeners.set(el, typeMap);
    }
    typeMap.set(eventType, listener);
  }

  private removeRegisteredListeners(el: HTMLElement): void {
    const typeMap = this.registeredListeners.get(el);
    if (!typeMap) {
      return;
    }
    for (const [eventType, listener] of typeMap.entries()) {
      el.removeEventListener(eventType, listener);
    }
    this.registeredListeners.delete(el);
  }

  private queueOrAttachBehavior(element: HTMLElement, role: string, props: Record<string, any>): void {
    if (element.isConnected) {
      attachComponentBehavior(element, role, props);
    } else {
      this.pendingBehaviors.push({ element, role, props });
    }
  }

  private flushPendingBehaviors(): void {
    const pending = this.pendingBehaviors;
    this.pendingBehaviors = [];
    for (const entry of pending) {
      if (entry.element.isConnected) {
        attachComponentBehavior(entry.element, entry.role, entry.props);
      }
    }
  }

  private renderNode(
    node: any,
    parent: HTMLElement,
    before: Node | null = null,
    kept?: Set<Node>,
    opaque?: Set<Node>,
  ): Node | null {
    if (!node) return null;

    if (typeof node === "string" || typeof node === "number") {
      const textNode = parent.ownerDocument.createTextNode(String(node));
      parent.insertBefore(textNode, before);
      kept?.add(textNode);
      return textNode;
    }

    const el = parent.ownerDocument.createElement(node.tag || "div");
    kept?.add(el);
    if (node.instanceKey) {
      el.setAttribute("data-mcl-instance-key", String(node.instanceKey));
      this.instanceIndex.set(String(node.instanceKey), el);
    }
    if (node.componentName) {
      el.setAttribute("data-mcl-component", String(node.componentName));
    }
    if (node.chartSpec) {
      el.setAttribute("data-mcl-chart", "true");
    }

    // Apply styles
    if (node.styles) {
      Object.assign(el.style, node.styles);
    }

    // Apply props/attributes
    if (node.props) {
      this.applyDomProps(el, node.props);
    }

    if (node.dangerouslySetInnerHTML) {
      el.innerHTML = node.dangerouslySetInnerHTML;
      opaque?.add(el);
    } else {
      // Render children
      if (node.children && Array.isArray(node.children)) {
        for (const child of node.children) {
          this.renderNode(child, el, null, kept, opaque);
        }
      }
    }

    parent.insertBefore(el, before);
    if (node.componentName) {
      this.queueOrAttachBehavior(el, String(node.renderRole || node.componentName), node.props ?? {});
    }

    if (node.chartSpec) {
      this.renderChart(el, node.chartSpec);
    }
    return el;
  }

  /**
   * Wrap MCL action handlers so a click reaches exactly one bound element.
   *
   * DOM bubbling visits the target first, so the innermost handler marks the
   * event; ancestor handlers see the mark and skip. `bubble: true` handlers
   * never mark/check, preserving the legacy "every ancestor runs" behaviour.
   * Built-in input handlers are not wrapped.
   */
  private resolveEventListener(listener: EventListener): EventListener {
    const action = listener as any;
    if (this.eventDispatch !== "nearest" || action.__mclEventAction !== true) {
      return listener;
    }
    if (action.__mclBubble === true) {
      return listener;
    }
    if (action.__mclNearestWrapper === undefined) {
      const wrapper = (event: Event) => {
        if ((event as any).__mclHandled === true) return;
        (event as any).__mclHandled = true;
        return (listener as any)(event);
      };
      (wrapper as any).__mclNearestWrapper = true;
      (action as any).__mclNearestWrapper = wrapper;
    }
    return (action as any).__mclNearestWrapper;
  }

  private applyDomProps(el: HTMLElement, props: Record<string, any>): void {
    if (!props) return;
    const normalizedProps = this.normalizeDomProps(props);
    // iframe host 中的元素属于 iframe 自己的 Window。此时它不会通过父页面的
    // HTMLTextAreaElement/HTMLInputElement instanceof 判断；若只 setAttribute，
    // value 属性看似正确，但原生表单控件的 value property 仍为空，界面会显示 placeholder。
    const tagName = el.tagName.toLowerCase();
    const isInput = tagName === "input";
    const isTextarea = tagName === "textarea";
    const isSelect = tagName === "select";
    for (const [key, value] of Object.entries(normalizedProps)) {
      if (value === undefined || key.startsWith("__")) {
        continue;
      }
      if (key.startsWith("on") && typeof value === "function") {
        const eventType = key.slice(2).toLowerCase();
        const listener = this.resolveEventListener(value as EventListener);
        el.addEventListener(eventType, listener);
        this.registerListener(el, eventType, listener);
      } else if (key === "value" && (isInput || isTextarea)) {
        (el as HTMLInputElement | HTMLTextAreaElement).value = String(value ?? "");
        el.setAttribute(key, String(value)); // Also set attribute so it shows in DOM inspector
      } else if (key === "value" && isSelect) {
        // 增量更新场景:option 子节点已挂载,直接写 el.value 生效选中态;首屏初始选中走 <option selected>。
        (el as HTMLSelectElement).value = String(value ?? "");
        el.setAttribute(key, String(value));
      } else if (key === "checked" && isInput) {
        (el as HTMLInputElement).checked = Boolean(value);
      } else if (typeof value === "boolean" && BOOLEAN_DOM_ATTRIBUTES.has(key)) {
        const propertyName = key === "readonly" ? "readOnly" : key;
        try {
          (el as any)[propertyName] = value;
        } catch {
          // Ignore non-writable DOM properties and keep attribute state in sync.
        }
        if (value) {
          el.setAttribute(key, "");
        } else {
          el.removeAttribute(key);
        }
      } else {
        el.setAttribute(key, String(value));
      }
    }
  }

  private renderChart(el: HTMLElement, chartSpec: any): void {
    this.cancelPendingChartRender(el);
    this.observeChartElement(el);
    this.tryRenderChart(el, chartSpec, 10);
  }

  private tryRenderChart(el: HTMLElement, chartSpec: any, remainingRetries: number): void {
    try {
      const echarts = currentEcharts();
      if (!echarts) {
        // First chart of the session: wait for the lazily loaded module and
        // retry. Dropping the retry here would leave a blank chart container.
        if (remainingRetries <= 0) {
          this.renderChartState(el, "Error", "图表运行时加载超时。");
          return;
        }
        void ensureEcharts()
          .then(() => this.tryRenderChart(el, chartSpec, remainingRetries - 1))
          .catch(() => this.renderChartState(el, "Error", "图表运行时加载失败。"));
        return;
      }
      if (!this.hasVisibleChartSize(el)) {
        if (remainingRetries <= 0) {
          this.renderChartState(el, "Error", "图表容器不可见，无法完成渲染。");
          return;
        }
        this.scheduleChartRenderRetry(el, chartSpec, remainingRetries - 1);
        return;
      }
      const model = buildChartRenderModel(chartSpec);
      el.setAttribute("data-mcl-chart-state", model.state);
      if (model.state === "Empty") {
        this.renderChartState(el, "Empty", model.emptyText);
        return;
      }
      if (!model.option || model.state === "Error") {
        this.renderChartState(el, "Error", model.diagnostics[0] || "图表渲染失败。");
        return;
      }
      // Reuse the mounted ECharts instance. Dispose + init on every chart data
      // tick is one of the most expensive things a dashboard can do.
      const existing = echarts.getInstanceByDom(el);
      if (existing) {
        existing.setOption(model.option, { notMerge: true, lazyUpdate: true });
        existing.resize();
      } else {
        el.innerHTML = "";
        const instance = echarts.init(el);
        instance.setOption(model.option);
        instance.resize();
      }
      if (model.diagnostics.length > 0) {
        el.setAttribute("data-mcl-chart-diagnostics", model.diagnostics.join(" | "));
      } else {
        el.removeAttribute("data-mcl-chart-diagnostics");
      }
    } catch (error) {
      this.renderChartState(el, "Error", `Chart render failed: ${String(error)}`);
    }
  }

  private scheduleChartRenderRetry(el: HTMLElement, chartSpec: any, remainingRetries: number): void {
    const ownerWindow = this.getOwnerWindow(el);
    if (!ownerWindow) {
      return;
    }
    const frameId = ownerWindow.requestAnimationFrame(() => {
      this.tryRenderChart(el, chartSpec, remainingRetries);
    });
    const pendingIds = this.pendingChartRenders.get(el) ?? [];
    pendingIds.push(frameId);
    this.pendingChartRenders.set(el, pendingIds);
  }

  private cancelPendingChartRender(el: HTMLElement): void {
    const pendingIds = this.pendingChartRenders.get(el) ?? [];
    const ownerWindow = this.getOwnerWindow(el);
    if (!ownerWindow) {
      return;
    }
    for (const frameId of pendingIds) {
      ownerWindow.cancelAnimationFrame(frameId);
    }
    this.pendingChartRenders.delete(el);
  }

  private observeContainerCharts(): void {
    const observer = this.getChartResizeObserver();
    if (!this.container || !observer) {
      return;
    }
    observer.observe(this.container);
  }

  private observeChartElement(el: HTMLElement): void {
    const observer = this.getChartResizeObserver();
    if (!observer || this.observedChartElements.has(el)) {
      return;
    }
    this.observedChartElements.add(el);
    observer.observe(el);
  }

  private resizeChart(el: HTMLElement): void {
    const instance = currentEcharts()?.getInstanceByDom(el);
    if (!instance || !this.hasVisibleChartSize(el)) {
      return;
    }
    instance.resize();
  }

  private hasVisibleChartSize(el: HTMLElement): boolean {
    return el.clientWidth > 0 && el.clientHeight > 0;
  }

  private renderChartState(
    el: HTMLElement,
    state: "Empty" | "Error",
    message: string,
  ): void {
    const existing = currentEcharts()?.getInstanceByDom(el);
    existing?.dispose();
    el.setAttribute("data-mcl-chart-state", state);
    el.innerHTML = `<div style="height:100%;min-height:240px;display:flex;align-items:center;justify-content:center;color:#666666;">${message}</div>`;
  }

  private disposeCharts(root: ParentNode): void {
    const chartElements = root.querySelectorAll("[data-mcl-chart='true']");
    for (const chartElement of chartElements) {
      const element = chartElement as HTMLElement;
      this.cancelPendingChartRender(element);
      if (this.chartResizeObserver && this.observedChartElements.has(element)) {
        this.chartResizeObserver.unobserve(element);
        this.observedChartElements.delete(element);
      }
      const instance = currentEcharts()?.getInstanceByDom(element);
      instance?.dispose();
    }
    if (this.container && this.chartResizeObserver) {
      this.chartResizeObserver.unobserve(this.container);
    }
  }

  private getChartResizeObserver(): ResizeObserver | null {
    if (this.chartResizeObserver) {
      return this.chartResizeObserver;
    }
    const ownerWindow = this.getOwnerWindow();
    const ResizeObserverCtor =
      (ownerWindow as (Window & typeof globalThis) | null)?.ResizeObserver ??
      (typeof ResizeObserver !== "undefined" ? ResizeObserver : undefined);
    if (!ResizeObserverCtor) {
      return null;
    }
    this.chartResizeObserver = new ResizeObserverCtor((entries: ResizeObserverEntry[]) => {
      for (const entry of entries) {
        this.resizeChart(entry.target as HTMLElement);
      }
    });
    return this.chartResizeObserver;
  }

  private getOwnerWindow(target?: HTMLElement | null): (Window & typeof globalThis) | null {
    const ownerDocument = target?.ownerDocument || this.container?.ownerDocument;
    return ownerDocument?.defaultView || (typeof window !== "undefined" ? window : null);
  }

  private normalizeDomProps(props: Record<string, any>): Record<string, any> {
    const normalized: Record<string, any> = {};
    for (const [key, value] of Object.entries(props || {})) {
      if (value !== undefined && !key.startsWith("__")) normalized[key] = value;
    }
    const mergedClassNames = [props.class, props.className]
      .flatMap((value) => String(value ?? "").split(/\s+/))
      .map((value) => value.trim())
      .filter(Boolean);
    if (mergedClassNames.length > 0) {
      normalized.class = Array.from(new Set(mergedClassNames)).join(" ");
    }
    delete normalized.className;
    if ("htmlFor" in normalized) {
      normalized.for = normalized.htmlFor;
      delete normalized.htmlFor;
    }
    return normalized;
  }
}
