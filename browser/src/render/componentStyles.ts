/**
 * Default styles for the T2 component primitives.
 *
 * Same contract as the existing theme CSS: zero-specificity `:where(...)` and
 * the `data-mcl-user-styled` opt-out, so page styles keep winning.  All visual
 * values come from `--mcl-*` tokens; i18n text is passed by the page.
 */

export const COMPONENT_STYLES = `
  :where(.mcl-builtin-table:not([data-mcl-user-styled])) {
    width: 100%;
    border-collapse: collapse;
    border-spacing: 0;
    color: var(--mcl-text-main, #111111);
    font-size: 13px;
  }
  :where(.mcl-builtin-table:not([data-mcl-user-styled]) th) {
    border-bottom: 1px solid var(--mcl-border, #e0e0e0);
    background-color: var(--mcl-surface, #f5f5f5);
    color: var(--mcl-text-muted, #666666);
    font-weight: 600;
    text-align: left;
    padding: 8px 10px;
    white-space: nowrap;
  }
  :where(.mcl-builtin-table:not([data-mcl-user-styled]) td) {
    border-bottom: 1px solid var(--mcl-border, #e0e0e0);
    padding: 8px 10px;
    vertical-align: top;
  }
  :where(.mcl-builtin-table:not([data-mcl-user-styled]) tr:hover td) {
    background-color: var(--mcl-surface, #f5f5f5);
  }
  :where(.mcl-builtin-table:not([data-mcl-user-styled]) .mcl-table-sort) {
    background: none;
    border: 0;
    color: inherit;
    cursor: pointer;
    font: inherit;
    padding: 0;
    text-align: inherit;
  }
  :where(.mcl-builtin-table:not([data-mcl-user-styled]) .mcl-table-select) {
    width: 32px;
    text-align: center;
  }
  :where(.mcl-builtin-table:not([data-mcl-user-styled]) .mcl-table-empty),
  :where(.mcl-builtin-table:not([data-mcl-user-styled]) .mcl-table-loading) {
    color: var(--mcl-text-muted, #666666);
    text-align: center;
    padding: 20px 10px;
  }
  :where(.mcl-builtin-table:not([data-mcl-user-styled]) .mcl-table-error) {
    color: var(--mcl-danger, #c62828);
    text-align: center;
    padding: 20px 10px;
  }

  :where(.mcl-builtin-tab_view:not([data-mcl-user-styled])) {
    display: flex;
    flex-direction: column;
    min-width: 0;
  }
  :where(.mcl-builtin-tab_view:not([data-mcl-user-styled]) .mcl-tab-list) {
    display: flex;
    gap: 4px;
    align-items: stretch;
    border-bottom: 1px solid var(--mcl-border, #e0e0e0);
    overflow-x: auto;
  }
  :where(.mcl-builtin-tab_view:not([data-mcl-user-styled]) .mcl-tab) {
    background: none;
    border: 0;
    border-bottom: 2px solid transparent;
    color: var(--mcl-text-muted, #666666);
    cursor: pointer;
    font: inherit;
    padding: 8px 12px;
    white-space: nowrap;
  }
  :where(.mcl-builtin-tab_view:not([data-mcl-user-styled]) .mcl-tab[aria-selected="true"]) {
    border-bottom-color: var(--mcl-accent, #7f6df2);
    color: var(--mcl-text-main, #111111);
    font-weight: 600;
  }
  :where(.mcl-builtin-tab_view:not([data-mcl-user-styled]) .mcl-tab:disabled) {
    cursor: not-allowed;
    opacity: 0.5;
  }

  :where(.mcl-builtin-dialog:not([data-mcl-user-styled])) {
    position: fixed;
    inset: 0;
    z-index: var(--mcl-z-overlay, 1000);
    display: flex;
    align-items: center;
    justify-content: center;
  }
  :where(.mcl-builtin-dialog:not([data-mcl-user-styled]) .mcl-dialog-overlay) {
    position: absolute;
    inset: 0;
    display: flex;
    align-items: center;
    justify-content: center;
    background: var(--mcl-overlay, rgba(0, 0, 0, 0.45));
    padding: 24px;
  }
  :where(.mcl-builtin-dialog:not([data-mcl-user-styled]) .mcl-dialog) {
    position: relative;
    display: flex;
    flex-direction: column;
    max-height: min(80vh, 720px);
    width: min(560px, 100%);
    background: var(--mcl-surface, #ffffff);
    border: 1px solid var(--mcl-border, #e0e0e0);
    border-radius: var(--mcl-radius, 8px);
    box-shadow: var(--mcl-shadow, 0 18px 48px rgba(0, 0, 0, 0.24));
    color: var(--mcl-text-main, #111111);
    outline: none;
  }
  :where(.mcl-builtin-dialog[data-mcl-dialog-size="sm"] .mcl-dialog) { width: min(400px, 100%); }
  :where(.mcl-builtin-dialog[data-mcl-dialog-size="lg"] .mcl-dialog) { width: min(820px, 100%); }
  :where(.mcl-builtin-dialog:not([data-mcl-user-styled]) .mcl-dialog-head) {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    padding: 16px 18px;
    border-bottom: 1px solid var(--mcl-border, #e0e0e0);
  }
  :where(.mcl-builtin-dialog:not([data-mcl-user-styled]) .mcl-dialog-title) {
    font-size: 16px;
    margin: 0;
  }
  :where(.mcl-builtin-dialog:not([data-mcl-user-styled]) .mcl-dialog-close) {
    background: none;
    border: 0;
    color: var(--mcl-text-muted, #666666);
    cursor: pointer;
    font-size: 20px;
    line-height: 1;
    padding: 4px 8px;
  }
  :where(.mcl-builtin-dialog:not([data-mcl-user-styled]) .mcl-dialog-body) {
    padding: 16px 18px;
    overflow: auto;
  }

  :where(.mcl-builtin-notice:not([data-mcl-user-styled])) {
    display: flex;
    align-items: flex-start;
    gap: 8px;
    border: 1px solid var(--mcl-border, #e0e0e0);
    border-left-width: 4px;
    border-radius: var(--mcl-radius, 6px);
    background: var(--mcl-surface, #f5f5f5);
    padding: 10px 12px;
    color: var(--mcl-text-main, #111111);
  }
  :where(.mcl-builtin-notice:not([data-mcl-user-styled]) .mcl-notice-content) {
    display: flex;
    flex: 1;
    flex-wrap: wrap;
    gap: 6px;
    align-items: baseline;
  }
  :where(.mcl-builtin-notice.mcl-notice-info:not([data-mcl-user-styled])) { border-left-color: var(--mcl-info, #1f6feb); }
  :where(.mcl-builtin-notice.mcl-notice-success:not([data-mcl-user-styled])) { border-left-color: var(--mcl-success, #2e7d32); }
  :where(.mcl-builtin-notice.mcl-notice-warning:not([data-mcl-user-styled])) { border-left-color: var(--mcl-warning, #b26a00); }
  :where(.mcl-builtin-notice.mcl-notice-error:not([data-mcl-user-styled])) { border-left-color: var(--mcl-danger, #c62828); }
  :where(.mcl-builtin-notice:not([data-mcl-user-styled]) .mcl-notice-close) {
    background: none;
    border: 0;
    color: var(--mcl-text-muted, #666666);
    cursor: pointer;
    font-size: 16px;
    line-height: 1;
    padding: 0 4px;
  }

  :where(.mcl-builtin-form_field:not([data-mcl-user-styled])) {
    display: flex;
    flex-direction: column;
    gap: 6px;
    min-width: 0;
  }
  :where(.mcl-builtin-form_field:not([data-mcl-user-styled]) .mcl-form-label) {
    color: var(--mcl-text-main, #111111);
    font-size: 13px;
    font-weight: 600;
  }
  :where(.mcl-builtin-form_field:not([data-mcl-user-styled]) .mcl-form-required) {
    color: var(--mcl-danger, #c62828);
  }
  :where(.mcl-builtin-form_field:not([data-mcl-user-styled]) .mcl-form-hint) {
    color: var(--mcl-text-muted, #666666);
    font-size: 12px;
  }
  :where(.mcl-builtin-form_field:not([data-mcl-user-styled]) .mcl-form-error) {
    color: var(--mcl-danger, #c62828);
    font-size: 12px;
  }

  :where(.mcl-builtin-badge:not([data-mcl-user-styled])) {
    display: inline-flex;
    align-items: center;
    border: 1px solid var(--mcl-border, #e0e0e0);
    border-radius: var(--mcl-radius, 999px);
    background: var(--mcl-surface, #f5f5f5);
    color: var(--mcl-text-main, #111111);
    font-size: 12px;
    line-height: 1.6;
    padding: 0 8px;
  }
  :where(.mcl-builtin-badge.mcl-badge-info:not([data-mcl-user-styled])) { color: var(--mcl-info, #1f6feb); border-color: var(--mcl-info, #1f6feb); }
  :where(.mcl-builtin-badge.mcl-badge-success:not([data-mcl-user-styled])) { color: var(--mcl-success, #2e7d32); border-color: var(--mcl-success, #2e7d32); }
  :where(.mcl-builtin-badge.mcl-badge-warning:not([data-mcl-user-styled])) { color: var(--mcl-warning, #b26a00); border-color: var(--mcl-warning, #b26a00); }
  :where(.mcl-builtin-badge.mcl-badge-danger:not([data-mcl-user-styled])) { color: var(--mcl-danger, #c62828); border-color: var(--mcl-danger, #c62828); }

  :where(.mcl-builtin-avatar:not([data-mcl-user-styled])) {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 32px;
    height: 32px;
    border-radius: 50%;
    background: var(--mcl-surface, #f5f5f5);
    color: var(--mcl-text-main, #111111);
    font-size: 12px;
    overflow: hidden;
  }
  :where(.mcl-builtin-avatar.mcl-avatar-sm) { width: 24px; height: 24px; font-size: 10px; }
  :where(.mcl-builtin-avatar.mcl-avatar-lg) { width: 44px; height: 44px; font-size: 15px; }
  :where(.mcl-builtin-avatar:not([data-mcl-user-styled]) .mcl-avatar-image) { width: 100%; height: 100%; object-fit: cover; }

  :where(.mcl-builtin-progress:not([data-mcl-user-styled])) {
    display: flex;
    align-items: center;
    gap: 8px;
    min-width: 120px;
  }
  :where(.mcl-builtin-progress:not([data-mcl-user-styled]) .mcl-progress-track) {
    flex: 1;
    height: 8px;
    border-radius: 999px;
    background: var(--mcl-surface, #f5f5f5);
    border: 1px solid var(--mcl-border, #e0e0e0);
    overflow: hidden;
  }
  :where(.mcl-builtin-progress:not([data-mcl-user-styled]) .mcl-progress-fill) {
    height: 100%;
    background: var(--mcl-accent, #7f6df2);
  }
  :where(.mcl-builtin-progress:not([data-mcl-user-styled]) .mcl-progress-label) {
    color: var(--mcl-text-muted, #666666);
    font-size: 12px;
    white-space: nowrap;
  }

  :where(.mcl-builtin-pagination:not([data-mcl-user-styled]) .mcl-page-list) {
    display: flex;
    align-items: center;
    gap: 4px;
    flex-wrap: wrap;
  }
  :where(.mcl-builtin-pagination:not([data-mcl-user-styled]) .mcl-page) {
    background: var(--mcl-surface, #f5f5f5);
    border: 1px solid var(--mcl-border, #e0e0e0);
    border-radius: var(--mcl-radius, 4px);
    color: var(--mcl-text-main, #111111);
    cursor: pointer;
    font: inherit;
    min-width: 32px;
    padding: 4px 8px;
  }
  :where(.mcl-builtin-pagination:not([data-mcl-user-styled]) .mcl-page[aria-current="page"]) {
    background: var(--mcl-interactive, #111111);
    border-color: var(--mcl-interactive, #111111);
    color: #ffffff;
  }
  :where(.mcl-builtin-pagination:not([data-mcl-user-styled]) .mcl-page:disabled) {
    cursor: not-allowed;
    opacity: 0.45;
  }

  :where(.mcl-builtin-tooltip:not([data-mcl-user-styled])) {
    position: relative;
    display: inline-flex;
    align-items: center;
  }
  :where(.mcl-builtin-tooltip:not([data-mcl-user-styled]) .mcl-tooltip-trigger) {
    display: inline-flex;
    align-items: center;
    gap: 4px;
  }
  :where(.mcl-builtin-tooltip:not([data-mcl-user-styled]) .mcl-tooltip-content) {
    display: none;
    position: absolute;
    z-index: var(--mcl-z-tooltip, 900);
    max-width: 240px;
    background: var(--mcl-text-main, #111111);
    color: #ffffff;
    border-radius: var(--mcl-radius, 4px);
    padding: 6px 8px;
    font-size: 12px;
    white-space: normal;
  }
  :where(.mcl-builtin-tooltip:not([data-mcl-user-styled]):hover .mcl-tooltip-content),
  :where(.mcl-builtin-tooltip:not([data-mcl-user-styled]):focus-within .mcl-tooltip-content) {
    display: block;
  }
  :where(.mcl-builtin-tooltip.mcl-tooltip-bottom) .mcl-tooltip-content { top: calc(100% + 6px); }
  :where(.mcl-builtin-tooltip.mcl-tooltip-top) .mcl-tooltip-content { bottom: calc(100% + 6px); }
  :where(.mcl-builtin-tooltip.mcl-tooltip-left) .mcl-tooltip-content { right: calc(100% + 8px); }
  :where(.mcl-builtin-tooltip.mcl-tooltip-right) .mcl-tooltip-content { left: calc(100% + 8px); }

  :where(.mcl-builtin-popover:not([data-mcl-user-styled])) { position: relative; display: inline-flex; }
  :where(.mcl-builtin-popover:not([data-mcl-user-styled]) .mcl-popover-trigger) { display: inline-flex; align-items: center; }
  :where(.mcl-builtin-popover:not([data-mcl-user-styled]) .mcl-popover-content) {
    position: absolute;
    z-index: var(--mcl-z-tooltip, 900);
    min-width: 160px;
    max-width: 320px;
    background: var(--mcl-surface, #ffffff);
    color: var(--mcl-text-main, #111111);
    border: 1px solid var(--mcl-border, #e0e0e0);
    border-radius: var(--mcl-radius, 8px);
    box-shadow: var(--mcl-shadow, 0 12px 32px rgba(0, 0, 0, 0.18));
    padding: 10px 12px;
  }
  :where(.mcl-builtin-popover.mcl-popover-bottom .mcl-popover-content) { top: calc(100% + 6px); }
  :where(.mcl-builtin-popover.mcl-popover-top .mcl-popover-content) { bottom: calc(100% + 6px); }
  :where(.mcl-builtin-popover.mcl-popover-left .mcl-popover-content) { right: calc(100% + 8px); }
  :where(.mcl-builtin-popover.mcl-popover-right .mcl-popover-content) { left: calc(100% + 8px); }

  :where(.mcl-builtin-menu:not([data-mcl-user-styled])) {
    min-width: 160px;
    border: 1px solid var(--mcl-border, #e0e0e0);
    border-radius: var(--mcl-radius, 6px);
    background: var(--mcl-surface, #ffffff);
    padding: 4px;
    box-shadow: var(--mcl-shadow, 0 10px 28px rgba(0, 0, 0, 0.16));
  }
  :where(.mcl-builtin-menu:not([data-mcl-user-styled]) .mcl-menu-item) {
    display: flex;
    align-items: center;
    gap: 8px;
    width: 100%;
    border: 0;
    background: none;
    color: var(--mcl-text-main, #111111);
    cursor: pointer;
    font: inherit;
    padding: 7px 9px;
    text-align: left;
    border-radius: calc(var(--mcl-radius, 6px) - 2px);
  }
  :where(.mcl-builtin-menu:not([data-mcl-user-styled]) .mcl-menu-item:hover),
  :where(.mcl-builtin-menu:not([data-mcl-user-styled]) .mcl-menu-item:focus-visible) {
    background: var(--mcl-surface, #f5f5f5);
    outline: none;
  }
  :where(.mcl-builtin-menu:not([data-mcl-user-styled]) .mcl-menu-item[aria-current="true"]),
  :where(.mcl-builtin-menu:not([data-mcl-user-styled]) .mcl-menu-item-selected) {
    color: var(--mcl-interactive, #111111);
    font-weight: 600;
  }
  :where(.mcl-builtin-menu:not([data-mcl-user-styled]) .mcl-menu-item:disabled) {
    cursor: not-allowed;
    opacity: 0.5;
  }

  :where(.mcl-builtin-table:not([data-mcl-user-styled]) :focus-visible),
  :where(.mcl-builtin-tab_view:not([data-mcl-user-styled]) :focus-visible),
  :where(.mcl-builtin-dialog:not([data-mcl-user-styled]) :focus-visible),
  :where(.mcl-builtin-form_field:not([data-mcl-user-styled]) :focus-visible),
  :where(.mcl-builtin-pagination:not([data-mcl-user-styled]) :focus-visible),
  :where(.mcl-builtin-menu:not([data-mcl-user-styled]) :focus-visible) {
    outline: 2px solid var(--mcl-focus-ring, #333333);
    outline-offset: 2px;
  }

  [hidden] { display: none !important; }

  @media (prefers-reduced-motion: reduce) {
    :where(.mcl-builtin-dialog:not([data-mcl-user-styled]) .mcl-dialog),
    :where(.mcl-builtin-popover:not([data-mcl-user-styled]) .mcl-popover-content) {
      transition: none;
    }
  }
`;
