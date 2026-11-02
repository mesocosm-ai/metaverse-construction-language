import { marked } from 'marked';
import DOMPurify from 'dompurify';

export interface MarkdownRenderOptions {
  sanitize?: boolean; // 默认 true，强制开启 XSS 净化
  gfm?: boolean;      // 默认 true，支持 Github Flavored Markdown
  breaks?: boolean;   // 默认 true，允许软换行
}

const MARKDOWN_CACHE_MAX = 200;
// 有界 LRU：Map 保持插入序（最新在后），命中时 delete+set 移到末尾即完成 LRU 触摸
const markdownCache = new Map<string, string>();

export function renderMarkdownSafe(text: string | null | undefined, options: MarkdownRenderOptions = {}): string {
  if (!text) {
    return '';
  }

  const {
    sanitize = true,
    gfm = true,
    breaks = true,
  } = options;

  try {
    const rawHtml = marked.parse(text, {
      gfm,
      breaks,
    }) as string;

    if (sanitize) {
      // Execute DOMPurify to strip dangerous tags and attributes
      return DOMPurify.sanitize(rawHtml);
    }

    return rawHtml;
  } catch (error) {
    console.error('[MarkdownRenderer] Error parsing markdown:', error);
    // Fallback to the original text if rendering fails
    if (sanitize) {
      return DOMPurify.sanitize(text);
    }
    return text;
  }
}

// 带缓存的 markdown 渲染：相同文本+选项重复渲染命中缓存，跳过 marked.parse + DOMPurify.sanitize
export function renderMarkdownCached(
  text: string | null | undefined,
  options: MarkdownRenderOptions = {}
): string {
  if (!text) {
    return '';
  }
  const key = buildMarkdownCacheKey(text, options);
  const hit = markdownCache.get(key);
  if (hit !== undefined) {
    markdownCache.delete(key);
    markdownCache.set(key, hit);
    return hit;
  }
  const html = renderMarkdownSafe(text, options);
  markdownCache.set(key, html);
  if (markdownCache.size > MARKDOWN_CACHE_MAX) {
    const oldestKey = markdownCache.keys().next().value;
    if (oldestKey !== undefined) {
      markdownCache.delete(oldestKey);
    }
  }
  return html;
}

function buildMarkdownCacheKey(text: string, options: MarkdownRenderOptions): string {
  const { sanitize = true, gfm = true, breaks = true } = options;
  return `${sanitize ? '1' : '0'}|${gfm ? '1' : '0'}|${breaks ? '1' : '0'}|${text}`;
}
