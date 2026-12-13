"""The single source of truth for built-in MCL component contracts.

Every component is described by a renderer-neutral descriptor: props schema,
events, slots, input-context semantics, a11y role, behaviour hooks, theme
tokens and renderer support.  The browser TypeScript table and
``contracts/components.json`` are **generated** from :meth:`ComponentRegistry.contract_table`
(see ``scripts/generate-component-contract.py``); do not edit those by hand.

The legacy ``required`` / ``optional`` / ``supported_events`` / ``target_tag``
shape is derived from the descriptor so older compiler code and tests keep
working.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

COMPONENT_CONTRACT_VERSION = 1
CONTRACT_SOURCE = "sdk/src/mcl_sdk/domain/parser/registry.py"

#: Aliases resolve to a canonical descriptor but preserve their own name in the
#: rendered ``data-mcl-component`` attribute.
COMPONENT_ALIASES: Dict[str, str] = {
    "data_grid": "table",
    "dropdown": "menu",
}

#: Props every component may receive without being component-specific.
UNIVERSAL_PROPS = frozenset(
    {
        "class",
        "id",
        "layout",
        "skeleton",
        "skeleton_rows",
        "text",
        "textContent",
        "role",
        "tabindex",
        "title",
        "style",
        "input_context",
    }
)

#: Prop prefixes that are always allowed (DOM hooks / a11y hooks).
UNIVERSAL_PROP_PREFIXES = ("data-", "aria-")


def _prop(
    type_name: str,
    *,
    required: bool = False,
    default: Any = None,
    enum: Optional[List[Any]] = None,
    description: str = "",
    aliases: Optional[List[str]] = None,
    deprecated: bool = False,
    item_type: Optional[str] = None,
    item_fields: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    return {
        "type": type_name,
        "required": bool(required),
        "default": default,
        "enum": list(enum or []),
        "description": description,
        "aliases": list(aliases or []),
        "deprecated": bool(deprecated),
        "item_type": item_type,
        "item_fields": dict(item_fields or {}),
    }


def _event(description: str = "", payload: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    return {"description": description, "payload": dict(payload or {})}


def _descriptor(
    name: str,
    display_name: str,
    *,
    render_role: Optional[str] = None,
    a11y_role: str = "generic",
    target_tag: str = "div",
    default_css_classes: Optional[List[str]] = None,
    fallback_strategy: str = "render-universal-container",
    props: Optional[Dict[str, Dict[str, Any]]] = None,
    events: Optional[Dict[str, Dict[str, Any]]] = None,
    slots: Optional[List[Dict[str, Any]]] = None,
    input_context: Optional[Dict[str, Any]] = None,
    theme_tokens: Optional[List[str]] = None,
    behavior: Optional[List[str]] = None,
    status: str = "implemented",
    since: str = "0.5.0",
    deprecated: bool = False,
    replacement: str = "",
    renderer_support: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    return {
        "name": name,
        "display_name": display_name,
        "contract_version": COMPONENT_CONTRACT_VERSION,
        "status": status,
        "since": since,
        "render_role": render_role or name,
        "a11y_role": a11y_role,
        "target_tag": target_tag,
        "default_css_classes": list(default_css_classes or []),
        "fallback_strategy": fallback_strategy,
        "props": dict(props or {}),
        "events": dict(events or {}),
        "slots": list(slots or []),
        "input_context": input_context,
        "theme_tokens": list(theme_tokens or []),
        "layout_props": ["layout"],
        "behavior": list(behavior or []),
        "renderer_support": {
            "dom": "full",
            "canvas": "planned",
            "native": "planned",
            **(renderer_support or {}),
        },
        "deprecated": bool(deprecated),
        "replacement": replacement,
        "aliases": [alias for alias, target in COMPONENT_ALIASES.items() if target == name],
    }


_THEME = ["--mcl-surface", "--mcl-border", "--mcl-text-main", "--mcl-text-muted"]
_FORM_THEME = [*_THEME, "--mcl-danger", "--mcl-focus-ring"]

COMPONENT_SPECS: Dict[str, Dict[str, Any]] = {
    "img": _descriptor(
        "img",
        "Image",
        a11y_role="img",
        target_tag="img",
        default_css_classes=["mcl-img"],
        props={
            "url": _prop("string", required=True, aliases=["src"], description="图片地址"),
            "src": _prop("string", description="url 的兼容别名"),
            "alt": _prop("string", default="", description="替代文本"),
        },
        fallback_strategy="render-image-placeholder",
    ),
    "video": _descriptor(
        "video",
        "Video",
        a11y_role="video",
        target_tag="video",
        default_css_classes=["mcl-video"],
        props={
            "url": _prop("string", required=True, description="视频地址"),
            "autoplay": _prop("boolean", default=False),
            "controls": _prop("boolean", default=True),
        },
        fallback_strategy="render-video-empty",
    ),
    "chart": _descriptor(
        "chart",
        "Chart",
        a11y_role="img",
        target_tag="div",
        default_css_classes=["mcl-chart"],
        props={
            "type": _prop(
                "string",
                required=True,
                default="line",
                enum=["line", "bar", "pie", "area", "scatter"],
                description="图表类型",
            ),
            "data": _prop("any", required=True, description="图表数据"),
            "title": _prop("string", default=""),
            "empty_text": _prop("string", default=""),
        },
        fallback_strategy="render-chart-placeholder",
    ),
    "svg": _descriptor(
        "svg",
        "SVG",
        a11y_role="img",
        target_tag="span",
        default_css_classes=["mcl-svg"],
        # SVG is a display-only component: its content comes from styles
        # (``content: <svg .../>``) and it must not force an id. ``id``/``class``
        # are universal props and remain usable for styling and targeting.
        # Icons are commonly used as buttons, so the click event is part of the
        # contract (the renderer binds it to the wrapping element).
        events={"click": _event("点击", {"value": "any"})},
        fallback_strategy="render-default-icon",
    ),
    "button": _descriptor(
        "button",
        "Button",
        a11y_role="button",
        target_tag="button",
        default_css_classes=["mcl-button"],
        props={
            "text": _prop("string", required=True, description="按钮文案"),
            "disabled": _prop("boolean", default=False),
            "type": _prop("string", default="button", enum=["button", "submit", "reset"]),
        },
        events={"click": _event("点击", {"value": "any"})},
        fallback_strategy="disable-button",
        theme_tokens=["--mcl-interactive", "--mcl-interactive-hover", "--mcl-focus-ring"],
        behavior=["button"],
        # T3: painted by the Canvas prototype (box + text + click/focus).
        renderer_support={"dom": "full", "canvas": "full", "native": "full"},
    ),
    "link_button": _descriptor(
        "link_button",
        "Link",
        a11y_role="link",
        target_tag="a",
        default_css_classes=["mcl-link-button"],
        props={
            "href": _prop("string", required=True),
            "text": _prop("string", required=True),
        },
        events={"click": _event("点击")},
        fallback_strategy="render-disabled-link",
        behavior=["link"],
    ),
    "input": _descriptor(
        "input",
        "Input",
        a11y_role="textbox",
        target_tag="input",
        default_css_classes=["mcl-input"],
        props={
            "placeholder": _prop("string", default=""),
            "type": _prop(
                "string",
                default="text",
                enum=["text", "email", "password", "number", "search", "tel", "url", "date", "time"],
            ),
            "value": _prop("string", default=""),
            "maxlength": _prop("integer"),
            "minlength": _prop("integer"),
            "readonly": _prop("boolean", default=False),
            "disabled": _prop("boolean", default=False),
            "autocomplete": _prop("string", default=""),
            "model": _prop("string", deprecated=True, description="废弃：使用 get_view_component().input_context"),
        },
        events={
            "input": _event("输入", {"input_context": "string", "value": "string"}),
            "change": _event("值变更", {"input_context": "string", "value": "string"}),
            "focus": _event("获得焦点"),
            "blur": _event("失焦"),
        },
        input_context={"type": "string", "default": "", "semantics": "输入框当前值"},
        fallback_strategy="render-readonly-input",
        theme_tokens=_FORM_THEME,
        behavior=["input"],
        # T3: painted as a box plus a host input overlay; IME, caret and
        # clipboard stay host responsibilities (see renderer contract doc).
        renderer_support={"dom": "full", "canvas": "full", "native": "full"},
    ),
    "text_input": _descriptor(
        "text_input",
        "Text Input (deprecated)",
        render_role="text_input",
        a11y_role="textbox",
        target_tag="input",
        default_css_classes=["mcl-text-input"],
        props={
            "placeholder": _prop("string", default=""),
            "type": _prop("string", default="text"),
            "value": _prop("string", default=""),
            "model": _prop("string", deprecated=True),
        },
        events={
            "input": _event("输入", {"input_context": "string"}),
            "change": _event("值变更", {"input_context": "string"}),
            "focus": _event("获得焦点"),
            "blur": _event("失焦"),
        },
        input_context={"type": "string", "default": "", "semantics": "输入框当前值"},
        fallback_strategy="render-readonly-input",
        status="deprecated",
        deprecated=True,
        replacement="input",
    ),
    "textarea": _descriptor(
        "textarea",
        "Textarea",
        a11y_role="textbox",
        target_tag="textarea",
        default_css_classes=["mcl-textarea"],
        props={
            "placeholder": _prop("string", default=""),
            "rows": _prop("integer", default=4),
            "cols": _prop("integer"),
            "wrap": _prop("string", default="soft", enum=["soft", "hard", "off"]),
            "maxlength": _prop("integer"),
            "readonly": _prop("boolean", default=False),
            "model": _prop("string", deprecated=True),
            "value": _prop("string", default=""),
        },
        events={
            "input": _event("输入", {"input_context": "string"}),
            "change": _event("值变更", {"input_context": "string"}),
            "focus": _event("获得焦点"),
            "blur": _event("失焦"),
        },
        input_context={"type": "string", "default": "", "semantics": "多行文本当前值"},
        fallback_strategy="render-readonly-input",
        theme_tokens=_FORM_THEME,
        behavior=["input"],
    ),
    "select": _descriptor(
        "select",
        "Select",
        a11y_role="combobox",
        target_tag="select",
        default_css_classes=["mcl-select"],
        props={
            "options": _prop("array", required=True, item_type="string|object", description="{label,value} 或字符串"),
            "value": _prop("string", default=""),
            "model": _prop("string", deprecated=True),
        },
        events={"change": _event("选择变更", {"input_context": "any", "value": "any"})},
        input_context={"type": "any", "default": "", "semantics": "选中项原始 value"},
        fallback_strategy="render-empty-select",
        theme_tokens=_FORM_THEME,
        behavior=["select"],
    ),
    "radio": _descriptor(
        "radio",
        "Radio Group",
        a11y_role="radiogroup",
        target_tag="fieldset",
        default_css_classes=["mcl-radio-group"],
        props={
            "options": _prop("array", required=True, item_type="string|object"),
            "默认选中项": _prop("any", default="", aliases=["default_value"]),
            "model": _prop("string", deprecated=True),
        },
        events={"change": _event("选择变更", {"input_context": "any", "value": "any"})},
        input_context={"type": "any", "default": "", "semantics": "选中项原始 value"},
        fallback_strategy="render-empty-radio-group",
        behavior=["radio"],
    ),
    "checkbox": _descriptor(
        "checkbox",
        "Checkbox Group",
        a11y_role="group",
        target_tag="fieldset",
        default_css_classes=["mcl-checkbox-group"],
        props={
            "options": _prop("array", required=True, item_type="string|object"),
            "默认选中项": _prop("array", default=[], aliases=["default_values"]),
            "model": _prop("string", deprecated=True),
        },
        events={"change": _event("勾选变更", {"input_context": "array", "value": "array"})},
        input_context={"type": "array", "default": [], "semantics": "已勾选 value 列表"},
        fallback_strategy="render-empty-checkbox-group",
        behavior=["checkbox"],
    ),
    "time_select": _descriptor(
        "time_select",
        "Time Select",
        a11y_role="textbox",
        target_tag="input",
        default_css_classes=["mcl-time-select"],
        props={
            "时间格式": _prop("string", default="", aliases=["format"]),
            "默认时间": _prop("string", default="", aliases=["default_time"]),
            "model": _prop("string", deprecated=True),
        },
        events={
            "change": _event("时间变更", {"input_context": "string", "value": "string"}),
        },
        input_context={"type": "string", "default": "", "semantics": "时间字符串"},
        fallback_strategy="fallback-to-text-input",
        behavior=["input"],
    ),
    "upload": _descriptor(
        "upload",
        "Upload",
        a11y_role="button",
        target_tag="div",
        default_css_classes=["mcl-upload"],
        props={
            "接收文件类型": _prop("string", default="", aliases=["accept"]),
            "最大文件大小": _prop("integer", aliases=["max_file_size"]),
        },
        events={"change": _event("上传完成", {"input_context": "array"})},
        input_context={
            "type": "array",
            "default": [],
            "semantics": "已上传文件描述符列表（file_name/file_size/file_type/file_path）",
        },
        fallback_strategy="render-disabled-upload",
        behavior=["upload"],
    ),
    "download": _descriptor(
        "download",
        "Download",
        a11y_role="link",
        target_tag="a",
        default_css_classes=["mcl-download"],
        props={
            "下载文件URL": _prop("string", required=True, aliases=["href"]),
            "下载文件名": _prop("string", required=True, aliases=["download", "file_name"]),
        },
        events={"click": _event("点击下载")},
        fallback_strategy="render-disabled-download",
        behavior=["link"],
    ),
    "markdown": _descriptor(
        "markdown",
        "Markdown",
        a11y_role="article",
        target_tag="div",
        default_css_classes=["mcl-markdown-container"],
        props={
            "text": _prop("string", required=True),
            "theme": _prop("string", default=""),
        },
        fallback_strategy="render-markdown-placeholder",
    ),
    # ------------------------------------------------------------------
    # P0: high-frequency primitives (T2)
    # ------------------------------------------------------------------
    "table": _descriptor(
        "table",
        "Table / Data Grid",
        a11y_role="table",
        target_tag="table",
        default_css_classes=["mcl-table"],
        props={
            "columns": _prop(
                "array",
                required=True,
                item_type="string|object",
                description="列定义：string 或 {key,label,align,width,sortable}",
            ),
            "rows": _prop("array", required=True, item_type="object", description="行数据"),
            "row_key": _prop("string", default="id", description="行主键字段"),
            "empty_text": _prop("string", default="", description="空态文案"),
            "error_text": _prop("string", default="", description="错误态文案"),
            "state": _prop("string", default="default", enum=["default", "loading", "empty", "error"]),
            "selectable": _prop("boolean", default=False),
            "sort_by": _prop("string", default=""),
            "sort_order": _prop("string", default="asc", enum=["asc", "desc"]),
            "aria_label": _prop("string", default="", aliases=["label"]),
        },
        events={
            "change": _event("行选择变更", {"input_context": "array", "selected": "array", "value": "array"}),
            "sort": _event("排序请求", {"sort_by": "string", "sort_order": "string"}),
            "click": _event("行点击", {"row": "object", "value": "any"}),
        },
        input_context={"type": "array", "default": [], "semantics": "选中行 key 列表"},
        fallback_strategy="render-empty-table",
        theme_tokens=["--mcl-border", "--mcl-surface", "--mcl-text-main", "--mcl-focus-ring"],
        behavior=["table"],
        renderer_support={"dom": "full", "canvas": "planned", "native": "planned"},
    ),
    "tab_view": _descriptor(
        "tab_view",
        "Tabs",
        a11y_role="tablist",
        target_tag="div",
        default_css_classes=["mcl-tab-view"],
        props={
            "tabs": _prop(
                "array",
                required=True,
                item_type="string|object",
                description="string 或 {key,label,disabled,panel_id}",
            ),
            "active": _prop("string", default=""),
            "aria_label": _prop("string", default="", aliases=["label"]),
        },
        events={"change": _event("活动 tab 变更", {"input_context": "string", "value": "string"})},
        input_context={"type": "string", "default": "", "semantics": "当前 tab key"},
        fallback_strategy="render-empty-tabs",
        theme_tokens=["--mcl-border", "--mcl-surface", "--mcl-text-main", "--mcl-accent"],
        behavior=["tablist"],
    ),
    "dialog": _descriptor(
        "dialog",
        "Dialog",
        a11y_role="dialog",
        target_tag="div",
        default_css_classes=["mcl-dialog"],
        props={
            "open": _prop("boolean", default=False),
            "title": _prop("string", default=""),
            "description": _prop("string", default=""),
            "close_text": _prop("string", default="关闭"),
            "close_on_backdrop": _prop("boolean", default=True),
            "size": _prop("string", default="md", enum=["sm", "md", "lg"]),
            "aria_label": _prop("string", default="", aliases=["label"]),
        },
        events={
            "close": _event("关闭请求"),
            "backdrop": _event("点击遮罩"),
        },
        slots=[{"name": "default", "required": False, "description": "对话框正文"}],
        fallback_strategy="render-empty-dialog",
        theme_tokens=["--mcl-surface", "--mcl-border", "--mcl-overlay", "--mcl-focus-ring"],
        behavior=["dialog"],
    ),
    "notice": _descriptor(
        "notice",
        "Notice / Toast",
        a11y_role="status",
        target_tag="div",
        default_css_classes=["mcl-notice"],
        props={
            "kind": _prop("string", default="info", enum=["info", "success", "warning", "error"]),
            "title": _prop("string", default=""),
            "text": _prop("string", default=""),
            "dismissible": _prop("boolean", default=False),
            "close_text": _prop("string", default="关闭"),
            "aria_live": _prop("string", default="", enum=["", "polite", "assertive"]),
        },
        events={"close": _event("关闭请求")},
        fallback_strategy="render-empty-notice",
        theme_tokens=["--mcl-surface", "--mcl-border", "--mcl-info", "--mcl-success", "--mcl-warning", "--mcl-danger"],
        behavior=["notice"],
    ),
    "form_field": _descriptor(
        "form_field",
        "Form Field",
        a11y_role="group",
        target_tag="div",
        default_css_classes=["mcl-form-field"],
        props={
            "label": _prop("string", default=""),
            "hint": _prop("string", default=""),
            "error": _prop("string", default=""),
            "required": _prop("boolean", default=False),
            "for": _prop("string", default="", aliases=["html_for"]),
            "value": _prop("any", default=None, description="用于静态规则校验的值"),
            "rules": _prop("array", default=[], item_type="object|string"),
            "state": _prop("string", default="default", enum=["default", "error", "disabled"]),
            "aria_label": _prop("string", default="", aliases=["label"]),
        },
        slots=[{"name": "default", "required": True, "description": "单个输入控件"}],
        fallback_strategy="render-universal-container",
        theme_tokens=_FORM_THEME,
        behavior=["form-field"],
    ),
    # ------------------------------------------------------------------
    # P1: lower-frequency primitives (implemented)
    # ------------------------------------------------------------------
    "badge": _descriptor(
        "badge",
        "Badge",
        a11y_role="status",
        target_tag="span",
        default_css_classes=["mcl-badge"],
        props={
            "text": _prop("string", required=True),
            "tone": _prop("string", default="neutral", enum=["neutral", "info", "success", "warning", "danger"]),
            "aria_label": _prop("string", default="", aliases=["label"]),
        },
        fallback_strategy="render-text",
        theme_tokens=["--mcl-surface", "--mcl-text-main"],
    ),
    "avatar": _descriptor(
        "avatar",
        "Avatar",
        a11y_role="img",
        target_tag="span",
        default_css_classes=["mcl-avatar"],
        props={
            "src": _prop("string", default=""),
            "name": _prop("string", default=""),
            "alt": _prop("string", default=""),
            "size": _prop("string", default="md", enum=["sm", "md", "lg"]),
        },
        fallback_strategy="render-avatar-initials",
        theme_tokens=["--mcl-surface", "--mcl-text-main"],
    ),
    "progress": _descriptor(
        "progress",
        "Progress",
        a11y_role="progressbar",
        target_tag="div",
        default_css_classes=["mcl-progress"],
        props={
            "value": _prop("number", default=0),
            "max": _prop("number", default=100),
            "label": _prop("string", default=""),
            "show_value": _prop("boolean", default=False),
        },
        fallback_strategy="render-empty-progress",
        theme_tokens=["--mcl-surface", "--mcl-accent", "--mcl-text-main"],
    ),
    "pagination": _descriptor(
        "pagination",
        "Pagination",
        a11y_role="navigation",
        target_tag="nav",
        default_css_classes=["mcl-pagination"],
        props={
            "page": _prop("integer", default=1),
            "pages": _prop("integer", default=1),
            "total": _prop("integer", default=0),
            "per_page": _prop("integer", default=20),
            "label": _prop("string", default="分页", aliases=["aria_label"]),
            "siblings": _prop("integer", default=1),
        },
        events={"change": _event("页码变更", {"input_context": "integer", "page": "integer"})},
        input_context={"type": "integer", "default": 1, "semantics": "当前页码"},
        fallback_strategy="render-empty-pagination",
        theme_tokens=["--mcl-border", "--mcl-surface", "--mcl-interactive", "--mcl-focus-ring"],
        behavior=["pagination"],
    ),
    "tooltip": _descriptor(
        "tooltip",
        "Tooltip",
        a11y_role="tooltip",
        target_tag="span",
        default_css_classes=["mcl-tooltip"],
        props={
            "content": _prop("string", required=True),
            "placement": _prop("string", default="top", enum=["top", "bottom", "left", "right"]),
            "content_id": _prop("string", default=""),
        },
        slots=[{"name": "default", "required": True, "description": "触发元素"}],
        fallback_strategy="render-text",
        theme_tokens=["--mcl-surface", "--mcl-border", "--mcl-text-main"],
        behavior=["tooltip"],
    ),
    "popover": _descriptor(
        "popover",
        "Popover",
        a11y_role="dialog",
        target_tag="span",
        default_css_classes=["mcl-popover"],
        props={
            "content": _prop("string", default=""),
            "placement": _prop("string", default="bottom", enum=["top", "bottom", "left", "right"]),
            "open": _prop("boolean", default=False),
            "trigger": _prop("string", default="click", enum=["click", "focus"]),
            "content_id": _prop("string", default=""),
        },
        events={"toggle": _event("展开/收起", {"open": "boolean"}), "close": _event("关闭")},
        slots=[{"name": "default", "required": True, "description": "触发元素"}],
        fallback_strategy="render-text",
        theme_tokens=["--mcl-surface", "--mcl-border", "--mcl-text-main"],
        behavior=["popover"],
    ),
    "menu": _descriptor(
        "menu",
        "Menu",
        a11y_role="menu",
        target_tag="div",
        default_css_classes=["mcl-menu"],
        props={
            "items": _prop("array", required=True, item_type="string|object", description="string 或 {key,label,disabled,icon}"),
            "open": _prop("boolean", default=True),
            "selected": _prop("string", default=""),
            "aria_label": _prop("string", default="", aliases=["label"]),
        },
        events={
            "select": _event("选择菜单项", {"input_context": "string", "value": "string"}),
            "close": _event("关闭请求"),
        },
        input_context={"type": "string", "default": "", "semantics": "当前选中菜单项 key"},
        fallback_strategy="render-empty-menu",
        theme_tokens=["--mcl-surface", "--mcl-border", "--mcl-text-main", "--mcl-focus-ring"],
        behavior=["menu"],
    ),
    # ------------------------------------------------------------------
    # P2: descriptors only (planned, not implemented)
    # ------------------------------------------------------------------
    "tree": _descriptor(
        "tree",
        "Tree",
        a11y_role="tree",
        target_tag="div",
        default_css_classes=["mcl-tree"],
        props={
            "nodes": _prop("array", required=True, item_type="object"),
            "expanded": _prop("array", default=[]),
            "selected": _prop("string", default=""),
            "node_key": _prop("string", default="id"),
        },
        events={
            "select": _event("选择节点", {"value": "string"}),
            "toggle": _event("展开/收起", {"value": "string", "expanded": "boolean"}),
        },
        fallback_strategy="render-universal-container",
        status="planned",
        renderer_support={"dom": "planned", "canvas": "planned", "native": "planned"},
    ),
    "virtual_list": _descriptor(
        "virtual_list",
        "Virtual List",
        a11y_role="list",
        target_tag="div",
        default_css_classes=["mcl-virtual-list"],
        props={
            "items": _prop("array", required=True, item_type="any"),
            "item_height": _prop("integer", default=48),
            "height": _prop("integer", default=400),
            "overscan": _prop("integer", default=4),
        },
        events={"scroll": _event("滚动", {"offset": "number"})},
        fallback_strategy="render-universal-container",
        status="planned",
        renderer_support={"dom": "planned", "canvas": "planned", "native": "planned"},
    ),
    "date_picker": _descriptor(
        "date_picker",
        "Date Picker",
        a11y_role="textbox",
        target_tag="input",
        default_css_classes=["mcl-date-picker"],
        props={
            "value": _prop("string", default=""),
            "min": _prop("string", default=""),
            "max": _prop("string", default=""),
            "placeholder": _prop("string", default=""),
        },
        events={"change": _event("日期变更", {"input_context": "string", "value": "string"})},
        input_context={"type": "string", "default": "", "semantics": "ISO 日期字符串"},
        fallback_strategy="render-text-input",
        status="planned",
        renderer_support={"dom": "planned", "canvas": "planned", "native": "planned"},
    ),
}

_UNIVERSAL_METADATA: Dict[str, Any] = {
    "target_tag": "div",
    "default_css_classes": ["mcl-universal"],
    "supported_events": ["click", "change", "input"],
    "fallback_strategy": "render-universal-container",
    "required": [],
    "optional": ["class", "id", "text"],
}


def _legacy_metadata(spec: Dict[str, Any]) -> Dict[str, Any]:
    required = [name for name, prop in spec["props"].items() if prop.get("required")]
    optional = [name for name, prop in spec["props"].items() if not prop.get("required")]
    return {
        "target_tag": spec.get("target_tag", "div"),
        "default_css_classes": list(spec.get("default_css_classes") or []),
        "supported_events": list(spec.get("events") or {}),
        "fallback_strategy": spec.get("fallback_strategy", "render-universal-container"),
        "required": required,
        "optional": optional,
        "render_role": spec.get("render_role"),
        "status": spec.get("status"),
        "deprecated": bool(spec.get("deprecated")),
        "replacement": spec.get("replacement", ""),
    }


def _resolved_name(component_name: str) -> str:
    name = str(component_name or "").strip()
    return COMPONENT_ALIASES.get(name, name)


class ComponentRegistry:
    """Descriptor lookup plus the legacy metadata facade used by the compiler."""

    REGISTRY: Dict[str, Dict[str, Any]] = {
        name: _legacy_metadata(spec) for name, spec in COMPONENT_SPECS.items()
    }
    REGISTRY["__universal__"] = dict(_UNIVERSAL_METADATA)

    @classmethod
    def get_descriptor(cls, component_name: str) -> Optional[Dict[str, Any]]:
        canonical = _resolved_name(component_name)
        return COMPONENT_SPECS.get(canonical)

    @classmethod
    def get_metadata(cls, component_name: str) -> Dict[str, Any]:
        descriptor = cls.get_descriptor(component_name)
        if descriptor is None or descriptor.get("status") == "planned":
            return cls.REGISTRY["__universal__"]
        return _legacy_metadata(descriptor)

    @classmethod
    def get_schema(cls, component_name: str) -> Dict[str, Any]:
        descriptor = cls.get_descriptor(component_name)
        if descriptor is None or descriptor.get("status") == "planned":
            metadata = cls.REGISTRY["__universal__"]
        else:
            metadata = _legacy_metadata(descriptor)
        return {"required": metadata.get("required", []), "optional": metadata.get("optional", [])}

    @classmethod
    def is_built_in(cls, component_name: str) -> bool:
        descriptor = cls.get_descriptor(component_name)
        if descriptor is None:
            return False
        return descriptor.get("status") in {"implemented", "deprecated"}

    @classmethod
    def is_planned(cls, component_name: str) -> bool:
        descriptor = cls.get_descriptor(component_name)
        return bool(descriptor and descriptor.get("status") == "planned")

    @classmethod
    def resolve_render_role(cls, component_name: str) -> str:
        descriptor = cls.get_descriptor(component_name)
        if descriptor is None:
            return str(component_name or "")
        return str(descriptor.get("render_role") or descriptor.get("name") or component_name)

    @classmethod
    def input_context_default(cls, component_name: str) -> Any:
        descriptor = cls.get_descriptor(component_name)
        if descriptor is None or descriptor.get("status") == "planned":
            return None
        spec = descriptor.get("input_context")
        if not spec:
            return None
        return spec.get("default")

    @classmethod
    def contract_table(cls) -> Dict[str, Any]:
        return {
            "version": COMPONENT_CONTRACT_VERSION,
            "source": CONTRACT_SOURCE,
            "components": {
                name: dict(spec)
                for name, spec in COMPONENT_SPECS.items()
            },
            "aliases": dict(COMPONENT_ALIASES),
        }


__all__ = [
    "COMPONENT_ALIASES",
    "COMPONENT_CONTRACT_VERSION",
    "COMPONENT_SPECS",
    "ComponentRegistry",
    "UNIVERSAL_PROPS",
    "UNIVERSAL_PROP_PREFIXES",
]
