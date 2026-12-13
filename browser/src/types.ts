import type { A11yNode, CanvasAdapterOptions, NativeSurfaceOptions, RendererDiagnostic, RendererMetrics } from "./render/adapter/types";
import type { RendererCapabilityRow } from "./render/adapter/capabilityMatrix.generated";

/** Orthogonal to UIState: whether the page's first data load is still pending. */
export type DataPhase = "loading" | "ready";

export interface BrowserRenderSDKConfig {
  /**
   * Event dispatch semantics. Defaults to `nearest` for contract >= 2.1 and
   * `bubble` for 2.0 (pre-v2).
   */
  eventDispatch?: "nearest" | "bubble";
  contractVersion: string;
  compatibilityProfileName: string;
  serviceBridgeAdapter?: ServiceBridgeAdapter;
  clientActionAdapter?: ClientActionAdapter;
  spaceId?: string;
  fileUploadAdapter?: FileUploadAdapter;
  runtimeSnapshotId?: string;
  /**
   * T3: `dom` stays the default.  `canvas` paints into a 2D surface; `native`
   * requires a host surface via `rendererOptions.native.surface`.
   */
  renderAdapterType: "dom" | "iframe" | "react" | "readonly-html" | "canvas" | "native";
  rendererOptions?: {
    canvas?: CanvasAdapterOptions;
    native?: NativeSurfaceOptions;
  };
  enableLocalExpressionEvaluation: boolean;
  enableFallbackSnapshot: boolean;
  customComponentMap?: Record<string, any>;
  renderHostConfig?: RenderHostConfig;
  onHostLifecycleEvent?: (event: RenderHostLifecycleEvent) => void;
  /** Keys whose changes identify a new page/view session (default: view_mode). */
  viewIdentityKeys?: string[];
  /** Initial space data revision; used to reject stale data patches. */
  initialDataVersion?: number;
  /** When false, responses are applied as full state (legacy behaviour). */
  enableStatePatches?: boolean;
  /**
   * Host-side page navigation. The renderer only parses the target; the host
   * owns URL, history and page lifecycle.
   */
  navigationAdapter?: NavigationAdapter;
  /** Current page route, so ``self.route`` and relative links resolve. */
  initialRoutePath?: string;
  initialRouteQuery?: Record<string, string>;
  /**
   * Generate automatic skeletons for data-bound components while the first
   * data load (the page `init` action) is pending. Defaults to false.
   */
  autoSkeleton?: boolean;
  /** Hard timeout for the skeleton phase. Defaults to 15000ms. */
  skeletonTimeoutMs?: number;
  /**
   * Fires once after the first MCL (or error/empty fallback) element has been
   * mounted for the current `loadSource` cycle. Hosts must remove any opaque
   * loading overlay when this fires; they must not wait for `init`.
   */
  onFirstRender?: () => void;
}

export interface NavigationTarget {
  /** Absolute page route inside the Space, e.g. ``/sub_pages/kb``. */
  path: string;
  query?: Record<string, string>;
  /** Replace the current history entry instead of pushing a new one. */
  replace?: boolean;
  /** Ask the host to go back instead of opening ``path``. */
  back?: boolean;
}

export interface NavigationAdapter {
  navigate(target: NavigationTarget): void;
}

export interface UploadedFileDescriptor {
  file_name: string;
  file_size: number;
  file_type: string;
  file_path: string;
}

export interface FileUploadRequest {
  file: File;
  componentId: string;
  runtimeSnapshotId: string;
  maxFileSize: number;
}

export interface FileUploadAdapter {
  upload(request: FileUploadRequest): Promise<UploadedFileDescriptor>;
}

export interface BrowserRenderHandle {
  loadSource(input: {
    mclSourceText: string;
    initialStateData?: Record<string, any>;
    pageNamespace?: string;
    styleText?: string;
    pollManifests?: PollManifest[];
    serverDataKeys?: string[];
    initialDataVersion?: number;
  }): Promise<Record<string, any>>;
  mountToContainer(container: HTMLElement): Promise<void>;
  syncViewport(viewport: RenderViewportContract): void;
  updateState(nextState: Record<string, any>): void;
  applyServerData(nextState: Record<string, any>, dataVersion?: number): void;
  setServerDataKeys(keys: string[]): void;
  setSurfaceActive(active: boolean): void;
  setRuntimeSnapshotId(runtimeSnapshotId: string): void;
  triggerAction(action: RuntimeActionRequest): Promise<Record<string, any>>;
  registerPolls(manifests: PollManifest[]): void;
  startPoll(pollName: string): void;
  pausePoll(pollName: string): void;
  runPollOnce(pollName: string): Promise<void>;
  getSnapshot(): BrowserRuntimeSnapshot;
  waitForStableViewSnapshot(options?: StableViewWaitOptions): Promise<StableViewCapture>;
  getHostSnapshot(): RenderHostSnapshot | null;
  /** T3 renderer diagnostics (empty for the DOM adapter). */
  getRendererDiagnostics?(): RendererDiagnostic[];
  /** T3 layout/paint metrics (null for the DOM adapter). */
  getRendererMetrics?(): RendererMetrics | null;
  /** T3 renderer capability matrix, derived from the component registry. */
  getRendererCapabilities?(): Record<string, RendererCapabilityRow>;
  /** T3 hit test used by tests and native shells. */
  hitTest?(x: number, y: number): string | null;
  /** T3 accessibility tree for adapters that paint without DOM elements. */
  getA11yTree?(): A11yNode[];
  getViewComponent(componentId: string): RuntimeComponentHandle | null;
  getDiagnosticsList(): Array<Record<string, any>>;
  setDataPhase(phase: DataPhase): void;
  getDataPhase(): DataPhase;
  destroy(): void;
}

