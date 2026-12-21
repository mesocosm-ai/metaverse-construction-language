import { RendererAdapter } from "./RendererAdapter";
import { ViewStateStore } from "../runtime/ViewStateStore";
import { ExpressionEngine } from "../runtime/ExpressionEngine";
import { BuiltInRenderer } from "./BuiltInRenderer";
import { ThemeInjector } from "./ThemeInjector";
import { mclPerf } from "../runtime/perf";
import { normalizeOptionList, buildValueMap, sameValue } from "./optionModel";
import {
  BindingDependencyNode,
  FileUploadAdapter,
  RenderPatch,
  RuntimeActionRequest,
  UploadedFileDescriptor,
} from "../types";

import { VirtualElement, VirtualTree } from "./virtualTree";
import {
  componentInputContextDefault,
  resolveRenderRole,
} from "./componentContract.generated";

const DEFAULT_UPLOAD_MAX_BYTES = 10 * 1024 * 1024;

/**
 * Upper bound on placeholder nodes produced by a single render cycle.
 *
 * The per-loop `skeleton_rows` cap (20) is a per-list limit, so a page with a
 * dozen loops could still emit hundreds of placeholders. Those nodes are then
 * discarded on the first real render, so the only thing a large placeholder
 * tree buys is a slower first paint. 300 nodes is well above the number of
 * placeholders that can be visible at once, and small enough that the
 * placeholder pass stays cheap.
 */
const SKELETON_NODE_BUDGET = 300;

interface NormalizedNode {
  id: string;
  type: "Container" | "Component" | "Text" | "Condition" | "Loop";
  componentName?: string;
  renderRole?: string;
  textContent?: string;
  attributes: Record<string, any>;
  events: Record<string, any>;
  styles: Record<string, any>;
  extensions: Record<string, any>;
  children: NormalizedNode[];
  fallback?: boolean;
  isBuiltIn?: boolean;
  svgContent?: string;
  condition?: string;
  listExpression?: string;
  itemName?: string;
  keyExpression?: string;
}

interface RenderContext {
  templatePath: string;
  scopes: Record<string, any>;
  /** "skeleton" means unresolved data bindings render as placeholders. */
  mode?: "live" | "skeleton";
  /** Nesting level of data loops rendered in skeleton mode. */
  skeletonDepth?: number;
  /** Loop item names whose values are intentionally undefined in skeleton rows. */
  skeletonItems?: Set<string>;
}

type SkeletonKind = "text" | "block" | "chart" | "media" | "markdown";

interface RenderCycleResult {
  virtualTree: VirtualTree;
  bindingGraph: BindingDependencyNode[];
  renderPatchList: RenderPatch[];
}

type ParsedControl =
  | { type: "Condition"; condition: string }
  | { type: "Loop"; listExpression: string; itemName: string; keyExpression?: string };

const reportMonitorLayoutDebug = (hypothesisId: string, location: string, data: Record<string, any>) => {
  const debugEnabled = Boolean((globalThis as typeof globalThis & { __MCL_RENDER_DEBUG__?: boolean }).__MCL_RENDER_DEBUG__);
  if (!debugEnabled) return;
  console.debug("[MCLRenderLifecycle]", {
    event: "monitor-layout",
    hypothesisId,
    location,
    data,
    timestamp: Date.now(),
  });
};

export class RenderKernel {
  private adapter: RendererAdapter;
  private viewStateStore: ViewStateStore;
  private expressionEngine: ExpressionEngine;
  private actionInvoker: (action: RuntimeActionRequest) => Promise<Record<string, any>>;
  private customComponents: Record<string, any>;
  private fileUploadAdapter?: FileUploadAdapter;
  private runtimeSnapshotId: string;
  private previousVirtualTree: VirtualTree = null;
  // 整轮渲染签名短路：同一 IR 引用 + 状态变异版本未变 => 渲染输出必然相同，跳过 normalize/build/diff
  private irVersionByTree = new WeakMap<object, number>();
  private irSequence = 0;
  private previousRenderSignature: string | null = null;
  private previousRenderResult: RenderCycleResult | null = null;
  // Normalized IR and the binding graph are pure functions of the IR reference.
  // Caching them removes two full tree walks from every state update.
  private normalizedTreeCache = new WeakMap<object, NormalizedNode | null>();
  private bindingGraphCache = new WeakMap<object, BindingDependencyNode[]>();
  private normalizeSequence = 0;
  // Expression evaluation context. `Object.create(base)` keeps page state and
  // loop scopes on the prototype chain instead of copying them for every single
  // binding evaluation (previously: one spread of the whole page state per
  // evaluated expression).
  private evaluationBase: { version: number; context: Record<string, any> } | null = null;
  // When true, unresolved data bindings are replaced with skeleton placeholders.
  private skeletonMode = false;
  // Global placeholder budget for one render cycle. Per-loop caps alone let a
  // page with many loops emit hundreds of placeholder nodes, which then had to
  // be thrown away; the budget keeps the placeholder DOM bounded.
  private skeletonNodeBudget = SKELETON_NODE_BUDGET;
  // Number of placeholder nodes the last render cycle actually produced. Zero
  // means the skeleton pass rendered exactly the live tree, so ending the data
  // phase must not trigger a second full render.
  private lastSkeletonNodeCount = 0;

  constructor(
    adapter: RendererAdapter,
    viewStateStore: ViewStateStore,
    expressionEngine: ExpressionEngine,
    actionInvoker: (action: RuntimeActionRequest) => Promise<Record<string, any>>,
    customComponents: Record<string, any> = {},
    fileUploadAdapter?: FileUploadAdapter,
    runtimeSnapshotId = ""
  ) {
    this.adapter = adapter;
    this.viewStateStore = viewStateStore;
    this.expressionEngine = expressionEngine;
    this.actionInvoker = actionInvoker;
    this.customComponents = customComponents;
    this.fileUploadAdapter = fileUploadAdapter;
    this.runtimeSnapshotId = runtimeSnapshotId;
  }

  public mount(container: HTMLElement, irTree: any): RenderCycleResult {
    ThemeInjector.inject(container);
    const result = this.renderTree(irTree);
    this.adapter.mount(container, result.virtualTree);
    this.previousVirtualTree = result.virtualTree;
    // mount 后 DOM 已就位，无待应用补丁；后续无变化 update 短路时返回空补丁结果
    this.previousRenderSignature = this.computeRenderSignature(irTree);
    this.previousRenderResult = { ...result, renderPatchList: [] };
    return result;
  }

  public setRuntimeSnapshotId(runtimeSnapshotId: string): void {
    this.runtimeSnapshotId = runtimeSnapshotId;
  }

  /** T3: forward the compiled page stylesheet to adapters that resolve styles. */
  public setPageStyles(pageNamespace: string, styleText: string): void {
    this.adapter.setPageStyles?.(pageNamespace, styleText);
  }

  public getAdapterDiagnostics() {
    return this.adapter.getDiagnostics?.() ?? [];
  }

  public getAdapterMetrics() {
    return this.adapter.getMetrics?.() ?? null;
  }

  public getAdapterA11yTree() {
    return this.adapter.getA11yTree?.() ?? [];
  }

  public getAdapterDebugSnapshot() {
    return this.adapter.debugSnapshot?.() ?? null;
  }

  public hitTest(x: number, y: number): string | null {
    return this.adapter.hitTest?.(x, y) ?? null;
  }

