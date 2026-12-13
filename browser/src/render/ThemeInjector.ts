import { COMPONENT_STYLES } from './componentStyles';

export class ThemeInjector {
  static inject(container: HTMLElement) {
    // 注入全局黑白灰极简 CSS 变量
    const styleId = "mcl-v2-theme-vars";
    const ownerDocument = container.ownerDocument;
    if (!ownerDocument.getElementById(styleId)) {
      const styleEl = ownerDocument.createElement("style");
      styleEl.id = styleId;
      styleEl.textContent = `
        :root {
          --mcl-bg: #ffffff;
          --mcl-text-main: #111111;
          --mcl-text-muted: #888888;
          --mcl-border: #e0e0e0;
          --mcl-border-focus: #333333;
          --mcl-surface: #f5f5f5;
          --mcl-interactive: #000000;
          --mcl-interactive-hover: #333333;
          --mcl-danger: #c62828;
          --mcl-success: #2e7d32;
          --mcl-warning: #b26a00;
          --mcl-info: #1f6feb;
          --mcl-radius: 6px;
          --mcl-focus-ring: #333333;
          --mcl-overlay: rgba(0, 0, 0, 0.45);
          --mcl-shadow: 0 12px 32px rgba(0, 0, 0, 0.18);
          --mcl-z-overlay: 1000;
          --mcl-z-tooltip: 900;
        }
        .mcl-root {
          background-color: transparent;
          color: var(--mcl-text-main);
          font-family: system-ui, -apple-system, sans-serif;
          width: 100%;
          height: 100%;
          min-height: 100%;
          box-sizing: border-box;
          overflow: visible;
        }

        /* 基础组件默认样式，提供最低优先级外观，确保可被用户 MCL 样式覆盖 */
        :where(.mcl-builtin-img-fallback:not([data-mcl-user-styled])) {
          background-color: var(--mcl-surface);
          display: flex;
          align-items: center;
          justify-content: center;
          min-height: 100px;
          min-width: 100px;
        }
        
        :where(.mcl-builtin-video-fallback:not([data-mcl-user-styled])) {
          background-color: #000000;
          display: flex;
          align-items: center;
          justify-content: center;
          min-height: 200px;
        }

        :where(.mcl-builtin-chart-fallback:not([data-mcl-user-styled])) {
          border-collapse: collapse;
          width: 100%;
        }

        :where(.mcl-builtin-chart-container:not([data-mcl-user-styled])) {
          width: 100%;
          height: 240px;
          min-height: 240px;
        }

        :where(.mcl-builtin-button:not([data-mcl-user-styled])) {
          background-color: var(--mcl-interactive, #111111);
          color: #ffffff;
          appearance: none;
          -webkit-appearance: none;
          border: none;
          border-radius: 4px;
          display: inline-flex;
          align-items: center;
          justify-content: center;
          box-sizing: border-box;
          padding: 8px 16px;
          min-width: 96px;
          white-space: nowrap;
          cursor: pointer;
        }

        :where(.mcl-builtin-button:not([data-mcl-user-styled])):disabled {
          opacity: 0.6;
          cursor: not-allowed;
        }

        :where(.mcl-builtin-link_button:not([data-mcl-user-styled])) {
          color: var(--mcl-text-main, #111111);
          text-decoration: underline;
          cursor: pointer;
        }

        :where(.mcl-builtin-input:not([data-mcl-user-styled])),
        :where(.mcl-builtin-text_input:not([data-mcl-user-styled])) {
          border: 1px solid var(--mcl-border, #e0e0e0);
          height: 36px;
          padding: 0 8px;
        }

        :where(.mcl-builtin-textarea:not([data-mcl-user-styled])) {
          width: 100%;
          min-height: 160px;
          box-sizing: border-box;
          border: 1px solid var(--mcl-border, #e0e0e0);
          padding: 12px;
          resize: vertical;
          white-space: pre-wrap;
          overflow-wrap: anywhere;
          overflow-y: auto;
        }

        :where(.mcl-builtin-select:not([data-mcl-user-styled])) {
          border: 1px solid var(--mcl-border, #e0e0e0);
          height: 36px;
        }

        :where(.mcl-builtin-upload:not([data-mcl-user-styled])) {
          border: 1px dashed var(--mcl-border, #e0e0e0);
          padding: 20px;
          text-align: center;
        }

        :where(.mcl-builtin-upload [data-mcl-upload-status]) {
          display: block;
          margin-top: 8px;
          font-size: 12px;
          color: var(--mcl-text-secondary, #666666);
        }

        :where(.mcl-builtin-upload [data-mcl-upload-status][data-state="error"]) {
          color: var(--mcl-danger, #c62828);
        }

        :where(.mcl-builtin-upload [data-mcl-upload-status][data-state="success"]) {
          color: var(--mcl-success, #2e7d32);
        }

        /* markdown 组件内正文基准字号（零特异性，可被用户 MCL 样式覆盖）
           显式锚定，避免依赖宿主/空间继承值不同导致正文与表格字号不协调
           注意：markdown 的容器/内层排版（标题、表格、代码、链接）是结构化内容默认，
           不参与 data-mcl-user-styled 整体禁用——它们必须始终生效，否则表格框线等会丢失 */
        :where(.mcl-markdown-container) {
          font-size: 13px;
        }

        /* 标题层级字号：所有标题 ≥ 正文字号，保证加大正文不会压过标题 */
        :where(.mcl-markdown-container h1) { font-size: 2em; }
        :where(.mcl-markdown-container h2) { font-size: 1.6em; }
        :where(.mcl-markdown-container h3) { font-size: 1.35em; }
        :where(.mcl-markdown-container h4) { font-size: 1.15em; }
        :where(.mcl-markdown-container h5) { font-size: 1.05em; }
        :where(.mcl-markdown-container h6) { font-size: 1em; }

        /* markdown 组件内 GFM 表格默认样式（零特异性，可被用户 MCL 样式覆盖）
           表格 HTML 由 marked(gfm) 生成 + DOMPurify 放行，此层补充视觉样式
           字号继承容器基准（13px），与正文（含加粗）保持一致 */
        :where(.mcl-markdown-container table) {
          border-collapse: collapse;
          border-spacing: 0;
          width: max-content;
          max-width: 100%;
          display: block;
          overflow-x: auto;
          margin: 0 0 1rem 0;
          line-height: 1.5;
        }

        :where(.mcl-markdown-container th),
        :where(.mcl-markdown-container td) {
          border: 1px solid var(--mcl-border, #e0e0e0);
          padding: 6px 12px;
          text-align: left;
          vertical-align: top;
          white-space: normal;
        }

        :where(.mcl-markdown-container thead th) {
          background-color: var(--mcl-surface, #f5f5f5);
          font-weight: 600;
          color: var(--mcl-text-main, #111111);
        }

        :where(.mcl-markdown-container tbody tr:nth-child(even)) {
          background-color: color-mix(in srgb, var(--mcl-surface, #f5f5f5) 50%, transparent);
        }

        :where(.mcl-markdown-container tbody tr:hover) {
          background-color: var(--mcl-surface, #f5f5f5);
        }

        /* 单元格内行内 markdown（marked GFM 在单元格内自动渲染粗体/链接/行内代码） */
        :where(.mcl-markdown-container code) {
          font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
          font-size: 0.9em;
          background-color: var(--mcl-surface, #f5f5f5);
          padding: 1px 4px;
          border-radius: 3px;
        }

        :where(.mcl-markdown-container a) {
          color: var(--mcl-interactive, #000000);
          text-decoration: underline;
        }
${COMPONENT_STYLES}
      `;
      ownerDocument.head.appendChild(styleEl);
    }
    // Skeleton placeholder styles live in their own style element so a hot
    // reload of the runtime cannot keep a stale skeleton stylesheet alive.
    const skeletonStyleId = "mcl-v2-skeleton-styles";
    let skeletonStyle = ownerDocument.getElementById(skeletonStyleId) as HTMLStyleElement | null;
    if (!skeletonStyle) {
      skeletonStyle = ownerDocument.createElement("style");
      skeletonStyle.id = skeletonStyleId;
      skeletonStyle.setAttribute("data-mcl-skeleton-styles", "true");
      ownerDocument.head.appendChild(skeletonStyle);
    }
    skeletonStyle.textContent = `
      .mcl-skeleton {
        --mcl-skeleton-base: rgba(127, 127, 127, 0.16);
        --mcl-skeleton-highlight: rgba(255, 255, 255, 0.38);
        display: inline-block;
        box-sizing: border-box;
        background-color: var(--mcl-skeleton-base);
        background-image: linear-gradient(
          90deg,
          transparent 0%,
          var(--mcl-skeleton-highlight) 50%,
          transparent 100%
        );
        background-size: 200% 100%;
        background-repeat: no-repeat;
        border-radius: var(--mcl-skeleton-radius, 6px);
        opacity: 1;
        animation:
          mcl-skeleton-reveal 180ms ease-out 140ms both,
          mcl-skeleton-pulse 1.6s ease-in-out 320ms infinite;
        pointer-events: none;
        user-select: none;
      }

      .mcl-skeleton[data-mcl-skeleton="text"] {
        width: var(--mcl-skeleton-width, 6ch);
        height: 0.82em;
        vertical-align: middle;
        border-radius: 4px;
      }

      .mcl-skeleton[data-mcl-skeleton="block"],
      .mcl-skeleton[data-mcl-skeleton="markdown"] {
        display: block;
        width: 100%;
        min-height: 1em;
      }

      .mcl-skeleton[data-mcl-skeleton="chart"] {
        display: block;
        width: 100%;
        min-height: 200px;
        border-radius: 12px;
      }

      .mcl-skeleton[data-mcl-skeleton="media"] {
        display: block;
        width: 100%;
        aspect-ratio: 16 / 9;
        min-height: 96px;
        border-radius: 10px;
      }

      .mcl-skeleton-row {
        pointer-events: none;
      }

      @keyframes mcl-skeleton-reveal {
        from { opacity: 0; }
        to { opacity: 1; }
      }

      @keyframes mcl-skeleton-pulse {
        0% { background-position: 0% 0; }
        100% { background-position: -200% 0; }
      }

      @media (prefers-reduced-motion: reduce) {
        .mcl-skeleton {
          animation: none;
          opacity: 1;
        }
      }
    `;
    container.classList.add("mcl-root");
  }
}