export interface StableViewWaitOptions {
  quietMs?: number;
  timeoutMs?: number;
  sampleMs?: number;
}

export interface StableViewCapture {
  snapshot: StableViewSnapshot;
  renderedMcl: string;
  stable: boolean;
  stabilizationLogs: string[];
}

export type RenderHostType = "dom" | "iframe";
export type RenderHostState = "creating" | "ready" | "error" | "destroyed";
export type RenderScrollOwner = "host-document" | "workspace-outer";
export type ChartResizeStrategy = "resize-immediately" | "resize-after-stable";

export interface RenderHostConfig {
  hostType?: RenderHostType;
  viewportStrategy?: "fill-width-fit-height-single-scroll";
  scrollOwner?: RenderScrollOwner;
  backgroundColor?: string;
  minContentWidth?: number;
  resizeThrottleMs?: number;
}

export interface RenderPreferenceConfig {
  recommendedMinPageWidth?: number;
  recommendedScrollStrategy?: RenderScrollOwner;
  recommendedChartResizeStrategy?: ChartResizeStrategy;
  pageBackgroundColor?: string;
  minVisualHeight?: number;
}

export interface RenderViewportContract {
  viewportWidth: number;
  viewportHeight: number;
  currentRunMode: string;
  allowInternalScroll: boolean;
  lastSyncedAt: string;
}

export interface RenderHostSnapshot {
  hostId: string;
  hostType: RenderHostType;
  state: RenderHostState;
  viewport: RenderViewportContract | null;
  lastSyncAt?: string;
  backgroundColor?: string;
  errorMessage?: string;
}

export interface RenderHostLifecycleEvent {
  eventName:
    | "host-created"
    | "document-ready"
    | "viewport-synced"
    | "host-destroyed"
    | "host-error";
  hostSnapshot: RenderHostSnapshot;
  occurredAt: string;
}

export type StateChangeSource =
  | "用户输入"
  | "脚本方法"
  | "服务回写"
  | "初始化注入"
  | "调试工具";

export type RiskLevel = "low" | "medium" | "high";

export interface StateChangeAction {
  actionId: string;
  actionSource: StateChangeSource;
  targetFieldPath: string;
  oldValue?: any;
  newValue: any;
  sourceComponentInstanceKey?: string;
  sourceRequestId: string;
  riskLevel: RiskLevel;
  writeTime: string;
}

export interface PageStateStoreSnapshot {
  snapshotId: string;
  contractVersion: string;
  pageState: Record<string, any>;
  componentStateMap: Record<string, Record<string, any>>;
  loopScopeMap: Record<string, any>;
  remoteDataSnapshotMap: Record<string, Record<string, any>>;
  lastSuccessfulViewSnapshotId?: string;
}

export type BindingType =
  | "text"
  | "attribute"
  | "visibility"
  | "list"
  | "event";

export interface BindingDependencyNode {
  bindingId: string;
  bindingType: BindingType;
  targetInstanceTemplate: string;
  targetField: string;
  dependencyFieldPaths: string[];
  fallbackValue?: any;
}

export type RenderPatchType =
  | "insert"
  | "remove"
  | "replace"
  | "update-props"
  | "update-text";

export interface RenderPatch {
  patchId: string;
  operationType: RenderPatchType;
  targetComponentInstanceKey: string;
  payload: Record<string, any>;
}

export interface RuntimeTraceRecord {
  traceId: string;
  requestId: string;
  snapshotId: string;
  eventActionSummary?: Record<string, any>;
  stateChangeActionList: StateChangeAction[];
  invalidatedBindingIdList: string[];
  renderPatchList: RenderPatch[];
  serviceCallSummary?: Record<string, any>;
  finalUiState: UIState;
}

export interface RuntimeActionRequest {
  componentId: string;
  eventName: string;
  parameters?: Record<string, any>;
  originatedFromUserGesture?: boolean;
}

export interface EventDispatchResult {
  requestId: string;
  isSuccess: boolean;
  /** Page navigations requested by the method (``self.navigate`` etc.). */
  navigationActions?: NavigationTarget[];
  stateUpdate?: Record<string, any>;
  stateRemovedKeys?: string[];
  dataVersion?: number;
  structuredError?: Record<string, any>;
  fallbackActionList: Array<Record<string, any>>;
  blockedByMutex?: boolean;
  streamed?: boolean;
  reconciledState?: boolean;
  /** Runtime V2: route that produced this response; a mismatch means it is stale. */
  route?: string;
  stateVersion?: number;
}

