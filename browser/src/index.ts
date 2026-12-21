import { 
  BindingDependencyNode,
  BrowserRuntimeSnapshot,
  BrowserRenderSDKConfig, 
  BrowserRenderHandle, 
  DataPhase,
  NavigationTarget,
  PollManifest,
  RenderPatch,
  RuntimeComponentHandle,
  RuntimeActionRequest,
  RuntimeTraceRecord,
  StableViewCapture,
  StableViewWaitOptions,
  StableViewSnapshot,
  StateChangeAction,
  UIState 
} from "./types";
import { ViewStateStore } from "./runtime/ViewStateStore";
import { mclPerf } from "./runtime/perf";
import { serializeStableViewToMcl } from "./runtime/ViewExportSerializer";
import { ExpressionEngine } from "./runtime/ExpressionEngine";
import { EventBridge } from "./runtime/EventBridge";
import { PollManager } from "./runtime/PollManager";
import { RenderKernel } from "./render/RenderKernel";
import { createRendererAdapter } from "./render/adapter/factory";
import { RENDERER_CAPABILITY_MATRIX } from "./render/adapter/capabilityMatrix.generated";
import { StyleRuntime } from "./render/StyleRuntime";
import { IframeRenderHost } from "./render/IframeRenderHost";
import { FallbackRenderManager } from "./render/FallbackRenderManager";
import { BrowserContractLoader } from "./facade/BrowserContractLoader";
import { resolveInternalHref } from "./runtime/internalLink";
import { MCLCompileFacade } from "./facade/MCLCompileFacade";

export * from "./types";
export * from "./render/componentContract.generated";
export * from "./render/adapter/types";
export * from "./render/adapter/style";
export * from "./render/adapter/layout";
export * from "./render/adapter/paint";
export * from "./render/adapter/hitTest";
export * from "./render/adapter/surfaces";
export * from "./render/adapter/nativeSurface";
export * from "./render/adapter/capabilityMatrix.generated";
export { CanvasRendererAdapter } from "./render/adapter/canvasAdapter";
export { NativeRendererAdapter } from "./render/adapter/nativeAdapter";
export { createRendererAdapter } from "./render/adapter/factory";
export { serializeStableViewToMcl } from "./runtime/ViewExportSerializer";
export * from "./devtools/DebugPanel";
export * from "./devtools/DiffViewer";

export class BrowserRenderSDK implements BrowserRenderHandle {
  private config: BrowserRenderSDKConfig;
  private viewStateStore: ViewStateStore;
  private expressionEngine: ExpressionEngine;
  private eventBridge: EventBridge;
  private renderKernel: RenderKernel;
  private fallbackManager: FallbackRenderManager;
  private contractLoader: BrowserContractLoader;
  private compileFacade: MCLCompileFacade;
  private styleRuntime: StyleRuntime;
  private pollManager: PollManager;
  private visibilityListener?: () => void;
  private currentPageNamespace = "";
  private currentStyleText = "";
  private routePath = "/";
  private routeQuery: Record<string, string> = {};
  private linkClickListener: ((event: Event) => void) | null = null;

  private currentIrTree: any = null;
  private currentVirtualTree: any = null;
  private container: HTMLElement | null = null;
  private iframeRenderHost: IframeRenderHost | null = null;
  private renderHostSnapshot: any = null;
  private diagnosticsList: Array<Record<string, any>> = [];
  private bindingGraph: BindingDependencyNode[] = [];
  private traceList: RuntimeTraceRecord[] = [];
  private latestRenderPatchList: RenderPatch[] = [];
  private componentContextMap: Record<string, RuntimeComponentHandle> = {};
  private currentViewExport: StableViewSnapshot | undefined;
  // The Agent-facing view export (component context map + sanitized view tree)
  // is a pure function of the rendered virtual tree. Building it walks the
  // whole tree and sanitizes every props bag, which made it 41% of a large
  // update even though most renders never read it. Renders now only mark it
  // dirty; readers build it on demand and the result is cached per revision.
  private viewExportDirty = true;
  private viewExportRevision = -1;
  private viewExportMutationVersion = -1;
  private viewExportTree: any = null;
  private prunedInstanceKeys: string | null = null;
  private instanceComponentMap: Record<string, { componentName: string; renderRole?: string; componentId?: string }> = {};
  private componentLockMap = new Map<string, string>();
  // Runtime responses contain a complete page-state snapshot. If two actions
  // are in flight, applying an older response can resurrect loading state or
  // data for a previously selected target.
  private actionSequence = 0;
  // A page switch (top-level surface hide/show, or a local view-key change)
  // bumps an epoch so responses started for the old view can never write UI
  // state after the switch.
  private surfaceEpoch = 0;
  private viewEpoch = 0;
  private surfaceActive = true;
  private documentHidden = false;
  private viewIdentityKeys: string[];
  private serverDataKeys = new Set<string>();
  private lastAppliedDataVersion: number | null;
  private enableStatePatches: boolean;
  // Render pacing. A streaming method can emit dozens of state events per
  // second; each one marks the view dirty, but the (expensive, synchronous)
  // render pipeline runs at most once per animation frame. The first event of
  // a frame still renders synchronously so DOM readers never observe stale
  // output (see test/interimState.test.ts).
  private renderRevision = 0;
  private renderPending = false;
  private renderFrameHandle: number | null = null;
  private renderStartedInFrame = false;
  // Data phase is orthogonal to UIState: "loading" means the page's first data
  // load (`init`) is still pending, so unresolved bindings render placeholders.
  private dataPhase: DataPhase = "ready";
  private skeletonTimeoutHandle: ReturnType<typeof setTimeout> | null = null;
  private firstRenderNotified = false;
  private dataPhaseAttributesApplied = false;

  constructor(config: BrowserRenderSDKConfig) {
    this.config = config;
    this.routePath = config.initialRoutePath || "/";
    this.routeQuery = { ...(config.initialRouteQuery ?? {}) };
    this.viewIdentityKeys = [...(config.viewIdentityKeys ?? ["view_mode"])];
    this.lastAppliedDataVersion = typeof config.initialDataVersion === "number"
      ? config.initialDataVersion
      : null;
    this.enableStatePatches = config.enableStatePatches !== false;
    
    this.contractLoader = new BrowserContractLoader();
    this.contractLoader.loadContract(config.contractVersion, config.compatibilityProfileName);
    
    if (config.customComponentMap) {
      for (const [k, v] of Object.entries(config.customComponentMap)) {
        this.contractLoader.registerComponent(k, v);
      }
    }

    this.viewStateStore = new ViewStateStore({}, config.contractVersion);
    this.expressionEngine = new ExpressionEngine(config.enableLocalExpressionEvaluation);
    this.eventBridge = new EventBridge(
      this.viewStateStore, 
      config.spaceId ?? "default-space",
      config.contractVersion,
      () => this.viewStateStore.getSnapshotId(),
      config.serviceBridgeAdapter,
      config.clientActionAdapter,
      () => this.routePath
    );
    
    const adapter = createRendererAdapter(config);

    this.renderKernel = new RenderKernel(
      adapter,
      this.viewStateStore,
      this.expressionEngine,
      (action) => this.triggerAction(action),
      this.contractLoader.getComponentRegistry(),
      config.fileUploadAdapter,
      config.runtimeSnapshotId,
    );

    this.fallbackManager = new FallbackRenderManager();
    this.compileFacade = new MCLCompileFacade();
    this.styleRuntime = new StyleRuntime();
    this.pollManager = new PollManager(
      async (manifest) => {
        const result = await this.triggerAction({
          componentId: `poll:${manifest.poll_name}`,
          eventName: manifest.target_method,
          originatedFromUserGesture: false,
        });
        if (result._error) {
          throw new Error(result._error.message || "Poll execution failed");
        }
      },
      (manifest) => {
        if (!manifest.stop_expression) {
          return false;
        }
        const evaluated = this.expressionEngine.evaluate(
          manifest.stop_expression,
          this.viewStateStore.getState()
        );
        return Boolean(evaluated.resultValue);
      }
    );

    this.renderKernel.setEventDispatch(
      config.eventDispatch
        ?? (isRuntimeV2Contract(config.contractVersion) ? "nearest" : "bubble")
    );
    this.styleRuntime.injectDefaultStyles();
    this.documentHidden = typeof document !== "undefined" ? Boolean(document.hidden) : false;
    if (typeof document !== "undefined" && document.addEventListener) {
      this.visibilityListener = () => {
        this.documentHidden = Boolean(document.hidden);
        this.pollManager.handleVisibilityChange(this.documentHidden || !this.surfaceActive);
      };
      document.addEventListener("visibilitychange", this.visibilityListener);
    }
  }

