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

const DEFAULT_UPLOAD_MAX_BYTES = 10 * 1024 * 1024;

type VirtualTree = string | number | null | VirtualElement;

interface VirtualElement {
  tag: string;
  key: string;
  instanceKey: string;
  componentName?: string;
  renderRole?: string;
  props: Record<string, any>;
  styles: Record<string, any>;
  children: VirtualTree[];
  dangerouslySetInnerHTML?: string;
  chartSpec?: Record<string, any>;
}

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
}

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
    return `${irId}:${this.viewStateStore.getMutationVersion()}`;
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
      const normalized = this.normalizeFor(irTree);
      const bindingGraph = this.getCachedBindingGraph(irTree);
      const virtualTree = normalized
        ? mclPerf.measure("render.buildVirtualTree", () => this.buildVirtualTree(
            normalized,
            { templatePath: normalized.id, scopes: {} },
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
      renderRole: node.renderRole ?? node.render_role,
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
    if (node.type === "Text") {
      return this.resolveText(node.textContent, context.scopes, context.templatePath);
    }
    if (node.type === "Condition") {
      return this.buildConditionTree(node, context);
    }
    if (node.type === "Loop") {
      return this.buildLoopTree(node, context);
    }
    return this.buildElementTree(node, context);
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
    const children = list.map((item, index) => {
      // The template path is part of every descendant instance key. Using the
      // array index here made the key of an unchanged row change whenever an
      // item was inserted/removed above it, which forced a DOM replace for the
      // whole list. The resolved loop instance key is stable per item identity.
      const instanceKey = this.resolveLoopInstanceKey(node, item, index, context);
      return this.wrapChildren(
        node,
        {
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

  private buildElementTree(node: NormalizedNode, context: RenderContext): VirtualElement {
    const instanceKey = this.resolveComponentInstanceKey(node, context);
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

  private resolveProps(
    node: NormalizedNode,
    context: RenderContext,
    instanceKey: string
  ): Record<string, any> {
    const componentState = this.viewStateStore.getComponentState(instanceKey);
    const props = Object.fromEntries(
      Object.entries(node.attributes)
        .filter(([key]) => key !== "expression")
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
    for (const [eventName, actionName] of Object.entries(node.events)) {
      const existingHandler = props[eventName];
      props[eventName] = async (domEvent?: Event) => {
        if (existingHandler) {
          await existingHandler(domEvent);
        }
        const eventPayload = this.extractEventPayload(domEvent);
        const optimisticSelectedMonitorId = String(
          props["data-mcl-optimistic-selected-monitor-id"] ?? ""
        ).trim();
        // select/radio/checkbox:内建 handler 已在事件目标阶段把原始值(标量/list)写入组件状态,
        // extractEventPayload 读到的只是 DOM 字符串(checkbox 甚至返回 undefined),若再次写入会覆盖原始值。
        // 故对原生选择类组件优先保留组件状态里已写入的 input_context。
        const componentState = this.viewStateStore.getComponentState(instanceKey);
        const resolvedInputContext =
          (this.isNativeSelectionInput(node.componentName) || node.componentName === "upload") &&
          componentState.input_context !== undefined
            ? componentState.input_context
            : eventPayload.input_context;
        if (this.isInputEvent(eventName) && resolvedInputContext !== undefined) {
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
    }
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
    for (const [eventName, actionName] of Object.entries(node.events)) {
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
    return Boolean(
      componentName &&
        ["input", "text_input", "textarea", "select", "radio", "checkbox", "time_select", "upload"].includes(componentName)
    );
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
      patches.push(this.createPatch("replace", next.instanceKey, { previous, next }));
      return;
    }
    if (!this.nodePropsEqual(previous, next)) {
      patches.push(this.createPatch("update-props", next.instanceKey, {
        props: next.props,
        styles: next.styles,
        dangerouslySetInnerHTML: next.dangerouslySetInnerHTML,
        chartSpec: next.chartSpec,
      }));
    }
    this.diffChildren(previous.children, next.children, next.instanceKey, patches);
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
