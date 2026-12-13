/**
 * 2D surface contract for the Canvas adapter.
 *
 * A browser host uses `DomCanvasSurface` (a real `<canvas>` 2D context);
 * tests/benchmarks inject `RecordingSurface` so they run headless without a
 * native canvas implementation.  Both speak the same tiny interface, so the
 * adapter never depends on jsdom having a 2D context.
 */

import type { FontSpec, Rect } from "./types";
import type { PaintSurface } from "./paint";
import { type TextMeasurer, ApproximateTextMeasurer, fontString } from "./text";

export interface Canvas2DSurface extends PaintSurface, TextMeasurer {
  readonly width: number;
  readonly height: number;
  readonly dpr: number;
  setSize(width: number, height: number, dpr?: number): void;
  clear(): void;
}

export interface RecordedSurfaceOp {
  kind: "save" | "restore" | "clip" | "fillRect" | "strokeRect" | "fillText" | "clear";
  rect?: Rect;
  color?: string;
  radius?: number;
  alpha?: number;
  text?: string;
  x?: number;
  y?: number;
  font?: FontSpec;
}

/**
 * Deterministic recording surface.  It records the paint commands and uses the
 * approximate metrics, which keeps jsdom tests and benchmarks reproducible.
 */
export class RecordingSurface implements Canvas2DSurface {
  public readonly ops: RecordedSurfaceOp[] = [];
  private widthValue: number;
  private heightValue: number;
  private dprValue: number;
  private readonly measurer = new ApproximateTextMeasurer();

  constructor(width = 1024, height = 768, dpr = 1) {
    this.widthValue = width;
    this.heightValue = height;
    this.dprValue = dpr;
  }

  public get width(): number {
    return this.widthValue;
  }

  public get height(): number {
    return this.heightValue;
  }

  public get dpr(): number {
    return this.dprValue;
  }

  public setSize(width: number, height: number, dpr = this.dprValue): void {
    this.widthValue = Math.max(1, Math.round(width));
    this.heightValue = Math.max(1, Math.round(height));
    this.dprValue = dpr;
  }

  public clear(): void {
    // A clear starts a new frame; keeping old ops would make `texts` report
    // content that is no longer painted.
    this.ops.length = 0;
    this.ops.push({ kind: "clear" });
  }

  public save(): void {
    this.ops.push({ kind: "save" });
  }

  public restore(): void {
    this.ops.push({ kind: "restore" });
  }

  public clipRect(rect: Rect): void {
    this.ops.push({ kind: "clip", rect });
  }

  public fillRect(rect: Rect, color: string, radius: number, alpha: number): void {
    this.ops.push({ kind: "fillRect", rect, color, radius, alpha });
  }

  public strokeRect(rect: Rect, color: string, lineWidth: number, radius: number, alpha: number): void {
    this.ops.push({ kind: "strokeRect", rect, color, radius, alpha, font: undefined });
    void lineWidth;
  }

  public fillText(text: string, x: number, y: number, font: FontSpec, color: string, alpha: number): void {
    this.ops.push({ kind: "fillText", text, x, y, font, color, alpha });
  }

  public measureText(text: string, font: FontSpec): number {
    return this.measurer.measure(text, font);
  }

  public measure(text: string, font: FontSpec): number {
    return this.measureText(text, font);
  }

  /** All painted text, in paint order (test helper). */
  public get texts(): string[] {
    return this.ops.filter((op) => op.kind === "fillText").map((op) => String(op.text));
  }

  public get fillCount(): number {
    return this.ops.filter((op) => op.kind === "fillRect").length;
  }

  public reset(): void {
    this.ops.length = 0;
  }
}

/** Real browser surface backed by a `<canvas>` element. */
export class DomCanvasSurface implements Canvas2DSurface {
  public readonly canvas: HTMLCanvasElement;
  private context: CanvasRenderingContext2D;
  private widthValue: number;
  private heightValue: number;
  private dprValue: number;

  constructor(canvas: HTMLCanvasElement, width = 1024, height = 768, dpr = 1) {
    this.canvas = canvas;
    const context = canvas.getContext("2d");
    if (!context) {
      throw new Error("MCL-RENDER-005: canvas 2d context unavailable");
    }
    this.context = context;
    this.widthValue = width;
    this.heightValue = height;
    this.dprValue = dpr;
    this.setSize(width, height, dpr);
  }

  public get width(): number {
    return this.widthValue;
  }

  public get height(): number {
    return this.heightValue;
  }

  public get dpr(): number {
    return this.dprValue;
  }

  public setSize(width: number, height: number, dpr = this.dprValue): void {
    this.widthValue = Math.max(1, Math.round(width));
    this.heightValue = Math.max(1, Math.round(height));
    this.dprValue = dpr;
    this.canvas.width = Math.max(1, Math.round(this.widthValue * dpr));
    this.canvas.height = Math.max(1, Math.round(this.heightValue * dpr));
    this.canvas.style.width = `${this.widthValue}px`;
    this.canvas.style.height = `${this.heightValue}px`;
    if (typeof this.context.setTransform === "function") {
      this.context.setTransform(dpr, 0, 0, dpr, 0, 0);
    }
    this.context.textBaseline = "top";
  }

  public clear(): void {
    this.context.clearRect(0, 0, this.widthValue, this.heightValue);
  }

  public save(): void {
    this.context.save();
  }

  public restore(): void {
    this.context.restore();
  }

  public clipRect(rect: Rect): void {
    this.context.beginPath();
    this.context.rect(rect.x, rect.y, rect.width, rect.height);
    this.context.clip();
  }

  public fillRect(rect: Rect, color: string, radius: number, alpha: number): void {
    this.context.globalAlpha = alpha;
    this.context.fillStyle = color;
    this.roundRectPath(rect, radius);
    this.context.fill();
  }

  public strokeRect(rect: Rect, color: string, lineWidth: number, radius: number, alpha: number): void {
    this.context.globalAlpha = alpha;
    this.context.strokeStyle = color;
    this.context.lineWidth = lineWidth;
    this.roundRectPath(rect, radius);
    this.context.stroke();
  }

  public fillText(text: string, x: number, y: number, font: FontSpec, color: string, alpha: number): void {
    this.context.globalAlpha = alpha;
    this.context.fillStyle = color;
    this.context.font = fontString(font);
    this.context.textBaseline = "top";
    this.context.fillText(text, x, y);
  }

  public measureText(text: string, font: FontSpec): number {
    this.context.font = fontString(font);
    const metrics = this.context.measureText(text);
    return typeof metrics?.width === "number" ? metrics.width : 0;
  }

  public measure(text: string, font: FontSpec): number {
    return this.measureText(text, font);
  }

  private roundRectPath(rect: Rect, radius: number): void {
    const context = this.context;
    context.beginPath();
    if (radius > 0 && typeof (context as any).roundRect === "function") {
      (context as any).roundRect(rect.x, rect.y, rect.width, rect.height, radius);
      return;
    }
    context.rect(rect.x, rect.y, rect.width, rect.height);
  }
}