  public async loadSource(input: {
    mclSourceText: string;
    initialStateData?: Record<string, any>;
    pageNamespace?: string;
    styleText?: string;
    pollManifests?: PollManifest[];
    serverDataKeys?: string[];
    initialDataVersion?: number;
  }): Promise<Record<string, any>> {
    // A source reload invalidates responses from the previous runtime tree.
    this.actionSequence += 1;
    this.surfaceEpoch += 1;
    this.viewEpoch += 1;
    this.clearSkeletonTimeout();
    this.dataPhase = "ready";
    this.renderKernel.setSkeletonMode(false);
    this.firstRenderNotified = false;
    this.applyDataPhaseAttributes();
    this.serverDataKeys = new Set(input.serverDataKeys ?? []);
    if (typeof input.initialDataVersion === "number") {
      this.lastAppliedDataVersion = input.initialDataVersion;
    }
    this.fallbackManager.transitionTo("Loading");
    this.diagnosticsList = [];
    this.traceList = [];
    this.latestRenderPatchList = [];
    this.currentVirtualTree = null;
    this.componentContextMap = {};
    this.currentViewExport = undefined;
    this.viewExportDirty = true;
    this.viewExportRevision = -1;
    this.viewExportMutationVersion = -1;
    this.viewExportTree = null;
    this.prunedInstanceKeys = null;
    this.instanceComponentMap = {};
    this.componentLockMap.clear();
    this.viewStateStore.initialize(this.config.contractVersion, input.initialStateData ?? {});
    this.currentPageNamespace = input.pageNamespace ?? "";
    this.currentStyleText = input.styleText ?? "";

    const { irTree, diagnostics } = await this.compileFacade.compile(input.mclSourceText);
    this.diagnosticsList = diagnostics;
    if (!irTree) {
      this.fallbackManager.transitionTo("Error");
      return { _status: "Error", diagnostics };
    }

    this.currentIrTree = irTree;
    this.bindingGraph = this.renderKernel.getBindingGraph(this.currentIrTree);
    this.fallbackManager.transitionTo("Ideal");
    if (this.config.autoSkeleton) {
      this.beginDataPhase();
    }
    this.captureSuccessfulSnapshot();
    this.registerPolls(input.pollManifests ?? []);
    
    if (this.container) {
      this.renderKernel.setPageStyles(this.currentPageNamespace, this.currentStyleText);
      this.styleRuntime.applyCompiledStyles(
        this.container,
        this.currentPageNamespace,
        this.currentStyleText,
      );
      this.applyDataPhaseAttributes();
      this.renderNow();
      // If the placeholder pass produced nothing, the live tree is already on
      // screen; skip the second render that ending the phase would trigger.
      this.settleDataPhaseIfRenderedLive();
      this.notifyFirstRender();
    }

    return { _status: "Ideal", diagnostics };
  }

  public async mountToContainer(container: HTMLElement): Promise<void> {
    this.destroyRenderHost();
    this.container = this.resolveMountContainer(container);
    this.attachLinkInterceptor(this.container);
    this.applyDataPhaseAttributes();
    this.renderKernel.setPageStyles(this.currentPageNamespace, this.currentStyleText);
    this.styleRuntime.applyCompiledStyles(
      this.container,
      this.currentPageNamespace,
      this.currentStyleText,
    );
    
    const state = this.fallbackManager.getCurrentState();
    
    if (state === "Loading") {
      this.container.innerHTML = "<div>Loading...</div>";
      return;
    }

    if (state === "Error") {
      const errorUI = this.fallbackManager.renderErrorState({ message: "Failed to render." });
      this.renderKernel.mount(this.container, errorUI);
      this.notifyFirstRender();
      return;
    }

    if (!this.currentIrTree) {
      this.fallbackManager.transitionTo("Empty");
      const emptyUI = this.fallbackManager.renderEmptyState();
      this.renderKernel.mount(this.container, emptyUI);
      this.notifyFirstRender();
      return;
    }

    const result = this.renderKernel.mount(this.container, this.currentIrTree);
    this.bindingGraph = result.bindingGraph;
    this.latestRenderPatchList = result.renderPatchList;
    this.refreshDerivedRuntimeView((result as any).virtualTree);
    this.captureSuccessfulSnapshot();
    // Same shortcut as loadSource: a placeholder pass that emitted nothing has
    // already painted the live tree, so the phase can end without re-rendering.
    this.settleDataPhaseIfRenderedLive();
    this.notifyFirstRender();
  }

  /** Start or end the first-load data phase that drives automatic skeletons. */
  public setDataPhase(phase: DataPhase): void {
    const next: DataPhase = phase === "loading" ? "loading" : "ready";
    if (this.dataPhase === next) {
      this.renderKernel.setSkeletonMode(next === "loading");
      this.applyDataPhaseAttributes();
      return;
    }
    this.dataPhase = next;
    this.renderKernel.setSkeletonMode(next === "loading");
    if (next === "ready") {
      this.clearSkeletonTimeout();
    }
    this.applyDataPhaseAttributes();
    this.requestRender();
    this.flushRenderNow();
  }

  public getDataPhase(): DataPhase {
    return this.dataPhase;
  }

  private beginDataPhase(): void {
    this.clearSkeletonTimeout();
    this.dataPhase = "loading";
    this.renderKernel.setSkeletonMode(true);
    this.applyDataPhaseAttributes();
    const configured = this.config.skeletonTimeoutMs;
    const timeoutMs = typeof configured === "number" ? configured : 15000;
    if (timeoutMs > 0) {
      this.skeletonTimeoutHandle = setTimeout(() => {
        this.skeletonTimeoutHandle = null;
        this.setDataPhase("ready");
      }, timeoutMs);
    }
  }

