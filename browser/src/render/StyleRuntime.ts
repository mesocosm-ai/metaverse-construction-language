export class StyleRuntime {
  private styleElement: HTMLStyleElement | null = null;
  private currentNamespace = "";
  private defaultStyles: Record<string, Record<string, string>> = {
    container: {
      display: "flex",
      flexDirection: "column",
      boxSizing: "border-box",
      padding: "0"
    },
    text: {
      fontSize: "14px",
      color: "#333",
      fontFamily: "sans-serif"
    },
    button: {
      padding: "8px 16px",
      backgroundColor: "#1890ff",
      color: "#fff",
      border: "none",
      borderRadius: "4px",
      cursor: "pointer"
    }
  };

  public injectDefaultStyles(): void {
    // In a real browser environment, we might inject a <style> tag.
    // For this kernel, we apply inline styles as fallbacks during render.
  }

  public applyCompiledStyles(
    container: HTMLElement,
    pageNamespace?: string,
    cssText?: string,
  ): void {
    this.ensureStyleElementForContainer(container);

    if (this.currentNamespace && this.currentNamespace !== pageNamespace) {
      container.classList.remove(this.currentNamespace);
    }

    this.currentNamespace = pageNamespace || "";
    if (this.currentNamespace) {
      container.classList.add(this.currentNamespace);
    }

    if (!cssText) {
      this.removeStyleElement();
      return;
    }

    const styleElement = this.styleElement;
    if (!styleElement) {
      return;
    }

    if (styleElement.textContent !== cssText) {
      styleElement.textContent = cssText;
    }

  }

  public cleanup(container?: HTMLElement | null): void {
    if (container && this.currentNamespace) {
      container.classList.remove(this.currentNamespace);
    }
    this.currentNamespace = "";
    this.removeStyleElement();
  }

  public applyStyles(componentType: string, customStyles: Record<string, string>): Record<string, string> {
    // Style Fallback: Invalid style properties are dropped
    const safeCustomStyles: Record<string, string> = {};
    for (const [key, val] of Object.entries(customStyles)) {
      if (val !== null && val !== undefined && val !== "") {
        safeCustomStyles[key] = val;
      }
    }

    // 用户一旦定义了任何样式，SDK 默认样式整体失效（替换语义，而非逐字段合并兜底）。
    if (Object.keys(safeCustomStyles).length > 0) {
      return safeCustomStyles;
    }
    return { ...(this.defaultStyles[componentType] || this.defaultStyles.container) };
  }

  private removeStyleElement(): void {
    if (!this.styleElement) {
      return;
    }
    this.styleElement.remove();
    this.styleElement = null;
  }

  private ensureStyleElementForContainer(container: HTMLElement): void {
    const ownerDocument = container.ownerDocument;
    const currentOwner = this.styleElement?.ownerDocument ?? null;
    const isDetached = this.styleElement ? !this.styleElement.isConnected : false;
    if (this.styleElement && currentOwner === ownerDocument && !isDetached) {
      return;
    }
    this.removeStyleElement();
    this.styleElement = ownerDocument.createElement("style");
    this.styleElement.setAttribute("data-mcl-runtime-style", "true");
    ownerDocument.head.appendChild(this.styleElement);
  }
}
