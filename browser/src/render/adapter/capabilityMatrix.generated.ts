/* eslint-disable */
// GENERATED FILE - DO NOT EDIT.
// Source: sdk/src/mcl_sdk/domain/parser/registry.py
// Regenerate: python scripts/generate-renderer-capability.py

export type RendererCapabilityLevel = "full" | "partial" | "fallback" | "planned" | "none";
export type RendererStrategy = "native" | "native-partial" | "hybrid-dom" | "placeholder";

export interface RendererCapabilityRow {
  name: string;
  kind: "structural" | "component";
  display_name: string;
  dom: RendererCapabilityLevel;
  canvas: RendererCapabilityLevel;
  native: RendererCapabilityLevel;
  canvas_strategy: RendererStrategy;
  native_strategy: RendererStrategy;
  canvas_fallback: string;
  native_fallback: string;
  fallback_strategy: string;
  notes: string;
}

export const RENDERER_CAPABILITY_VERSION = 1;

export const RENDERER_PRIMITIVES: RendererCapabilityRow[] = [
  {
    "canvas": "full",
    "canvas_fallback": "",
    "canvas_strategy": "native",
    "display_name": "Container / Box",
    "dom": "full",
    "fallback_strategy": "",
    "kind": "structural",
    "name": "container",
    "native": "full",
    "native_fallback": "",
    "native_strategy": "native",
    "notes": "block / flex-row / flex-column / grid-subset box, padding and border"
  },
  {
    "canvas": "full",
    "canvas_fallback": "",
    "canvas_strategy": "native",
    "display_name": "Text",
    "dom": "full",
    "fallback_strategy": "",
    "kind": "structural",
    "name": "text",
    "native": "full",
    "native_fallback": "",
    "native_strategy": "native",
    "notes": "measure, wrap, CJK line breaking, ellipsis and line clamp"
  },
  {
    "canvas": "full",
    "canvas_fallback": "",
    "canvas_strategy": "native",
    "display_name": "List (each)",
    "dom": "full",
    "fallback_strategy": "",
    "kind": "structural",
    "name": "list",
    "native": "full",
    "native_fallback": "",
    "native_strategy": "native",
    "notes": "stable instance keys; layout only, no DOM requirement"
  },
  {
    "canvas": "full",
    "canvas_fallback": "",
    "canvas_strategy": "native",
    "display_name": "Conditional (when)",
    "dom": "full",
    "fallback_strategy": "",
    "kind": "structural",
    "name": "conditional",
    "native": "full",
    "native_fallback": "",
    "native_strategy": "native",
    "notes": "subtree inclusion is resolved before the adapter sees it"
  },
  {
    "canvas": "full",
    "canvas_fallback": "",
    "canvas_strategy": "native",
    "display_name": "Modal overlay",
    "dom": "full",
    "fallback_strategy": "",
    "kind": "structural",
    "name": "modal",
    "native": "full",
    "native_fallback": "",
    "native_strategy": "native",
    "notes": "position:fixed overlay + centered dialog box + z-order"
  },
  {
    "canvas": "full",
    "canvas_fallback": "",
    "canvas_strategy": "native",
    "display_name": "Scroll viewport",
    "dom": "full",
    "fallback_strategy": "",
    "kind": "structural",
    "name": "scroll",
    "native": "full",
    "native_fallback": "",
    "native_strategy": "native",
    "notes": "clipped painting, wheel offset and hit testing in scrolled content"
  }
] as RendererCapabilityRow[];