  private finishDataPhase(render: boolean): void {
    this.clearSkeletonTimeout();
    this.dataPhase = "ready";
    this.renderKernel.setSkeletonMode(false);
    this.applyDataPhaseAttributes();
    // Request unconditionally: a superseded/stale init may have ended the
    // phase before its normal render, and the placeholders still need removal.
    // Unchanged signatures short-circuit inside RenderKernel.
    if (render) {
      this.requestRender();
    }
  }

  /**
   * End the data phase without rendering when the placeholder pass produced no
   * placeholders at all.
   *
   * Turning skeleton mode off changes the render signature, so ending the phase
   * always forced a full second render — even for pages whose data arrived with
   * the source and whose first paint already was the live tree. When the
   * placeholder pass emitted zero nodes the live tree is already on screen, so
   * the second render can only reproduce it.
   */
  private settleDataPhaseIfRenderedLive(): void {
    if (this.dataPhase !== "loading") {
      return;
    }
    if (this.renderKernel.getLastSkeletonNodeCount() > 0) {
      return;
    }
    this.clearSkeletonTimeout();
    this.dataPhase = "ready";
    this.renderKernel.setSkeletonMode(false);
    this.applyDataPhaseAttributes();
  }

  private clearSkeletonTimeout(): void {
    if (this.skeletonTimeoutHandle !== null) {
      clearTimeout(this.skeletonTimeoutHandle);
      this.skeletonTimeoutHandle = null;
    }
  }

  private applyDataPhaseAttributes(): void {
    const container = this.container;
    if (!container) {
      return;
    }
    if (this.dataPhase === "loading") {
      container.setAttribute("data-mcl-data-phase", "loading");
      container.setAttribute("aria-busy", "true");
      if (!container.hasAttribute("inert")) {
        container.setAttribute("inert", "");
        this.dataPhaseAttributesApplied = true;
      }
      return;
    }
    if (this.dataPhaseAttributesApplied) {
      container.removeAttribute("inert");
      this.dataPhaseAttributesApplied = false;
    }
    container.removeAttribute("data-mcl-data-phase");
    container.removeAttribute("aria-busy");
  }

  /**
   * Host contract: the opaque loading overlay must disappear as soon as any
   * element has been mounted. Never wait for `init` or a status transition.
   */
  private notifyFirstRender(): void {
    if (this.firstRenderNotified) {
      return;
    }
    if (!this.container || this.container.childNodes.length === 0) {
      return;
    }
    this.firstRenderNotified = true;
    try {
      this.config.onFirstRender?.();
    } catch {
      // A host callback must never break rendering.
    }
  }

  public updateState(nextState: Record<string, any>): void {
    const requestId = this.nextRequestId();
    const actions = this.viewStateStore.updateState(nextState, "调试工具", requestId);
    this.maybeBumpViewEpoch(actions);
    const invalidatedBindingIdList = this.resolveInvalidatedBindings(actions);
    this.fallbackManager.transitionTo("Ideal");
    this.requestRender();
    // A full state hand-off (data refresh / host-driven update) is rare and the
    // caller usually measures right after; apply it before returning.
    this.flushRenderNow();
    this.recordTrace({
      requestId,
      eventActionSummary: { eventName: "updateState" },
      stateChangeActionList: actions,
      invalidatedBindingIdList,
      finalUiState: "Ideal",
    });
  }

  /**
   * Apply only server-owned data keys.  Host data refreshes must never touch
   * page state such as view_mode/detail_id/modal.
   */
  public applyServerData(nextState: Record<string, any>, dataVersion?: number): void {
    if (
      this.lastAppliedDataVersion !== null
      && typeof dataVersion === "number"
      && dataVersion < this.lastAppliedDataVersion
    ) {
      return;
    }
    const patch: Record<string, any> = {};
    for (const key of this.serverDataKeys) {
      if (Object.prototype.hasOwnProperty.call(nextState, key)) {
        patch[key] = nextState[key];
      }
    }
    if (typeof dataVersion === "number") {
      this.lastAppliedDataVersion = Math.max(this.lastAppliedDataVersion ?? dataVersion, dataVersion);
    }
    if (!Object.keys(patch).length) {
      return;
    }
    const requestId = this.nextRequestId();
    const actions = this.viewStateStore.applyStatePatch(
      patch,
      [],
      "服务回写",
      requestId,
      undefined,
      this.serverDataKeys,
    );
    if (!actions.length) {
      return;
    }
    this.resolveInvalidatedBindings(actions);
    this.fallbackManager.transitionTo("Ideal");
    this.requestRender();
    this.flushRenderNow();
  }

  public setServerDataKeys(keys: string[]): void {
    this.serverDataKeys = new Set(keys ?? []);
  }

  public setSurfaceActive(active: boolean): void {
    if (this.surfaceActive === active) {
      return;
    }
    this.surfaceActive = active;
    this.surfaceEpoch += 1;
    this.pollManager.handleVisibilityChange(this.documentHidden || !active);
    if (active) {
      this.requestRender();
    }
  }

  private maybeBumpViewEpoch(actions: StateChangeAction[]): void {
    if (!actions.length || !this.viewIdentityKeys.length) {
      return;
    }
    const viewKeys = new Set(this.viewIdentityKeys);
    for (const action of actions) {
      const rootKey = String(action.targetFieldPath || "").split(".")[0];
      if (viewKeys.has(rootKey)) {
        this.viewEpoch += 1;
        return;
      }
    }
  }

  private updateAppliedDataVersion(dataVersion?: number): void {
    if (typeof dataVersion !== "number") {
      return;
    }
    this.lastAppliedDataVersion = Math.max(this.lastAppliedDataVersion ?? dataVersion, dataVersion);
  }

  /**
   * A stale response may still carry newer space data, but must never change
   * page/UI state.  Only server-owned data keys are eligible.
   */
  private applyStaleDataPatch(
    result: {
      stateUpdate?: Record<string, any>;
      stateRemovedKeys?: string[];
      dataVersion?: number;
    },
    componentInstanceKey?: string,
  ): void {
    if (!this.enableStatePatches) {
      return;
    }
    if (!result.stateUpdate && !result.stateRemovedKeys?.length) {
      return;
    }
    if (typeof result.dataVersion !== "number") {
      return;
    }
    if (
      this.lastAppliedDataVersion !== null
      && result.dataVersion < this.lastAppliedDataVersion
    ) {
      return;
    }
    const actions = this.viewStateStore.applyStatePatch(
      result.stateUpdate ?? {},
      result.stateRemovedKeys ?? [],
      "服务回写",
      this.nextRequestId(),
      componentInstanceKey,
      this.serverDataKeys,
    );
    if (!actions.length) {
      return;
    }
    this.resolveInvalidatedBindings(actions);
    this.updateAppliedDataVersion(result.dataVersion);
    this.fallbackManager.transitionTo("Ideal");
    this.requestRender();
  }

