import { renderMarkdownCached } from './markdownRenderer';
import { isInternalHref } from '../runtime/internalLink';
import { normalizeOptionList, sameValue, OptionModel } from './optionModel';
import { resolveRenderRole } from './componentContract.generated';
import { renderTable } from './components/table';
import { renderTabView } from './components/tabView';
import { renderDialog } from './components/dialog';
import { renderNotice } from './components/notice';
import { renderFormField } from './components/formField';
import { renderBadge } from './components/badge';
import { renderAvatar } from './components/avatar';
import { renderProgress } from './components/progress';
import { renderPagination } from './components/pagination';
import { renderTooltip } from './components/tooltip';
import { renderPopover } from './components/popover';
import { renderMenu } from './components/menu';

function insertTextareaIndent(event: Event): void {
  const keyboardEvent = event as KeyboardEvent;
  if (
    keyboardEvent.key !== "Tab" ||
    keyboardEvent.shiftKey ||
    keyboardEvent.ctrlKey ||
    keyboardEvent.altKey ||
    keyboardEvent.metaKey
  ) {
    return;
  }

  const textarea = event.currentTarget as HTMLTextAreaElement | null;
  if (!textarea || textarea.disabled || textarea.readOnly) {
    return;
  }

  keyboardEvent.preventDefault();

  const value = textarea.value;
  const start = Math.max(0, Math.min(textarea.selectionStart ?? value.length, value.length));
  const end = Math.max(start, Math.min(textarea.selectionEnd ?? start, value.length));
  const nextValue = `${value.slice(0, start)}\t${value.slice(end)}`;
  const nextCursor = start + 1;

  textarea.value = nextValue;
  textarea.setSelectionRange(nextCursor, nextCursor);

  // Use the textarea's own Window so this also works when MCL is rendered in an iframe.
  const ownerWindow = textarea.ownerDocument.defaultView;
  const inputEvent = ownerWindow
    ? new ownerWindow.Event("input", { bubbles: true })
    : new Event("input", { bubbles: true });
  textarea.dispatchEvent(inputEvent);
}

function withTextareaTabIndent(props: Record<string, any>): void {
  const previousHandlers = [props.onkeydown, props.onKeyDown].filter(
    (handler, index, handlers): handler is (event: Event) => unknown =>
      typeof handler === "function" && handlers.indexOf(handler) === index
  );
  delete props.onKeyDown;
  props.onkeydown = (event: Event) => {
    insertTextareaIndent(event);
    for (const handler of previousHandlers) {
      handler(event);
    }
  };
}

