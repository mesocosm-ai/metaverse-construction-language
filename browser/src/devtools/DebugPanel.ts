import { BrowserRenderHandle } from "../types";

export interface DebugPanelConfig {
    container: HTMLElement;
    renderHandle: BrowserRenderHandle;
}

export class DebugPanel {
    private container: HTMLElement;
    private renderHandle: BrowserRenderHandle;
    private rootElement: HTMLElement;
    
    constructor(config: DebugPanelConfig) {
        this.container = config.container;
        this.renderHandle = config.renderHandle;
        this.rootElement = document.createElement("div");
        this.rootElement.className = "mcl-debug-panel";
        this.rootElement.style.cssText = `
            position: fixed;
            bottom: 0;
            right: 0;
            width: 400px;
            height: 300px;
            background: #f8f9fa;
            border-top-left-radius: 8px;
            box-shadow: -2px -2px 10px rgba(0,0,0,0.1);
            display: flex;
            flex-direction: column;
            font-family: monospace;
            z-index: 9999;
            overflow: hidden;
        `;
        this.container.appendChild(this.rootElement);
        this.render();
    }
    
    public update() {
        this.render();
    }
    
    private render() {
        this.rootElement.innerHTML = "";
        
        const header = document.createElement("div");
        header.style.cssText = "padding: 8px; background: #343a40; color: white; font-weight: bold;";
        header.innerText = "MCL Debug Panel";
        
        const content = document.createElement("div");
        content.style.cssText = "padding: 8px; overflow-y: auto; flex: 1;";
        
        const diagnostics = this.renderHandle.getDiagnosticsList() || [];
        const snapshot = this.renderHandle.getSnapshot() || {};
        const traceList = snapshot.traceList || [];
        const latestTrace = traceList[traceList.length - 1];
        
        content.innerHTML = `
            <div>
                <strong>Status:</strong> ${snapshot.uiState || 'Unknown'}
            </div>
            <div>
                <strong>Snapshot ID:</strong> ${snapshot.snapshotId || snapshot.snapshot_id || 'N/A'}
            </div>
            <div>
                <strong>Bindings:</strong> ${(snapshot.bindingGraph || []).length}
            </div>
            <div>
                <strong>Latest Trace:</strong> ${latestTrace ? latestTrace.requestId : 'N/A'}
            </div>
            <div>
                <strong>Diagnostics (${diagnostics.length}):</strong>
                <ul style="margin: 4px 0; padding-left: 20px;">
                    ${diagnostics.map(d => `<li style="color: ${d.severity === 'Error' ? 'red' : (d.severity === 'Warning' ? 'orange' : 'black')}">${d.code}: ${d.message}</li>`).join('')}
                </ul>
            </div>
            <div>
                <strong>Latest Patches:</strong> ${(snapshot.latestRenderPatchList || []).length}
            </div>
            <div>
                <button id="mcl-debug-copy-btn" style="margin-top: 8px; padding: 4px 8px; cursor: pointer;">Copy Snapshot JSON</button>
            </div>
        `;
        
        this.rootElement.appendChild(header);
        this.rootElement.appendChild(content);
        
        const copyBtn = this.rootElement.querySelector("#mcl-debug-copy-btn");
        if (copyBtn) {
            copyBtn.addEventListener("click", () => {
                navigator.clipboard.writeText(JSON.stringify(snapshot, null, 2)).then(() => {
                    alert("Snapshot copied to clipboard!");
                });
            });
        }
    }
    
    public destroy() {
        if (this.rootElement.parentNode) {
            this.rootElement.parentNode.removeChild(this.rootElement);
        }
    }
}
