import {
  type RenderHostConfig,
  type RenderHostLifecycleEvent,
  type RenderHostSnapshot,
  type RenderViewportContract,
} from "../types";

const HOST_DOCUMENT_STYLE = `
html, body {
  margin: 0;
  padding: 0;
  width: 100%;
  height: 100%;
  min-width: 100%;
  min-height: 100%;
  overflow-x: auto;
  overflow-y: auto;
  background: transparent;
}
body {
  font-family: Arial, sans-serif;
  overscroll-behavior: contain;
}
*, *::before, *::after {
  box-sizing: border-box;
}
img, video, svg, canvas {
  max-width: 100%;
}
#mcl-runtime-host-root {
  min-width: 100%;
  min-height: 100%;
  background: transparent;
}
#mcl-runtime-host-root,
#mcl-runtime-host-root > *,
#mcl-runtime-host-root > .mcl-root,
#mcl-runtime-host-root > page,
#mcl-runtime-host-root > [data-mcl-component="page"] {
  margin: 0 !important;
  border: 0 !important;
  outline: none !important;
  box-shadow: none !important;
}
#mcl-runtime-host-root > *,
#mcl-runtime-host-root > .mcl-root,
#mcl-runtime-host-root > page,
#mcl-runtime-host-root > [data-mcl-component="page"] {
  background: transparent !important;
  background-image: none !important;
  background-clip: border-box !important;
}
#mcl-runtime-host-root > .mcl-root,
#mcl-runtime-host-root > page,
#mcl-runtime-host-root > [data-mcl-component="page"] {
  width: 100% !important;
  min-width: 100% !important;
  min-height: 100% !important;
  padding: 0 !important;
}
`;

const nowIso = (): string => new Date().toISOString();

export class IframeRenderHost {
  private readonly hostId = `host-${Math.random().toString(16).slice(2, 10)}`;
  private readonly config: RenderHostConfig;
  private readonly emitEvent?: (event: RenderHostLifecycleEvent) => void;
  private iframe: HTMLIFrameElement | null = null;
  private root: HTMLDivElement | null = null;
  private snapshot: RenderHostSnapshot;
  // The viewport contract is re-synced on every resize measurement. Writing the
  // same styles again invalidates style for the whole host document, so remember
  // what was applied last.
  private appliedViewportSignature = "";

  constructor(
    config: RenderHostConfig = {},
    emitEvent?: (event: RenderHostLifecycleEvent) => void,
  ) {
    this.config = config;
    this.emitEvent = emitEvent;
    this.snapshot = {
      hostId: this.hostId,
      hostType: "iframe",
      state: "creating",
      viewport: null,
      backgroundColor: config.backgroundColor,
    };
  }

  public mount(container: HTMLElement): HTMLElement {
    const ownerDocument = container.ownerDocument;
    const iframe = ownerDocument.createElement("iframe");

    this.destroy();
    this.snapshot = {
      ...this.snapshot,
      state: "creating",
      errorMessage: undefined,
    };
    this.dispatch("host-created");

    iframe.setAttribute("title", "MCL Runtime Host");
    iframe.setAttribute("data-mcl-render-host", "iframe");
    iframe.style.display = "block";
    iframe.style.width = "100%";
    iframe.style.height = "100%";
    iframe.style.border = "0";
    iframe.style.background = "transparent";
    iframe.setAttribute("scrolling", "yes");
    iframe.setAttribute("allowTransparency", "true");

    container.replaceChildren(iframe);

    const hostDocument = iframe.contentDocument;
    if (!hostDocument) {
      this.fail("Unable to initialize iframe document.");
    }

    hostDocument.open();
    hostDocument.write(
      `<!doctype html><html><head><meta charset="utf-8" /><style>${HOST_DOCUMENT_STYLE}</style></head><body><div id="mcl-runtime-host-root"></div></body></html>`,
    );
    hostDocument.close();

    const root = hostDocument.getElementById("mcl-runtime-host-root");
    if (!root || root.tagName !== "DIV") {
      this.fail("Unable to create iframe mount root.");
    }

    this.iframe = iframe;
    this.root = root as HTMLDivElement;
    this.appliedViewportSignature = "";
    this.snapshot = {
      ...this.snapshot,
      state: "ready",
      errorMessage: undefined,
    };
    this.applyViewport(this.snapshot.viewport);
    this.dispatch("document-ready");
    return this.root;
  }

