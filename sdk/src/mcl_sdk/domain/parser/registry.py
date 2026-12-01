from typing import Any, Dict


class ComponentRegistry:
    REGISTRY: Dict[str, Dict[str, Any]] = {
        "img": {
            "target_tag": "img",
            "default_css_classes": ["mcl-img"],
            "supported_events": [],
            "fallback_strategy": "render-image-placeholder",
            "required": ["url"],
            "optional": ["src", "alt", "class", "id", "text"],
        },
        "video": {
            "target_tag": "video",
            "default_css_classes": ["mcl-video"],
            "supported_events": [],
            "fallback_strategy": "render-video-empty",
            "required": ["url"],
            "optional": ["autoplay", "controls", "class", "id", "text"],
        },
        "chart": {
            "target_tag": "div",
            "default_css_classes": ["mcl-chart"],
            "supported_events": [],
            "fallback_strategy": "render-chart-placeholder",
            "required": ["type", "data"],
            "optional": ["class", "id", "text", "title", "empty_text"],
        },
        "svg": {
            "target_tag": "span",
            "default_css_classes": ["mcl-svg"],
            "supported_events": [],
            "fallback_strategy": "render-default-icon",
            "required": ["id"],
            "optional": ["class", "text"],
        },
        "button": {
            "target_tag": "button",
            "default_css_classes": ["mcl-button"],
            "supported_events": ["click"],
            "fallback_strategy": "disable-button",
            "required": ["text", "onClick"],
            "optional": ["class", "id"],
        },
        "link_button": {
            "target_tag": "a",
            "default_css_classes": ["mcl-link-button"],
            "supported_events": ["click"],
            "fallback_strategy": "render-disabled-link",
            "required": ["href", "text"],
            "optional": ["class", "id"],
        },
        "input": {
            "target_tag": "input",
            "default_css_classes": ["mcl-input"],
            "supported_events": ["input", "focus", "blur"],
            "fallback_strategy": "render-readonly-input",
            "required": [],
            "optional": [
                "placeholder",
                "type",
                "value",
                "maxlength",
                "minlength",
                "readonly",
                "disabled",
                "autocomplete",
                "model",
                "class",
                "id",
                "text",
            ],
        },
        # Backward-compatible alias. New MCL should use the HTML-aligned [input].
        "text_input": {
            "target_tag": "input",
            "default_css_classes": ["mcl-text-input"],
            "supported_events": ["input", "focus", "blur"],
            "fallback_strategy": "render-readonly-input",
            "required": [],
            "optional": ["placeholder", "type", "value", "model", "class", "id", "text"],
        },
        "textarea": {
            "target_tag": "textarea",
            "default_css_classes": ["mcl-textarea"],
            "supported_events": ["input", "focus", "blur"],
            "fallback_strategy": "render-readonly-input",
            "required": [],
            "optional": [
                "placeholder",
                "rows",
                "cols",
                "wrap",
                "maxlength",
                "readonly",
                "model",
                "class",
                "id",
                "text",
                "value",
            ],
        },
        "select": {
            "target_tag": "select",
            "default_css_classes": ["mcl-select"],
            "supported_events": ["change"],
            "fallback_strategy": "render-empty-select",
            "required": ["options"],
            "optional": ["model", "class", "id", "text"],
        },
        "radio": {
            "target_tag": "fieldset",
            "default_css_classes": ["mcl-radio-group"],
            "supported_events": ["change"],
            "fallback_strategy": "render-empty-radio-group",
            "required": ["options"],
            "optional": ["默认选中项", "model", "class", "id", "text"],
        },
        "checkbox": {
            "target_tag": "fieldset",
            "default_css_classes": ["mcl-checkbox-group"],
            "supported_events": ["change"],
            "fallback_strategy": "render-empty-checkbox-group",
            "required": ["options"],
            "optional": ["默认选中项", "model", "class", "id", "text"],
        },
        "time_select": {
            "target_tag": "input",
            "default_css_classes": ["mcl-time-select"],
            "supported_events": ["change"],
            "fallback_strategy": "fallback-to-text-input",
            "required": [],
            "optional": ["时间格式", "默认时间", "model", "class", "id", "text"],
        },
        "upload": {
            "target_tag": "div",
            "default_css_classes": ["mcl-upload"],
            "supported_events": ["change"],
            "fallback_strategy": "render-disabled-upload",
            "input_context_schema": {
                "type": "array",
                "item_fields": ["file_name", "file_size", "file_type", "file_path"],
                "file_path_semantics": "local_service_managed_absolute_path",
            },
            "required": [],
            "optional": ["接收文件类型", "最大文件大小", "class", "id", "text"],
        },
        "download": {
            "target_tag": "a",
            "default_css_classes": ["mcl-download"],
            "supported_events": ["click"],
            "fallback_strategy": "render-disabled-download",
            "required": ["下载文件URL", "下载文件名"],
            "optional": ["class", "id", "text"],
        },
        "markdown": {
            "target_tag": "div",
            "default_css_classes": ["mcl-markdown-container"],
            "supported_events": [],
            "fallback_strategy": "render-markdown-placeholder",
            "required": ["text"],
            "optional": ["theme", "class", "id"],
        },
        "__universal__": {
            "target_tag": "div",
            "default_css_classes": ["mcl-universal"],
            "supported_events": ["click", "change", "input"],
            "fallback_strategy": "render-universal-container",
            "required": [],
            "optional": ["class", "id", "text"],
        },
    }

    @classmethod
    def is_built_in(cls, component_name: str) -> bool:
        return component_name in cls.REGISTRY and component_name != "__universal__"

    @classmethod
    def get_metadata(cls, component_name: str) -> Dict[str, Any]:
        return cls.REGISTRY.get(component_name, cls.REGISTRY["__universal__"])

    @classmethod
    def get_schema(cls, component_name: str) -> Dict[str, Any]:
        metadata = cls.get_metadata(component_name)
        return {
            "required": metadata.get("required", []),
            "optional": metadata.get("optional", []),
        }
