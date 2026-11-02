import {
  PageStateStoreSnapshot,
  StateChangeAction,
  StateChangeSource,
  RiskLevel,
} from "../types";
import { mclPerf } from "./perf";

const MAX_RECENT_ACTIONS = 100;

const isPlainObject = (value: any): value is Record<string, any> =>
  Boolean(value) && typeof value === "object" && !Array.isArray(value);

interface WriteContext {
  source: StateChangeSource;
  requestId: string;
  componentInstanceKey?: string;
  riskLevel: RiskLevel;
  /**
   * True when the incoming values are owned by the runtime (for example a value
   * parsed from a server-sent event). Owned values can be stored by reference
   * because nobody else keeps a handle on them; otherwise they are cloned so a
   * caller-owned object (React props / server payload cache) can never be
   * mutated through the state store.
   */
  owned: boolean;
}

export interface SnapshotOptions {
  /**
   * Deep-clone every field of the snapshot. Off by default: the hot render path
   * only needs the snapshot id, and a JSON round-trip of a multi-hundred-KB
   * data store per render cycle is the single most expensive thing this class
   * used to do.
   */
  deep?: boolean;
}

export class ViewStateStore {
  private pageStore: PageStateStoreSnapshot;
  private recentActionList: StateChangeAction[] = [];
  private snapshotSequence = 0;
  // 总变异版本：任何状态写入（pageState / componentStateMap / loopScopeMap / remoteDataSnapshot）
  // 都递增。RenderKernel 用它做整轮渲染签名短路，覆盖比 snapshotId 更全（含无渲染触发的写入）。
  private mutationVersion = 0;

  constructor(initialState: Record<string, any> = {}, contractVersion = "2.0.0") {
    this.pageStore = this.createStore(contractVersion, initialState);
  }

  public initialize(contractVersion: string, initialState: Record<string, any> = {}): void {
    this.snapshotSequence = 0;
    this.mutationVersion = 0;
    this.recentActionList = [];
    this.pageStore = this.createStore(contractVersion, initialState);
  }

  public getMutationVersion(): number {
    return this.mutationVersion;
  }

  public getSnapshotId(): string {
    return this.pageStore.snapshotId;
  }

  public getState(): Record<string, any> {
    return this.pageStore.pageState;
  }

  public getSnapshot(options: SnapshotOptions = {}): PageStateStoreSnapshot {
    return mclPerf.measure("state.getSnapshot", () => {
      const store = this.pageStore;
      if (!options.deep) {
        return {
          snapshotId: store.snapshotId,
          contractVersion: store.contractVersion,
          pageState: store.pageState,
          componentStateMap: store.componentStateMap,
          loopScopeMap: store.loopScopeMap,
          remoteDataSnapshotMap: store.remoteDataSnapshotMap,
          lastSuccessfulViewSnapshotId: store.lastSuccessfulViewSnapshotId,
        };
      }
      return {
        snapshotId: store.snapshotId,
        contractVersion: store.contractVersion,
        pageState: this.clone(store.pageState),
        componentStateMap: this.clone(store.componentStateMap),
        loopScopeMap: this.clone(store.loopScopeMap),
        remoteDataSnapshotMap: this.clone(store.remoteDataSnapshotMap),
        lastSuccessfulViewSnapshotId: store.lastSuccessfulViewSnapshotId,
      };
    });
  }

  public getRecentActions(limit = 20): StateChangeAction[] {
    return this.recentActionList.slice(-limit);
  }

  public getComponentState(componentInstanceKey: string): Record<string, any> {
    return this.pageStore.componentStateMap[componentInstanceKey] ?? {};
  }

  public getFullContext(
    loopScopes: Record<string, any> = {},
    componentInstanceKey?: string
  ): Record<string, any> {
    const componentState = componentInstanceKey
      ? this.getComponentState(componentInstanceKey)
      : {};
    return {
      ...this.pageStore.pageState,
      ...this.pageStore.loopScopeMap,
      ...loopScopes,
      $component: componentState,
    };
  }

