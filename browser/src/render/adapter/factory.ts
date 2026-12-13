/**
 * Adapter factory.  DOM stays the default; `canvas`/`native` are explicit
 * opt-ins and never change the behaviour of an existing host configuration.
 */

import type { BrowserRenderSDKConfig } from "../../types";
import { DOMRendererAdapter, type RendererAdapter } from "../RendererAdapter";
import { CanvasRendererAdapter } from "./canvasAdapter";
import { NativeRendererAdapter } from "./nativeAdapter";

export function createRendererAdapter(config: BrowserRenderSDKConfig): RendererAdapter {
  switch (config.renderAdapterType) {
    case "canvas":
      return new CanvasRendererAdapter(config.rendererOptions?.canvas ?? {});
    case "native": {
      const surface = config.rendererOptions?.native?.surface;
      if (!surface) {
        throw new Error(
          "MCL-RENDER-004: renderAdapterType=native 需要 rendererOptions.native.surface（由原生壳提供）",
        );
      }
      return new NativeRendererAdapter({
        surface,
        width: config.rendererOptions?.native?.width,
        height: config.rendererOptions?.native?.height,
        dpr: config.rendererOptions?.native?.dpr,
      });
    }
    default:
      return new DOMRendererAdapter();
  }
}
