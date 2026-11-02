export interface DiffItem {
    category: string;
    path: string;
    expected: any;
    actual: any;
    is_blocking: boolean;
}

export interface ConsistencyReport {
    report_id: string;
    contract_version: string;
    total_cases: number;
    passed_cases: number;
    allowed_diffs: number;
    blocking_diffs: number;
    diff_items: DiffItem[];
    failure_reasons: string[];
    is_release_allowed: boolean;
}

export class DiffViewer {
    private container: HTMLElement;
    
    constructor(container: HTMLElement) {
        this.container = container;
    }
    
    public renderReport(report: ConsistencyReport) {
        this.container.innerHTML = "";
        
        const wrapper = document.createElement("div");
        wrapper.className = "mcl-diff-viewer";
        wrapper.style.cssText = "font-family: sans-serif; padding: 16px; border: 1px solid #ddd; border-radius: 4px;";
        
        const headerColor = report.is_release_allowed ? "green" : "red";
        
        wrapper.innerHTML = `
            <h2 style="color: ${headerColor}; margin-top: 0;">Consistency Report: ${report.is_release_allowed ? "PASSED" : "FAILED"}</h2>
            <div style="margin-bottom: 16px;">
                <div><strong>Contract Version:</strong> ${report.contract_version}</div>
                <div><strong>Total Cases:</strong> ${report.total_cases}</div>
                <div><strong>Passed Cases:</strong> ${report.passed_cases}</div>
                <div><strong>Allowed Diffs:</strong> ${report.allowed_diffs}</div>
                <div><strong>Blocking Diffs:</strong> ${report.blocking_diffs}</div>
            </div>
            
            ${report.failure_reasons.length > 0 ? `
                <div style="margin-bottom: 16px; padding: 8px; background: #fee; border-left: 4px solid red;">
                    <strong>Failure Reasons:</strong>
                    <ul style="margin: 4px 0; padding-left: 20px;">
                        ${report.failure_reasons.map(r => `<li>${r}</li>`).join('')}
                    </ul>
                </div>
            ` : ''}
            
            ${report.diff_items.length > 0 ? `
                <h3>Differences</h3>
                <table style="width: 100%; border-collapse: collapse;">
                    <thead>
                        <tr style="background: #f5f5f5; text-align: left;">
                            <th style="padding: 8px; border: 1px solid #ddd;">Category</th>
                            <th style="padding: 8px; border: 1px solid #ddd;">Path</th>
                            <th style="padding: 8px; border: 1px solid #ddd;">Expected</th>
                            <th style="padding: 8px; border: 1px solid #ddd;">Actual</th>
                            <th style="padding: 8px; border: 1px solid #ddd;">Blocking</th>
                        </tr>
                    </thead>
                    <tbody>
                        ${report.diff_items.map(diff => `
                            <tr style="background: ${diff.is_blocking ? '#fff0f0' : 'white'};">
                                <td style="padding: 8px; border: 1px solid #ddd;">${diff.category}</td>
                                <td style="padding: 8px; border: 1px solid #ddd;">${diff.path}</td>
                                <td style="padding: 8px; border: 1px solid #ddd;"><pre style="margin:0;">${JSON.stringify(diff.expected)}</pre></td>
                                <td style="padding: 8px; border: 1px solid #ddd;"><pre style="margin:0;">${JSON.stringify(diff.actual)}</pre></td>
                                <td style="padding: 8px; border: 1px solid #ddd;">${diff.is_blocking ? 'Yes' : 'No'}</td>
                            </tr>
                        `).join('')}
                    </tbody>
                </table>
            ` : ''}
        `;
        
        this.container.appendChild(wrapper);
    }
}