  /** Toggle automatic skeleton placeholders for unresolved data bindings. */
  public setSkeletonMode(enabled: boolean): void {
    this.skeletonMode = Boolean(enabled);
  }

  public isSkeletonMode(): boolean {
    return this.skeletonMode;
  }

  public update(irTree: any): RenderCycleResult {
    const signature = this.computeRenderSignature(irTree);
    if (this.previousRenderSignature === signature && this.previousRenderResult) {
      // 无实质变化：整轮渲染短路，不触碰 adapter（DOM 已正确）；对外报告本轮 0 补丁
      return { ...this.previousRenderResult, renderPatchList: [] };
    }
    const result = this.renderTree(irTree);
    this.adapter.update(result.virtualTree, result.renderPatchList);
    this.previousVirtualTree = result.virtualTree;
    this.previousRenderSignature = signature;
    this.previousRenderResult = result;
    return result;
  }

  public unmount(): void {
    this.adapter.unmount();
    this.previousVirtualTree = null;
    this.previousRenderSignature = null;
    this.previousRenderResult = null;
    this.irVersionByTree = new WeakMap();
    this.irSequence = 0;
    this.normalizedTreeCache = new WeakMap();
    this.bindingGraphCache = new WeakMap();
    this.evaluationBase = null;
  }

  public getBindingGraph(irTree: any): BindingDependencyNode[] {
    return this.getCachedBindingGraph(irTree);
  }

  private getCachedBindingGraph(irTree: any): BindingDependencyNode[] {
    if (!irTree || typeof irTree !== "object") {
      return [];
    }
    const cached = this.bindingGraphCache.get(irTree);
    if (cached) {
      return cached;
    }
    const normalized = this.normalizeFor(irTree);
    const graph = normalized ? this.collectBindings(normalized, "root") : [];
    this.bindingGraphCache.set(irTree, graph);
    return graph;
  }

  private normalizeFor(irTree: any): NormalizedNode | null {
    if (!irTree || typeof irTree !== "object") {
      return null;
    }
    if (this.normalizedTreeCache.has(irTree)) {
      return this.normalizedTreeCache.get(irTree) ?? null;
    }
    this.normalizeSequence = 0;
    const normalized = this.normalizeNode(irTree);
    this.normalizedTreeCache.set(irTree, normalized);
    return normalized;
  }

  /**
   * Stable fallback id for IR nodes without an id. It only has to be stable
   * within one normalization pass (the pass itself is cached per IR reference);
   * a random id would produce a new instance key on every render and force a
   * full DOM replace.
   */
  private nextFallbackNodeId(): string {
    this.normalizeSequence += 1;
    return `node-${this.normalizeSequence}`;
  }

  private computeRenderSignature(irTree: any): string {
    // 渲染输出是 (IR 内容, 状态内容) 的纯函数；IR 用对象引用稳定 id（新引用=新内容=新签名），
    // 状态用 mutationVersion（覆盖 pageState / componentStateMap / loopScopeMap / remoteDataSnapshot）
    const irId = this.getIrStableId(irTree);
    return `${irId}:${this.viewStateStore.getMutationVersion()}:${this.skeletonMode ? "skeleton" : "live"}`;
  }

  private getIrStableId(irTree: any): number {
    if (!irTree || typeof irTree !== "object") {
      return 0;
    }
    const existing = this.irVersionByTree.get(irTree);
    if (existing !== undefined) {
      return existing;
    }
    this.irSequence += 1;
    this.irVersionByTree.set(irTree, this.irSequence);
    return this.irSequence;
  }

  private renderTree(irTree: any): RenderCycleResult {
    return mclPerf.measure("render.cycle", () => {
      this.evaluationBase = null;
      this.beginSkeletonPass();
      const normalized = this.normalizeFor(irTree);
      const bindingGraph = this.getCachedBindingGraph(irTree);
      const virtualTree = normalized
        ? mclPerf.measure("render.buildVirtualTree", () => this.buildVirtualTree(
            normalized,
            {
              templatePath: normalized.id,
              scopes: {},
              mode: this.skeletonMode ? "skeleton" : "live",
              skeletonDepth: 0,
              skeletonItems: new Set<string>(),
            },
          ))
        : null;
      const renderPatchList = mclPerf.measure(
        "render.diff",
        () => this.diffTrees(this.previousVirtualTree, virtualTree),
      );
      return { virtualTree, bindingGraph, renderPatchList };
    });
  }

  private normalizeNode(node: any): NormalizedNode | null {
    if (!node && node !== 0) {
      return null;
    }
    // Virtual trees can contain bare strings (the built-in fallback screens do).
    // Treating them as empty component nodes silently dropped their text.
    if (typeof node === "string" || typeof node === "number") {
      return {
        id: this.nextFallbackNodeId(),
        type: "Text",
        attributes: {},
        events: {},
        styles: {},
        extensions: {},
        children: [],
        textContent: String(node),
      };
    }
    const rawType = String(node.type ?? node.node_type ?? "component").toLowerCase();
    const attributes = { ...(node.attributes ?? node.props ?? {}) };
    const control = this.parseControlExpression(String(attributes.expression ?? ""));
    const condition = control?.type === "Condition" ? control.condition : undefined;
    const listExpression = control?.type === "Loop" ? control.listExpression : undefined;
    const itemName = control?.type === "Loop" ? control.itemName : undefined;
    const keyExpression = control?.type === "Loop" ? control.keyExpression : undefined;
    let type: NormalizedNode["type"] = "Component";
    if (rawType === "text") {
      type = "Text";
    } else if (condition) {
      type = "Condition";
    } else if (listExpression) {
      type = "Loop";
    } else if (rawType === "container" || rawType === "view" || rawType === "mcl") {
      type = "Container";
    }
    return {
      id: String(node.id ?? node.node_id ?? this.nextFallbackNodeId()),
      type,
      componentName: node.componentName ?? node.component_name ?? node.tag,
      renderRole: node.renderRole ?? node.render_role ?? resolveRenderRole(node.componentName ?? node.component_name ?? node.tag),
      textContent: node.textContent ?? node.content ?? node.text,
      attributes,
      events: { ...(node.events ?? {}) },
      styles: { ...(node.styles ?? {}) },
      extensions: { ...(node.extensions ?? {}) },
      children: (node.children ?? [])
        .map((child: any) => this.normalizeNode(child))
        .filter((child: NormalizedNode | null): child is NormalizedNode => Boolean(child)),
      fallback: node.fallback ?? attributes.fallback,
      isBuiltIn: node.isBuiltIn,
      // Accept both contract spellings.  Python currently emits svgContent,
      // while persisted/legacy IR snapshots may contain svg_content.
      svgContent:
        node.svgContent
        ?? node.svg_content
        ?? attributes.svgContent
        ?? attributes.svg_content,
      condition,
      listExpression,
      itemName,
      keyExpression,
    };
  }

  private buildVirtualTree(node: NormalizedNode, context: RenderContext): VirtualTree {
    const effectiveContext = this.effectiveRenderContext(node, context);
    if (node.type === "Text") {
      if (this.isSkeletonContext(effectiveContext) && this.isPendingTextBinding(node.textContent, effectiveContext)) {
        return this.buildInlineSkeleton(`${effectiveContext.templatePath}:${node.id}:skeleton`);
      }
      return this.resolveText(node.textContent, context.scopes, context.templatePath);
    }
    if (node.type === "Condition") {
      return this.buildConditionTree(node, effectiveContext);
    }
    if (node.type === "Loop") {
      return this.buildLoopTree(node, effectiveContext);
    }
    return this.buildElementTree(node, effectiveContext);
  }

