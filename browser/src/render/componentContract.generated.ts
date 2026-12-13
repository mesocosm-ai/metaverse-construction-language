/* eslint-disable */
// GENERATED FILE - DO NOT EDIT.
// Source: sdk/src/mcl_sdk/domain/parser/registry.py
// Regenerate: python scripts/generate-component-contract.py

export type ComponentStatus = "implemented" | "planned" | "deprecated";

export interface ComponentPropSpec {
  type: string;
  required?: boolean;
  default?: any;
  enum?: any[];
  description?: string;
  aliases?: string[];
  deprecated?: boolean;
  item_type?: string | null;
  item_fields?: Record<string, any>;
}

export interface ComponentEventSpec {
  description?: string;
  payload?: Record<string, string>;
}

export interface ComponentSlotSpec {
  name: string;
  required?: boolean;
  description?: string;
}

export interface ComponentInputContextSpec {
  type: string;
  default?: any;
  semantics?: string;
}

export interface ComponentDescriptor {
  name: string;
  display_name: string;
  contract_version: number;
  status: ComponentStatus;
  since: string;
  render_role: string;
  a11y_role: string;
  target_tag?: string;
  default_css_classes?: string[];
  fallback_strategy?: string;
  props: Record<string, ComponentPropSpec>;
  events: Record<string, ComponentEventSpec>;
  slots?: ComponentSlotSpec[];
  input_context?: ComponentInputContextSpec | null;
  theme_tokens?: string[];
  layout_props?: string[];
  behavior?: string[];
  renderer_support?: Record<string, string>;
  deprecated?: boolean;
  replacement?: string;
  aliases?: string[];
}

export const COMPONENT_CONTRACT_VERSION = 1;

