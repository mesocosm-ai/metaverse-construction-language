import { UIState } from "../types";

export class FallbackRenderManager {
  private currentState: UIState = "Loading";
  private lastSuccessfulSnapshot: any = null;

  public transitionTo(state: UIState): void {
    this.currentState = state;
  }

  public getCurrentState(): UIState {
    return this.currentState;
  }

  public saveSnapshot(snapshot: any): void {
    this.lastSuccessfulSnapshot = JSON.parse(JSON.stringify(snapshot));
  }

  public getFallbackSnapshot(): any {
    return this.lastSuccessfulSnapshot;
  }

  public renderEmptyState(): any {
    return {
      tag: "div",
      styles: { padding: "20px", textAlign: "center", color: "#999" },
      children: ["No data available"]
    };
  }

  public renderErrorState(error: any): any {
    return {
      tag: "div",
      styles: { padding: "20px", backgroundColor: "#fff2f0", border: "1px solid #ffccc7", color: "#cf1322" },
      children: [
        { tag: "h3", children: ["Rendering Error"] },
        { tag: "p", children: [error.message || "Unknown error occurred."] },
        this.lastSuccessfulSnapshot ? {
          tag: "div",
          styles: { marginTop: "10px", opacity: "0.6" },
          children: ["Showing last successful snapshot...", this.lastSuccessfulSnapshot]
        } : null
      ].filter(Boolean)
    };
  }

  public renderPartialState(_fallbackMessage: string, content: any): any {
    return content;
  }
}