  private isSkeletonContext(context: RenderContext): boolean {
    return context.mode === "skeleton";
  }

  /**
   * `skeleton: "off"` disables automatic placeholders for a whole subtree.
   * A live ancestor always wins; the flag can never re-enable skeletons.
   */
  private effectiveRenderContext(node: NormalizedNode, context: RenderContext): RenderContext {
    if (context.mode !== "skeleton") {
      return context;
    }
    const flag = node.attributes?.skeleton;
    if (flag === false || flag === "off") {
      return { ...context, mode: "live" };
    }
    return context;
  }

  private buildConditionTree(node: NormalizedNode, context: RenderContext): VirtualTree {
    const isVisible = Boolean(this.evaluateExpression(node.condition, context.scopes, context.templatePath));
    if (!isVisible) {
      return null;
    }
    // #region debug-point B:condition-wrapper
    reportMonitorLayoutDebug("B", "RenderKernel.ts:buildConditionTree", {
      nodeId: node.id,
      childComponentNames: node.children.map((child) => child.componentName ?? child.type),
      templatePath: context.templatePath,
    });
    // #endregion
    return this.wrapChildren(node, context, `${node.id}:condition`);
  }

  private buildLoopTree(node: NormalizedNode, context: RenderContext): VirtualTree {
    const result = this.evaluateExpression(node.listExpression, context.scopes, context.templatePath);
    const list = Array.isArray(result) ? result : [];
    // #region debug-point A:loop-wrapper
    reportMonitorLayoutDebug("A", "RenderKernel.ts:buildLoopTree", {
      nodeId: node.id,
      listLength: list.length,
      itemName: node.itemName ?? "item",
      childComponentNames: node.children.map((child) => child.componentName ?? child.type),
      templatePath: context.templatePath,
    });
    // #endregion
    const skeletonRowCount =
      this.isSkeletonContext(context) && this.isPendingLoopList(node, result, context)
        ? this.resolveSkeletonRowCount(node, context)
        : 0;
    if (skeletonRowCount > 0) {
      const rows: VirtualTree[] = [];
      for (let index = 0; index < skeletonRowCount; index += 1) {
        // Stop as soon as the global placeholder budget is spent: further rows
        // would only be thrown away on the first real render.
        if (this.skeletonNodeBudget <= 0) {
          break;
        }
        const instanceKey = this.resolveSkeletonRowInstanceKey(node, index, context);
        this.consumeSkeletonBudget();
        const row = this.wrapChildren(
          node,
          {
            ...context,
            templatePath: instanceKey,
            mode: "skeleton",
            skeletonDepth: (context.skeletonDepth ?? 0) + 1,
            skeletonItems: new Set([
              ...(context.skeletonItems ?? []),
              node.itemName ?? "item",
            ]),
            scopes: {
              ...context.scopes,
              [node.itemName ?? "item"]: undefined,
              index,
            },
          },
          instanceKey,
        );
        rows.push(this.markSkeletonRow(row));
      }
      return {
        tag: "div",
        key: `${node.id}:loop`,
        instanceKey: `${node.id}:loop`,
        props: { "data-mcl-instance-key": `${node.id}:loop` },
        styles: { display: "contents" },
        children: rows,
      };
    }
    const children = list.map((item, index) => {
      // The template path is part of every descendant instance key. Using the
      // array index here made the key of an unchanged row change whenever an
      // item was inserted/removed above it, which forced a DOM replace for the
      // whole list. The resolved loop instance key is stable per item identity.
      const instanceKey = this.resolveLoopInstanceKey(node, item, index, context);
      return this.wrapChildren(
        node,
        {
          ...context,
          templatePath: instanceKey,
          scopes: {
            ...context.scopes,
            [node.itemName ?? "item"]: item,
            index,
          },
        },
        instanceKey,
      );
    });
    return {
      tag: "div",
      key: `${node.id}:loop`,
      instanceKey: `${node.id}:loop`,
      props: { "data-mcl-instance-key": `${node.id}:loop` },
      styles: { display: "contents" },
      children,
    };
  }

  private isPendingLoopList(
    node: NormalizedNode,
    result: any,
    context: RenderContext,
  ): boolean {
    if (Array.isArray(result) && result.length > 0) {
      return false;
    }
    if (Array.isArray(result)) {
      return this.isDataBearingExpression(node.listExpression, context);
    }
    // Non-array values are not a usable list (missing root / wrong type).
    return this.isDataBearingExpression(node.listExpression, context);
  }

  private resolveSkeletonRowCount(node: NormalizedNode, context: RenderContext): number {
    const raw = node.attributes?.skeleton_rows;
    const parsed = typeof raw === "number" ? raw : Number.parseInt(String(raw ?? ""), 10);
    const requested = Number.isFinite(parsed) ? parsed : 5;
    const capped = Math.max(0, Math.min(20, Math.trunc(requested)));
    const depth = context.skeletonDepth ?? 0;
    // The per-list cap is also bounded by what is left of the global budget, so
    // a page with many loops cannot emit hundreds of throwaway placeholders.
    const budget = Math.max(0, this.skeletonNodeBudget);
    if (depth <= 0) {
      return Math.min(capped, budget);
    }
    return Math.min(capped, depth === 1 ? 2 : 1, budget);
  }

  private markSkeletonRow(row: VirtualElement): VirtualElement {
    const classNames = [row.props?.class, row.props?.className, "mcl-skeleton-row"]
      .flatMap((value) => String(value ?? "").split(/\s+/))
      .map((value) => value.trim())
      .filter(Boolean);
    const props: Record<string, any> = {
      ...row.props,
      class: Array.from(new Set(classNames)).join(" "),
      "data-mcl-skeleton": "row",
      "aria-hidden": "true",
      inert: "",
    };
    delete props.className;
    return {
      ...row,
      props,
      styles: { ...row.styles, pointerEvents: "none" },
    };
  }

  private isDataBearingExpression(
    expression: string | undefined,
    context: RenderContext,
  ): boolean {
    const normalized = this.normalizeBindingExpression(expression);
    if (!normalized) {
      return false;
    }
    const root = normalized.split(".")[0];
    const info = this.lookupBindingRoot(root, context);
    if (info.isScopeOwn) {
      return true;
    }
    if (!info.exists) {
      return true;
    }
    return this.isContainerValue(info.value);
  }

