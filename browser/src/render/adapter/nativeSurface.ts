/**
 * Native surface contract for Electron/desktop shells (T3 spike).
 *
 * The SDK owns layout, paint commands, hit testing, event semantics and state;
 * the host owns the window, text/graphics stack, input method, clipboard, file
 * picker, frame scheduling and the accessibility bridge.  A real Skia /
 * CoreGraphics implementation is intentionally out of scope: `RecordingNativeSurface`
 * proves the contract's minimal loop (text/box/button/list + scroll + input/IME)
 * without a native toolchain in this repository.
 */

import type { A11yNode, FontSpec, Rect } from "./types";
import { approximateCharWidth } from "./text";

export interface NativeInputRegion {
  key: string;
  rect: Rect;
  value: string;
  placeholder: string;
  disabled: boolean;
  multiline: boolean;
}

export interface NativeSurface {
  readonly width: number;
  readonly height: number;
  readonly scale: number;
  setSize(width: number, height: number, scale?: number): void;
  beginFrame(): void;
  endFrame(): void;
  save(): void;
  restore(): void;
  clipRect(rect: Rect): void;
  fillRect(rect: Rect, color: string, radius: number, alpha: number): void;
  strokeRect(rect: Rect, color: string, lineWidth: number, radius: number, alpha: number): void;
  fillText(text: string, x: number, y: number, font: FontSpec, color: string, alpha: number): void;
  measureText(text: string, font: FontSpec): number;
  setInputRegions(regions: NativeInputRegion[]): void;
  setA11yTree(tree: A11yNode[]): void;
}

export type HostInputEvent =
  | { type: "pointer"; x: number; y: number; phase: "down" | "up" | "click" }
  | { type: "wheel"; x: number; y: number; deltaX?: number; deltaY: number }
  | { type: "key"; key: string; shift?: boolean }
  | { type: "text"; text: string }
  | { type: "composition"; phase: "start" | "update" | "end"; text?: string }
  | { type: "resize"; width: number; height: number };

export interface NativeSurfaceOp {
  kind: "fillRect" | "strokeRect" | "fillText" | "clip" | "frame";
  rect?: Rect;
  text?: string;
  x?: number;
  y?: number;
  font?: FontSpec;
  color?: string;
  alpha?: number;
}

/** Headless native surface used by the spike and tests. */
export class RecordingNativeSurface implements NativeSurface {
  public readonly ops: NativeSurfaceOp[] = [];
  public inputRegions: NativeInputRegion[] = [];
  public a11yTree: A11yNode[] = [];
  private widthValue: number;
  private heightValue: number;
  private scaleValue: number;

  constructor(width = 1024, height = 768, scale = 1) {
    this.widthValue = width;
    this.heightValue = height;
    this.scaleValue = scale;
  }

  public get width(): number {
    return this.widthValue;
  }

  public get height(): number {
    return this.heightValue;
  }

  public get scale(): number {
    return this.scaleValue;
  }

  public setSize(width: number, height: number, scale = this.scaleValue): void {
    this.widthValue = width;
    this.heightValue = height;
    this.scaleValue = scale;
  }

  public beginFrame(): void {
    this.ops.push({ kind: "frame", text: "begin" });
  }

  public endFrame(): void {
    this.ops.push({ kind: "frame", text: "end" });
  }

  public save(): void {
    /* recording surface has no state stack beyond clip bookkeeping */
  }

  public restore(): void {
    /* no-op */
  }

  public clipRect(rect: Rect): void {
    this.ops.push({ kind: "clip", rect });
  }

  public fillRect(rect: Rect, color: string, _radius: number, alpha: number): void {
    this.ops.push({ kind: "fillRect", rect, color, alpha });
  }

  public strokeRect(rect: Rect, color: string, _lineWidth: number, _radius: number, alpha: number): void {
    this.ops.push({ kind: "strokeRect", rect, color, alpha });
  }

  public fillText(text: string, x: number, y: number, font: FontSpec, color: string, alpha: number): void {
    this.ops.push({ kind: "fillText", text, x, y, font, color, alpha });
  }

  public measureText(text: string, font: FontSpec): number {
    let width = 0;
    for (const char of text) width += approximateCharWidth(char, font);
    return width;
  }

  public setInputRegions(regions: NativeInputRegion[]): void {
    this.inputRegions = regions;
  }

  public setA11yTree(tree: A11yNode[]): void {
    this.a11yTree = tree;
  }

  public get texts(): string[] {
    return this.ops.filter((op) => op.kind === "fillText").map((op) => String(op.text));
  }

  public reset(): void {
    this.ops.length = 0;
  }
}
