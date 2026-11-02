import { PollManifest, PollRuntimeState } from "../types";

type PollTimer = ReturnType<typeof setTimeout>;

export class PollManager {
  private manifestMap = new Map<string, PollManifest>();
  private stateMap = new Map<string, PollRuntimeState>();
  private timerMap = new Map<string, PollTimer>();
  private inFlightMap = new Map<string, boolean>();
  private hiddenPausedSet = new Set<string>();

  constructor(
    private readonly executeTarget: (poll: PollManifest) => Promise<void>,
    private readonly shouldStop: (poll: PollManifest) => boolean
  ) {}

  public register(manifests: PollManifest[]): void {
    manifests.forEach((manifest) => {
      this.manifestMap.set(manifest.poll_name, manifest);
      this.stateMap.set(manifest.poll_name, {
        pollName: manifest.poll_name,
        targetMethod: manifest.target_method,
        intervalMs: manifest.interval_ms,
        status: manifest.auto_start ? "running" : "paused",
        consecutiveFailures: 0,
      });
      if (manifest.auto_start) {
        this.scheduleNext(manifest);
      }
    });
  }

  public start(pollName: string): void {
    const manifest = this.manifestMap.get(pollName);
    const state = this.stateMap.get(pollName);
    if (!manifest || !state) {
      return;
    }
    state.status = "running";
    this.hiddenPausedSet.delete(pollName);
    this.scheduleNext(manifest);
  }

  public pause(pollName: string): void {
    const state = this.stateMap.get(pollName);
    this.clearTimer(pollName);
    if (state && state.status !== "stopped") {
      state.status = "paused";
    }
  }

  public async runOnce(pollName: string): Promise<void> {
    const manifest = this.manifestMap.get(pollName);
    const state = this.stateMap.get(pollName);
    if (!manifest || !state) {
      return;
    }
    if (this.inFlightMap.get(pollName) && manifest.overlap_policy === "skip") {
      return;
    }
    this.inFlightMap.set(pollName, true);
    state.lastPollTime = new Date().toISOString();
    try {
      await this.executeTarget(manifest);
      state.consecutiveFailures = 0;
      state.lastErrorSummary = undefined;
      if (manifest.stop_condition === "target_state" && this.shouldStop(manifest)) {
        this.stop(pollName, "stopped");
        return;
      }
      if (state.status !== "paused") {
        state.status = "running";
      }
    } catch (error: any) {
      state.consecutiveFailures += 1;
      state.lastErrorSummary = error?.message ?? "Poll failed";
      if (state.consecutiveFailures >= manifest.max_failures) {
        this.stop(pollName, "error_stopped", state.lastErrorSummary);
        return;
      }
    } finally {
      this.inFlightMap.set(pollName, false);
    }
    if (state.status === "running") {
      this.scheduleNext(manifest);
    }
  }

  public handleVisibilityChange(hidden: boolean): void {
    this.manifestMap.forEach((manifest, pollName) => {
      if (!manifest.pause_when_hidden) {
        return;
      }
      if (hidden) {
        this.hiddenPausedSet.add(pollName);
        this.pause(pollName);
        return;
      }
      if (this.hiddenPausedSet.has(pollName)) {
        this.hiddenPausedSet.delete(pollName);
        this.start(pollName);
      }
    });
  }

  public getStateMap(): Record<string, PollRuntimeState> {
    return Array.from(this.stateMap.entries()).reduce<Record<string, PollRuntimeState>>(
      (result, [pollName, state]) => {
        result[pollName] = { ...state };
        return result;
      },
      {}
    );
  }

  public hasInFlightRequest(): boolean {
    return Array.from(this.inFlightMap.values()).some(Boolean);
  }

  public destroy(): void {
    Array.from(this.timerMap.keys()).forEach((pollName) => this.clearTimer(pollName));
    this.manifestMap.forEach((manifest) => {
      if (manifest.stop_condition === "page_destroy") {
        this.stop(manifest.poll_name, "stopped");
      }
    });
  }

  private scheduleNext(manifest: PollManifest): void {
    this.clearTimer(manifest.poll_name);
    this.timerMap.set(
      manifest.poll_name,
      setTimeout(() => {
        void this.runOnce(manifest.poll_name);
      }, manifest.interval_ms)
    );
  }

  private stop(pollName: string, status: PollRuntimeState["status"], errorSummary?: string): void {
    const state = this.stateMap.get(pollName);
    this.clearTimer(pollName);
    if (!state) {
      return;
    }
    state.status = status;
    state.lastErrorSummary = errorSummary;
  }

  private clearTimer(pollName: string): void {
    const timer = this.timerMap.get(pollName);
    if (timer) {
      clearTimeout(timer);
      this.timerMap.delete(pollName);
    }
  }
}