  public syncViewport(viewport: RenderViewportContract): void {
    this.snapshot = {
      ...this.snapshot,
      viewport: { ...viewport },
      lastSyncAt: viewport.lastSyncedAt,
    };
    this.applyViewport(viewport);
    this.dispatch("viewport-synced");
  }

  public getSnapshot(): RenderHostSnapshot {
    return {
      ...this.snapshot,
      viewport: this.snapshot.viewport ? { ...this.snapshot.viewport } : null,
    };
  }

  public destroy(): void {
    if (this.iframe?.parentNode) {
      this.iframe.parentNode.removeChild(this.iframe);
    }
    this.iframe = null;
    this.root = null;
    this.snapshot = {
      ...this.snapshot,
      state: "destroyed",
    };
    this.dispatch("host-destroyed");
  }

  private applyViewport(viewport: RenderViewportContract | null): void {
    if (!this.root) {
      return;
    }
    const signature = [
      viewport?.viewportWidth ?? 0,
      viewport?.viewportHeight ?? 0,
      viewport?.currentRunMode ?? "",
      viewport?.allowInternalScroll === false ? "0" : "1",
      viewport?.lastSyncedAt ?? "",
      this.config.scrollOwner ?? "",
      this.config.minContentWidth ?? 0,
    ].join("|");
    if (signature === this.appliedViewportSignature) {
      return;
    }
    this.appliedViewportSignature = signature;
    const hostDocument = this.root.ownerDocument;
    const html = hostDocument.documentElement;
    const body = hostDocument.body;
    const backgroundColor = "transparent";
    const minContentWidth = Math.max(this.config.minContentWidth || 0, 0);
    const minVisualHeight = Math.max(viewport?.viewportHeight || 0, 0);
    const overflowValue =
      this.config.scrollOwner === "workspace-outer"
        ? "hidden"
        : viewport?.allowInternalScroll === false
          ? "hidden"
          : "auto";

    html.style.setProperty("--mcl-host-bg", backgroundColor);
    html.style.backgroundColor = backgroundColor;
    html.style.overflowX = overflowValue;
    html.style.overflowY = overflowValue;
    html.style.minWidth = "100%";
    html.style.minHeight = "100%";
    body.style.backgroundColor = backgroundColor;
    body.style.overflowX = overflowValue;
    body.style.overflowY = overflowValue;
    body.style.minWidth = "100%";
    body.style.minHeight = "100%";

    this.root.style.width = "100%";
    this.root.style.maxWidth = "100%";
    this.root.style.minWidth = "100%";
    this.root.style.minHeight = `${Math.max(minVisualHeight, 1)}px`;
    this.root.style.backgroundColor = backgroundColor;

    if (minContentWidth > 0) {
      this.root.style.minWidth = `min(100%, ${minContentWidth}px)`;
    }

    if (viewport) {
      this.root.dataset.mclViewportWidth = String(viewport.viewportWidth);
      this.root.dataset.mclViewportHeight = String(viewport.viewportHeight);
      this.root.dataset.mclRunMode = viewport.currentRunMode;
      this.root.dataset.mclLastSyncedAt = viewport.lastSyncedAt;
    }
  }

  private fail(message: string): never {
    this.snapshot = {
      ...this.snapshot,
      state: "error",
      errorMessage: message,
    };
    this.dispatch("host-error");
    throw new Error(message);
  }

  private dispatch(eventName: RenderHostLifecycleEvent["eventName"]): void {
    this.emitEvent?.({
      eventName,
      hostSnapshot: this.getSnapshot(),
      occurredAt: nowIso(),
    });
  }
}