export const COMPONENT_CONTRACTS: Record<string, ComponentDescriptor> = {
  "avatar": {
    "a11y_role": "img",
    "aliases": [],
    "behavior": [],
    "contract_version": 1,
    "default_css_classes": [
      "mcl-avatar"
    ],
    "deprecated": false,
    "display_name": "Avatar",
    "events": {},
    "fallback_strategy": "render-avatar-initials",
    "input_context": null,
    "layout_props": [
      "layout"
    ],
    "name": "avatar",
    "props": {
      "alt": {
        "aliases": [],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "name": {
        "aliases": [],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "size": {
        "aliases": [],
        "default": "md",
        "deprecated": false,
        "description": "",
        "enum": [
          "sm",
          "md",
          "lg"
        ],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "src": {
        "aliases": [],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      }
    },
    "render_role": "avatar",
    "renderer_support": {
      "canvas": "planned",
      "dom": "full",
      "native": "planned"
    },
    "replacement": "",
    "since": "0.5.0",
    "slots": [],
    "status": "implemented",
    "target_tag": "span",
    "theme_tokens": [
      "--mcl-surface",
      "--mcl-text-main"
    ]
  },
  "badge": {
    "a11y_role": "status",
    "aliases": [],
    "behavior": [],
    "contract_version": 1,
    "default_css_classes": [
      "mcl-badge"
    ],
    "deprecated": false,
    "display_name": "Badge",
    "events": {},
    "fallback_strategy": "render-text",
    "input_context": null,
    "layout_props": [
      "layout"
    ],
    "name": "badge",
    "props": {
      "aria_label": {
        "aliases": [
          "label"
        ],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "text": {
        "aliases": [],
        "default": null,
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": true,
        "type": "string"
      },
      "tone": {
        "aliases": [],
        "default": "neutral",
        "deprecated": false,
        "description": "",
        "enum": [
          "neutral",
          "info",
          "success",
          "warning",
          "danger"
        ],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      }
    },
    "render_role": "badge",
    "renderer_support": {
      "canvas": "planned",
      "dom": "full",
      "native": "planned"
    },
    "replacement": "",
    "since": "0.5.0",
    "slots": [],
    "status": "implemented",
    "target_tag": "span",
    "theme_tokens": [
      "--mcl-surface",
      "--mcl-text-main"
    ]
  },
  "button": {
    "a11y_role": "button",
    "aliases": [],
    "behavior": [
      "button"
    ],
    "contract_version": 1,
    "default_css_classes": [
      "mcl-button"
    ],
    "deprecated": false,
    "display_name": "Button",
    "events": {
      "click": {
        "description": "点击",
        "payload": {
          "value": "any"
        }
      }
    },
    "fallback_strategy": "disable-button",
    "input_context": null,
    "layout_props": [
      "layout"
    ],
    "name": "button",
    "props": {
      "disabled": {
        "aliases": [],
        "default": false,
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "boolean"
      },
      "text": {
        "aliases": [],
        "default": null,
        "deprecated": false,
        "description": "按钮文案",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": true,
        "type": "string"
      },
      "type": {
        "aliases": [],
        "default": "button",
        "deprecated": false,
        "description": "",
        "enum": [
          "button",
          "submit",
          "reset"
        ],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      }
    },
    "render_role": "button",
    "renderer_support": {
      "canvas": "full",
      "dom": "full",
      "native": "full"
    },
    "replacement": "",
    "since": "0.5.0",
    "slots": [],
    "status": "implemented",
    "target_tag": "button",
    "theme_tokens": [
      "--mcl-interactive",
      "--mcl-interactive-hover",
      "--mcl-focus-ring"
    ]
  },
  "chart": {
    "a11y_role": "img",
    "aliases": [],
    "behavior": [],
    "contract_version": 1,
    "default_css_classes": [
      "mcl-chart"
    ],
    "deprecated": false,
    "display_name": "Chart",
    "events": {},
    "fallback_strategy": "render-chart-placeholder",
    "input_context": null,
    "layout_props": [
      "layout"
    ],
    "name": "chart",
    "props": {
      "data": {
        "aliases": [],
        "default": null,
        "deprecated": false,
        "description": "图表数据",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": true,
        "type": "any"
      },
      "empty_text": {
        "aliases": [],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "title": {
        "aliases": [],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "type": {
        "aliases": [],
        "default": "line",
        "deprecated": false,
        "description": "图表类型",
        "enum": [
          "line",
          "bar",
          "pie",
          "area",
          "scatter"
        ],
        "item_fields": {},
        "item_type": null,
        "required": true,
        "type": "string"
      }
    },
    "render_role": "chart",
    "renderer_support": {
      "canvas": "planned",
      "dom": "full",
      "native": "planned"
    },
    "replacement": "",
    "since": "0.5.0",
    "slots": [],
    "status": "implemented",
    "target_tag": "div",
    "theme_tokens": []
  },
  "checkbox": {
    "a11y_role": "group",
    "aliases": [],
    "behavior": [
      "checkbox"
    ],
    "contract_version": 1,
    "default_css_classes": [
      "mcl-checkbox-group"
    ],
    "deprecated": false,
    "display_name": "Checkbox Group",
    "events": {
      "change": {
        "description": "勾选变更",
        "payload": {
          "input_context": "array",
          "value": "array"
        }
      }
    },
    "fallback_strategy": "render-empty-checkbox-group",
    "input_context": {
      "default": [],
      "semantics": "已勾选 value 列表",
      "type": "array"
    },
    "layout_props": [
      "layout"
    ],
    "name": "checkbox",
    "props": {
      "model": {
        "aliases": [],
        "default": null,
        "deprecated": true,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "options": {
        "aliases": [],
        "default": null,
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": "string|object",
        "required": true,
        "type": "array"
      },
      "默认选中项": {
        "aliases": [
          "default_values"
        ],
        "default": [],
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "array"
      }
    },
    "render_role": "checkbox",
    "renderer_support": {
      "canvas": "planned",
      "dom": "full",
      "native": "planned"
    },
    "replacement": "",
    "since": "0.5.0",
    "slots": [],
    "status": "implemented",
    "target_tag": "fieldset",
    "theme_tokens": []
  },
  "date_picker": {
    "a11y_role": "textbox",
    "aliases": [],
    "behavior": [],
    "contract_version": 1,
    "default_css_classes": [
      "mcl-date-picker"
    ],
    "deprecated": false,
    "display_name": "Date Picker",
    "events": {
      "change": {
        "description": "日期变更",
        "payload": {
          "input_context": "string",
          "value": "string"
        }
      }
    },
    "fallback_strategy": "render-text-input",
    "input_context": {
      "default": "",
      "semantics": "ISO 日期字符串",
      "type": "string"
    },
    "layout_props": [
      "layout"
    ],
    "name": "date_picker",
    "props": {
      "max": {
        "aliases": [],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "min": {
        "aliases": [],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "placeholder": {
        "aliases": [],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "value": {
        "aliases": [],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      }
    },
    "render_role": "date_picker",
    "renderer_support": {
      "canvas": "planned",
      "dom": "planned",
      "native": "planned"
    },
    "replacement": "",
    "since": "0.5.0",
    "slots": [],
    "status": "planned",
    "target_tag": "input",
    "theme_tokens": []
  },
  "dialog": {
    "a11y_role": "dialog",
    "aliases": [],
    "behavior": [
      "dialog"
    ],
    "contract_version": 1,
    "default_css_classes": [
      "mcl-dialog"
    ],
    "deprecated": false,
    "display_name": "Dialog",
    "events": {
      "backdrop": {
        "description": "点击遮罩",
        "payload": {}
      },
      "close": {
        "description": "关闭请求",
        "payload": {}
      }
    },
    "fallback_strategy": "render-empty-dialog",
    "input_context": null,
    "layout_props": [
      "layout"
    ],
    "name": "dialog",
    "props": {
      "aria_label": {
        "aliases": [
          "label"
        ],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "close_on_backdrop": {
        "aliases": [],
        "default": true,
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "boolean"
      },
      "close_text": {
        "aliases": [],
        "default": "关闭",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "description": {
        "aliases": [],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "open": {
        "aliases": [],
        "default": false,
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "boolean"
      },
      "size": {
        "aliases": [],
        "default": "md",
        "deprecated": false,
        "description": "",
        "enum": [
          "sm",
          "md",
          "lg"
        ],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "title": {
        "aliases": [],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      }
    },
    "render_role": "dialog",
    "renderer_support": {
      "canvas": "planned",
      "dom": "full",
      "native": "planned"
    },
    "replacement": "",
    "since": "0.5.0",
    "slots": [
      {
        "description": "对话框正文",
        "name": "default",
        "required": false
      }
    ],
    "status": "implemented",
    "target_tag": "div",
    "theme_tokens": [
      "--mcl-surface",
      "--mcl-border",
      "--mcl-overlay",
      "--mcl-focus-ring"
    ]
  },
  "download": {
    "a11y_role": "link",
    "aliases": [],
    "behavior": [
      "link"
    ],
    "contract_version": 1,
    "default_css_classes": [
      "mcl-download"
    ],
    "deprecated": false,
    "display_name": "Download",
    "events": {
      "click": {
        "description": "点击下载",
        "payload": {}
      }
    },
    "fallback_strategy": "render-disabled-download",
    "input_context": null,
    "layout_props": [
      "layout"
    ],
    "name": "download",
    "props": {
      "下载文件URL": {
        "aliases": [
          "href"
        ],
        "default": null,
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": true,
        "type": "string"
      },
      "下载文件名": {
        "aliases": [
          "download",
          "file_name"
        ],
        "default": null,
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": true,
        "type": "string"
      }
    },
    "render_role": "download",
    "renderer_support": {
      "canvas": "planned",
      "dom": "full",
      "native": "planned"
    },
    "replacement": "",
    "since": "0.5.0",
    "slots": [],
    "status": "implemented",
    "target_tag": "a",
    "theme_tokens": []
  },
  "form_field": {
    "a11y_role": "group",
    "aliases": [],
    "behavior": [
      "form-field"
    ],
    "contract_version": 1,
    "default_css_classes": [
      "mcl-form-field"
    ],
    "deprecated": false,
    "display_name": "Form Field",
    "events": {},
    "fallback_strategy": "render-universal-container",
    "input_context": null,
    "layout_props": [
      "layout"
    ],
    "name": "form_field",
    "props": {
      "aria_label": {
        "aliases": [
          "label"
        ],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "error": {
        "aliases": [],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "for": {
        "aliases": [
          "html_for"
        ],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "hint": {
        "aliases": [],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "label": {
        "aliases": [],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "required": {
        "aliases": [],
        "default": false,
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "boolean"
      },
      "rules": {
        "aliases": [],
        "default": [],
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": "object|string",
        "required": false,
        "type": "array"
      },
      "state": {
        "aliases": [],
        "default": "default",
        "deprecated": false,
        "description": "",
        "enum": [
          "default",
          "error",
          "disabled"
        ],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "value": {
        "aliases": [],
        "default": null,
        "deprecated": false,
        "description": "用于静态规则校验的值",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "any"
      }
    },
    "render_role": "form_field",
    "renderer_support": {
      "canvas": "planned",
      "dom": "full",
      "native": "planned"
    },
    "replacement": "",
    "since": "0.5.0",
    "slots": [
      {
        "description": "单个输入控件",
        "name": "default",
        "required": true
      }
    ],
    "status": "implemented",
    "target_tag": "div",
    "theme_tokens": [
      "--mcl-surface",
      "--mcl-border",
      "--mcl-text-main",
      "--mcl-text-muted",
      "--mcl-danger",
      "--mcl-focus-ring"
    ]
  },
  "img": {
    "a11y_role": "img",
    "aliases": [],
    "behavior": [],
    "contract_version": 1,
    "default_css_classes": [
      "mcl-img"
    ],
    "deprecated": false,
    "display_name": "Image",
    "events": {},
    "fallback_strategy": "render-image-placeholder",
    "input_context": null,
    "layout_props": [
      "layout"
    ],
    "name": "img",
    "props": {
      "alt": {
        "aliases": [],
        "default": "",
        "deprecated": false,
        "description": "替代文本",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "src": {
        "aliases": [],
        "default": null,
        "deprecated": false,
        "description": "url 的兼容别名",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "url": {
        "aliases": [
          "src"
        ],
        "default": null,
        "deprecated": false,
        "description": "图片地址",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": true,
        "type": "string"
      }
    },
    "render_role": "img",
    "renderer_support": {
      "canvas": "planned",
      "dom": "full",
      "native": "planned"
    },
    "replacement": "",
    "since": "0.5.0",
    "slots": [],
    "status": "implemented",
    "target_tag": "img",
    "theme_tokens": []
  },
  "input": {
    "a11y_role": "textbox",
    "aliases": [],
    "behavior": [
      "input"
    ],
    "contract_version": 1,
    "default_css_classes": [
      "mcl-input"
    ],
    "deprecated": false,
    "display_name": "Input",
    "events": {
      "blur": {
        "description": "失焦",
        "payload": {}
      },
      "change": {
        "description": "值变更",
        "payload": {
          "input_context": "string",
          "value": "string"
        }
      },
      "focus": {
        "description": "获得焦点",
        "payload": {}
      },
      "input": {
        "description": "输入",
        "payload": {
          "input_context": "string",
          "value": "string"
        }
      }
    },
    "fallback_strategy": "render-readonly-input",
    "input_context": {
      "default": "",
      "semantics": "输入框当前值",
      "type": "string"
    },
    "layout_props": [
      "layout"
    ],
    "name": "input",
    "props": {
      "autocomplete": {
        "aliases": [],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "disabled": {
        "aliases": [],
        "default": false,
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "boolean"
      },
      "maxlength": {
        "aliases": [],
        "default": null,
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "integer"
      },
      "minlength": {
        "aliases": [],
        "default": null,
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "integer"
      },
      "model": {
        "aliases": [],
        "default": null,
        "deprecated": true,
        "description": "废弃：使用 get_view_component().input_context",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "placeholder": {
        "aliases": [],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "readonly": {
        "aliases": [],
        "default": false,
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "boolean"
      },
      "type": {
        "aliases": [],
        "default": "text",
        "deprecated": false,
        "description": "",
        "enum": [
          "text",
          "email",
          "password",
          "number",
          "search",
          "tel",
          "url",
          "date",
          "time"
        ],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "value": {
        "aliases": [],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      }
    },
    "render_role": "input",
    "renderer_support": {
      "canvas": "full",
      "dom": "full",
      "native": "full"
    },
    "replacement": "",
    "since": "0.5.0",
    "slots": [],
    "status": "implemented",
    "target_tag": "input",
    "theme_tokens": [
      "--mcl-surface",
      "--mcl-border",
      "--mcl-text-main",
      "--mcl-text-muted",
      "--mcl-danger",
      "--mcl-focus-ring"
    ]
  },
  "link_button": {
    "a11y_role": "link",
    "aliases": [],
    "behavior": [
      "link"
    ],
    "contract_version": 1,
    "default_css_classes": [
      "mcl-link-button"
    ],
    "deprecated": false,
    "display_name": "Link",
    "events": {
      "click": {
        "description": "点击",
        "payload": {}
      }
    },
    "fallback_strategy": "render-disabled-link",
    "input_context": null,
    "layout_props": [
      "layout"
    ],
    "name": "link_button",
    "props": {
      "href": {
        "aliases": [],
        "default": null,
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": true,
        "type": "string"
      },
      "text": {
        "aliases": [],
        "default": null,
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": true,
        "type": "string"
      }
    },
    "render_role": "link_button",
    "renderer_support": {
      "canvas": "planned",
      "dom": "full",
      "native": "planned"
    },
    "replacement": "",
    "since": "0.5.0",
    "slots": [],
    "status": "implemented",
    "target_tag": "a",
    "theme_tokens": []
  },
  "markdown": {
    "a11y_role": "article",
    "aliases": [],
    "behavior": [],
    "contract_version": 1,
    "default_css_classes": [
      "mcl-markdown-container"
    ],
    "deprecated": false,
    "display_name": "Markdown",
    "events": {},
    "fallback_strategy": "render-markdown-placeholder",
    "input_context": null,
    "layout_props": [
      "layout"
    ],
    "name": "markdown",
    "props": {
      "text": {
        "aliases": [],
        "default": null,
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": true,
        "type": "string"
      },
      "theme": {
        "aliases": [],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      }
    },
    "render_role": "markdown",
    "renderer_support": {
      "canvas": "planned",
      "dom": "full",
      "native": "planned"
    },
    "replacement": "",
    "since": "0.5.0",
    "slots": [],
    "status": "implemented",
    "target_tag": "div",
    "theme_tokens": []
  },
  "menu": {
    "a11y_role": "menu",
    "aliases": [
      "dropdown"
    ],
    "behavior": [
      "menu"
    ],
    "contract_version": 1,
    "default_css_classes": [
      "mcl-menu"
    ],
    "deprecated": false,
    "display_name": "Menu",
    "events": {
      "close": {
        "description": "关闭请求",
        "payload": {}
      },
      "select": {
        "description": "选择菜单项",
        "payload": {
          "input_context": "string",
          "value": "string"
        }
      }
    },
    "fallback_strategy": "render-empty-menu",
    "input_context": {
      "default": "",
      "semantics": "当前选中菜单项 key",
      "type": "string"
    },
    "layout_props": [
      "layout"
    ],
    "name": "menu",
    "props": {
      "aria_label": {
        "aliases": [
          "label"
        ],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "items": {
        "aliases": [],
        "default": null,
        "deprecated": false,
        "description": "string 或 {key,label,disabled,icon}",
        "enum": [],
        "item_fields": {},
        "item_type": "string|object",
        "required": true,
        "type": "array"
      },
      "open": {
        "aliases": [],
        "default": true,
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "boolean"
      },
      "selected": {
        "aliases": [],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      }
    },
    "render_role": "menu",
    "renderer_support": {
      "canvas": "planned",
      "dom": "full",
      "native": "planned"
    },
    "replacement": "",
    "since": "0.5.0",
    "slots": [],
    "status": "implemented",
    "target_tag": "div",
    "theme_tokens": [
      "--mcl-surface",
      "--mcl-border",
      "--mcl-text-main",
      "--mcl-focus-ring"
    ]
  },
  "notice": {
    "a11y_role": "status",
    "aliases": [],
    "behavior": [
      "notice"
    ],
    "contract_version": 1,
    "default_css_classes": [
      "mcl-notice"
    ],
    "deprecated": false,
    "display_name": "Notice / Toast",
    "events": {
      "close": {
        "description": "关闭请求",
        "payload": {}
      }
    },
    "fallback_strategy": "render-empty-notice",
    "input_context": null,
    "layout_props": [
      "layout"
    ],
    "name": "notice",
    "props": {
      "aria_live": {
        "aliases": [],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [
          "",
          "polite",
          "assertive"
        ],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "close_text": {
        "aliases": [],
        "default": "关闭",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "dismissible": {
        "aliases": [],
        "default": false,
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "boolean"
      },
      "kind": {
        "aliases": [],
        "default": "info",
        "deprecated": false,
        "description": "",
        "enum": [
          "info",
          "success",
          "warning",
          "error"
        ],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "text": {
        "aliases": [],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "title": {
        "aliases": [],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      }
    },
    "render_role": "notice",
    "renderer_support": {
      "canvas": "planned",
      "dom": "full",
      "native": "planned"
    },
    "replacement": "",
    "since": "0.5.0",
    "slots": [],
    "status": "implemented",
    "target_tag": "div",
    "theme_tokens": [
      "--mcl-surface",
      "--mcl-border",
      "--mcl-info",
      "--mcl-success",
      "--mcl-warning",
      "--mcl-danger"
    ]
  },
  "pagination": {
    "a11y_role": "navigation",
    "aliases": [],
    "behavior": [
      "pagination"
    ],
    "contract_version": 1,
    "default_css_classes": [
      "mcl-pagination"
    ],
    "deprecated": false,
    "display_name": "Pagination",
    "events": {
      "change": {
        "description": "页码变更",
        "payload": {
          "input_context": "integer",
          "page": "integer"
        }
      }
    },
    "fallback_strategy": "render-empty-pagination",
    "input_context": {
      "default": 1,
      "semantics": "当前页码",
      "type": "integer"
    },
    "layout_props": [
      "layout"
    ],
    "name": "pagination",
    "props": {
      "label": {
        "aliases": [
          "aria_label"
        ],
        "default": "分页",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "page": {
        "aliases": [],
        "default": 1,
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "integer"
      },
      "pages": {
        "aliases": [],
        "default": 1,
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "integer"
      },
      "per_page": {
        "aliases": [],
        "default": 20,
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "integer"
      },
      "siblings": {
        "aliases": [],
        "default": 1,
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "integer"
      },
      "total": {
        "aliases": [],
        "default": 0,
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "integer"
      }
    },
    "render_role": "pagination",
    "renderer_support": {
      "canvas": "planned",
      "dom": "full",
      "native": "planned"
    },
    "replacement": "",
    "since": "0.5.0",
    "slots": [],
    "status": "implemented",
    "target_tag": "nav",
    "theme_tokens": [
      "--mcl-border",
      "--mcl-surface",
      "--mcl-interactive",
      "--mcl-focus-ring"
    ]
  },
  "popover": {
    "a11y_role": "dialog",
    "aliases": [],
    "behavior": [
      "popover"
    ],
    "contract_version": 1,
    "default_css_classes": [
      "mcl-popover"
    ],
    "deprecated": false,
    "display_name": "Popover",
    "events": {
      "close": {
        "description": "关闭",
        "payload": {}
      },
      "toggle": {
        "description": "展开/收起",
        "payload": {
          "open": "boolean"
        }
      }
    },
    "fallback_strategy": "render-text",
    "input_context": null,
    "layout_props": [
      "layout"
    ],
    "name": "popover",
    "props": {
      "content": {
        "aliases": [],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "content_id": {
        "aliases": [],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "open": {
        "aliases": [],
        "default": false,
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "boolean"
      },
      "placement": {
        "aliases": [],
        "default": "bottom",
        "deprecated": false,
        "description": "",
        "enum": [
          "top",
          "bottom",
          "left",
          "right"
        ],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "trigger": {
        "aliases": [],
        "default": "click",
        "deprecated": false,
        "description": "",
        "enum": [
          "click",
          "focus"
        ],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      }
    },
    "render_role": "popover",
    "renderer_support": {
      "canvas": "planned",
      "dom": "full",
      "native": "planned"
    },
    "replacement": "",
    "since": "0.5.0",
    "slots": [
      {
        "description": "触发元素",
        "name": "default",
        "required": true
      }
    ],
    "status": "implemented",
    "target_tag": "span",
    "theme_tokens": [
      "--mcl-surface",
      "--mcl-border",
      "--mcl-text-main"
    ]
  },
  "progress": {
    "a11y_role": "progressbar",
    "aliases": [],
    "behavior": [],
    "contract_version": 1,
    "default_css_classes": [
      "mcl-progress"
    ],
    "deprecated": false,
    "display_name": "Progress",
    "events": {},
    "fallback_strategy": "render-empty-progress",
    "input_context": null,
    "layout_props": [
      "layout"
    ],
    "name": "progress",
    "props": {
      "label": {
        "aliases": [],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "max": {
        "aliases": [],
        "default": 100,
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "number"
      },
      "show_value": {
        "aliases": [],
        "default": false,
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "boolean"
      },
      "value": {
        "aliases": [],
        "default": 0,
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "number"
      }
    },
    "render_role": "progress",
    "renderer_support": {
      "canvas": "planned",
      "dom": "full",
      "native": "planned"
    },
    "replacement": "",
    "since": "0.5.0",
    "slots": [],
    "status": "implemented",
    "target_tag": "div",
    "theme_tokens": [
      "--mcl-surface",
      "--mcl-accent",
      "--mcl-text-main"
    ]
  },
  "radio": {
    "a11y_role": "radiogroup",
    "aliases": [],
    "behavior": [
      "radio"
    ],
    "contract_version": 1,
    "default_css_classes": [
      "mcl-radio-group"
    ],
    "deprecated": false,
    "display_name": "Radio Group",
    "events": {
      "change": {
        "description": "选择变更",
        "payload": {
          "input_context": "any",
          "value": "any"
        }
      }
    },
    "fallback_strategy": "render-empty-radio-group",
    "input_context": {
      "default": "",
      "semantics": "选中项原始 value",
      "type": "any"
    },
    "layout_props": [
      "layout"
    ],
    "name": "radio",
    "props": {
      "model": {
        "aliases": [],
        "default": null,
        "deprecated": true,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "options": {
        "aliases": [],
        "default": null,
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": "string|object",
        "required": true,
        "type": "array"
      },
      "默认选中项": {
        "aliases": [
          "default_value"
        ],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "any"
      }
    },
    "render_role": "radio",
    "renderer_support": {
      "canvas": "planned",
      "dom": "full",
      "native": "planned"
    },
    "replacement": "",
    "since": "0.5.0",
    "slots": [],
    "status": "implemented",
    "target_tag": "fieldset",
    "theme_tokens": []
  },
  "select": {
    "a11y_role": "combobox",
    "aliases": [],
    "behavior": [
      "select"
    ],
    "contract_version": 1,
    "default_css_classes": [
      "mcl-select"
    ],
    "deprecated": false,
    "display_name": "Select",
    "events": {
      "change": {
        "description": "选择变更",
        "payload": {
          "input_context": "any",
          "value": "any"
        }
      }
    },
    "fallback_strategy": "render-empty-select",
    "input_context": {
      "default": "",
      "semantics": "选中项原始 value",
      "type": "any"
    },
    "layout_props": [
      "layout"
    ],
    "name": "select",
    "props": {
      "model": {
        "aliases": [],
        "default": null,
        "deprecated": true,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "options": {
        "aliases": [],
        "default": null,
        "deprecated": false,
        "description": "{label,value} 或字符串",
        "enum": [],
        "item_fields": {},
        "item_type": "string|object",
        "required": true,
        "type": "array"
      },
      "value": {
        "aliases": [],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      }
    },
    "render_role": "select",
    "renderer_support": {
      "canvas": "planned",
      "dom": "full",
      "native": "planned"
    },
    "replacement": "",
    "since": "0.5.0",
    "slots": [],
    "status": "implemented",
    "target_tag": "select",
    "theme_tokens": [
      "--mcl-surface",
      "--mcl-border",
      "--mcl-text-main",
      "--mcl-text-muted",
      "--mcl-danger",
      "--mcl-focus-ring"
    ]
  },
  "svg": {
    "a11y_role": "img",
    "aliases": [],
    "behavior": [],
    "contract_version": 1,
    "default_css_classes": [
      "mcl-svg"
    ],
    "deprecated": false,
    "display_name": "SVG",
    "events": {
      "click": {
        "description": "点击",
        "payload": {
          "value": "any"
        }
      }
    },
    "fallback_strategy": "render-default-icon",
    "input_context": null,
    "layout_props": [
      "layout"
    ],
    "name": "svg",
    "props": {},
    "render_role": "svg",
    "renderer_support": {
      "canvas": "planned",
      "dom": "full",
      "native": "planned"
    },
    "replacement": "",
    "since": "0.5.0",
    "slots": [],
    "status": "implemented",
    "target_tag": "span",
    "theme_tokens": []
  },
  "tab_view": {
    "a11y_role": "tablist",
    "aliases": [],
    "behavior": [
      "tablist"
    ],
    "contract_version": 1,
    "default_css_classes": [
      "mcl-tab-view"
    ],
    "deprecated": false,
    "display_name": "Tabs",
    "events": {
      "change": {
        "description": "活动 tab 变更",
        "payload": {
          "input_context": "string",
          "value": "string"
        }
      }
    },
    "fallback_strategy": "render-empty-tabs",
    "input_context": {
      "default": "",
      "semantics": "当前 tab key",
      "type": "string"
    },
    "layout_props": [
      "layout"
    ],
    "name": "tab_view",
    "props": {
      "active": {
        "aliases": [],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "aria_label": {
        "aliases": [
          "label"
        ],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "tabs": {
        "aliases": [],
        "default": null,
        "deprecated": false,
        "description": "string 或 {key,label,disabled,panel_id}",
        "enum": [],
        "item_fields": {},
        "item_type": "string|object",
        "required": true,
        "type": "array"
      }
    },
    "render_role": "tab_view",
    "renderer_support": {
      "canvas": "planned",
      "dom": "full",
      "native": "planned"
    },
    "replacement": "",
    "since": "0.5.0",
    "slots": [],
    "status": "implemented",
    "target_tag": "div",
    "theme_tokens": [
      "--mcl-border",
      "--mcl-surface",
      "--mcl-text-main",
      "--mcl-accent"
    ]
  },
  "table": {
    "a11y_role": "table",
    "aliases": [
      "data_grid"
    ],
    "behavior": [
      "table"
    ],
    "contract_version": 1,
    "default_css_classes": [
      "mcl-table"
    ],
    "deprecated": false,
    "display_name": "Table / Data Grid",
    "events": {
      "change": {
        "description": "行选择变更",
        "payload": {
          "input_context": "array",
          "selected": "array",
          "value": "array"
        }
      },
      "click": {
        "description": "行点击",
        "payload": {
          "row": "object",
          "value": "any"
        }
      },
      "sort": {
        "description": "排序请求",
        "payload": {
          "sort_by": "string",
          "sort_order": "string"
        }
      }
    },
    "fallback_strategy": "render-empty-table",
    "input_context": {
      "default": [],
      "semantics": "选中行 key 列表",
      "type": "array"
    },
    "layout_props": [
      "layout"
    ],
    "name": "table",
    "props": {
      "aria_label": {
        "aliases": [
          "label"
        ],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "columns": {
        "aliases": [],
        "default": null,
        "deprecated": false,
        "description": "列定义：string 或 {key,label,align,width,sortable}",
        "enum": [],
        "item_fields": {},
        "item_type": "string|object",
        "required": true,
        "type": "array"
      },
      "empty_text": {
        "aliases": [],
        "default": "",
        "deprecated": false,
        "description": "空态文案",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "error_text": {
        "aliases": [],
        "default": "",
        "deprecated": false,
        "description": "错误态文案",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "row_key": {
        "aliases": [],
        "default": "id",
        "deprecated": false,
        "description": "行主键字段",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "rows": {
        "aliases": [],
        "default": null,
        "deprecated": false,
        "description": "行数据",
        "enum": [],
        "item_fields": {},
        "item_type": "object",
        "required": true,
        "type": "array"
      },
      "selectable": {
        "aliases": [],
        "default": false,
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "boolean"
      },
      "sort_by": {
        "aliases": [],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "sort_order": {
        "aliases": [],
        "default": "asc",
        "deprecated": false,
        "description": "",
        "enum": [
          "asc",
          "desc"
        ],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "state": {
        "aliases": [],
        "default": "default",
        "deprecated": false,
        "description": "",
        "enum": [
          "default",
          "loading",
          "empty",
          "error"
        ],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      }
    },
    "render_role": "table",
    "renderer_support": {
      "canvas": "planned",
      "dom": "full",
      "native": "planned"
    },
    "replacement": "",
    "since": "0.5.0",
    "slots": [],
    "status": "implemented",
    "target_tag": "table",
    "theme_tokens": [
      "--mcl-border",
      "--mcl-surface",
      "--mcl-text-main",
      "--mcl-focus-ring"
    ]
  },
  "text_input": {
    "a11y_role": "textbox",
    "aliases": [],
    "behavior": [],
    "contract_version": 1,
    "default_css_classes": [
      "mcl-text-input"
    ],
    "deprecated": true,
    "display_name": "Text Input (deprecated)",
    "events": {
      "blur": {
        "description": "失焦",
        "payload": {}
      },
      "change": {
        "description": "值变更",
        "payload": {
          "input_context": "string"
        }
      },
      "focus": {
        "description": "获得焦点",
        "payload": {}
      },
      "input": {
        "description": "输入",
        "payload": {
          "input_context": "string"
        }
      }
    },
    "fallback_strategy": "render-readonly-input",
    "input_context": {
      "default": "",
      "semantics": "输入框当前值",
      "type": "string"
    },
    "layout_props": [
      "layout"
    ],
    "name": "text_input",
    "props": {
      "model": {
        "aliases": [],
        "default": null,
        "deprecated": true,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "placeholder": {
        "aliases": [],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "type": {
        "aliases": [],
        "default": "text",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "value": {
        "aliases": [],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      }
    },
    "render_role": "text_input",
    "renderer_support": {
      "canvas": "planned",
      "dom": "full",
      "native": "planned"
    },
    "replacement": "input",
    "since": "0.5.0",
    "slots": [],
    "status": "deprecated",
    "target_tag": "input",
    "theme_tokens": []
  },
  "textarea": {
    "a11y_role": "textbox",
    "aliases": [],
    "behavior": [
      "input"
    ],
    "contract_version": 1,
    "default_css_classes": [
      "mcl-textarea"
    ],
    "deprecated": false,
    "display_name": "Textarea",
    "events": {
      "blur": {
        "description": "失焦",
        "payload": {}
      },
      "change": {
        "description": "值变更",
        "payload": {
          "input_context": "string"
        }
      },
      "focus": {
        "description": "获得焦点",
        "payload": {}
      },
      "input": {
        "description": "输入",
        "payload": {
          "input_context": "string"
        }
      }
    },
    "fallback_strategy": "render-readonly-input",
    "input_context": {
      "default": "",
      "semantics": "多行文本当前值",
      "type": "string"
    },
    "layout_props": [
      "layout"
    ],
    "name": "textarea",
    "props": {
      "cols": {
        "aliases": [],
        "default": null,
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "integer"
      },
      "maxlength": {
        "aliases": [],
        "default": null,
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "integer"
      },
      "model": {
        "aliases": [],
        "default": null,
        "deprecated": true,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "placeholder": {
        "aliases": [],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "readonly": {
        "aliases": [],
        "default": false,
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "boolean"
      },
      "rows": {
        "aliases": [],
        "default": 4,
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "integer"
      },
      "value": {
        "aliases": [],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "wrap": {
        "aliases": [],
        "default": "soft",
        "deprecated": false,
        "description": "",
        "enum": [
          "soft",
          "hard",
          "off"
        ],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      }
    },
    "render_role": "textarea",
    "renderer_support": {
      "canvas": "planned",
      "dom": "full",
      "native": "planned"
    },
    "replacement": "",
    "since": "0.5.0",
    "slots": [],
    "status": "implemented",
    "target_tag": "textarea",
    "theme_tokens": [
      "--mcl-surface",
      "--mcl-border",
      "--mcl-text-main",
      "--mcl-text-muted",
      "--mcl-danger",
      "--mcl-focus-ring"
    ]
  },
  "time_select": {
    "a11y_role": "textbox",
    "aliases": [],
    "behavior": [
      "input"
    ],
    "contract_version": 1,
    "default_css_classes": [
      "mcl-time-select"
    ],
    "deprecated": false,
    "display_name": "Time Select",
    "events": {
      "change": {
        "description": "时间变更",
        "payload": {
          "input_context": "string",
          "value": "string"
        }
      }
    },
    "fallback_strategy": "fallback-to-text-input",
    "input_context": {
      "default": "",
      "semantics": "时间字符串",
      "type": "string"
    },
    "layout_props": [
      "layout"
    ],
    "name": "time_select",
    "props": {
      "model": {
        "aliases": [],
        "default": null,
        "deprecated": true,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "时间格式": {
        "aliases": [
          "format"
        ],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "默认时间": {
        "aliases": [
          "default_time"
        ],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      }
    },
    "render_role": "time_select",
    "renderer_support": {
      "canvas": "planned",
      "dom": "full",
      "native": "planned"
    },
    "replacement": "",
    "since": "0.5.0",
    "slots": [],
    "status": "implemented",
    "target_tag": "input",
    "theme_tokens": []
  },
  "tooltip": {
    "a11y_role": "tooltip",
    "aliases": [],
    "behavior": [
      "tooltip"
    ],
    "contract_version": 1,
    "default_css_classes": [
      "mcl-tooltip"
    ],
    "deprecated": false,
    "display_name": "Tooltip",
    "events": {},
    "fallback_strategy": "render-text",
    "input_context": null,
    "layout_props": [
      "layout"
    ],
    "name": "tooltip",
    "props": {
      "content": {
        "aliases": [],
        "default": null,
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": true,
        "type": "string"
      },
      "content_id": {
        "aliases": [],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "placement": {
        "aliases": [],
        "default": "top",
        "deprecated": false,
        "description": "",
        "enum": [
          "top",
          "bottom",
          "left",
          "right"
        ],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      }
    },
    "render_role": "tooltip",
    "renderer_support": {
      "canvas": "planned",
      "dom": "full",
      "native": "planned"
    },
    "replacement": "",
    "since": "0.5.0",
    "slots": [
      {
        "description": "触发元素",
        "name": "default",
        "required": true
      }
    ],
    "status": "implemented",
    "target_tag": "span",
    "theme_tokens": [
      "--mcl-surface",
      "--mcl-border",
      "--mcl-text-main"
    ]
  },
  "tree": {
    "a11y_role": "tree",
    "aliases": [],
    "behavior": [],
    "contract_version": 1,
    "default_css_classes": [
      "mcl-tree"
    ],
    "deprecated": false,
    "display_name": "Tree",
    "events": {
      "select": {
        "description": "选择节点",
        "payload": {
          "value": "string"
        }
      },
      "toggle": {
        "description": "展开/收起",
        "payload": {
          "expanded": "boolean",
          "value": "string"
        }
      }
    },
    "fallback_strategy": "render-universal-container",
    "input_context": null,
    "layout_props": [
      "layout"
    ],
    "name": "tree",
    "props": {
      "expanded": {
        "aliases": [],
        "default": [],
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "array"
      },
      "node_key": {
        "aliases": [],
        "default": "id",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "nodes": {
        "aliases": [],
        "default": null,
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": "object",
        "required": true,
        "type": "array"
      },
      "selected": {
        "aliases": [],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      }
    },
    "render_role": "tree",
    "renderer_support": {
      "canvas": "planned",
      "dom": "planned",
      "native": "planned"
    },
    "replacement": "",
    "since": "0.5.0",
    "slots": [],
    "status": "planned",
    "target_tag": "div",
    "theme_tokens": []
  },
  "upload": {
    "a11y_role": "button",
    "aliases": [],
    "behavior": [
      "upload"
    ],
    "contract_version": 1,
    "default_css_classes": [
      "mcl-upload"
    ],
    "deprecated": false,
    "display_name": "Upload",
    "events": {
      "change": {
        "description": "上传完成",
        "payload": {
          "input_context": "array"
        }
      }
    },
    "fallback_strategy": "render-disabled-upload",
    "input_context": {
      "default": [],
      "semantics": "已上传文件描述符列表（file_name/file_size/file_type/file_path）",
      "type": "array"
    },
    "layout_props": [
      "layout"
    ],
    "name": "upload",
    "props": {
      "接收文件类型": {
        "aliases": [
          "accept"
        ],
        "default": "",
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "string"
      },
      "最大文件大小": {
        "aliases": [
          "max_file_size"
        ],
        "default": null,
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "integer"
      }
    },
    "render_role": "upload",
    "renderer_support": {
      "canvas": "planned",
      "dom": "full",
      "native": "planned"
    },
    "replacement": "",
    "since": "0.5.0",
    "slots": [],
    "status": "implemented",
    "target_tag": "div",
    "theme_tokens": []
  },
  "video": {
    "a11y_role": "video",
    "aliases": [],
    "behavior": [],
    "contract_version": 1,
    "default_css_classes": [
      "mcl-video"
    ],
    "deprecated": false,
    "display_name": "Video",
    "events": {},
    "fallback_strategy": "render-video-empty",
    "input_context": null,
    "layout_props": [
      "layout"
    ],
    "name": "video",
    "props": {
      "autoplay": {
        "aliases": [],
        "default": false,
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "boolean"
      },
      "controls": {
        "aliases": [],
        "default": true,
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "boolean"
      },
      "url": {
        "aliases": [],
        "default": null,
        "deprecated": false,
        "description": "视频地址",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": true,
        "type": "string"
      }
    },
    "render_role": "video",
    "renderer_support": {
      "canvas": "planned",
      "dom": "full",
      "native": "planned"
    },
    "replacement": "",
    "since": "0.5.0",
    "slots": [],
    "status": "implemented",
    "target_tag": "video",
    "theme_tokens": []
  },
  "virtual_list": {
    "a11y_role": "list",
    "aliases": [],
    "behavior": [],
    "contract_version": 1,
    "default_css_classes": [
      "mcl-virtual-list"
    ],
    "deprecated": false,
    "display_name": "Virtual List",
    "events": {
      "scroll": {
        "description": "滚动",
        "payload": {
          "offset": "number"
        }
      }
    },
    "fallback_strategy": "render-universal-container",
    "input_context": null,
    "layout_props": [
      "layout"
    ],
    "name": "virtual_list",
    "props": {
      "height": {
        "aliases": [],
        "default": 400,
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "integer"
      },
      "item_height": {
        "aliases": [],
        "default": 48,
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "integer"
      },
      "items": {
        "aliases": [],
        "default": null,
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": "any",
        "required": true,
        "type": "array"
      },
      "overscan": {
        "aliases": [],
        "default": 4,
        "deprecated": false,
        "description": "",
        "enum": [],
        "item_fields": {},
        "item_type": null,
        "required": false,
        "type": "integer"
      }
    },
    "render_role": "virtual_list",
    "renderer_support": {
      "canvas": "planned",
      "dom": "planned",
      "native": "planned"
    },
    "replacement": "",
    "since": "0.5.0",
    "slots": [],
    "status": "planned",
    "target_tag": "div",
    "theme_tokens": []
  }
} as Record<string, ComponentDescriptor>;

export const COMPONENT_ALIASES: Record<string, string> = {
  "data_grid": "table",
  "dropdown": "menu"
} as Record<string, string>;

export function getComponentDescriptor(name?: string | null): ComponentDescriptor | null {
  if (!name) return null;
  const key = COMPONENT_ALIASES[String(name)] ?? String(name);
  return COMPONENT_CONTRACTS[key] ?? null;
}

export function resolveRenderRole(name?: string | null): string {
  const descriptor = getComponentDescriptor(name);
  return descriptor ? descriptor.render_role : String(name ?? "");
}

export function isImplementedComponent(name?: string | null): boolean {
  const descriptor = getComponentDescriptor(name);
  return Boolean(descriptor && (descriptor.status === "implemented" || descriptor.status === "deprecated"));
}

export function componentInputContextDefault(name?: string | null): any {
  const descriptor = getComponentDescriptor(name);
  if (!descriptor || !descriptor.input_context) return undefined;
  return descriptor.input_context.default;
}

export function componentSupportsEvent(name?: string | null, eventName?: string | null): boolean {
  const descriptor = getComponentDescriptor(name);
  if (!descriptor) return false;
  const key = String(eventName ?? "").replace(/^on/i, "").toLowerCase();
  return Object.prototype.hasOwnProperty.call(descriptor.events ?? {}, key);
}