  private rollbackOptimisticIfUnchanged(
    optimisticState: Record<string, any> | null,
    optimisticPreviousState: Record<string, any> | null,
    requestId: string,
    componentInstanceKey?: string,
    errorMessage?: string,
  ): void {
    if (!optimisticState || !optimisticPreviousState) {
      return;
    }
    const current = this.viewStateStore.getState();
    const rollback: Record<string, any> = {};
    for (const key of Object.keys(optimisticState)) {
      if (!this.viewStateStore.isSameValue(current[key], optimisticState[key])) {
        continue;
      }
      rollback[key] = optimisticPreviousState[key];
    }
    if (Object.prototype.hasOwnProperty.call(optimisticState, "detail_loading")) {
      if (this.viewStateStore.isSameValue(current.detail_loading, optimisticState.detail_loading)) {
        rollback.detail_loading = false;
      }
    }
    if (Object.prototype.hasOwnProperty.call(optimisticState, "detail_error")) {
      if (this.viewStateStore.isSameValue(current.detail_error, optimisticState.detail_error)) {
        rollback.detail_error = errorMessage || "Unable to refresh the selected target details.";
      }
    }
    if (!Object.keys(rollback).length) {
      return;
    }
    const actions = this.viewStateStore.updateState(
      rollback,
      "服务回写",
      requestId,
      componentInstanceKey,
      "medium",
    );
    this.maybeBumpViewEpoch(actions);
  }

  /** Update the route the renderer reports through ``self.route``. */
  public setRoute(path: string, query?: Record<string, string>): void {
    this.routePath = path || "/";
    this.routeQuery = { ...(query ?? {}) };
  }

  public getRoute(): { path: string; query: Record<string, string> } {
    return { path: this.routePath, query: { ...this.routeQuery } };
  }

  /**
   * Ask the host to navigate. Used by internal ``link_button`` hrefs and by
   * host-side client actions, so both paths share one adapter.
   */
  public navigate(path: string, params?: Record<string, string>, replace = false): void {
    const adapter = this.config.navigationAdapter;
    if (!adapter) {
      return;
    }
    adapter.navigate({ path, query: params ? { ...params } : { ...this.routeQuery }, replace });
  }

  private dispatchNavigation(actions: NavigationTarget[]): void {
    const adapter = this.config.navigationAdapter;
    if (!adapter) {
      return;
    }
    for (const action of actions) {
      if (action.back) {
        adapter.navigate({ path: this.routePath, back: true });
        continue;
      }
      if (!action.path) {
        continue;
      }
      adapter.navigate({
        path: action.path,
        query: action.query ? { ...action.query } : {},
        replace: action.replace === true,
      });
    }
  }

  public goBack(): void {
    const adapter = this.config.navigationAdapter;
    if (!adapter) {
      return;
    }
    adapter.navigate({ path: this.routePath, back: true });
  }

  public setRuntimeSnapshotId(runtimeSnapshotId: string): void {
    // A server recompile may change the snapshot id without changing the MCL
    // source (for example, when the workspace etag changes). Keep the mounted
    // runtime and only update the invocation/stream identity.
    this.config.runtimeSnapshotId = runtimeSnapshotId;
    this.renderKernel.setRuntimeSnapshotId(runtimeSnapshotId);
  }

  public syncViewport(viewport: any): void {
    if (this.iframeRenderHost) {
      this.iframeRenderHost.syncViewport(viewport);
      this.renderHostSnapshot = this.iframeRenderHost.getSnapshot();
      return;
    }
    if (!this.container) {
      return;
    }
    this.container.style.width = "100%";
    this.container.style.minWidth = "100%";
    this.container.style.minHeight = `${Math.max(viewport.viewportHeight || 0, 1)}px`;
    this.container.style.overflowX = viewport.allowInternalScroll ? "auto" : "hidden";
    this.container.style.overflowY = viewport.allowInternalScroll ? "auto" : "hidden";
  }

