/**
 * Text measurement and line breaking for the Canvas/native adapters.
 *
 * The DOM adapter delegates both to the browser.  Here the adapter owns the
 * contract: a host supplies a `TextMeasurer` (real canvas metrics in a browser,
 * a deterministic approximation in jsdom/benchmarks), and this module turns a
 * text run into lines with wrapping, CJK breaks, ellipsis and line clamp.
 */

import type { FontSpec } from "./types";

export interface TextMeasurer {
  measure(text: string, font: FontSpec): number;
}

export interface WrapOptions {
  maxWidth: number;
  maxLines?: number;
  nowrap?: boolean;
  whiteSpace?: string;
}

export interface WrappedText {
  lines: string[];
  widths: number[];
  ellipsis: boolean;
}

const CJK_PATTERN =
  /[\u2e80-\u303f\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff00-\uffef]/;
const WORD_PATTERN = /[^\s\u2e80-\u303f\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff00-\uffef]+/;

export function fontString(font: FontSpec): string {
  return `${font.weight} ${font.size}px ${font.family}`;
}

export function isCjk(char: string): boolean {
  return CJK_PATTERN.test(char);
}

/** Deterministic per-character metrics used when a real text stack is absent. */
export function approximateCharWidth(char: string, font: FontSpec): number {
  const unit = font.size;
  if (char === " ") return 0.28 * unit;
  if (char === "\t") return 1.2 * unit;
  if (isCjk(char)) return 1.0 * unit;
  if (/[0-9]/.test(char)) return 0.56 * unit;
  if (/[A-Z]/.test(char)) return 0.62 * unit;
  if (/[a-z]/.test(char)) return 0.52 * unit;
  if (/[.,:;!?'"()\[\]{}]/.test(char)) return 0.34 * unit;
  if (/[-_/\\|]/.test(char)) return 0.45 * unit;
  return 0.5 * unit;
}

export class ApproximateTextMeasurer implements TextMeasurer {
  public measure(text: string, font: FontSpec): number {
    let width = 0;
    for (const char of String(text ?? "")) {
      width += approximateCharWidth(char, font);
    }
    return width;
  }
}

function tokenize(text: string): string[] {
  const tokens: string[] = [];
  let index = 0;
  while (index < text.length) {
    const char = text[index];
    if (char === "\n") {
      tokens.push("\n");
      index += 1;
      continue;
    }
    if (/\s/.test(char)) {
      let spaces = char;
      index += 1;
      while (index < text.length && /\s/.test(text[index]) && text[index] !== "\n") {
        spaces += text[index];
        index += 1;
      }
      tokens.push(spaces);
      continue;
    }
    if (isCjk(char)) {
      tokens.push(char);
      index += 1;
      continue;
    }
    const match = WORD_PATTERN.exec(text.slice(index));
    if (match && match.index === 0) {
      tokens.push(match[0]);
      index += match[0].length;
      continue;
    }
    tokens.push(char);
    index += 1;
  }
  return tokens;
}

function splitOversizedToken(
  token: string,
  maxWidth: number,
  font: FontSpec,
  measurer: TextMeasurer,
): string[] {
  const parts: string[] = [];
  let current = "";
  for (const char of token) {
    const candidate = current + char;
    if (current && measurer.measure(candidate, font) > maxWidth) {
      parts.push(current);
      current = char;
    } else {
      current = candidate;
    }
  }
  if (current) parts.push(current);
  return parts;
}

function truncateWithEllipsis(
  text: string,
  maxWidth: number,
  font: FontSpec,
  measurer: TextMeasurer,
): { text: string; width: number } {
  const ellipsis = "…";
  if (measurer.measure(text, font) <= maxWidth) {
    return { text, width: measurer.measure(text, font) };
  }
  let current = "";
  for (const char of text) {
    const candidate = current + char + ellipsis;
    if (measurer.measure(candidate, font) > maxWidth) break;
    current += char;
  }
  const result = current + ellipsis;
  return { text: result, width: measurer.measure(result, font) };
}

export function wrapText(
  rawText: string,
  font: FontSpec,
  options: WrapOptions,
  measurer: TextMeasurer,
): WrappedText {
  const text = String(rawText ?? "");
  const maxWidth = Math.max(0, options.maxWidth);
  const maxLines = options.maxLines && options.maxLines > 0 ? Math.floor(options.maxLines) : undefined;
  const preserveNewlines = options.whiteSpace !== undefined && /pre/.test(options.whiteSpace);
  const nowrap = options.nowrap === true || /nowrap/.test(options.whiteSpace ?? "");

  if (nowrap) {
    const lines = preserveNewlines ? text.split("\n") : [text.replace(/\n/g, " ")];
    const widths = lines.map((line) => measurer.measure(line, font));
    let ellipsis = false;
    if (maxWidth > 0) {
      for (let index = 0; index < lines.length; index += 1) {
        if (widths[index] > maxWidth) {
          const truncated = truncateWithEllipsis(lines[index], maxWidth, font, measurer);
          lines[index] = truncated.text;
          widths[index] = truncated.width;
          ellipsis = true;
        }
      }
    }
    if (maxLines && lines.length > maxLines) {
      lines.length = maxLines;
      widths.length = maxLines;
      return { lines, widths, ellipsis: true };
    }
    return { lines, widths, ellipsis };
  }

  const tokens = tokenize(text);
  const lines: string[] = [];
  const widths: number[] = [];
  let line = "";
  let lineWidth = 0;

  const pushLine = () => {
    lines.push(line.replace(/\s+$/g, ""));
    widths.push(Math.min(lineWidth, maxWidth > 0 ? maxWidth : lineWidth));
    line = "";
    lineWidth = 0;
  };

  for (const token of tokens) {
    if (token === "\n") {
      pushLine();
      continue;
    }
    const tokenWidth = measurer.measure(token, font);
    if (!line && tokenWidth > maxWidth && maxWidth > 0) {
      const parts = splitOversizedToken(token, maxWidth, font, measurer);
      for (let index = 0; index < parts.length; index += 1) {
        if (index === parts.length - 1) {
          line = parts[index];
          lineWidth = measurer.measure(line, font);
        } else {
          lines.push(parts[index]);
          widths.push(measurer.measure(parts[index], font));
        }
      }
      continue;
    }
    if (line && lineWidth + tokenWidth > maxWidth) {
      if (/^\s+$/.test(token)) {
        pushLine();
        continue;
      }
      pushLine();
    }
    line += token;
    lineWidth += tokenWidth;
  }
  if (line || lines.length === 0) pushLine();

  let ellipsis = false;
  if (maxLines && lines.length > maxLines) {
    lines.length = maxLines;
    widths.length = maxLines;
    ellipsis = true;
  }
  const lastIndex = lines.length - 1;
  if (lastIndex >= 0 && maxWidth > 0 && widths[lastIndex] > maxWidth) {
    const truncated = truncateWithEllipsis(lines[lastIndex], maxWidth, font, measurer);
    lines[lastIndex] = truncated.text;
    widths[lastIndex] = truncated.width;
    ellipsis = true;
  }
  if (ellipsis) {
    const truncated = truncateWithEllipsis(lines[lastIndex], maxWidth, font, measurer);
    if (!truncated.text.endsWith("…")) {
      lines[lastIndex] = truncated.text;
      widths[lastIndex] = truncated.width;
    }
  }
  return { lines, widths, ellipsis };
}