  private buildElementTree(node: NormalizedNode, context: RenderContext): VirtualElement {
    const instanceKey = this.resolveComponentInstanceKey(node, context);
    const renderRole = node.renderRole ?? node.componentName;
    const explicitKind = this.resolveExplicitSkeletonKind(node);

    if (this.isSkeletonContext(context)) {
      if (
        explicitKind === "chart" ||
        (renderRole === "chart" && this.isPendingBindingValue(node.attributes?.data, context, "chartData"))
      ) {
        return this.buildSkeletonElement("chart", node, context, instanceKey);
      }
      if (
        explicitKind === "media" ||
        ((renderRole === "img" || renderRole === "video") && this.isPendingMediaSource(node, context))
      ) {
        return this.buildSkeletonElement("media", node, context, instanceKey);
      }
      if (
        explicitKind === "markdown" ||
        (renderRole === "markdown" && this.isPendingMarkdown(node, context))
      ) {
        return this.buildSkeletonElement("markdown", node, context, instanceKey);
      }
      if (explicitKind === "block") {
        return this.buildSkeletonElement("block", node, context, instanceKey);
      }
      if (renderRole === "svg" && this.isPendingSvg(node, context)) {
        return this.buildSkeletonElement("block", node, context, instanceKey);
      }
    }

    const props = this.resolveProps(node, context, instanceKey);
    const tagName = node.componentName ?? "div";
    const tag = this.customComponents[tagName] ? tagName : tagName;
    let virtualNode: VirtualElement = {
      tag,
      key: instanceKey,
      instanceKey,
      componentName: node.componentName,
      renderRole: node.renderRole,
      props: {
        ...props,
        "data-mcl-instance-key": instanceKey,
      },
      styles: { ...node.styles },
      children: node.children
        .map((child, index) =>
          this.buildVirtualTree(child, {
            ...context,
            templatePath: `${context.templatePath}.${node.id}.${index}`,
            scopes: context.scopes,
          })
        )
        .filter((child): child is Exclude<VirtualTree, null> => child !== null),
    };
    const resolvedText = this.resolveText(node.textContent, context.scopes, instanceKey);
    const runtimeNode = {
      componentName: node.componentName,
      component_name: node.componentName,
      renderRole: node.renderRole,
      render_role: node.renderRole,
      textContent: resolvedText ?? undefined,
      fallback: node.fallback,
      isBuiltIn: node.isBuiltIn,
      attributes: node.attributes,
      extensions: node.extensions,
      svgContent: node.svgContent,
    };
    virtualNode = BuiltInRenderer.resolve(runtimeNode, virtualNode) as VirtualElement;
    if (this.isSkeletonContext(context)) {
      const pendingText =
        explicitKind === "text" || this.isPendingTextBinding(node.textContent, context);
      if (pendingText) {
        virtualNode.children = this.withInlineSkeleton(virtualNode.children, instanceKey);
      }
    }
    // #region debug-point C:monitor-list-shape
    if (node.componentName === "monitor_list") {
      reportMonitorLayoutDebug("C", "RenderKernel.ts:buildElementTree", {
        instanceKey,
        childCount: virtualNode.children.length,
        childTags: virtualNode.children.map((child) =>
          child && typeof child === "object" ? child.tag : typeof child
        ),
        childComponentNames: virtualNode.children.map((child) =>
          child && typeof child === "object" ? child.componentName ?? "" : ""
        ),
        styleKeys: Object.keys(virtualNode.styles || {}),
      });
    }
    // #endregion
    return virtualNode;
  }

  private resolveExplicitSkeletonKind(
    node: NormalizedNode,
  ): SkeletonKind | "off" | null {
    const raw = node.attributes?.skeleton;
    if (raw === false || raw === "off") {
      return "off";
    }
    if (
      raw === "text" ||
      raw === "block" ||
      raw === "chart" ||
      raw === "media" ||
      raw === "markdown"
    ) {
      return raw;
    }
    return null;
  }

  private isPendingMediaSource(node: NormalizedNode, context: RenderContext): boolean {
    const raw = node.attributes?.url ?? node.attributes?.src;
    return this.isPendingBindingValue(raw, context, "media");
  }

  private isPendingMarkdown(node: NormalizedNode, context: RenderContext): boolean {
    const raw = node.textContent ?? node.attributes?.text;
    return typeof raw === "string" && this.isPendingTextBinding(raw, context);
  }

  private isPendingSvg(node: NormalizedNode, context: RenderContext): boolean {
    const raw =
      node.svgContent ??
      node.attributes?.svgContent ??
      node.attributes?.svg_content;
    return this.isPendingBindingValue(raw, context, "media");
  }

  private buildSkeletonElement(
    kind: SkeletonKind,
    node: NormalizedNode,
    context: RenderContext,
    instanceKey: string,
  ): VirtualElement {
    this.consumeSkeletonBudget();
    const props = this.resolveProps(node, context, instanceKey);
    for (const key of ["data", "url", "src", "href", "text", "value", "svgContent", "svg_content"]) {
      delete props[key];
    }
    const className = this.mergeClassName(props.class, props.className, "mcl-skeleton");
    delete props.className;
    return {
      tag: "div",
      key: instanceKey,
      instanceKey,
      componentName: node.componentName,
      renderRole: node.renderRole,
      props: {
        ...props,
        class: className,
        "data-mcl-skeleton": kind,
        "data-mcl-instance-key": instanceKey,
        "aria-hidden": "true",
        inert: "",
      },
      styles: { ...node.styles, pointerEvents: "none" },
      children: [],
    };
  }

  private buildInlineSkeleton(instanceKey: string): VirtualElement {
    this.consumeSkeletonBudget();
    return {
      tag: "span",
      key: instanceKey,
      instanceKey,
      props: {
        class: "mcl-skeleton",
        "data-mcl-skeleton": "text",
        "aria-hidden": "true",
      },
      styles: {},
      children: [],
    };
  }

  private consumeSkeletonBudget(): void {
    this.skeletonNodeBudget = Math.max(0, this.skeletonNodeBudget - 1);
    this.lastSkeletonNodeCount += 1;
  }

  /** Reset the per-render placeholder budget and its counter. */
  private beginSkeletonPass(): void {
    this.skeletonNodeBudget = SKELETON_NODE_BUDGET;
    this.lastSkeletonNodeCount = 0;
  }

  /**
   * How many placeholder nodes the last render cycle produced.
   *
   * Zero means the placeholder pass produced the live tree, so the caller can
   * end the data phase without a second full render.
   */
  public getLastSkeletonNodeCount(): number {
    return this.lastSkeletonNodeCount;
  }

  private withInlineSkeleton(children: VirtualTree[], instanceKey: string): VirtualTree[] {
    const preserved = (Array.isArray(children) ? children : []).filter(
      (child) => typeof child !== "string" && typeof child !== "number",
    );
    return [this.buildInlineSkeleton(`${instanceKey}:text:skeleton`), ...preserved];
  }

  private mergeClassName(...values: any[]): string {
    const parts = values
      .flatMap((value) => String(value ?? "").split(/\s+/))
      .map((value) => value.trim())
      .filter(Boolean);
    parts.push("mcl-skeleton");
    return Array.from(new Set(parts)).join(" ");
  }

  private isPendingBindingValue(
    rawValue: any,
    context: RenderContext,
    kind: "text" | "list" | "chartData" | "media" | "markdown",
  ): boolean {
    if (rawValue === undefined || rawValue === null) {
      return false;
    }
    if (typeof rawValue === "string") {
      if (!this.normalizeBindingExpression(rawValue)) {
        return false;
      }
      return this.isPendingExpression(rawValue, context, kind);
    }
    if (!this.hasBindingInValue(rawValue)) {
      return false;
    }
    const resolved = this.resolveBindingValue(rawValue, context.scopes, context.templatePath);
    if (this.isEmptyDataShape(resolved)) {
      return true;
    }
    if (Array.isArray(rawValue)) {
      return rawValue.some((item) => this.isPendingBindingValue(item, context, kind));
    }
    if (rawValue && typeof rawValue === "object") {
      return Object.values(rawValue).some((item) =>
        this.isPendingBindingValue(item, context, kind),
      );
    }
    return false;
  }