  public async triggerAction(action: RuntimeActionRequest): Promise<Record<string, any>> {
    const requestId = this.nextRequestId();
    // The page-level `init` action is the first-load boundary: when it settles,
    // unresolved bindings must stop rendering placeholders.
    const settlesDataPhase = action.componentId === "__page_init__";
    const shouldLock = this.shouldLockComponentAction(action.componentId);
    if (shouldLock && this.componentLockMap.has(action.componentId)) {
      return {
        _error: {
          code: "MCL-BUTTON-LOCKED",
          message: "当前按钮正在执行中，请等待上一次操作完成后再点击。",
        },
        requestId,
        _blockedByMutex: true,
      };
    }
    const actionSequence = ++this.actionSequence;
    const responseSurfaceEpoch = this.surfaceEpoch;
    const responseViewEpoch = this.viewEpoch;
    if (shouldLock) {
      this.beginComponentExecution(action.componentId, requestId);
    }
    const optimisticState = this.extractOptimisticState(action.parameters);
    const optimisticPreviousState = optimisticState
      ? this.captureStateShape(optimisticState)
      : null;
    const serviceParameters = this.stripActionMeta(action.parameters);
    const componentContextMap = this.buildComponentContextMap();
    const interimPrevious = new Map<string, { existed: boolean; value: any }>();
    let streamRequestId: string | null = null;
    let lastStreamSequence = 0;
    const onInterimState = (event: import("./types").InterimStateEvent) => {
      if (actionSequence !== this.actionSequence ||
          responseSurfaceEpoch !== this.surfaceEpoch ||
          responseViewEpoch !== this.viewEpoch ||
          (this.config.runtimeSnapshotId && event.snapshotId !== this.config.runtimeSnapshotId) ||
          (streamRequestId !== null && event.requestId !== streamRequestId) ||
          event.eventSequence <= lastStreamSequence) return;
      streamRequestId = event.requestId;
      lastStreamSequence = event.eventSequence;
      if (!interimPrevious.has(event.rootKey)) {
        const current = this.viewStateStore.getState();
        interimPrevious.set(event.rootKey, {
          existed: Object.prototype.hasOwnProperty.call(current, event.rootKey),
          value: current[event.rootKey] === undefined ? undefined : JSON.parse(JSON.stringify(current[event.rootKey])),
        });
      }
      // Interim values were just parsed from the server event: nobody else
      // holds a reference, so the store can own them without cloning.
      this.viewStateStore.replaceRootState(
        event.rootKey, event.value, event.deleted, "脚本方法", requestId, action.componentId, true
      );
      this.requestRender();
    };
    try {
      if (optimisticState) {
        this.viewStateStore.updateState(
          optimisticState,
          "用户输入",
          requestId,
          action.componentId,
          "low"
        );
        this.requestRender(false);
      }
      const result = await this.eventBridge.triggerAction(
        action.componentId,
        action.eventName,
        serviceParameters,
        componentContextMap,
        requestId,
        action.originatedFromUserGesture === true,
        onInterimState
      );
      if (result.isSuccess) {
        // Runtime V2: a response that belongs to another route is stale even if
        // its sequence is current (for example after a host-driven navigation).
        // Drop its page state; never paint it onto the new page.
        if (result.route && normalizeRoutePath(result.route) !== normalizeRoutePath(this.routePath)) {
          this.pushDiagnostic({
            severity: "Warning",
            code: "STALE_ROUTE_RESPONSE",
            message: `Discarded a response for ${result.route} on ${this.routePath}`,
          });
          this.rollbackOptimisticIfUnchanged(
            optimisticState,
            optimisticPreviousState,
            result.requestId,
            action.componentId,
          );
          return { requestId: result.requestId, _staleRoute: result.route };
        }
        if (settlesDataPhase) {
          // End the phase before the state render so the final paint is live.
          this.finishDataPhase(false);
        }
        if (result.navigationActions?.length) {
          this.dispatchNavigation(result.navigationActions);
        }
        // Older responses must not overwrite the newest page state.  Data is
        // allowed to merge when its revision is not older, but UI state never
        // is.  They still settle normally so component mutexes can be released.
        const stale = actionSequence !== this.actionSequence
          || responseSurfaceEpoch !== this.surfaceEpoch
          || responseViewEpoch !== this.viewEpoch;
        if (stale) {
          this.applyStaleDataPatch(result, action.componentId);
          this.rollbackOptimisticIfUnchanged(
            optimisticState,
            optimisticPreviousState,
            result.requestId,
            action.componentId,
          );
          return result.stateUpdate ?? {};
        }
        const actions = result.stateUpdate
          ? (this.enableStatePatches
              ? this.viewStateStore.applyStatePatch(
                  result.stateUpdate,
                  result.stateRemovedKeys ?? [],
                  "服务回写",
                  result.requestId,
                  action.componentId,
                )
              : (result.streamed
                  ? this.viewStateStore.replacePageState(
                      result.stateUpdate,
                      "服务回写",
                      result.requestId,
                      action.componentId,
                    )
                  : this.viewStateStore.updateState(
                      result.stateUpdate,
                      "服务回写",
                      result.requestId,
                      action.componentId,
                      "medium",
                    )))
          : [];
        this.maybeBumpViewEpoch(actions);
        this.updateAppliedDataVersion(result.dataVersion);
        const invalidatedBindingIdList = this.resolveInvalidatedBindings(actions);
        this.fallbackManager.transitionTo("Ideal");
        this.requestRender();
        this.recordTrace({
          requestId: result.requestId,
          eventActionSummary: action,
          stateChangeActionList: actions,
          invalidatedBindingIdList,
          serviceCallSummary: { fallbackActionList: result.fallbackActionList },
          finalUiState: "Ideal",
        });
        return result.stateUpdate ?? {};
      }
      if (action.componentId === "__page_init__" &&
          result.structuredError?.code === "METHOD_NOT_FOUND") {
        return { _error: result.structuredError, requestId: result.requestId };
      }
      this.pushDiagnostic({
        severity: "Warning",
        code: result.structuredError?.code ?? "ACTION_FAILED",
        message: result.structuredError?.message ?? "Action failed",
      });
      this.recordTrace({
        requestId: result.requestId,
        eventActionSummary: action,
        stateChangeActionList: [],
        invalidatedBindingIdList: [],
        serviceCallSummary: { fallbackActionList: result.fallbackActionList },
        finalUiState: "Partial",
      });
      const staleFailure = actionSequence !== this.actionSequence
        || responseSurfaceEpoch !== this.surfaceEpoch
        || responseViewEpoch !== this.viewEpoch;
      if (staleFailure) {
        this.rollbackOptimisticIfUnchanged(
          optimisticState,
          optimisticPreviousState,
          result.requestId,
          action.componentId,
        );
        return {
          _error: result.structuredError,
          _fallbacks: result.fallbackActionList,
          requestId: result.requestId,
          _blockedByMutex: result.blockedByMutex,
        };
      }
      for (const [rootKey, previous] of interimPrevious) {
        this.viewStateStore.replaceRootState(
          rootKey, previous.value, !previous.existed, "服务回写", requestId, action.componentId
        );
      }
      if (interimPrevious.size && this.currentIrTree) {
        this.requestRender();
      }
      if (result.reconciledState && result.stateUpdate) {
        const reconciledActions = this.viewStateStore.applyStatePatch(
          result.stateUpdate,
          result.stateRemovedKeys ?? [],
          "服务回写",
          result.requestId,
          action.componentId,
        );
        this.maybeBumpViewEpoch(reconciledActions);
        this.updateAppliedDataVersion(result.dataVersion);
        this.requestRender();
      }
      if (optimisticState && optimisticPreviousState) {
        this.rollbackOptimisticIfUnchanged(
          optimisticState,
          optimisticPreviousState,
          result.requestId,
          action.componentId,
          result.structuredError?.message,
        );
        this.requestRender(false);
      }
      if (result.structuredError) {
        this.fallbackManager.transitionTo("Partial");
        if (this.container && this.currentIrTree) {
          const partialUI = this.fallbackManager.renderPartialState(
            result.structuredError.message || "Action failed", 
            this.currentIrTree
          );
          const partialResult = this.renderKernel.update(partialUI);
          this.latestRenderPatchList = partialResult.renderPatchList;
          this.refreshDerivedRuntimeView((partialResult as any).virtualTree);
        }
      }
      return {
        _error: result.structuredError,
        _fallbacks: result.fallbackActionList,
        requestId: result.requestId,
        _blockedByMutex: result.blockedByMutex,
      };
    } finally {
      if (shouldLock) {
        this.finishComponentExecution(action.componentId, requestId);
      }
      if (settlesDataPhase) {
        // Covers METHOD_NOT_FOUND, failures and thrown errors.
        this.finishDataPhase(true);
      }
      // The caller may inspect the DOM as soon as this promise settles.
      this.flushRenderNow();
    }
  }

  private extractOptimisticState(parameters?: Record<string, any>): Record<string, any> | null {
    const rawState = parameters?.__mclOptimisticState;
    if (!rawState || typeof rawState !== "object" || Array.isArray(rawState)) {
      return null;
    }
    return { ...rawState };
  }

  private captureStateShape(shape: Record<string, any>): Record<string, any> {
    const currentState = this.viewStateStore.getState();
    return Object.fromEntries(
      Object.keys(shape).map((key) => [
        key,
        this.captureStateValue(currentState[key], shape[key]),
      ])
    );
  }

  private captureStateValue(currentValue: any, shape: any): any {
    if (!shape || typeof shape !== "object" || Array.isArray(shape)) {
      return this.cloneValue(currentValue);
    }
    return Object.fromEntries(
      Object.keys(shape).map((key) => [
        key,
        this.captureStateValue(currentValue?.[key], shape[key]),
      ])
    );
  }

  private cloneValue<T>(value: T): T {
    if (value === undefined) return value;
    return JSON.parse(JSON.stringify(value));
  }

  private stripActionMeta(parameters?: Record<string, any>): Record<string, any> {
    if (!parameters) {
      return {};
    }
    const nextParameters = { ...parameters };
    delete nextParameters.__mclOptimisticState;
    return nextParameters;
  }

  public registerPolls(manifests: PollManifest[]): void {
    this.pollManager.register(manifests);
  }

  public startPoll(pollName: string): void {
    this.pollManager.start(pollName);
  }

  public pausePoll(pollName: string): void {
    this.pollManager.pause(pollName);
  }

  public async runPollOnce(pollName: string): Promise<void> {
    await this.pollManager.runOnce(pollName);
  }