export interface BrowserRuntimeSnapshot {
  uiState: UIState;
  overall_status: UIState;
  dataPhase: DataPhase;
  snapshotId: string;
  snapshot_id: string;
  contractVersion: string;
  pageStore: PageStateStoreSnapshot;
  viewState: Record<string, any>;
  bindingGraph: BindingDependencyNode[];
  traceList: RuntimeTraceRecord[];
  latestRenderPatchList: RenderPatch[];
  diagnostics: Array<Record<string, any>>;
  irTree: any;
  pollRuntimeMap: Record<string, PollRuntimeState>;
  lastSuccessfulSnapshot?: any;
  componentContextMap: Record<string, RuntimeComponentHandle>;
  viewExport?: StableViewSnapshot;
  renderHostSnapshot?: RenderHostSnapshot | null;
}

export interface RuntimeComponentHandle {
  id: string;
  component_name: string;
  text?: string | null;
  class?: string | null;
  input_context?: any;
  value?: any; // = input_context 别名,与后端 _ViewComponentHandle.value 语义对齐
  attributes: Record<string, any>;
  child_component_ids: string[];
  is_disabled: boolean;
  is_executing: boolean;
  last_request_id?: string;
  instance_key?: string;
}

export interface ViewExportNode {
  component_type: string;
  id?: string;
  text?: string;
  input_context?: any;
  rendered_attributes: Record<string, any>;
  child_nodes: ViewExportNode[];
}

export interface StableViewSnapshot {
  status: "Ideal" | "Partial" | "Error";
  snapshot_id: string;
  stripped_fields: string[];
  view_tree: ViewExportNode | null;
  component_context_map: Record<string, RuntimeComponentHandle>;
}

export interface PollManifest {
  poll_name: string;
  target_method: string;
  description?: string;
  interval_ms: number;
  auto_start: boolean;
  pause_when_hidden: boolean;
  overlap_policy: "skip" | "allow";
  max_failures: number;
  stop_condition: "manual" | "page_destroy" | "max_failures" | "target_state";
  stop_expression?: string | null;
}

export interface PollRuntimeState {
  pollName: string;
  targetMethod: string;
  intervalMs: number;
  status: "running" | "paused" | "stopped" | "error_stopped";
  consecutiveFailures: number;
  lastPollTime?: string;
  lastErrorSummary?: string;
}

export interface ServiceBridgeRequest {
  spaceId: string;
  methodName: string;
  inputParameters: Record<string, any>;
  currentComponentId: string;
  currentSnapshotId: string;
  componentContextMap?: Record<string, RuntimeComponentHandle>;
  expectedDataVersion?: number;
  originatedFromUserGesture?: boolean;
  /** Runtime V2: the route the action was dispatched from. */
  route?: string;
}

export interface SkillInvocationRequest {
  skill_path: string;
  script_path: string;
  method_name: string;
  args: Record<string, any>;
}

export interface ServiceBridgeResponse {
  isSuccess: boolean;
  returnData: Record<string, any>;
  statePatch?: Record<string, any>;
  stateRemovedKeys?: string[];
  dataVersion?: number;
  structuredError?: Record<string, any>;
  fallbackActionList: Array<Record<string, any>>;
  clientActionList?: ClientAction[];
  streamed?: boolean;
  reconciledState?: boolean;
  /** Runtime V2: route that produced this response; a mismatch means it is stale. */
  route?: string;
  stateVersion?: number;
}

export interface InterimStateEvent {
  requestId: string;
  eventSequence: number;
  snapshotId: string;
  rootKey: string;
  value: any;
  deleted: boolean;
}

/** Legacy wire compatibility only. Authorization actions are never executed by the SDK. */
export type ClientAction =
  | PageNavigationAction
  | {
      type: "START_MAIL_OAUTH";
      attemptId: string;
      provider: "gmail" | "outlook";
      authorizationUrl: string;
      expiresAt: string;
    }
  | {
      type: "OPEN_MAIL_CREDENTIAL_FORM";
      connectionAttemptId: string;
      provider: "netease_163";
    };

export interface PageNavigationAction {
  type: "navigate";
  path?: string;
  query?: Record<string, string>;
  replace?: boolean;
  back?: boolean;
}

export interface ClientActionAdapter {
  execute(
    action: ClientAction,
    context: {
      spaceId: string;
      componentId: string;
      requestId: string;
      originatedFromUserGesture: boolean;
    }
  ): Promise<void>;
}

export interface ServiceBridgeAdapter {
  call(request: ServiceBridgeRequest, onState?: (event: InterimStateEvent) => void): Promise<ServiceBridgeResponse>;
}

export interface ExpressionResult {
  isSuccess: boolean;
  originalExpression: string;
  normalizedExpression: string;
  resultValue: any;
  errorMessage?: string;
  fallbackActionId?: string;
}

export type UIState = "Loading" | "Empty" | "Ideal" | "Partial" | "Error";
