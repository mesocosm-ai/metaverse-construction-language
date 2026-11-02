/**
 * Lightweight, opt-in performance recorder for the browser runtime.
 *
 * The runtime renders on the main thread, so every avoidable millisecond counts.
 * Instrumentation must therefore cost (almost) nothing when it is disabled:
 * `measure()` returns the wrapped call directly without touching the clock.
 *
 * Enable it with any of:
 * - `globalThis.__MCL_RENDER_DEBUG__ = true`
 * - `globalThis.__MCL_PERF__ = true`
 * - `localStorage.setItem("mcl.perf", "1")`
 *
 * Read the summary from `window.__MCL_PERF_REPORT__` (installed automatically
 * when running in a browser document).
 */

export interface PerfBucket {
  count: number;
  totalMs: number;
  maxMs: number;
  lastMs: number;
}

export interface PerfSnapshot {
  enabled: boolean;
  counters: Record<string, number>;
  buckets: Record<string, PerfBucket>;
}

type PerfGlobal = typeof globalThis & {
  __MCL_RENDER_DEBUG__?: boolean;
  __MCL_PERF__?: boolean;
  __MCL_PERF_REPORT__?: unknown;
};

const now = (): number =>
  typeof performance !== "undefined" && typeof performance.now === "function"
    ? performance.now()
    : Date.now();

export class PerfRecorder {
  private enabledFlag = false;
  private readonly bucketMap = new Map<string, PerfBucket>();
  private readonly counterMap = new Map<string, number>();

  constructor() {
    this.enabledFlag = this.detectEnabled();
    this.installGlobalHandle();
  }

  public get enabled(): boolean {
    return this.enabledFlag;
  }

  /** Re-read the global flags (useful after toggling the debug switch at runtime). */
  public refresh(): boolean {
    this.enabledFlag = this.detectEnabled();
    return this.enabledFlag;
  }

  public enable(value = true): void {
    this.enabledFlag = value;
  }

  public measure<T>(label: string, operation: () => T): T {
    if (!this.enabledFlag) {
      return operation();
    }
    const startedAt = now();
    try {
      return operation();
    } finally {
      this.record(label, now() - startedAt);
    }
  }

  public record(label: string, elapsedMs: number): void {
    if (!this.enabledFlag) return;
    const bucket = this.bucketMap.get(label) ?? {
      count: 0,
      totalMs: 0,
      maxMs: 0,
      lastMs: 0,
    };
    bucket.count += 1;
    bucket.totalMs += elapsedMs;
    bucket.maxMs = Math.max(bucket.maxMs, elapsedMs);
    bucket.lastMs = elapsedMs;
    this.bucketMap.set(label, bucket);
  }

  public increment(counter: string, by = 1): void {
    if (!this.enabledFlag) return;
    this.counterMap.set(counter, (this.counterMap.get(counter) ?? 0) + by);
  }

  public snapshot(): PerfSnapshot {
    return {
      enabled: this.enabledFlag,
      counters: Object.fromEntries(this.counterMap.entries()),
      buckets: Object.fromEntries(
        Array.from(this.bucketMap.entries()).map(([label, bucket]) => [
          label,
          {
            ...bucket,
            avgMs: bucket.count > 0 ? bucket.totalMs / bucket.count : 0,
          },
        ]),
      ),
    };
  }

  public reset(): void {
    this.bucketMap.clear();
    this.counterMap.clear();
  }

  private detectEnabled(): boolean {
    const scope = globalThis as PerfGlobal;
    if (scope.__MCL_RENDER_DEBUG__ || scope.__MCL_PERF__) {
      return true;
    }
    try {
      if (typeof localStorage !== "undefined" && localStorage.getItem("mcl.perf") === "1") {
        return true;
      }
    } catch {
      // Storage can be unavailable (private mode / sandboxed iframe).
    }
    return false;
  }

  private installGlobalHandle(): void {
    const scope = globalThis as PerfGlobal;
    if (scope.__MCL_PERF_REPORT__ !== undefined) {
      return;
    }
    scope.__MCL_PERF_REPORT__ = {
      snapshot: () => this.snapshot(),
      reset: () => this.reset(),
      enable: (value = true) => this.enable(value),
    };
  }
}

export const mclPerf = new PerfRecorder();