export const RENDERER_COMPONENTS: Record<string, RendererCapabilityRow> = {
  "avatar": {
    "canvas": "planned",
    "canvas_fallback": "hybrid-dom",
    "canvas_strategy": "hybrid-dom",
    "display_name": "Avatar",
    "dom": "full",
    "fallback_strategy": "render-avatar-initials",
    "kind": "component",
    "name": "avatar",
    "native": "planned",
    "native_fallback": "placeholder",
    "native_strategy": "placeholder",
    "notes": ""
  },
  "badge": {
    "canvas": "planned",
    "canvas_fallback": "hybrid-dom",
    "canvas_strategy": "hybrid-dom",
    "display_name": "Badge",
    "dom": "full",
    "fallback_strategy": "render-text",
    "kind": "component",
    "name": "badge",
    "native": "planned",
    "native_fallback": "placeholder",
    "native_strategy": "placeholder",
    "notes": ""
  },
  "button": {
    "canvas": "full",
    "canvas_fallback": "",
    "canvas_strategy": "native",
    "display_name": "Button",
    "dom": "full",
    "fallback_strategy": "disable-button",
    "kind": "component",
    "name": "button",
    "native": "full",
    "native_fallback": "",
    "native_strategy": "native",
    "notes": ""
  },
  "chart": {
    "canvas": "planned",
    "canvas_fallback": "hybrid-dom",
    "canvas_strategy": "hybrid-dom",
    "display_name": "Chart",
    "dom": "full",
    "fallback_strategy": "render-chart-placeholder",
    "kind": "component",
    "name": "chart",
    "native": "planned",
    "native_fallback": "placeholder",
    "native_strategy": "placeholder",
    "notes": ""
  },
  "checkbox": {
    "canvas": "planned",
    "canvas_fallback": "hybrid-dom",
    "canvas_strategy": "hybrid-dom",
    "display_name": "Checkbox Group",
    "dom": "full",
    "fallback_strategy": "render-empty-checkbox-group",
    "kind": "component",
    "name": "checkbox",
    "native": "planned",
    "native_fallback": "placeholder",
    "native_strategy": "placeholder",
    "notes": ""
  },
  "date_picker": {
    "canvas": "planned",
    "canvas_fallback": "hybrid-dom",
    "canvas_strategy": "hybrid-dom",
    "display_name": "Date Picker",
    "dom": "planned",
    "fallback_strategy": "render-text-input",
    "kind": "component",
    "name": "date_picker",
    "native": "planned",
    "native_fallback": "placeholder",
    "native_strategy": "placeholder",
    "notes": ""
  },
  "dialog": {
    "canvas": "planned",
    "canvas_fallback": "hybrid-dom",
    "canvas_strategy": "hybrid-dom",
    "display_name": "Dialog",
    "dom": "full",
    "fallback_strategy": "render-empty-dialog",
    "kind": "component",
    "name": "dialog",
    "native": "planned",
    "native_fallback": "placeholder",
    "native_strategy": "placeholder",
    "notes": ""
  },
  "download": {
    "canvas": "planned",
    "canvas_fallback": "hybrid-dom",
    "canvas_strategy": "hybrid-dom",
    "display_name": "Download",
    "dom": "full",
    "fallback_strategy": "render-disabled-download",
    "kind": "component",
    "name": "download",
    "native": "planned",
    "native_fallback": "placeholder",
    "native_strategy": "placeholder",
    "notes": ""
  },
  "form_field": {
    "canvas": "planned",
    "canvas_fallback": "hybrid-dom",
    "canvas_strategy": "hybrid-dom",
    "display_name": "Form Field",
    "dom": "full",
    "fallback_strategy": "render-universal-container",
    "kind": "component",
    "name": "form_field",
    "native": "planned",
    "native_fallback": "placeholder",
    "native_strategy": "placeholder",
    "notes": ""
  },
  "img": {
    "canvas": "planned",
    "canvas_fallback": "hybrid-dom",
    "canvas_strategy": "hybrid-dom",
    "display_name": "Image",
    "dom": "full",
    "fallback_strategy": "render-image-placeholder",
    "kind": "component",
    "name": "img",
    "native": "planned",
    "native_fallback": "placeholder",
    "native_strategy": "placeholder",
    "notes": ""
  },
  "input": {
    "canvas": "full",
    "canvas_fallback": "",
    "canvas_strategy": "native",
    "display_name": "Input",
    "dom": "full",
    "fallback_strategy": "render-readonly-input",
    "kind": "component",
    "name": "input",
    "native": "full",
    "native_fallback": "",
    "native_strategy": "native",
    "notes": ""
  },
  "link_button": {
    "canvas": "planned",
    "canvas_fallback": "hybrid-dom",
    "canvas_strategy": "hybrid-dom",
    "display_name": "Link",
    "dom": "full",
    "fallback_strategy": "render-disabled-link",
    "kind": "component",
    "name": "link_button",
    "native": "planned",
    "native_fallback": "placeholder",
    "native_strategy": "placeholder",
    "notes": ""
  },
  "markdown": {
    "canvas": "planned",
    "canvas_fallback": "hybrid-dom",
    "canvas_strategy": "hybrid-dom",
    "display_name": "Markdown",
    "dom": "full",
    "fallback_strategy": "render-markdown-placeholder",
    "kind": "component",
    "name": "markdown",
    "native": "planned",
    "native_fallback": "placeholder",
    "native_strategy": "placeholder",
    "notes": ""
  },
  "menu": {
    "canvas": "planned",
    "canvas_fallback": "hybrid-dom",
    "canvas_strategy": "hybrid-dom",
    "display_name": "Menu",
    "dom": "full",
    "fallback_strategy": "render-empty-menu",
    "kind": "component",
    "name": "menu",
    "native": "planned",
    "native_fallback": "placeholder",
    "native_strategy": "placeholder",
    "notes": ""
  },
  "notice": {
    "canvas": "planned",
    "canvas_fallback": "hybrid-dom",
    "canvas_strategy": "hybrid-dom",
    "display_name": "Notice / Toast",
    "dom": "full",
    "fallback_strategy": "render-empty-notice",
    "kind": "component",
    "name": "notice",
    "native": "planned",
    "native_fallback": "placeholder",
    "native_strategy": "placeholder",
    "notes": ""
  },
  "pagination": {
    "canvas": "planned",
    "canvas_fallback": "hybrid-dom",
    "canvas_strategy": "hybrid-dom",
    "display_name": "Pagination",
    "dom": "full",
    "fallback_strategy": "render-empty-pagination",
    "kind": "component",
    "name": "pagination",
    "native": "planned",
    "native_fallback": "placeholder",
    "native_strategy": "placeholder",
    "notes": ""
  },
  "popover": {
    "canvas": "planned",
    "canvas_fallback": "hybrid-dom",
    "canvas_strategy": "hybrid-dom",
    "display_name": "Popover",
    "dom": "full",
    "fallback_strategy": "render-text",
    "kind": "component",
    "name": "popover",
    "native": "planned",
    "native_fallback": "placeholder",
    "native_strategy": "placeholder",
    "notes": ""
  },
  "progress": {
    "canvas": "planned",
    "canvas_fallback": "hybrid-dom",
    "canvas_strategy": "hybrid-dom",
    "display_name": "Progress",
    "dom": "full",
    "fallback_strategy": "render-empty-progress",
    "kind": "component",
    "name": "progress",
    "native": "planned",
    "native_fallback": "placeholder",
    "native_strategy": "placeholder",
    "notes": ""
  },
  "radio": {
    "canvas": "planned",
    "canvas_fallback": "hybrid-dom",
    "canvas_strategy": "hybrid-dom",
    "display_name": "Radio Group",
    "dom": "full",
    "fallback_strategy": "render-empty-radio-group",
    "kind": "component",
    "name": "radio",
    "native": "planned",
    "native_fallback": "placeholder",
    "native_strategy": "placeholder",
    "notes": ""
  },
  "select": {
    "canvas": "planned",
    "canvas_fallback": "hybrid-dom",
    "canvas_strategy": "hybrid-dom",
    "display_name": "Select",
    "dom": "full",
    "fallback_strategy": "render-empty-select",
    "kind": "component",
    "name": "select",
    "native": "planned",
    "native_fallback": "placeholder",
    "native_strategy": "placeholder",
    "notes": ""
  },
  "svg": {
    "canvas": "planned",
    "canvas_fallback": "hybrid-dom",
    "canvas_strategy": "hybrid-dom",
    "display_name": "SVG",
    "dom": "full",
    "fallback_strategy": "render-default-icon",
    "kind": "component",
    "name": "svg",
    "native": "planned",
    "native_fallback": "placeholder",
    "native_strategy": "placeholder",
    "notes": ""
  },
  "tab_view": {
    "canvas": "planned",
    "canvas_fallback": "hybrid-dom",
    "canvas_strategy": "hybrid-dom",
    "display_name": "Tabs",
    "dom": "full",
    "fallback_strategy": "render-empty-tabs",
    "kind": "component",
    "name": "tab_view",
    "native": "planned",
    "native_fallback": "placeholder",
    "native_strategy": "placeholder",
    "notes": ""
  },
  "table": {
    "canvas": "planned",
    "canvas_fallback": "hybrid-dom",
    "canvas_strategy": "hybrid-dom",
    "display_name": "Table / Data Grid",
    "dom": "full",
    "fallback_strategy": "render-empty-table",
    "kind": "component",
    "name": "table",
    "native": "planned",
    "native_fallback": "placeholder",
    "native_strategy": "placeholder",
    "notes": ""
  },
  "text_input": {
    "canvas": "planned",
    "canvas_fallback": "hybrid-dom",
    "canvas_strategy": "hybrid-dom",
    "display_name": "Text Input (deprecated)",
    "dom": "full",
    "fallback_strategy": "render-readonly-input",
    "kind": "component",
    "name": "text_input",
    "native": "planned",
    "native_fallback": "placeholder",
    "native_strategy": "placeholder",
    "notes": ""
  },
  "textarea": {
    "canvas": "planned",
    "canvas_fallback": "hybrid-dom",
    "canvas_strategy": "hybrid-dom",
    "display_name": "Textarea",
    "dom": "full",
    "fallback_strategy": "render-readonly-input",
    "kind": "component",
    "name": "textarea",
    "native": "planned",
    "native_fallback": "placeholder",
    "native_strategy": "placeholder",
    "notes": ""
  },
  "time_select": {
    "canvas": "planned",
    "canvas_fallback": "hybrid-dom",
    "canvas_strategy": "hybrid-dom",
    "display_name": "Time Select",
    "dom": "full",
    "fallback_strategy": "fallback-to-text-input",
    "kind": "component",
    "name": "time_select",
    "native": "planned",
    "native_fallback": "placeholder",
    "native_strategy": "placeholder",
    "notes": ""
  },
  "tooltip": {
    "canvas": "planned",
    "canvas_fallback": "hybrid-dom",
    "canvas_strategy": "hybrid-dom",
    "display_name": "Tooltip",
    "dom": "full",
    "fallback_strategy": "render-text",
    "kind": "component",
    "name": "tooltip",
    "native": "planned",
    "native_fallback": "placeholder",
    "native_strategy": "placeholder",
    "notes": ""
  },
  "tree": {
    "canvas": "planned",
    "canvas_fallback": "hybrid-dom",
    "canvas_strategy": "hybrid-dom",
    "display_name": "Tree",
    "dom": "planned",
    "fallback_strategy": "render-universal-container",
    "kind": "component",
    "name": "tree",
    "native": "planned",
    "native_fallback": "placeholder",
    "native_strategy": "placeholder",
    "notes": ""
  },
  "upload": {
    "canvas": "planned",
    "canvas_fallback": "hybrid-dom",
    "canvas_strategy": "hybrid-dom",
    "display_name": "Upload",
    "dom": "full",
    "fallback_strategy": "render-disabled-upload",
    "kind": "component",
    "name": "upload",
    "native": "planned",
    "native_fallback": "placeholder",
    "native_strategy": "placeholder",
    "notes": ""
  },
  "video": {
    "canvas": "planned",
    "canvas_fallback": "hybrid-dom",
    "canvas_strategy": "hybrid-dom",
    "display_name": "Video",
    "dom": "full",
    "fallback_strategy": "render-video-empty",
    "kind": "component",
    "name": "video",
    "native": "planned",
    "native_fallback": "placeholder",
    "native_strategy": "placeholder",
    "notes": ""
  },
  "virtual_list": {
    "canvas": "planned",
    "canvas_fallback": "hybrid-dom",
    "canvas_strategy": "hybrid-dom",
    "display_name": "Virtual List",
    "dom": "planned",
    "fallback_strategy": "render-universal-container",
    "kind": "component",
    "name": "virtual_list",
    "native": "planned",
    "native_fallback": "placeholder",
    "native_strategy": "placeholder",
    "notes": ""
  }
} as Record<string, RendererCapabilityRow>;

export const RENDERER_CAPABILITY_MATRIX: Record<string, RendererCapabilityRow> = {
  ...Object.fromEntries(RENDERER_PRIMITIVES.map((row) => [row.name, row])),
  ...RENDERER_COMPONENTS,
};

export function getRendererCapability(name?: string | null): RendererCapabilityRow | null {
  if (!name) return null;
  return RENDERER_CAPABILITY_MATRIX[String(name)] ?? null;
}

export function resolveCanvasStrategy(name?: string | null): RendererStrategy {
  const row = getRendererCapability(name);
  // Unknown names are structural nodes emitted by the compiler (page blocks,
  // wrappers); they are laid out and painted as boxes.
  return row ? row.canvas_strategy : "native";
}

export function resolveNativeStrategy(name?: string | null): RendererStrategy {
  const row = getRendererCapability(name);
  return row ? row.native_strategy : "native";
}