  public getSnapshot(): BrowserRuntimeSnapshot {
    // A reader must never observe a view that is still waiting for its frame.
    this.flushRenderNow();
    const pageStore = this.viewStateStore.getSnapshot();
    return {
      uiState: this.fallbackManager.getCurrentState(),
      overall_status: this.fallbackManager.getCurrentState(),
      dataPhase: this.dataPhase,
      snapshotId: pageStore.snapshotId,
      snapshot_id: pageStore.snapshotId,
      contractVersion: this.config.contractVersion,
      pageStore,
      viewState: pageStore.pageState,
      bindingGraph: this.bindingGraph,
      traceList: this.traceList,
      latestRenderPatchList: this.latestRenderPatchList,
      diagnostics: this.diagnosticsList,
      irTree: this.currentIrTree,
      pollRuntimeMap: this.pollManager.getStateMap(),
      lastSuccessfulSnapshot: this.fallbackManager.getFallbackSnapshot(),
      componentContextMap: this.componentContextMap,
      viewExport: this.ensureViewExport(),
      renderHostSnapshot: this.getHostSnapshot(),
    };
  }

  public async waitForStableViewSnapshot(options: StableViewWaitOptions = {}): Promise<StableViewCapture> {
    const quietMs = Math.max(50, options.quietMs ?? 300);
    const timeoutMs = Math.max(quietMs, options.timeoutMs ?? 8000);
    const sampleMs = Math.max(16, options.sampleMs ?? 50);
    const startedAt = Date.now();
    let stableSince = startedAt;
    let previousSignature = "";
    let latest: StableViewSnapshot | undefined;

    while (Date.now() - startedAt <= timeoutMs) {
      // Apply a coalesced render before sampling so the export matches the DOM.
      this.flushRenderNow();
      // Do not rebuild the whole runtime snapshot (component context map + view
      // export) on every sample: this loop runs every 50ms while an Agent turn
      // waits for the view to settle, and it used to deep-clone the page state
      // and JSON.stringify the whole view tree each time.
      latest = this.ensureViewExport();
      const busy =
        this.componentLockMap.size > 0 ||
        this.pollManager.hasInFlightRequest() ||
        this.dataPhase === "loading";
      const hostReady = !this.iframeRenderHost || this.getHostSnapshot()?.state === "ready";
      const signature = latest
        ? `${this.viewStateStore.getMutationVersion()}:${this.renderRevision}`
        : "";
      if (!busy && hostReady && latest?.view_tree && signature === previousSignature) {
        if (Date.now() - stableSince >= quietMs) {
          return {
            snapshot: latest,
            renderedMcl: serializeStableViewToMcl(latest),
            stable: true,
            stabilizationLogs: [`view remained stable for ${quietMs}ms`],
          };
        }
      } else {
        stableSince = Date.now();
        previousSignature = signature;
      }
      await new Promise<void>((resolve) => setTimeout(resolve, sampleMs));
    }

    latest = this.ensureViewExport() ?? {
      status: "Error",
      snapshot_id: this.viewStateStore.getSnapshotId(),
      stripped_fields: ["class"],
      view_tree: null,
      component_context_map: {},
    };
    const partial: StableViewSnapshot = {
      ...latest,
      status: latest.status === "Error" ? "Error" : "Partial",
    };
    return {
      snapshot: partial,
      renderedMcl: serializeStableViewToMcl(partial),
      stable: false,
      stabilizationLogs: [`view did not stabilize within ${timeoutMs}ms`],
    };
  }

  public getHostSnapshot(): any {
    return this.renderHostSnapshot;
  }

  /** T3: renderer diagnostics (empty for the DOM adapter). */
  public getRendererDiagnostics() {
    return this.renderKernel.getAdapterDiagnostics();
  }

  /** T3: layout/paint metrics (null for the DOM adapter). */
  public getRendererMetrics() {
    return this.renderKernel.getAdapterMetrics();
  }

  /** T3: capability matrix generated from the component registry. */
  public getRendererCapabilities() {
    return RENDERER_CAPABILITY_MATRIX;
  }

  /** T3: accessibility tree for adapters that paint without DOM elements. */
  public getA11yTree() {
    return this.renderKernel.getAdapterA11yTree();
  }

  /** T3: hit test in adapter viewport coordinates. */
  public hitTest(x: number, y: number): string | null {
    return this.renderKernel.hitTest(x, y);
  }

  /** T3: adapter debug snapshot (layout boxes / diagnostics / metrics). */
  public getRendererDebugSnapshot() {
    return this.renderKernel.getAdapterDebugSnapshot();
  }

  public getViewComponent(componentId: string): RuntimeComponentHandle | null {
    this.buildComponentContextMap();
    return this.componentContextMap[componentId] ?? null;
  }

  public getDiagnosticsList(): Array<Record<string, any>> {
    return this.diagnosticsList;
  }

  public destroy(): void {
    // Do not allow a response from a destroyed runtime to mutate cleared state.
    this.actionSequence += 1;
    this.surfaceEpoch += 1;
    this.viewEpoch += 1;
    this.surfaceActive = false;
    this.clearSkeletonTimeout();
    this.dataPhase = "ready";
    this.renderKernel.setSkeletonMode(false);
    this.applyDataPhaseAttributes();
    this.cancelFrameBoundary();
    this.renderPending = false;
    this.renderStartedInFrame = false;
    this.pollManager.destroy();
    if (typeof document !== "undefined" && this.visibilityListener) {
      document.removeEventListener("visibilitychange", this.visibilityListener);
    }
    this.detachLinkInterceptor();
    this.renderKernel.unmount();
    this.styleRuntime.cleanup(this.container);
    this.destroyRenderHost();
    this.viewStateStore.clear();
    this.container = null;
    this.currentIrTree = null;
    this.currentVirtualTree = null;
    this.componentContextMap = {};
    this.currentViewExport = undefined;
    this.viewExportDirty = true;
    this.viewExportRevision = -1;
    this.viewExportMutationVersion = -1;
    this.viewExportTree = null;
    this.prunedInstanceKeys = null;
    this.instanceComponentMap = {};
    this.componentLockMap.clear();
    this.renderHostSnapshot = null;
  }

  private renderIntoMountedContainer(): RenderPatch[] {
    if (!this.container || !this.currentIrTree) {
      return [];
    }
    const result = mclPerf.measure("sdk.renderIntoMountedContainer", () => {
      const rendered = this.renderKernel.update(this.currentIrTree);
      this.bindingGraph = rendered.bindingGraph;
      this.refreshDerivedRuntimeView((rendered as any).virtualTree);
      this.captureSuccessfulSnapshot();
      return rendered;
    });
    this.renderRevision += 1;
    this.viewStateStore.markViewSnapshot(this.viewStateStore.getSnapshotId());
    return result.renderPatchList;
  }

  /** Render immediately, bypassing the frame budget. */
  private renderNow(): RenderPatch[] {
    this.renderPending = false;
    const patches = this.renderIntoMountedContainer();
    this.latestRenderPatchList = patches;
    return patches;
  }

  /**
   * Mark the view dirty. The first dirty mark of a frame renders synchronously
   * (so a caller that inspects the DOM right after writing state sees the new
   * output); any further mark in the same frame is coalesced into the next
   * animation frame.
   */
  private requestRender(immediate = true): void {
    if (!this.container || !this.currentIrTree) {
      this.latestRenderPatchList = [];
      return;
    }
    if (immediate && !this.renderStartedInFrame) {
      this.renderStartedInFrame = true;
      this.renderNow();
      this.scheduleFrameBoundary();
      return;
    }
    this.renderPending = true;
    this.scheduleFrameBoundary();
    mclPerf.increment("render.coalesced");
  }