  private hasBindingInValue(value: any): boolean {
    if (typeof value === "string") {
      return this.normalizeBindingExpression(value) !== null;
    }
    if (Array.isArray(value)) {
      return value.some((item) => this.hasBindingInValue(item));
    }
    if (value && typeof value === "object") {
      return Object.values(value).some((item) => this.hasBindingInValue(item));
    }
    return false;
  }

  private isPendingExpression(
    expression: string,
    context: RenderContext,
    kind: "text" | "list" | "chartData" | "media" | "markdown",
  ): boolean {
    const normalized = this.normalizeBindingExpression(expression);
    if (!normalized) {
      return false;
    }
    const root = normalized.split(".")[0];
    const info = this.lookupBindingRoot(root, context);
    const resolved = this.evaluateExpression(expression, context.scopes, context.templatePath);
    if (!this.isEmptyDataShape(resolved)) {
      return false;
    }
    if (kind === "media") {
      // A media source (image/video URL or SVG body) is always data; an empty
      // resolved value means the resource has not arrived yet.
      return true;
    }
    if (kind === "list" || kind === "chartData") {
      return info.isScopeOwn || !info.exists || this.isContainerValue(info.value);
    }
    return info.isScopeOwn || (info.exists && this.isContainerValue(info.value));
  }

  private lookupBindingRoot(
    root: string,
    context: RenderContext,
  ): { exists: boolean; value: any; isScopeOwn: boolean } {
    if (Object.prototype.hasOwnProperty.call(context.scopes, root)) {
      return { exists: true, value: context.scopes[root], isScopeOwn: true };
    }
    const base = this.getEvaluationBase();
    const exists = root in base;
    return { exists, value: exists ? base[root] : undefined, isScopeOwn: false };
  }

  private isContainerValue(value: any): boolean {
    return Array.isArray(value) || (value !== null && typeof value === "object");
  }

  private normalizeBindingExpression(expression: string | undefined | null): string | null {
    if (typeof expression !== "string") {
      return null;
    }
    let value = expression.trim();
    if (!value) {
      return null;
    }
    let wrapped = false;
    if (value.startsWith("{{") && value.endsWith("}}")) {
      wrapped = true;
      value = value.slice(2, -2).trim();
    }
    if (
      !wrapped &&
      !value.startsWith("$") &&
      !value.startsWith("self.") &&
      !value.startsWith("$self.")
    ) {
      return null;
    }
    value = value
      .replace(/^\$self\./, "")
      .replace(/^self\./, "")
      .replace(/^\$/, "")
      .trim();
    return value || null;
  }

  private isEmptyDataShape(value: any): boolean {
    if (value === undefined || value === null || value === "") {
      return true;
    }
    if (Array.isArray(value)) {
      return value.length === 0;
    }
    if (value && typeof value === "object") {
      const entries = Object.values(value);
      if (entries.length === 0) {
        return true;
      }
      return entries.every((item) => this.isEmptyDataShape(item));
    }
    return false;
  }

  private isPendingTextBinding(
    value: string | undefined | null,
    context: RenderContext,
  ): boolean {
    if (!value || !this.normalizeBindingExpression(value)) {
      return false;
    }
    return this.isPendingExpression(value, context, "text");
  }

  private resolveProps(
    node: NormalizedNode,
    context: RenderContext,
    instanceKey: string
  ): Record<string, any> {
    const componentState = this.viewStateStore.getComponentState(instanceKey);
    const props = Object.fromEntries(
      Object.entries(node.attributes)
        .filter(([key]) => key !== "expression" && key !== "skeleton" && key !== "skeleton_rows")
        .map(([key, value]) => [key, this.resolveBindingValue(value, context.scopes, instanceKey)])
    );
    const inputContext = this.resolveInputContext(node, props, componentState);
    if (this.isInputComponent(node.componentName)) {
      props.input_context = inputContext;
    }
    if (node.componentName === "input" || node.componentName === "text_input" || node.componentName === "textarea" || node.componentName === "time_select") {
      props.value = inputContext;
    }
    if (node.componentName === "select") {
      props.value = inputContext ?? "";
    }
    if ((node.renderRole ?? node.componentName) === "button") {
      props.disabled = Boolean(props.disabled || componentState.isDisabled || componentState.isExecuting);
      props["aria-busy"] = Boolean(componentState.isExecuting);
    }
    this.attachBuiltinInputHandlers(node, props, instanceKey, inputContext);
    const eventHandlers = new Map<string, (domEvent?: Event, explicit?: Record<string, any>) => Promise<void>>();
    const normalizeEventKey = (name: string): string => String(name ?? "").replace(/^on/i, "").toLowerCase();
    for (const [eventName, rawAction] of Object.entries(node.events)) {
      const { handler: actionName, bubble } = this.normalizeEventEntry(rawAction);
      if (!actionName) continue;
      const existingHandler = props[eventName];
      const eventHandler = async (domEvent?: Event, explicit?: Record<string, any>) => {
        if (existingHandler) {
          await existingHandler(domEvent);
        }
        const eventPayload = { ...this.extractEventPayload(domEvent), ...(explicit ?? {}) };
        const optimisticSelectedMonitorId = String(
          props["data-mcl-optimistic-selected-monitor-id"] ?? ""
        ).trim();
        // select/radio/checkbox:内建 handler 已在事件目标阶段把原始值(标量/list)写入组件状态,
        // extractEventPayload 读到的只是 DOM 字符串(checkbox 甚至返回 undefined),若再次写入会覆盖原始值。
        // 故对原生选择类组件优先保留组件状态里已写入的 input_context。
        const componentState = this.viewStateStore.getComponentState(instanceKey);
        const explicitInputContext = explicit && Object.prototype.hasOwnProperty.call(explicit, "input_context")
          ? explicit.input_context
          : undefined;
        const resolvedInputContext =
          (this.isNativeSelectionInput(node.componentName) || node.componentName === "upload") &&
          componentState.input_context !== undefined
            ? componentState.input_context
            : explicitInputContext !== undefined
              ? explicitInputContext
              : eventPayload.input_context;
        if ((this.isInputEvent(eventName) || this.isInputComponent(node.componentName)) && resolvedInputContext !== undefined) {
          this.viewStateStore.writeComponentState(
            instanceKey,
            { input_context: resolvedInputContext },
            "用户输入",
            `evt-${instanceKey}`
          );
        }
        await this.actionInvoker({
          componentId: instanceKey,
          eventName: String(actionName),
          originatedFromUserGesture: domEvent?.isTrusted === true,
          parameters: {
            ...this.viewStateStore.getFullContext(context.scopes, instanceKey),
            ...eventPayload,
            ...(resolvedInputContext !== undefined ? { input_context: resolvedInputContext } : {}),
            ...(optimisticSelectedMonitorId
              ? {
                  __mclOptimisticState: {
                    selected_monitor_id: optimisticSelectedMonitorId,
                    detail_loading: true,
                    detail_error: "",
                  },
                }
              : {}),
          },
        });
      };
      // The adapter uses these flags to dispatch the event to the nearest
      // bound element only; `bubble: true` opts back into legacy bubbling.
      (eventHandler as any).__mclEventAction = true;
      (eventHandler as any).__mclBubble = bubble;
      props[eventName] = eventHandler;
      eventHandlers.set(normalizeEventKey(eventName), eventHandler);
    }
    // Composite primitives (table selection, tabs, dialog close, menu select)
    // emit through this helper instead of fabricating DOM events.  If the page
    // did not bind the event, an input_context payload still updates the local
    // component state so selection stays usable without a server round-trip.
    props.__mclEmit = async (eventName: string, payload: Record<string, any> = {}) => {
      const normalized = normalizeEventKey(String(eventName));
      const handler = eventHandlers.get(normalized);
      if (handler) {
        await handler(undefined, payload);
        return;
      }
      if (payload && Object.prototype.hasOwnProperty.call(payload, "input_context")) {
        this.viewStateStore.writeComponentState(
          instanceKey,
          { input_context: payload.input_context },
          "用户输入",
          `emit-${instanceKey}`
        );
      }
    };
    props.__mclSetComponentState = (patch: Record<string, any>) => {
      this.viewStateStore.writeComponentState(instanceKey, patch, "脚本方法", `emit-${instanceKey}`);
    };
    return props;
  }

