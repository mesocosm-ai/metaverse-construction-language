/**
 * CSS subset used by the Canvas/native adapters.
 *
 * MCL pages compile their style block into a page-scoped stylesheet where the
 * common selectors are `[data-mcl-component="x"]`, `.class` and `#id`.  This
 * module parses that subset (no @media, no @keyframes in the corpus), resolves
 * custom properties/`var()`, and exposes typed length/font/edge helpers.
 *
 * Anything outside the subset is reported as `MCL-RENDER-001` by the caller and
 * rendered approximately; there is deliberately no full CSS engine here.
 */

import type { VirtualElement } from "../virtualTree";
import type { BoxEdges, FontSpec } from "./types";

export interface ComputedStyle {
  /** kebab-case declarations after cascade (inline styles already merged). */
  decl: Record<string, string>;
  /** CSS custom properties (`--x`) after inheritance. */
  custom: Record<string, string>;
}

export interface PseudoState {
  hover?: boolean;
  active?: boolean;
  focus?: boolean;
}

export interface LengthContext {
  fontSize: number;
  rootFontSize?: number;
  viewportWidth: number;
  viewportHeight: number;
  /** Containing-block width used for percentage lengths. */
  percentBasis: number;
}

interface Declaration {
  prop: string;
  value: string;
}

interface Compound {
  tag?: string;
  id?: string;
  classes: string[];
  component?: string;
  attributes: Array<{ name: string; value?: string }>;
  pseudoClasses: string[];
  pseudoElement?: string;
}

interface Selector {
  compounds: Compound[];
  specificity: [number, number, number];
}

interface Rule {
  selector: Selector;
  declarations: Declaration[];
  order: number;
}

const INHERITED_PROPERTIES = new Set([
  "color",
  "font-size",
  "font-weight",
  "font-family",
  "line-height",
  "letter-spacing",
  "white-space",
  "text-align",
  "visibility",
  "cursor",
]);

const SUPPORTED_PSEUDO_CLASSES = new Set(["hover", "active", "focus", "focus-visible", "disabled"]);

function splitTopLevel(value: string, separator: string): string[] {
  const parts: string[] = [];
  let depth = 0;
  let quote: string | null = null;
  let current = "";
  for (const char of value) {
    if (quote) {
      current += char;
      if (char === quote) quote = null;
      continue;
    }
    if (char === '"' || char === "'") {
      quote = char;
      current += char;
      continue;
    }
    if (char === "(" || char === "[") depth += 1;
    if (char === ")" || char === "]") depth = Math.max(0, depth - 1);
    if (char === separator && depth === 0) {
      parts.push(current);
      current = "";
      continue;
    }
    current += char;
  }
  parts.push(current);
  return parts;
}