export class BuiltInRenderer {
  static resolve(node: any, virtualNode: any): any {
    const compName = node.componentName || node.component_name;
    const renderRole = node.renderRole || node.render_role || resolveRenderRole(compName) || compName;
    const isFallback = node.fallback || node.attributes?.fallback;
    const props = virtualNode.props || {};

    // 1. Theme and Base styles
    const defaultStyle: Record<string, string> = {};

    // Text content projection
    if (node.textContent) {
      virtualNode.children = virtualNode.children || [];
      virtualNode.children.unshift(node.textContent);
    }

    if (!compName) return virtualNode;

    switch (renderRole) {
      case "img":
        if (isFallback) {
          virtualNode.tag = "div";
          virtualNode.props = virtualNode.props || {};
          virtualNode.props.className = (virtualNode.props.className ? virtualNode.props.className + " " : "") + "mcl-builtin-img-fallback";
          virtualNode.children = ["🖼️"]; // simple icon placeholder
        } else {
          virtualNode.tag = "img";
          props.src = props.url || props.src;
        }
        break;

      case "video":
        if (isFallback) {
          virtualNode.tag = "div";
          virtualNode.props = virtualNode.props || {};
          virtualNode.props.className = (virtualNode.props.className ? virtualNode.props.className + " " : "") + "mcl-builtin-video-fallback";
          virtualNode.children = ["▶️"];
        } else {
          virtualNode.tag = "video";
          props.src = props.url;
          if (props.autoplay) props.autoplay = true;
          props.controls = true;
        }
        break;

      case "chart":
        if (isFallback || !props.data) {
          virtualNode.tag = "table";
          virtualNode.props = virtualNode.props || {};
          virtualNode.props.className = (virtualNode.props.className ? virtualNode.props.className + " " : "") + "mcl-builtin-chart-fallback";
          virtualNode.children = [
            { tag: "tr", children: [{ tag: "td", children: ["Chart Data Fallback"] }] }
          ];
        } else {
          const chartMeta = node.extensions?.chart || {};
          virtualNode.tag = "div";
          virtualNode.props = virtualNode.props || {};
          virtualNode.props.className = (virtualNode.props.className ? virtualNode.props.className + " " : "") + "mcl-builtin-chart-container";
          
          virtualNode.children = [];
          virtualNode.chartSpec = {
            type: chartMeta.chart_type || props.type || "line",
            data: props.data,
            title: chartMeta.title || props.title,
            emptyText: chartMeta.empty_text || props.empty_text,
            styles: chartMeta.chart_styles || {},
            meta: chartMeta,
          };
        }
        break;

      case "svg": {
        const svgContent = node.svgContent ?? node.svg_content ?? props.svgContent ?? props.svg_content;
        if (isFallback || typeof svgContent !== "string" || !svgContent.trim()) {
          virtualNode.tag = "div";
          virtualNode.children = ["💠"];
        } else {
          virtualNode.tag = "div";
          virtualNode.children = [];
          virtualNode.dangerouslySetInnerHTML = svgContent;
        }
        break;
      }

      case "button":
        virtualNode.tag = "button";
        virtualNode.props = virtualNode.props || {};
        virtualNode.props.type = virtualNode.props.type || "button";
        virtualNode.props.className = (virtualNode.props.className ? virtualNode.props.className + " " : "") + "mcl-builtin-button";
        break;

      case "link_button":
        virtualNode.tag = "a";
        virtualNode.props = virtualNode.props || {};
        virtualNode.props.className = (virtualNode.props.className ? virtualNode.props.className + " " : "") + "mcl-builtin-link_button";
        if (!isFallback) {
          props.href = props.href;
          // Internal links address a Space page and are intercepted by the
          // renderer; external links keep native browser behaviour.
          props["data-mcl-link"] = isInternalHref(props.href) ? "internal" : "external";
        }
        break;

      case "input":
        virtualNode.tag = "input";
        props.type = props.type || "text";
        virtualNode.props = virtualNode.props || {};
        virtualNode.props.className = (virtualNode.props.className ? virtualNode.props.className + " " : "") + "mcl-builtin-input";
        break;

      case "text_input":
        virtualNode.tag = "input";
        props.type = props.type || "text";
        virtualNode.props = virtualNode.props || {};
        virtualNode.props.className = (virtualNode.props.className ? virtualNode.props.className + " " : "") + "mcl-builtin-text_input";
        break;

      case "textarea":
        virtualNode.tag = "textarea";
        virtualNode.props = virtualNode.props || {};
        virtualNode.props.className = (virtualNode.props.className ? virtualNode.props.className + " " : "") + "mcl-builtin-textarea";
        withTextareaTabIndent(virtualNode.props);
        break;

      case "select":
        virtualNode.tag = "select";
        virtualNode.props = virtualNode.props || {};
        virtualNode.props.className = (virtualNode.props.className ? virtualNode.props.className + " " : "") + "mcl-builtin-select";
        {
          const models = normalizeOptionList(props.options);
          if (models.length > 0) {
            // 首屏初始选中态走 <option selected>:渲染时序先应用 select 的 props 再挂载 option 子节点,
            // 直接设 el.value 在此刻是空操作;增量更新走 RendererAdapter 的 select 分支。
            // option 子节点带 instanceKey,使 selected 变化可被 update-props 补丁精确命中,避免整树重建。
            virtualNode.children = models.map((opt: OptionModel, index: number) => ({
              tag: "option",
              key: `opt:${index}`,
              instanceKey: `${virtualNode.instanceKey}:opt:${index}`,
              props: {
                value: String(opt.value),
                selected: sameValue(props.input_context, opt.value),
              },
              children: [opt.label]
            }));
          }
        }
        break;

      case "radio":
        virtualNode.tag = "div";
        {
          const models = normalizeOptionList(props.options);
          if (models.length > 0) {
            virtualNode.children = models.map((opt: OptionModel, index: number) => ({
              tag: "label",
              key: `opt:${index}`,
              instanceKey: `${virtualNode.instanceKey}:opt:${index}`,
              children: [
                {
                  tag: "input",
                  key: `opt:${index}:input`,
                  instanceKey: `${virtualNode.instanceKey}:opt:${index}:input`,
                  props: {
                    type: "radio",
                    name: props.id || "radio_grp",
                    value: String(opt.value),
                    checked: sameValue(props.input_context, opt.value),
                    onChange: () => props.__onInputContextChange?.(opt.value),
                  },
                },
                opt.label
              ]
            }));
          }
        }
        break;

      case "checkbox":
        virtualNode.tag = "div";
        {
          const models = normalizeOptionList(props.options);
          const ctx: any[] = Array.isArray(props.input_context) ? props.input_context : [];
          if (models.length > 0) {
            virtualNode.children = models.map((opt: OptionModel, index: number) => ({
              tag: "label",
              key: `opt:${index}`,
              instanceKey: `${virtualNode.instanceKey}:opt:${index}`,
              children: [
                {
                  tag: "input",
                  key: `opt:${index}:input`,
                  instanceKey: `${virtualNode.instanceKey}:opt:${index}:input`,
                  props: {
                    type: "checkbox",
                    value: String(opt.value),
                    checked: ctx.some((item: any) => sameValue(item, opt.value)),
                    onChange: (event: Event) =>
                      props.__onInputContextChange?.(
                        opt.value,
                        Boolean((event.target as HTMLInputElement | null)?.checked)
                      ),
                  },
                },
                opt.label
              ]
            }));
          }
        }
        break;

      case "time_select":
        virtualNode.tag = "input";
        props.type = "time";
        break;

      case "upload":
        virtualNode.tag = "div";
        virtualNode.props = virtualNode.props || {};
        virtualNode.props.className = (virtualNode.props.className ? virtualNode.props.className + " " : "") + "mcl-builtin-upload";
        virtualNode.children = [
          {
            tag: "input",
            key: `${virtualNode.instanceKey}:file-input`,
            instanceKey: `${virtualNode.instanceKey}:file-input`,
            props: {
              type: "file",
              accept: props["接收文件类型"],
              disabled: !props.__uploadAvailable,
              onChange: async (event: Event) => {
                event.stopPropagation();
                const target = event.target as HTMLInputElement | null;
                const file = target?.files?.[0];
                if (!target || !file) return;
                const status = target.parentElement?.querySelector<HTMLElement>("[data-mcl-upload-status]");
                target.disabled = true;
                if (status) {
                  status.textContent = "上传中…";
                  status.setAttribute("data-state", "uploading");
                }
                try {
                  const uploaded = await props.__uploadFile?.(file);
                  if (!uploaded) {
                    throw new Error("上传服务未返回文件信息");
                  }
                  if (status) {
                    status.textContent = `已上传：${uploaded.file_name}`;
                    status.setAttribute("data-state", "success");
                  }
                  const changeHandler = props.onChange || props.onchange;
                  if (typeof changeHandler === "function") {
                    await changeHandler(event);
                  }
                } catch (error) {
                  if (status) {
                    status.textContent = error instanceof Error ? error.message : "文件上传失败";
                    status.setAttribute("data-state", "error");
                  }
                } finally {
                  target.disabled = !props.__uploadAvailable;
                  target.value = "";
                }
              },
            },
          },
          {
            tag: "span",
            key: `${virtualNode.instanceKey}:upload-status`,
            instanceKey: `${virtualNode.instanceKey}:upload-status`,
            props: {
              "data-mcl-upload-status": "true",
              "data-state": props.__uploadAvailable ? "idle" : "error",
            },
            children: [props.__uploadAvailable ? "选择文件上传" : "当前运行环境未配置文件上传服务"],
          }
        ];
        break;

      case "download":
        virtualNode.tag = "a";
        props.href = props["下载文件URL"];
        props.download = props["下载文件名"] || "download";
        virtualNode.children = ["⬇️ 下载"];
        break;

      case "markdown":
        virtualNode.tag = "div";
        if (virtualNode.props && virtualNode.props.className) {
          virtualNode.props.className += " mcl-markdown-container";
        } else {
          virtualNode.props = virtualNode.props || {};
          virtualNode.props.className = "mcl-markdown-container";
        }
        
        let markdownText = node.textContent || props.text || "";
        if (typeof markdownText !== "string") {
          console.warn("[BuiltInRenderer] markdown text is not a string:", markdownText);
          markdownText = String(markdownText);
        }
        
        if (!markdownText) {
          // Loading/Empty placeholder
          Object.assign(defaultStyle, { minHeight: "24px" });
          virtualNode.children = [];
        } else {
          const safeHtml = renderMarkdownCached(markdownText);
          virtualNode.dangerouslySetInnerHTML = safeHtml;
          // Clear children when using dangerouslySetInnerHTML
          virtualNode.children = [];
        }
        break;
        
      case "table":
        virtualNode = renderTable(virtualNode, props);
        break;

      case "tab_view":
        virtualNode = renderTabView(virtualNode, props);
        break;

      case "dialog":
        virtualNode = renderDialog(virtualNode, props);
        break;

      case "notice":
        virtualNode = renderNotice(virtualNode, props);
        break;

      case "form_field":
        virtualNode = renderFormField(virtualNode, props);
        break;

      case "badge":
        virtualNode = renderBadge(virtualNode, props);
        break;

      case "avatar":
        virtualNode = renderAvatar(virtualNode, props);
        break;

      case "progress":
        virtualNode = renderProgress(virtualNode, props);
        break;

      case "pagination":
        virtualNode = renderPagination(virtualNode, props);
        break;

      case "tooltip":
        virtualNode = renderTooltip(virtualNode, props);
        break;

      case "popover":
        virtualNode = renderPopover(virtualNode, props);
        break;

      case "menu":
        virtualNode = renderMenu(virtualNode, props);
        break;

      default:
        // Universal Renderer Fallback
        if (node.isBuiltIn === false) {
           virtualNode.tag = "div";
           virtualNode.props["data-component"] = compName;
        }
        break;
    }

    // Keep the renderer-provided emit bridge available to imperative
    // behaviours; the DOM adapter filters __mcl* keys from the DOM.
    if (typeof props.__mclEmit === "function") {
      virtualNode.props = {
        ...(virtualNode.props || {}),
        __mclEmit: props.__mclEmit,
        __mclSetComponentState: props.__mclSetComponentState,
      };
    }
    // Merge user styles ON TOP of default styles
    virtualNode.styles = { ...defaultStyle, ...virtualNode.styles };
    return virtualNode;
  }
}