  private wrapChildren(
    node: NormalizedNode,
    context: RenderContext,
    instanceKey: string
  ): VirtualElement {
    // #region debug-point D:wrapper-shape
    reportMonitorLayoutDebug("D", "RenderKernel.ts:wrapChildren", {
      nodeId: node.id,
      instanceKey,
      childCount: node.children.length,
      childComponentNames: node.children.map((child) => child.componentName ?? child.type),
      templatePath: context.templatePath,
    });
    // #endregion
    return {
      tag: "div",
      key: instanceKey,
      instanceKey,
      props: { "data-mcl-instance-key": instanceKey },
      styles: { display: "contents" },
      children: node.children
        .map((child, index) =>
          this.buildVirtualTree(child, {
            ...context,
            templatePath: `${context.templatePath}.${node.id}.${index}`,
            scopes: context.scopes,
          })
        )
        .filter((child): child is Exclude<VirtualTree, null> => child !== null),
    };
  }

  private collectBindings(node: NormalizedNode, path: string): BindingDependencyNode[] {
    const bindings: BindingDependencyNode[] = [];
    if (node.textContent) {
      bindings.push(this.createBinding("text", path, "textContent", node.textContent, ""));
    }
    for (const [key, value] of Object.entries(node.attributes)) {
      const dependencyPaths = this.extractDependenciesFromValue(value);
      if (dependencyPaths.length > 0) {
        bindings.push({
          bindingId: `${path}.${key}`,
          bindingType: "attribute",
          targetInstanceTemplate: path,
          targetField: key,
          dependencyFieldPaths: dependencyPaths,
          fallbackValue: null,
        });
      }
    }
    if (node.condition) {
      bindings.push(this.createBinding("visibility", path, "condition", node.condition, false));
    }
    if (node.listExpression) {
      bindings.push(this.createBinding("list", path, "listExpression", node.listExpression, []));
    }
    for (const [eventName, rawAction] of Object.entries(node.events)) {
      const { handler: actionName } = this.normalizeEventEntry(rawAction);
      bindings.push({
        bindingId: `${path}.${node.id}.${eventName}`,
        bindingType: "event",
        targetInstanceTemplate: path,
        targetField: String(actionName),
        dependencyFieldPaths: [],
      });
    }
    return bindings.concat(
      node.children.flatMap((child, index) =>
        this.collectBindings(child, `${path}.${node.id}.${index}`)
      )
    );
  }

  private createBinding(
    bindingType: BindingDependencyNode["bindingType"],
    path: string,
    targetField: string,
    expression: string,
    fallbackValue: any
  ): BindingDependencyNode {
    return {
      bindingId: `${path}.${targetField}`,
      bindingType,
      targetInstanceTemplate: path,
      targetField,
      dependencyFieldPaths: this.extractDependencies(expression),
      fallbackValue,
    };
  }

  private resolveText(
    value: string | undefined,
    scopes: Record<string, any>,
    instanceKey: string
  ): string | null {
    if (value === undefined) {
      return null;
    }
    const resolved = this.resolveBindingValue(value, scopes, instanceKey);
    return resolved === null || resolved === undefined ? "" : String(resolved);
  }

  private resolveBindingValue(
    value: any,
    scopes: Record<string, any>,
    instanceKey: string
  ): any {
    if (Array.isArray(value)) {
      return value.map((item) => this.resolveBindingValue(item, scopes, instanceKey));
    }
    if (value && typeof value === "object") {
      return Object.fromEntries(
        Object.entries(value).map(([key, item]) => [
          key,
          this.resolveBindingValue(item, scopes, instanceKey),
        ])
      );
    }
    if (typeof value !== "string") {
      return value;
    }
    if (value.startsWith("{{") && value.endsWith("}}")) {
      return this.evaluateExpression(value.slice(2, -2), scopes, instanceKey);
    }
    if (value.startsWith("$")) {
      return this.evaluateExpression(value, scopes, instanceKey);
    }
    return value;
  }

  private evaluateExpression(
    expression: string | undefined,
    scopes: Record<string, any>,
    instanceKey: string
  ): any {
    if (!expression) {
      return null;
    }
    const result = mclPerf.measure("render.evaluateExpression", () =>
      this.expressionEngine.evaluate(expression, this.buildEvaluationContext(scopes, instanceKey))
    );
    return result.isSuccess ? result.resultValue : null;
  }

  /**
   * Build the expression scope without copying the page state for every single
   * evaluation: the page state + loop scope map live on the prototype, only the
   * loop variables and `$component` are own properties.
   */
  private buildEvaluationContext(
    scopes: Record<string, any>,
    instanceKey: string,
  ): Record<string, any> {
    const context = Object.create(this.getEvaluationBase());
    for (const key in scopes) {
      context[key] = scopes[key];
    }
    context.$component = this.viewStateStore.getComponentState(instanceKey);
    return context;
  }

  private getEvaluationBase(): Record<string, any> {
    const version = this.viewStateStore.getMutationVersion();
    if (!this.evaluationBase || this.evaluationBase.version !== version) {
      this.evaluationBase = {
        version,
        context: this.viewStateStore.getFullContext({}, undefined),
      };
    }
    return this.evaluationBase.context;
  }

  private extractDependencies(expression: string): string[] {
    const dependencies = new Set<string>();
    const directMatches =
      expression.match(/\$self\.[A-Za-z_][\w.]*(?:\.[A-Za-z_][\w]*)*|self\.[A-Za-z_][\w.]*(?:\.[A-Za-z_][\w]*)*|\$[A-Za-z_][\w.]*/g) ?? [];
    for (const match of directMatches) {
      dependencies.add(this.normalizeDependencyPath(match));
    }
    const inlineMatch = expression.match(/^\{\{\s*([A-Za-z_][\w.]*)\s*\}\}$/);
    if (inlineMatch) {
      dependencies.add(this.normalizeDependencyPath(inlineMatch[1]));
    }
    const plainMatch = expression.trim().match(/^[A-Za-z_][\w]*(?:\.[A-Za-z_][\w]*)*$/);
    if (plainMatch && !expression.includes(":")) {
      dependencies.add(this.normalizeDependencyPath(plainMatch[0]));
    }
    return Array.from(dependencies);
  }

  private extractDependenciesFromValue(value: any): string[] {
    if (typeof value === "string") {
      return this.extractDependencies(value);
    }
    if (Array.isArray(value)) {
      return Array.from(new Set(value.flatMap((item) => this.extractDependenciesFromValue(item))));
    }
    if (value && typeof value === "object") {
      return Array.from(
        new Set(
          Object.values(value).flatMap((item) => this.extractDependenciesFromValue(item))
        )
      );
    }
    return [];
  }