  /** Apply any coalesced render synchronously. */
  private flushRenderNow(): void {
    this.cancelFrameBoundary();
    this.renderStartedInFrame = false;
    if (this.renderPending && this.container && this.currentIrTree) {
      this.renderPending = false;
      this.renderStartedInFrame = true;
      this.renderNow();
      this.scheduleFrameBoundary();
    }
  }

  private scheduleFrameBoundary(): void {
    if (this.renderFrameHandle !== null) {
      return;
    }
    const requestFrame = typeof requestAnimationFrame === "function"
      ? requestAnimationFrame
      : (callback: FrameRequestCallback): number =>
          setTimeout(() => callback(Date.now()), 0) as unknown as number;
    this.renderFrameHandle = requestFrame(() => {
      this.renderFrameHandle = null;
      this.renderStartedInFrame = false;
      if (this.renderPending && this.container && this.currentIrTree) {
        this.renderPending = false;
        this.renderNow();
        this.scheduleFrameBoundary();
      }
    });
  }

  private cancelFrameBoundary(): void {
    if (this.renderFrameHandle === null) {
      return;
    }
    const cancelFrame = typeof cancelAnimationFrame === "function"
      ? cancelAnimationFrame
      : clearTimeout;
    cancelFrame(this.renderFrameHandle);
    this.renderFrameHandle = null;
  }

  private resolveInvalidatedBindings(actions: StateChangeAction[]): string[] {
    const graph = this.bindingGraph.length > 0
      ? this.bindingGraph
      : this.currentIrTree
        ? this.renderKernel.getBindingGraph(this.currentIrTree)
        : [];
    const changedPaths = actions.map((action) => action.targetFieldPath);
    return graph
      .filter((binding) =>
        binding.dependencyFieldPaths.some((dependency) =>
          changedPaths.some((changedPath) => this.isPathAffected(dependency, changedPath))
        )
      )
      .map((binding) => binding.bindingId);
  }

  private isPathAffected(dependency: string, changedPath: string): boolean {
    return (
      dependency === changedPath ||
      dependency.startsWith(`${changedPath}.`) ||
      changedPath.startsWith(`${dependency}.`)
    );
  }

  private recordTrace(input: {
    requestId: string;
    eventActionSummary?: Record<string, any>;
    stateChangeActionList: StateChangeAction[];
    invalidatedBindingIdList: string[];
    serviceCallSummary?: Record<string, any>;
    finalUiState: UIState;
  }): void {
    this.traceList.push({
      traceId: `trace-${Math.random().toString(16).slice(2, 10)}`,
      requestId: input.requestId,
      snapshotId: this.viewStateStore.getSnapshotId(),
      eventActionSummary: input.eventActionSummary,
      stateChangeActionList: input.stateChangeActionList,
      invalidatedBindingIdList: input.invalidatedBindingIdList,
      renderPatchList: this.latestRenderPatchList,
      serviceCallSummary: input.serviceCallSummary,
      finalUiState: input.finalUiState,
    });
    this.traceList = this.traceList.slice(-30);
  }

  private captureSuccessfulSnapshot(): void {
    this.fallbackManager.saveSnapshot({
      snapshotId: this.viewStateStore.getSnapshotId(),
      viewState: this.viewStateStore.getState(),
      uiState: this.fallbackManager.getCurrentState(),
      latestRenderPatchList: this.latestRenderPatchList,
    });
  }

  private shouldLockComponentAction(componentInstanceKey: string): boolean {
    // The instance map is filled by the (now lazy) view export build. An action
    // needs it before it can decide whether the button is already running, so
    // build on demand; the export is then cached for the rest of the action.
    this.buildComponentContextMap();
    const component = this.instanceComponentMap[componentInstanceKey];
    return (component?.renderRole ?? component?.componentName) === "button";
  }

  private beginComponentExecution(componentInstanceKey: string, requestId: string): void {
    this.componentLockMap.set(componentInstanceKey, requestId);
    this.viewStateStore.writeComponentState(
      componentInstanceKey,
      {
        isExecuting: true,
        isDisabled: true,
        lastRequestId: requestId,
      },
      "脚本方法",
      requestId,
      "medium"
    );
    this.requestRender(false);
  }

  private finishComponentExecution(componentInstanceKey: string, requestId: string): void {
    if (this.componentLockMap.get(componentInstanceKey) !== requestId) {
      return;
    }
    this.componentLockMap.delete(componentInstanceKey);
    this.viewStateStore.writeComponentState(
      componentInstanceKey,
      {
        isExecuting: false,
        isDisabled: false,
        lastRequestId: requestId,
      },
      "脚本方法",
      requestId,
      "medium"
    );
    this.requestRender(false);
  }

  /**
   * Build the Agent-facing component context map and view export.
   *
   * Expensive (a full tree walk plus per-node props sanitizing), so it is only
   * built when a reader asks for it and the cached result is reused until the
   * rendered tree or the page state actually changes.
   */
  private buildComponentContextMap(): Record<string, RuntimeComponentHandle> {
    const mutationVersion = this.viewStateStore.getMutationVersion();
    const isCurrent =
      !this.viewExportDirty &&
      this.viewExportRevision === this.renderRevision &&
      this.viewExportMutationVersion === mutationVersion;
    if (isCurrent && this.currentViewExport) {
      return this.componentContextMap;
    }
    this.viewExportDirty = false;
    this.viewExportRevision = this.renderRevision;
    this.viewExportMutationVersion = mutationVersion;
    const virtualTree = this.currentVirtualTree;
    if (!virtualTree) {
      this.componentContextMap = {};
      this.instanceComponentMap = {};
      this.viewExportTree = null;
      this.prunedInstanceKeys = null;
      this.currentViewExport = {
        status: this.fallbackManager.getCurrentState() === "Error" ? "Error" : "Partial",
        snapshot_id: this.viewStateStore.getSnapshotId(),
        stripped_fields: ["class"],
        view_tree: null,
        component_context_map: {},
      };
      return this.componentContextMap;
    }
    // A fresh tree reference means every node is new, so the whole export must
    // be rebuilt; an unchanged tree only needs its snapshot id refreshed.
    if (this.viewExportTree !== virtualTree) {
      const nextMap: Record<string, RuntimeComponentHandle> = {};
      const nextInstanceMap: Record<string, { componentName: string; renderRole?: string; componentId?: string }> = {};
      this.viewExportTree = virtualTree;
      const viewTree = mclPerf.measure(
        "view.export",
        () => this.buildViewExportNode(virtualTree, nextMap, nextInstanceMap),
      );
      // Conditional inputs are unmounted in preview/detail modes. Drop their
      // transient DOM state so the next mount is initialized from the latest
      // server-backed value instead of stale content from a previously edited note.
      const instanceKeys = Object.keys(nextInstanceMap);
      const pruneSignature = instanceKeys.length > 0 ? instanceKeys.join("|") : "";
      if (this.prunedInstanceKeys !== pruneSignature) {
        this.prunedInstanceKeys = pruneSignature;
        this.viewStateStore.pruneComponentState(instanceKeys);
      }
      this.componentContextMap = nextMap;
      this.instanceComponentMap = nextInstanceMap;
      this.currentViewExport = {
        status: this.fallbackManager.getCurrentState() === "Error"
          ? "Error"
          : this.fallbackManager.getCurrentState() === "Partial"
            ? "Partial"
            : "Ideal",
        snapshot_id: this.viewStateStore.getSnapshotId(),
        stripped_fields: ["class"],
        view_tree: viewTree,
        component_context_map: nextMap,
      };
      return this.componentContextMap;
    }
    // Same tree: the sanitized export is reusable, only the snapshot id moves.
    this.currentViewExport = {
      ...(this.currentViewExport as StableViewSnapshot),
      snapshot_id: this.viewStateStore.getSnapshotId(),
    };
    return this.componentContextMap;
  }