  /**
   * Merge `nextState` into the store.
   *
   * Top-level plain objects are merged key by key so a partial update never
   * replaces an unrelated subtree; everything else (arrays, primitives, class
   * instances) is assigned. Compared with the previous leaf-flattening
   * implementation this avoids: JSON.stringify driven equality per leaf,
   * per-leaf path string splitting, and one action allocation per changed leaf.
   */
  public updateState(
    nextState: Record<string, any>,
    source: StateChangeSource = "调试工具",
    requestId = this.nextId("req"),
    componentInstanceKey?: string,
    riskLevel: RiskLevel = "low"
  ): StateChangeAction[] {
    return mclPerf.measure("state.updateState", () => {
      const actions = this.applyRoots(nextState, {
        source,
        requestId,
        componentInstanceKey,
        riskLevel,
        owned: false,
      });
      if (actions.length > 0) {
        this.bumpSnapshot();
      }
      return actions;
    });
  }

  /** Apply a full state snapshot produced by the server. Values are cloned per changed root. */
  public applyFullState(
    nextState: Record<string, any>,
    source: StateChangeSource = "服务回写",
    requestId = this.nextId("req"),
    componentInstanceKey?: string
  ): StateChangeAction[] {
    return mclPerf.measure("state.applyFullState", () => {
      const actions = this.applyRoots(nextState, {
        source,
        requestId,
        componentInstanceKey,
        riskLevel: "medium",
        owned: false,
      });
      if (actions.length > 0) {
        this.bumpSnapshot();
      }
      return actions;
    });
  }

  public replaceRootState(
    rootKey: string, value: any, deleted: boolean,
    source: StateChangeSource, requestId: string, componentInstanceKey?: string,
    owned = false
  ): StateChangeAction[] {
    const state = this.pageStore.pageState;
    const existed = Object.prototype.hasOwnProperty.call(state, rootKey);
    const oldValue = existed ? state[rootKey] : undefined;
    if (deleted ? !existed : existed && this.isSameValue(oldValue, value)) {
      return [];
    }
    if (deleted) {
      delete state[rootKey];
    } else {
      state[rootKey] = owned || !this.isCloneable(value) ? value : this.clone(value);
    }
    const action = this.recordAction(rootKey, oldValue, deleted ? undefined : value,
      source, requestId, componentInstanceKey, "medium");
    this.bumpSnapshot();
    return [action];
  }

  public replacePageState(
    nextState: Record<string, any>, source: StateChangeSource,
    requestId: string, componentInstanceKey?: string
  ): StateChangeAction[] {
    const actions: StateChangeAction[] = [];
    const current = this.pageStore.pageState;
    for (const key of Object.keys(current)) {
      if (!Object.prototype.hasOwnProperty.call(nextState, key)) {
        actions.push(...this.replaceRootState(key, undefined, true, source, requestId, componentInstanceKey));
      }
    }
    for (const [key, value] of Object.entries(nextState)) {
      actions.push(...this.replaceRootState(key, value, false, source, requestId, componentInstanceKey));
    }
    return actions;
  }

  /**
   * Apply a server-produced patch without replacing unrelated roots.
   * ``allowedKeys`` restricts the write to server-owned data keys; this is how
   * a late response can refresh data but can never change the current page.
   */
  public applyStatePatch(
    patch: Record<string, any>,
    removedKeys: string[] = [],
    source: StateChangeSource = "服务回写",
    requestId: string = this.nextId("req"),
    componentInstanceKey?: string,
    allowedKeys?: Set<string> | null,
  ): StateChangeAction[] {
    const allowed = allowedKeys ?? null;
    const nextPatch: Record<string, any> = {};
    for (const [key, value] of Object.entries(patch || {})) {
      if (!allowed || allowed.has(key)) {
        nextPatch[key] = value;
      }
    }
    const actions = Object.keys(nextPatch).length
      ? this.updateState(nextPatch, source, requestId, componentInstanceKey, "medium")
      : [];
    for (const key of removedKeys || []) {
      if (allowed && !allowed.has(key)) {
        continue;
      }
      actions.push(
        ...this.replaceRootState(key, undefined, true, source, requestId, componentInstanceKey),
      );
    }
    return actions;
  }