  private normalizeDependencyPath(path: string): string {
    return path.replace(/^\$self\./, "").replace(/^self\./, "").replace(/^\$/, "");
  }

  /** Normalize the two supported event spellings (`"handler"` / `{handler, bubble}`). */
  private normalizeEventEntry(raw: any): { handler: string; bubble: boolean } {
    if (raw && typeof raw === "object" && !Array.isArray(raw)) {
      const handler = (raw as any).handler ?? (raw as any).action ?? "";
      return { handler: String(handler ?? "").trim(), bubble: (raw as any).bubble === true };
    }
    return { handler: String(raw ?? "").trim(), bubble: false };
  }

  /** Runtime V2: nearest-bound-element event dispatch (opt-out via config). */
  public setEventDispatch(mode: "nearest" | "bubble"): void {
    const adapter = this.adapter as any;
    if (adapter && typeof adapter.setEventDispatch === "function") {
      adapter.setEventDispatch(mode);
    }
  }

  private parseControlExpression(
    expression: string
  ): ParsedControl | null {
    const trimmed = expression.trim();
    if (!trimmed.startsWith("{") || !trimmed.endsWith("}")) {
      return null;
    }
    if (trimmed.startsWith("{when:")) {
      return {
        type: "Condition",
        condition: trimmed.slice(6, -1).trim(),
      };
    }
    if (!trimmed.startsWith("{each:")) {
      return null;
    }
    const inner = trimmed.slice(6, -1).trim();
    const segments = inner.split(/\s+as\s+/i);
    const listExpression = segments[0]?.trim() ?? "";
    const itemSegment = segments[1] ?? "item";
    const [itemName, keyExpression] = itemSegment.split(/\s+by\s+/i).map((part) => part.trim());
    return {
      type: "Loop",
      listExpression,
      itemName: itemName || "item",
      keyExpression: keyExpression || undefined,
    };
  }

  private resolveComponentInstanceKey(node: NormalizedNode, context: RenderContext): string {
    return `${context.templatePath}:${node.id}`;
  }

  private resolveLoopInstanceKey(
    node: NormalizedNode,
    item: any,
    index: number,
    context: RenderContext
  ): string {
    const explicitKey = node.keyExpression
      ? this.evaluateExpression(node.keyExpression, {
          ...context.scopes,
          [node.itemName ?? "item"]: item,
          index,
        }, `${node.id}:${index}`)
      : undefined;
    const stableKey = explicitKey ?? item?.id ?? item?.key ?? index;
    return `${context.templatePath}:${node.id}:${String(stableKey)}`;
  }

  /**
   * Instance key for a placeholder loop row.
   *
   * Placeholder rows used to be keyed `${node.id}:skeleton:${index}`, which can
   * never equal a live row's key (`${templatePath}:${node.id}:${stableKey}`).
   * The adapter therefore destroyed every placeholder subtree and rebuilt the
   * real one, turning the first data arrival into a full second render of the
   * list. Reusing the live key rule (with the row index as the fallback stable
   * key, exactly as a live row without an id would resolve) lets keyed
   * reconcile upgrade the placeholder element in place.
   */
  private resolveSkeletonRowInstanceKey(
    node: NormalizedNode,
    index: number,
    context: RenderContext,
  ): string {
    return `${context.templatePath}:${node.id}:${String(index)}`;
  }

  private extractEventPayload(domEvent?: Event): Record<string, any> {
    const target = domEvent?.target as HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement | null;
    if (!target) {
      return {};
    }
    const fileList =
      "files" in target && target.files
        ? Array.from(target.files).map((file) => ({
            file_name: file.name,
            file_size: file.size,
            file_type: file.type,
          }))
        : undefined;
    return {
      value: "value" in target ? target.value : undefined,
      checked: "checked" in target ? target.checked : undefined,
      input_context:
        fileList !== undefined
          ? fileList
          : "checked" in target && target.type === "checkbox"
            ? undefined
            : "checked" in target && target.type === "radio"
              ? target.value
              : "value" in target
                ? target.value
                : undefined,
    };
  }

  private isInputEvent(eventName: string): boolean {
    const normalized = eventName.toLowerCase();
    return normalized.includes("input") || normalized.includes("change");
  }

  private isInputComponent(componentName?: string): boolean {
    if (!componentName) return false;
    if (["input", "text_input", "textarea", "select", "radio", "checkbox", "time_select", "upload"].includes(componentName)) {
      return true;
    }
    return componentInputContextDefault(componentName) !== undefined;
  }

  /** 原生选择类组件:select/radio/checkbox 的 input_context 由内建 handler 以原始值写入组件状态。 */
  private isNativeSelectionInput(componentName?: string): boolean {
    return Boolean(componentName && ["select", "radio", "checkbox"].includes(componentName));
  }

  private resolveInputContext(
    node: NormalizedNode,
    props: Record<string, any>,
    componentState: Record<string, any>
  ): any {
    if (componentState.input_context !== undefined) {
      return componentState.input_context;
    }
    switch (node.componentName) {
      case "input":
      case "text_input":
      case "textarea":
        return props.value ?? "";
      case "select":
        return props.value ?? "";
      case "radio":
        return props["默认选中项"] ?? "";
      case "checkbox":
        return Array.isArray(props["默认选中项"]) ? props["默认选中项"] : [];
      case "time_select":
        return props["默认时间"] ?? props.value ?? "";
      case "upload":
        return [];
      case "table":
        return [];
      case "tab_view": {
        if (props.input_context !== undefined) return props.input_context;
        if (props.active !== undefined) return props.active;
        const tabs = Array.isArray(props.tabs) ? props.tabs : [];
        const first = tabs[0];
        if (first && typeof first === "object") return String((first as any).key ?? (first as any).id ?? "");
        return first === undefined || first === null ? "" : String(first);
      }
      case "pagination":
        return props.input_context ?? props.page ?? 1;
      default:
        return undefined;
    }
  }