  private refreshDerivedRuntimeView(virtualTree: any): void {
    this.currentVirtualTree = virtualTree;
    // Mark the export stale instead of building it: most renders never read it.
    this.viewExportDirty = true;
  }

  /** Build the export if a reader needs it and return the current snapshot. */
  private ensureViewExport(): StableViewSnapshot | undefined {
    this.buildComponentContextMap();
    return this.currentViewExport;
  }

  private buildViewExportNode(
    node: any,
    componentMap: Record<string, RuntimeComponentHandle>,
    instanceMap: Record<string, { componentName: string; renderRole?: string; componentId?: string }>
  ): any {
    if (node === null || node === undefined) {
      return null;
    }
    if (typeof node === "string" || typeof node === "number") {
      return {
        component_type: "text",
        text: String(node),
        rendered_attributes: {},
        child_nodes: [],
      };
    }
    // Placeholders are runtime-only; Agent-facing view exports never contain them.
    if (node.props && node.props["data-mcl-skeleton"]) {
      return null;
    }
    const props = this.sanitizeProps(node.props ?? {});
    const componentId = typeof props.id === "string" ? props.id : undefined;
    const componentName = String(node.componentName || node.tag || "div");
    const componentState = this.viewStateStore.getComponentState(node.instanceKey);
    const childNodes = Array.isArray(node.children)
      ? node.children
          .map((child: any) => this.buildViewExportNode(child, componentMap, instanceMap))
          .filter((child: any) => child !== null)
      : [];
    const directChildIds = childNodes
      .map((child: any) => child?.id)
      .filter((childId: any): childId is string => Boolean(childId));
    const text = this.collectDirectText(node.children ?? []);
    // Input components must expose their rendered initial value even before the
    // user fires an input/change event. Otherwise an external submit button
    // sends `undefined` for untouched fields and backend form handlers receive
    // None instead of the value currently visible in the UI.
    const inputContext =
      componentState.input_context !== undefined
        ? componentState.input_context
        : props.input_context !== undefined
          ? props.input_context
          : props.value;
    instanceMap[node.instanceKey] = {
      componentName,
      renderRole: node.renderRole,
      componentId,
    };
    if (componentId) {
      componentMap[componentId] = {
        id: componentId,
        component_name: componentName,
        text,
        class: props.class ?? null,
        input_context: inputContext,
        value: inputContext,
        attributes: props,
        child_component_ids: directChildIds,
        is_disabled: Boolean(props.disabled || componentState.isDisabled || componentState.isExecuting),
        is_executing: Boolean(componentState.isExecuting),
        last_request_id: componentState.lastRequestId,
        instance_key: node.instanceKey,
      };
    }
    const renderedAttributes = { ...props };
    delete renderedAttributes.class;
    return {
      component_type: componentName,
      id: componentId,
      text,
      input_context: inputContext,
      rendered_attributes: renderedAttributes,
      child_nodes: childNodes,
    };
  }

  private sanitizeProps(props: Record<string, any>): Record<string, any> {
    return Object.fromEntries(
      Object.entries(props).filter(([key, value]) => {
        if (typeof value === "function") {
          return false;
        }
        if (key.startsWith("__")) {
          return false;
        }
        if (key === "data-mcl-instance-key") {
          return false;
        }
        return true;
      })
    );
  }

  private collectDirectText(children: any[]): string | undefined {
    const text = (children ?? [])
      .filter((child) => typeof child === "string" || typeof child === "number")
      .map((child) => String(child))
      .join("")
      .trim();
    return text || undefined;
  }

  private pushDiagnostic(diagnostic: Record<string, any>): void {
    this.diagnosticsList = [...this.diagnosticsList, diagnostic];
  }

  private nextRequestId(): string {
    return `req-${Math.random().toString(16).slice(2, 10)}`;
  }

  private attachLinkInterceptor(container: HTMLElement): void {
    this.detachLinkInterceptor();
    if (!container || typeof container.addEventListener !== "function") {
      return;
    }
    const listener = (event: Event): void => {
      if (!this.config.navigationAdapter) {
        return;
      }
      const target = event.target as Element | null;
      const anchor = target && typeof (target as any).closest === "function"
        ? (target as Element).closest("a")
        : null;
      if (!anchor) {
        return;
      }
      const resolved = resolveInternalHref(anchor.getAttribute("href"));
      if (!resolved) {
        return;
      }
      // Internal pages must never navigate the iframe/document away; the host
      // owns the URL and the page lifecycle.
      event.preventDefault();
      event.stopPropagation();
      this.config.navigationAdapter.navigate({ path: resolved.path, query: resolved.query, replace: false });
    };
    container.addEventListener("click", listener);
    this.linkClickListener = listener;
  }

  private detachLinkInterceptor(): void {
    if (this.container && this.linkClickListener) {
      this.container.removeEventListener("click", this.linkClickListener);
    }
    this.linkClickListener = null;
  }

  private resolveMountContainer(container: HTMLElement): HTMLElement {
    if (this.config.renderAdapterType !== "iframe") {
      this.renderHostSnapshot = null;
      return container;
    }
    this.iframeRenderHost = new IframeRenderHost(
      this.config.renderHostConfig,
      (event) => {
        this.renderHostSnapshot = event.hostSnapshot;
        this.config.onHostLifecycleEvent?.(event);
      },
    );
    const mountContainer = this.iframeRenderHost.mount(container);
    this.renderHostSnapshot = this.iframeRenderHost.getSnapshot();
    return mountContainer;
  }

  private destroyRenderHost(): void {
    if (!this.iframeRenderHost) {
      return;
    }
    this.iframeRenderHost.destroy();
    this.iframeRenderHost = null;
  }
}


/** Runtime V2 contract versions start at 2.1.0 (nearest event dispatch, diff patches). */
function isRuntimeV2Contract(version: string | undefined): boolean {
  const parts = String(version ?? "").split(".").map((part) => Number.parseInt(part, 10));
  if (parts.length < 2 || Number.isNaN(parts[0]) || Number.isNaN(parts[1])) {
    return false;
  }
  return parts[0] > 2 || (parts[0] === 2 && parts[1] >= 1);
}

function normalizeRoutePath(path: string | undefined): string {
  const value = String(path ?? "/").split("?")[0].trim();
  if (!value || value === "/") return "/";
  return "/" + value.replace(/\\/g, "/").split("/").filter(Boolean).join("/");
}