function stripComments(text: string): string {
  return text.replace(/\/\*[\s\S]*?\*\//g, "");
}

function parseDeclarations(body: string): Declaration[] {
  const declarations: Declaration[] = [];
  for (const chunk of splitTopLevel(body, ";")) {
    const index = chunk.indexOf(":");
    if (index <= 0) continue;
    const prop = chunk.slice(0, index).trim().toLowerCase();
    let value = chunk.slice(index + 1).trim();
    if (!prop || !value) continue;
    value = value.replace(/\s*!important\s*$/i, "");
    declarations.push({ prop, value });
  }
  return declarations;
}

function parseCompound(raw: string): Compound | null {
  let text = raw.trim();
  if (!text) return null;
  const compound: Compound = { classes: [], attributes: [], pseudoClasses: [] };
  let index = 0;
  if (text.startsWith("*")) {
    index = 1;
  } else {
    const tagMatch = /^[a-zA-Z][a-zA-Z0-9_-]*/.exec(text);
    if (tagMatch) {
      compound.tag = tagMatch[0].toLowerCase();
      index = tagMatch[0].length;
    }
  }
  while (index < text.length) {
    const char = text[index];
    if (char === ".") {
      const match = /^\.([a-zA-Z0-9_-]+)/.exec(text.slice(index));
      if (!match) return null;
      compound.classes.push(match[1]);
      index += match[0].length;
      continue;
    }
    if (char === "#") {
      const match = /^#([a-zA-Z0-9_-]+)/.exec(text.slice(index));
      if (!match) return null;
      compound.id = match[1];
      index += match[0].length;
      continue;
    }
    if (char === "[") {
      const end = text.indexOf("]", index);
      if (end < 0) return null;
      const body = text.slice(index + 1, end).trim();
      const eq = body.indexOf("=");
      if (eq < 0) {
        compound.attributes.push({ name: body.toLowerCase() });
      } else {
        const name = body.slice(0, eq).trim().toLowerCase();
        const value = body
          .slice(eq + 1)
          .trim()
          .replace(/^["']|["']$/g, "");
        // The compiler keys component rules on `data-mcl-component`; the
        // virtual tree keeps that as `componentName`, not as a DOM prop.
        if (name === "data-mcl-component") {
          compound.component = value;
        } else {
          compound.attributes.push({ name, value });
        }
      }
      index = end + 1;
      continue;
    }
    if (char === ":") {
      const isElement = text[index + 1] === ":";
      const match = /^::?([a-zA-Z-]+)/.exec(text.slice(index));
      if (!match) return null;
      const name = match[1].toLowerCase();
      if (isElement) {
        compound.pseudoElement = name;
      } else {
        compound.pseudoClasses.push(name);
      }
      index += match[0].length;
      continue;
    }
    return null;
  }
  return compound;
}

function parseSelector(raw: string): Selector | null {
  const text = raw.trim();
  if (!text) return null;
  const compounds: Compound[] = [];
  for (const part of text.split(/\s+/)) {
    if (!part) continue;
    if (part.includes(">") || part.includes("+") || part.includes("~")) {
      // Child/sibling combinators are outside the subset; skip the rule.
      return null;
    }
    const compound = parseCompound(part);
    if (!compound) return null;
    compounds.push(compound);
  }
  if (compounds.length === 0) return null;
  let ids = 0;
  let classes = 0;
  let tags = 0;
  for (const compound of compounds) {
    if (compound.id) ids += 1;
    classes += compound.classes.length + compound.attributes.length + compound.pseudoClasses.length;
    if (compound.tag) tags += 1;
  }
  return { compounds, specificity: [ids, classes, tags] };
}

function parseStylesheet(styleText: string): { rules: Rule[]; globals: Declaration[] } {
  const text = stripComments(styleText || "");
  const rules: Rule[] = [];
  const globals: Declaration[] = [];
  const rulePattern = /([^{}]+)\{([^{}]*)\}/g;
  let match: RegExpExecArray | null;
  let order = 0;
  while ((match = rulePattern.exec(text))) {
    const selectors = splitTopLevel(match[1].trim(), ",");
    const declarations = parseDeclarations(match[2]);
    if (declarations.length === 0) continue;
    for (const rawSelector of selectors) {
      let selectorText = rawSelector.trim();
      if (!selectorText) continue;
      // Compiled page rules are scoped under `.mcl-page-<route>-<hash>`.
      // The adapter matches against the virtual tree, which has no page
      // wrapper element, so drop the leading namespace compound.
      selectorText = selectorText.replace(/^\.mcl-page-[a-zA-Z0-9_-]+\s+/, "");
      if (selectorText === ":root" || selectorText === ".mcl-theme-default") {
        globals.push(...declarations);
        continue;
      }
      const selector = parseSelector(selectorText);
      if (!selector) continue;
      rules.push({ selector, declarations, order });
      order += 1;
    }
  }
  return { rules, globals };
}

function splitClasses(node: VirtualElement): string[] {
  return String(node.props?.class ?? node.props?.className ?? "")
    .split(/\s+/)
    .filter(Boolean);
}

function compoundMatches(
  compound: Compound,
  node: VirtualElement,
  pseudo: PseudoState,
): boolean {
  if (compound.pseudoElement) {
    // Pseudo-elements are not painted by the prototype (placeholder text is
    // rendered by the host input overlay); matching the rule is harmless.
    return false;
  }
  if (compound.tag && String(node.tag ?? "").toLowerCase() !== compound.tag) {
    return false;
  }
  if (compound.component && String(node.componentName ?? "") !== compound.component) {
    return false;
  }
  if (compound.id && String(node.props?.id ?? "") !== compound.id) {
    return false;
  }
  if (compound.classes.length > 0) {
    const classes = splitClasses(node);
    for (const className of compound.classes) {
      if (!classes.includes(className)) return false;
    }
  }
  for (const attribute of compound.attributes) {
    const raw = node.props?.[attribute.name];
    if (attribute.value === undefined) {
      if (raw === undefined || raw === null || raw === false) return false;
    } else if (String(raw ?? "") !== attribute.value) {
      return false;
    }
  }
  for (const pseudoClass of compound.pseudoClasses) {
    if (!SUPPORTED_PSEUDO_CLASSES.has(pseudoClass)) {
      return false;
    }
    if (pseudoClass === "hover" && !pseudo.hover) return false;
    if (pseudoClass === "active" && !pseudo.active) return false;
    if (pseudoClass === "focus" && !pseudo.focus) return false;
    if (pseudoClass === "focus-visible" && !pseudo.focus) return false;
    if (pseudoClass === "disabled" && !node.props?.disabled) return false;
  }
  return true;
}

function selectorMatches(
  selector: Selector,
  node: VirtualElement,
  parents: VirtualElement[],
  pseudo: PseudoState,
): boolean {
  let nodeIndex = parents.length - 1;
  for (let index = selector.compounds.length - 1; index >= 0; index -= 1) {
    const compound = selector.compounds[index];
    if (index === selector.compounds.length - 1) {
      if (!compoundMatches(compound, node, pseudo)) return false;
      continue;
    }
    let matched = false;
    while (nodeIndex >= 0) {
      const ancestor = parents[nodeIndex];
      nodeIndex -= 1;
      if (compoundMatches(compound, ancestor, pseudo)) {
        matched = true;
        break;
      }
    }
    if (!matched) return false;
  }
  return true;
}

function subjectKey(compound: Compound): string {
  if (compound.component) return `c:${compound.component}`;
  if (compound.id) return `i:${compound.id}`;
  if (compound.classes.length > 0) return `l:${compound.classes[0]}`;
  if (compound.tag) return `t:${compound.tag}`;
  return "*";
}

function compareSpecificity(a: Selector, b: Selector): number {
  for (let index = 0; index < 3; index += 1) {
    if (a.specificity[index] !== b.specificity[index]) {
      return a.specificity[index] - b.specificity[index];
    }
  }
  return 0;
}

function normalizeVarName(name: string): string {
  return name.startsWith("--") ? name : `--${name}`;
}

/** Replace `var(--x, fallback)` recursively using the inherited custom properties. */
export function resolveVars(value: string, custom: Record<string, string>): string {
  let output = String(value ?? "");
  for (let guard = 0; guard < 12; guard += 1) {
    const next = output.replace(/var\(\s*(--[a-zA-Z0-9_-]+)\s*(?:,\s*([^()]*))?\)/g, (_all, name, fallback) => {
      const resolved = custom[normalizeVarName(name)];
      if (resolved !== undefined && resolved !== "") return resolved;
      return fallback !== undefined ? String(fallback).trim() : "";
    });
    if (next === output) break;
    output = next;
  }
  return output.trim();
}

function unitValue(amount: number, unit: string, ctx: LengthContext): number {
  switch (unit) {
    case "%":
      return (ctx.percentBasis * amount) / 100;
    case "em":
      return amount * ctx.fontSize;
    case "rem":
      return amount * (ctx.rootFontSize ?? 16);
    case "vw":
      return (amount * ctx.viewportWidth) / 100;
    case "vh":
      return (amount * ctx.viewportHeight) / 100;
    case "vmin":
      return (amount * Math.min(ctx.viewportWidth, ctx.viewportHeight)) / 100;
    case "vmax":
      return (amount * Math.max(ctx.viewportWidth, ctx.viewportHeight)) / 100;
    case "pt":
      return (amount * 4) / 3;
    case "":
    case "px":
    default:
      return amount;
  }
}

const MATH_FUNCTIONS = new Set(["calc", "clamp", "min", "max"]);

function clampNumber(value: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, value));
}

function evaluateExpression(raw: string, ctx: LengthContext): number | null {
  const tokens: string[] = [];
  const pattern = /\s*([a-zA-Z-]+\(|\)|,|\+|-|\*|\/|\d*\.?\d+(?:px|%|em|rem|vw|vh|vmin|vmax|pt)?)/g;
  let match: RegExpExecArray | null;
  while ((match = pattern.exec(raw))) {
    tokens.push(match[1]);
  }
  let index = 0;

  const peek = (): string | undefined => tokens[index];
  const take = (): string | undefined => tokens[index++];

  const parseNumber = (token: string | undefined): number | null => {
    if (token === undefined) return null;
    const amountMatch = /^(-?\d*\.?\d+)(px|%|em|rem|vw|vh|vmin|vmax|pt)?$/.exec(token);
    if (!amountMatch) return null;
    const amount = Number(amountMatch[1]);
    if (Number.isNaN(amount)) return null;
    return unitValue(amount, amountMatch[2] ?? "", ctx);
  };

  const parseFunction = (name: string): number | null => {
    const args: number[] = [];
    if (peek() === ")") {
      take();
      return null;
    }
    for (;;) {
      const value = parseAdditive();
      if (value === null) return null;
      args.push(value);
      const separator = take();
      if (separator === ")") break;
      if (separator !== ",") return null;
    }
    if (name === "clamp" && args.length >= 3) {
      return clampNumber(args[1], args[0], args[2]);
    }
    if (name === "min") return Math.min(...args);
    if (name === "max") return Math.max(...args);
    if (name === "calc" && args.length === 1) return args[0];
    return null;
  };

  const parsePrimary = (): number | null => {
    const token = take();
    if (token === undefined) return null;
    if (token.endsWith("(")) {
      return parseFunction(token.slice(0, -1).toLowerCase());
    }
    if (token === "-") {
      const value = parsePrimary();
      return value === null ? null : -value;
    }
    if (token === "(") {
      const value = parseAdditive();
      if (take() !== ")") return null;
      return value;
    }
    return parseNumber(token);
  };

  const parseMultiplicative = (): number | null => {
    let value = parsePrimary();
    if (value === null) return null;
    for (;;) {
      const operator = peek();
      if (operator !== "*" && operator !== "/") break;
      take();
      const right = parsePrimary();
      if (right === null) return null;
      value = operator === "*" ? value * right : right === 0 ? 0 : value / right;
    }
    return value;
  };

  const parseAdditive = (): number | null => {
    let value = parseMultiplicative();
    if (value === null) return null;
    for (;;) {
      const operator = peek();
      if (operator !== "+" && operator !== "-") break;
      take();
      const right = parseMultiplicative();
      if (right === null) return null;
      value = operator === "+" ? value + right : value - right;
    }
    return value;
  };

  const result = parseAdditive();
  if (result === null || Number.isNaN(result)) return null;
  return result;
}

/** Resolve one CSS length.  Returns `null` for `auto`/keywords/unknown values. */
export function parseLength(
  raw: string | number | null | undefined,
  ctx: LengthContext,
  custom: Record<string, string> = {},
): number | null {
  if (raw === null || raw === undefined) return null;
  if (typeof raw === "number") return Number.isFinite(raw) ? raw : null;
  let value = resolveVars(String(raw), custom).trim();
  if (!value) return null;
  if (value === "auto" || value === "none" || value === "inherit" || value === "initial" || value === "unset") {
    return null;
  }
  if (value.startsWith("calc(") || value.startsWith("clamp(") || value.startsWith("min(") || value.startsWith("max(")) {
    return evaluateExpression(value, ctx);
  }
  const match = /^(-?\d*\.?\d+)(px|%|em|rem|vw|vh|vmin|vmax|pt)?$/.exec(value);
  if (!match) {
    const functionMatch = /^([a-zA-Z-]+)\(([^()]+)\)$/.exec(value);
    if (functionMatch && MATH_FUNCTIONS.has(functionMatch[1].toLowerCase())) {
      return evaluateExpression(value, ctx);
    }
    return null;
  }
  return unitValue(Number(match[1]), match[2] ?? "", ctx);
}

export function parseNumber(raw: string | number | null | undefined, fallback: number): number {
  if (raw === null || raw === undefined) return fallback;
  const value = parseFloat(String(raw));
  return Number.isFinite(value) ? value : fallback;
}

export function resolveColor(raw: string | undefined, custom: Record<string, string>, fallback = "#333333"): string {
  if (!raw) return fallback;
  const value = resolveVars(raw, custom).trim();
  return value || fallback;
}

export function readEdges(style: ComputedStyle, prop: "margin" | "padding", ctx: LengthContext): BoxEdges {
  const sides = ["top", "right", "bottom", "left"] as const;
  const hasSide = sides.some((side) => style.decl[`${prop}-${side}`] !== undefined);
  const shorthandValues = splitTopLevel(String(style.decl[prop] ?? ""), " ")
    .map((part) => part.trim())
    .filter(Boolean);
  const shorthand = shorthandValues.map((value) => parseLength(value, ctx, style.custom) ?? 0);
  const shorthandAt = (index: number): number | undefined => {
    if (shorthand.length === 0) return undefined;
    if (shorthand.length === 1) return shorthand[0];
    if (shorthand.length === 2) return shorthand[index % 2];
    if (shorthand.length === 3) return index === 3 ? shorthand[1] : shorthand[index];
    return shorthand[index];
  };
  const read = (index: number): number => {
    const side = sides[index];
    const direct = style.decl[`${prop}-${side}`];
    if (direct !== undefined) return parseLength(direct, ctx, style.custom) ?? 0;
    if (hasSide) return shorthandAt(index) ?? 0;
    return shorthandAt(index) ?? 0;
  };
  // Fast path: the common `padding: 10px 20px` form.
  if (!hasSide && shorthandValues.length > 0) {
    return {
      top: read(0),
      right: read(1),
      bottom: read(2),
      left: read(3),
    };
  }
  return { top: read(0), right: read(1), bottom: read(2), left: read(3) };
}

export function readBorderWidth(style: ComputedStyle, side: "top" | "right" | "bottom" | "left", ctx: LengthContext): number {
  const direct = style.decl[`border-${side}-width`];
  if (direct !== undefined) return parseLength(direct, ctx, style.custom) ?? 0;
  const shorthand = style.decl[`border-${side}`] ?? style.decl.border;
  if (!shorthand) return 0;
  const parts = splitTopLevel(shorthand, " ").map((part) => part.trim()).filter(Boolean);
  if (parts.length === 0) return 0;
  const value = parseLength(parts[0], ctx, style.custom);
  if (value !== null) return value;
  const keyword = parts[0].toLowerCase();
  if (keyword === "thin") return 1;
  if (keyword === "medium") return 3;
  if (keyword === "thick") return 5;
  return 0;
}

export function readBorderColor(style: ComputedStyle, side: "top" | "right" | "bottom" | "left"): string | undefined {
  const direct = style.decl[`border-${side}-color`];
  if (direct) return direct;
  if (style.decl["border-color"]) return style.decl["border-color"];
  const shorthand = style.decl[`border-${side}`] ?? style.decl.border;
  if (!shorthand) return undefined;
  const parts = splitTopLevel(shorthand, " ").map((part) => part.trim()).filter(Boolean);
  return parts.find((part) => /^#|^rgb|^hsl|^var\(/.test(part));
}

export function readBackground(style: ComputedStyle): string | undefined {
  return style.decl["background-color"] ?? style.decl.background;
}

export function readBorderRadius(style: ComputedStyle, ctx: LengthContext): number {
  const raw = style.decl["border-radius"];
  if (!raw) return 0;
  const first = splitTopLevel(raw, " ")[0] ?? raw;
  return parseLength(first, ctx, style.custom) ?? 0;
}

export function fontSpecOf(style: ComputedStyle, ctx: LengthContext): FontSpec {
  const size = parseLength(style.decl["font-size"], { ...ctx, percentBasis: ctx.fontSize }, style.custom) ?? 14;
  const weight = parseNumber(style.decl["font-weight"], 400);
  const family = resolveVars(style.decl["font-family"] ?? "", style.custom)
    .replace(/["']/g, "")
    .trim() || "system-ui, -apple-system, sans-serif";
  let lineHeight = size * 1.4;
  const rawLineHeight = style.decl["line-height"];
  if (rawLineHeight !== undefined) {
    const asNumber = Number(rawLineHeight);
    if (Number.isFinite(asNumber)) {
      lineHeight = asNumber * size;
    } else {
      lineHeight = parseLength(rawLineHeight, { ...ctx, fontSize: size }, style.custom) ?? lineHeight;
    }
  }
  return { family, size, weight, lineHeight };
}

export class StyleSheet {
  private readonly rulesByKey = new Map<string, Rule[]>();
  private readonly rules: Rule[] = [];
  private readonly globalCustom: Record<string, string> = {};
  private readonly pageNamespace: string;

  constructor(styleText: string, pageNamespace = "") {
    this.pageNamespace = String(pageNamespace ?? "");
    const parsed = parseStylesheet(styleText);
    for (const declaration of parsed.globals) {
      if (declaration.prop.startsWith("--")) {
        this.globalCustom[declaration.prop] = declaration.value;
      }
    }
    for (const rule of parsed.rules) {
      const subject = rule.selector.compounds[rule.selector.compounds.length - 1];
      const key = subjectKey(subject);
      const bucket = this.rulesByKey.get(key) ?? [];
      bucket.push(rule);
      this.rulesByKey.set(key, bucket);
      this.rules.push(rule);
    }
  }

  public get className(): string {
    return this.pageNamespace;
  }

  public resolve(
    node: VirtualElement,
    parents: VirtualElement[],
    parentStyle: ComputedStyle | null,
    pseudo: PseudoState = {},
  ): ComputedStyle {
    const matched: Rule[] = [];
    const classes = splitClasses(node);
    const keys: string[] = [`c:${String(node.componentName ?? "")}`, `*`];
    if (node.props?.id) keys.push(`i:${String(node.props.id)}`);
    for (const className of classes) keys.push(`l:${className}`);
    if (node.tag) keys.push(`t:${String(node.tag).toLowerCase()}`);
    for (const key of keys) {
      const bucket = this.rulesByKey.get(key);
      if (!bucket) continue;
      for (const rule of bucket) {
        if (!matched.includes(rule) && selectorMatches(rule.selector, node, parents, pseudo)) {
          matched.push(rule);
        }
      }
    }
    matched.sort((a, b) => compareSpecificity(a.selector, b.selector) || a.order - b.order);

    const decl: Record<string, string> = {};
    const custom: Record<string, string> = { ...(parentStyle?.custom ?? {}), ...this.globalCustom };
    for (const rule of matched) {
      for (const declaration of rule.declarations) {
        if (declaration.prop.startsWith("--")) {
          custom[declaration.prop] = declaration.value;
        } else {
          decl[declaration.prop] = declaration.value;
        }
      }
    }
    if (parentStyle) {
      for (const prop of INHERITED_PROPERTIES) {
        if (decl[prop] === undefined && parentStyle.decl[prop] !== undefined) {
          decl[prop] = parentStyle.decl[prop];
        }
      }
    }
    const inline = node.styles || {};
    for (const [rawProp, rawValue] of Object.entries(inline)) {
      if (rawValue === undefined || rawValue === null || rawValue === "") continue;
      const prop = String(rawProp)
        .replace(/[A-Z]/g, (char) => `-${char.toLowerCase()}`)
        .toLowerCase();
      if (prop.startsWith("--")) {
        custom[prop] = String(rawValue);
      } else {
        decl[prop] = String(rawValue);
      }
    }
    return { decl, custom };
  }

  /** Diagnostic for declarations outside the supported subset (deduped by caller). */
  public unsupportedProperties(style: ComputedStyle): string[] {
    const unsupported: string[] = [];
    for (const prop of Object.keys(style.decl)) {
      if (prop.includes("shadow") || prop === "outline" || prop === "transition" || prop === "cursor") {
        unsupported.push(prop);
      }
    }
    return unsupported;
  }
}