  private attachBuiltinInputHandlers(
    node: NormalizedNode,
    props: Record<string, any>,
    instanceKey: string,
    inputContext: any
  ): void {
    if (!this.isInputComponent(node.componentName)) {
      return;
    }
    const requestId = `input-${instanceKey}`;
    const writeContext = (nextInputContext: any) => {
      this.viewStateStore.writeComponentState(
        instanceKey,
        { input_context: nextInputContext },
        "用户输入",
        requestId
      );
    };
    if (node.componentName === "input" || node.componentName === "text_input" || node.componentName === "textarea" || node.componentName === "time_select" || node.componentName === "select") {
      const eventName = node.componentName === "input" || node.componentName === "text_input" || node.componentName === "textarea" ? "oninput" : "onchange";
      const previous = props[eventName];
      // select:DOM 的 value 是字符串,需反查回 options 里的原始值(数字/字符串等),保留提交类型。
      const valueMap =
        node.componentName === "select"
          ? buildValueMap(normalizeOptionList(props.options))
          : new Map<string, any>();
      props[eventName] = async (domEvent?: Event) => {
        const payload = this.extractEventPayload(domEvent);
        const domString = payload.input_context ?? "";
        const resolved = valueMap.has(domString) ? valueMap.get(domString) : domString;
        writeContext(resolved);
        if (previous) {
          await previous(domEvent);
        }
      };
      return;
    }
    if (node.componentName === "radio") {
      props.__onInputContextChange = (value: any) => {
        writeContext(value);
      };
      props.input_context = inputContext ?? "";
      return;
    }
    if (node.componentName === "checkbox") {
      props.__onInputContextChange = (value: any, checked: boolean) => {
        const current = Array.isArray(this.viewStateStore.getComponentState(instanceKey).input_context)
          ? [...this.viewStateStore.getComponentState(instanceKey).input_context]
          : Array.isArray(inputContext)
            ? [...inputContext]
            : [];
        const next = checked
          ? Array.from(new Set([...current, value]))
          : current.filter((item) => !sameValue(item, value));
        writeContext(next);
      };
      props.input_context = Array.isArray(inputContext) ? inputContext : [];
      return;
    }
    if (node.componentName === "upload") {
      const declaredMax = Number(props["最大文件大小"]);
      const maxFileSize = Number.isFinite(declaredMax) && declaredMax > 0
        ? Math.floor(declaredMax)
        : DEFAULT_UPLOAD_MAX_BYTES;
      props.__uploadAvailable = Boolean(this.fileUploadAdapter && this.runtimeSnapshotId);
      props.__uploadFile = async (file: File): Promise<UploadedFileDescriptor> => {
        // iframe host 的 File 属于另一个 Window，不能使用 instanceof File 判断。
        if (!file || typeof file.name !== "string" || typeof file.size !== "number") {
          throw new Error("未选择有效文件");
        }
        if (file.size > maxFileSize) {
          throw new Error(`文件大小超过限制（最大 ${maxFileSize} 字节）`);
        }
        if (!this.fileUploadAdapter || !this.runtimeSnapshotId) {
          throw new Error("当前运行环境未配置文件上传服务");
        }
        const uploaded = await this.fileUploadAdapter.upload({
          file,
          componentId: String(props.id ?? node.id),
          runtimeSnapshotId: this.runtimeSnapshotId,
          maxFileSize,
        });
        writeContext([uploaded]);
        return uploaded;
      };
    }
  }

  private diffTrees(previous: VirtualTree, next: VirtualTree): RenderPatch[] {
    const patches: RenderPatch[] = [];
    this.diffNode(previous, next, "root", patches);
    return patches;
  }

  private diffNode(
    previous: VirtualTree,
    next: VirtualTree,
    targetKey: string,
    patches: RenderPatch[]
  ): void {
    if (previous === next) {
      return;
    }
    if (previous == null && next != null) {
      patches.push(this.createPatch("insert", this.getNodeKey(next, targetKey), { next }));
      return;
    }
    if (previous != null && next == null) {
      patches.push(this.createPatch("remove", this.getNodeKey(previous, targetKey), { previous }));
      return;
    }
    if (this.isPrimitive(previous) || this.isPrimitive(next)) {
      if (previous !== next) {
        patches.push(this.createPatch("update-text", targetKey, { previous, next }));
      }
      return;
    }
    if (!previous || !next) {
      return;
    }
    if (previous.tag !== next.tag || previous.instanceKey !== next.instanceKey) {
      patches.push(this.createPatch("replace", next.instanceKey ?? targetKey, { previous, next }));
      return;
    }
    if (!this.nodePropsEqual(previous, next)) {
      patches.push(this.createPatch("update-props", next.instanceKey ?? targetKey, {
        props: next.props,
        styles: next.styles,
        dangerouslySetInnerHTML: next.dangerouslySetInnerHTML,
        chartSpec: next.chartSpec,
      }));
    }
    this.diffChildren(previous.children, next.children, next.instanceKey ?? targetKey, patches);
  }

  private diffChildren(
    previousChildren: VirtualTree[],
    nextChildren: VirtualTree[],
    parentKey: string,
    patches: RenderPatch[]
  ): void {
    const safePreviousChildren = Array.isArray(previousChildren) ? previousChildren : [];
    const safeNextChildren = Array.isArray(nextChildren) ? nextChildren : [];
    const previousMap = new Map(
      safePreviousChildren.map((child, index) => [this.getNodeKey(child, `${parentKey}:${index}`), child])
    );
    const nextMap = new Map(
      safeNextChildren.map((child, index) => [this.getNodeKey(child, `${parentKey}:${index}`), child])
    );
    for (const [key, child] of previousMap.entries()) {
      if (!nextMap.has(key)) {
        patches.push(this.createPatch("remove", key, { previous: child }));
      }
    }
    for (const [key, child] of nextMap.entries()) {
      if (!previousMap.has(key)) {
        patches.push(this.createPatch("insert", key, { next: child }));
        continue;
      }
      this.diffNode(previousMap.get(key) ?? null, child, key, patches);
    }
  }

  private createPatch(
    operationType: RenderPatch["operationType"],
    targetComponentInstanceKey: string,
    payload: Record<string, any>
  ): RenderPatch {
    return {
      patchId: `patch-${Math.random().toString(16).slice(2, 10)}`,
      operationType,
      targetComponentInstanceKey,
      payload,
    };
  }

  private getNodeKey(node: VirtualTree, fallbackKey: string): string {
    if (node == null) {
      return fallbackKey;
    }
    if (this.isPrimitive(node)) {
      return fallbackKey;
    }
    return node.instanceKey ?? node.key ?? fallbackKey;
  }

  /**
   * Structural comparison of everything that can produce an `update-props`
   * patch. The previous implementation JSON.stringify'd all props, styles and
   * the (potentially huge) markdown HTML of every node on every render.
   */
  private nodePropsEqual(previous: VirtualElement, next: VirtualElement): boolean {
    return (
      previous.dangerouslySetInnerHTML === next.dangerouslySetInnerHTML
      && this.valueEqual(previous.styles, next.styles)
      && this.valueEqual(previous.props, next.props, (key) => !key.startsWith("on"))
      && this.valueEqual(previous.chartSpec, next.chartSpec)
    );
  }

  private valueEqual(
    left: any,
    right: any,
    keyFilter?: (key: string) => boolean,
  ): boolean {
    if (left === right) {
      return true;
    }
    if (typeof left !== typeof right) {
      return false;
    }
    if (typeof left === "number" && Number.isNaN(left) && Number.isNaN(right)) {
      return true;
    }
    if (!left || !right || typeof left !== "object") {
      // DOM handlers differ by reference on purpose: a changed handler must be
      // re-applied. Non-function primitives were already covered by `===`.
      return typeof left === "function" && typeof right === "function"
        ? true
        : false;
    }
    const leftIsArray = Array.isArray(left);
    if (leftIsArray !== Array.isArray(right)) {
      return false;
    }
    if (leftIsArray) {
      if (left.length !== right.length) {
        return false;
      }
      for (let index = 0; index < left.length; index += 1) {
        if (!this.valueEqual(left[index], right[index], keyFilter)) {
          return false;
        }
      }
      return true;
    }
    const leftKeys = Object.keys(left).filter((key) => !keyFilter || keyFilter(key));
    const rightKeys = Object.keys(right).filter((key) => !keyFilter || keyFilter(key));
    if (leftKeys.length !== rightKeys.length) {
      return false;
    }
    for (const key of leftKeys) {
      if (!Object.prototype.hasOwnProperty.call(right, key)) {
        return false;
      }
      if (!this.valueEqual(left[key], right[key], keyFilter)) {
        return false;
      }
    }
    return true;
  }

  private isPrimitive(value: VirtualTree): value is string | number {
    return typeof value === "string" || typeof value === "number";
  }
}