  public writeComponentState(
    componentInstanceKey: string,
    partialState: Record<string, any>,
    source: StateChangeSource,
    requestId: string,
    riskLevel: RiskLevel = "low"
  ): StateChangeAction[] {
    return mclPerf.measure("state.writeComponentState", () => {
      const currentState = this.pageStore.componentStateMap[componentInstanceKey] ?? {};
      const nextState = { ...currentState };
      const actions: StateChangeAction[] = [];
      for (const { path, value } of this.collectWrites("", partialState)) {
        const oldValue = this.getByPath(nextState, path);
        this.setByPath(nextState, path, value);
        // 值未变化：不记录 action、不 bump 快照版本，重复输入不再触发整轮渲染
        if (this.isSameValue(oldValue, value)) {
          continue;
        }
        actions.push(
          this.recordAction(
            this.buildActionPath("componentStateMap", `${componentInstanceKey}.${path}`),
            oldValue,
            value,
            source,
            requestId,
            componentInstanceKey,
            riskLevel
          )
        );
      }
      this.pageStore.componentStateMap[componentInstanceKey] = nextState;
      if (actions.length > 0) {
        this.bumpSnapshot();
      }
      return actions;
    });
  }

  public pruneComponentState(activeInstanceKeys: Iterable<string>): void {
    const activeKeys = new Set(activeInstanceKeys);
    let changed = false;
    for (const instanceKey of Object.keys(this.pageStore.componentStateMap)) {
      if (!activeKeys.has(instanceKey)) {
        delete this.pageStore.componentStateMap[instanceKey];
        changed = true;
      }
    }
    if (changed) {
      this.bumpSnapshot();
    }
  }

  public recordRemoteDataSnapshot(requestId: string, payload: Record<string, any>): void {
    this.pageStore.remoteDataSnapshotMap[requestId] = this.clone(payload);
    this.mutationVersion += 1;
  }

  public markViewSnapshot(viewSnapshotId: string): void {
    this.pageStore.lastSuccessfulViewSnapshotId = viewSnapshotId;
  }

  public setLoopScope(scopeId: string, scopeData: any): void {
    this.pageStore.loopScopeMap[scopeId] = scopeData;
    this.mutationVersion += 1;
  }

  public getLoopScope(scopeId: string): any {
    return this.pageStore.loopScopeMap[scopeId];
  }

  public clear(): void {
    this.initialize(this.pageStore.contractVersion, {});
  }

  private applyRoots(
    nextState: Record<string, any>,
    context: WriteContext,
  ): StateChangeAction[] {
    const actions: StateChangeAction[] = [];
    const state = this.pageStore.pageState;
    for (const [key, value] of Object.entries(nextState)) {
      const existed = Object.prototype.hasOwnProperty.call(state, key);
      const current = state[key];
      // `runtime.initial_state` objects are usually re-created by every fetch.
      // Reference equality alone is not enough, but the deep comparison below is
      // allocation free and skips the entire (often huge) subtree when unchanged.
      if (current === value) {
        continue;
      }
      if (existed && isPlainObject(current) && isPlainObject(value)) {
        const changed = this.mergeObject(current, value, "", context);
        if (changed) {
          // The root object is merged in place, so the previous value cannot be
          // exposed without a copy. Debug traces only need the target path.
          actions.push(this.recordAction(key, undefined, value, context.source,
            context.requestId, context.componentInstanceKey, context.riskLevel));
        }
        continue;
      }
      if (existed && this.isSameValue(current, value)) {
        continue;
      }
      state[key] = this.storeValue(value, context.owned);
      actions.push(this.recordAction(key, current, value, context.source,
        context.requestId, context.componentInstanceKey, context.riskLevel));
    }
    return actions;
  }

  private mergeObject(
    target: Record<string, any>,
    source: Record<string, any>,
    path: string,
    context: WriteContext,
  ): boolean {
    let changed = false;
    for (const [key, value] of Object.entries(source)) {
      const current = target[key];
      if (current === value) {
        continue;
      }
      if (isPlainObject(current) && isPlainObject(value)) {
        changed = this.mergeObject(current, value, this.buildActionPath(path, key), context) || changed;
        continue;
      }
      if (this.isSameValue(current, value)) {
        continue;
      }
      target[key] = this.storeValue(value, context.owned);
      changed = true;
    }
    return changed;
  }

  private storeValue(value: any, owned: boolean): any {
    if (owned || !this.isCloneable(value)) {
      return value;
    }
    return this.clone(value);
  }

  private isCloneable(value: any): boolean {
    return Boolean(value) && typeof value === "object";
  }

  private createStore(
    contractVersion: string,
    initialState: Record<string, any>
  ): PageStateStoreSnapshot {
    return {
      snapshotId: this.nextSnapshotId(),
      contractVersion,
      pageState: this.clone(initialState),
      componentStateMap: {},
      loopScopeMap: {},
      remoteDataSnapshotMap: {},
    };
  }

  private recordAction(
    targetFieldPath: string,
    oldValue: any,
    newValue: any,
    source: StateChangeSource,
    requestId: string,
    componentInstanceKey?: string,
    riskLevel: RiskLevel = "low"
  ): StateChangeAction {
    const action: StateChangeAction = {
      actionId: this.nextId("act"),
      actionSource: source,
      targetFieldPath,
      oldValue,
      newValue,
      sourceComponentInstanceKey: componentInstanceKey,
      sourceRequestId: requestId,
      riskLevel,
      writeTime: new Date().toISOString(),
    };
    this.recentActionList.push(action);
    if (this.recentActionList.length > MAX_RECENT_ACTIONS) {
      this.recentActionList = this.recentActionList.slice(-MAX_RECENT_ACTIONS);
    }
    return action;
  }

  private collectWrites(prefix: string, value: any): Array<{ path: string; value: any }> {
    if (!isPlainObject(value)) {
      return [{ path: prefix, value }];
    }
    return Object.entries(value).flatMap(([key, childValue]) =>
      this.collectWrites(this.buildActionPath(prefix, key), childValue)
    );
  }

  private getByPath(target: Record<string, any>, path: string): any {
    if (!path) {
      return target;
    }
    return path.split(".").reduce<any>((current, segment) => current?.[segment], target);
  }

  private setByPath(target: Record<string, any>, path: string, value: any): void {
    const parts = path.split(".");
    const lastKey = parts.pop();
    if (!lastKey) {
      return;
    }
    let cursor: Record<string, any> = target;
    for (const part of parts) {
      cursor[part] = isPlainObject(cursor[part]) ? cursor[part] : {};
      cursor = cursor[part];
    }
    cursor[lastKey] = value;
  }

  /**
   * Structural equality without serialization. This is still O(size) for deep
   * values but allocates nothing, which is what makes it usable in the hot
   * write path for multi-hundred-KB data stores.
   */
  public isSameValue(a: any, b: any): boolean {
    if (a === b) {
      return true;
    }
    if (typeof a !== typeof b) {
      return false;
    }
    if (typeof a === "number" && Number.isNaN(a) && Number.isNaN(b)) {
      return true;
    }
    if (!a || !b || typeof a !== "object") {
      return false;
    }
    const aIsArray = Array.isArray(a);
    if (aIsArray !== Array.isArray(b)) {
      return false;
    }
    if (aIsArray) {
      if (a.length !== b.length) {
        return false;
      }
      for (let index = 0; index < a.length; index += 1) {
        if (!this.isSameValue(a[index], b[index])) {
          return false;
        }
      }
      return true;
    }
    if (!isPlainObject(a) || !isPlainObject(b)) {
      // Class instances (Date, Map, DOM nodes, ...) are compared by reference only.
      return false;
    }
    const aKeys = Object.keys(a);
    if (aKeys.length !== Object.keys(b).length) {
      return false;
    }
    for (const key of aKeys) {
      if (!Object.prototype.hasOwnProperty.call(b, key)) {
        return false;
      }
      if (!this.isSameValue(a[key], b[key])) {
        return false;
      }
    }
    return true;
  }

  private buildActionPath(prefix: string, key: string): string {
    return prefix ? `${prefix}.${key}` : key;
  }

  private clone<T>(value: T): T {
    return JSON.parse(JSON.stringify(value));
  }

  private bumpSnapshot(): void {
    this.pageStore.snapshotId = this.nextSnapshotId();
    this.mutationVersion += 1;
  }

  private nextSnapshotId(): string {
    this.snapshotSequence += 1;
    return `snap-${this.snapshotSequence}`;
  }

  private nextId(prefix: string): string {
    return `${prefix}-${Math.random().toString(16).slice(2, 10)}`;
  }
}
