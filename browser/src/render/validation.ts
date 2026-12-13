/**
 * Small declarative field validator used by `form_field`.
 *
 * Validation is intentionally renderer-neutral and deterministic: rules are
 * data, messages are supplied by the page (i18n), and an empty value only
 * triggers `required`.  MCS remains the authority for business rules.
 */

export type FieldRuleType =
  | "required"
  | "min_length"
  | "max_length"
  | "pattern"
  | "email"
  | "url"
  | "number";

export interface FieldRule {
  type: FieldRuleType;
  value?: any;
  message?: string;
}

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

function isEmpty(value: any): boolean {
  if (value === null || value === undefined) return true;
  if (typeof value === "string") return value.trim() === "";
  if (Array.isArray(value)) return value.length === 0;
  return false;
}

export function normalizeRules(rules: any): FieldRule[] {
  if (!Array.isArray(rules)) return [];
  return rules
    .map((rule: any): FieldRule | null => {
      if (typeof rule === "string") return { type: rule as FieldRuleType };
      if (!rule || typeof rule !== "object") return null;
      const type = String(rule.type ?? "").trim() as FieldRuleType;
      if (!type) return null;
      return { type, value: rule.value, message: rule.message ? String(rule.message) : undefined };
    })
    .filter((rule): rule is FieldRule => Boolean(rule));
}

export function validateField(value: any, rules: any): string {
  const normalized = normalizeRules(rules);
  if (normalized.length === 0) return "";
  const empty = isEmpty(value);
  for (const rule of normalized) {
    if (rule.type === "required") {
      if (empty) return rule.message ?? "此项为必填项";
      continue;
    }
    if (empty) continue;
    if (rule.type === "min_length") {
      const minimum = Number(rule.value ?? 0);
      const length = typeof value === "string" || Array.isArray(value) ? value.length : 0;
      if (length < minimum) return rule.message ?? `至少需要 ${minimum} 个字符`;
    } else if (rule.type === "max_length") {
      const maximum = Number(rule.value ?? 0);
      const length = typeof value === "string" || Array.isArray(value) ? value.length : 0;
      if (maximum > 0 && length > maximum) return rule.message ?? `最多允许 ${maximum} 个字符`;
    } else if (rule.type === "pattern") {
      try {
        const pattern = rule.value instanceof RegExp ? rule.value : new RegExp(String(rule.value ?? ""));
        if (!pattern.test(String(value))) return rule.message ?? "格式不正确";
      } catch {
        // An invalid page-authored pattern must not crash rendering.
      }
    } else if (rule.type === "email") {
      if (!EMAIL_RE.test(String(value))) return rule.message ?? "请输入有效邮箱";
    } else if (rule.type === "url") {
      try {
        new URL(String(value));
      } catch {
        return rule.message ?? "请输入有效链接";
      }
    } else if (rule.type === "number") {
      if (!Number.isFinite(Number(value))) return rule.message ?? "请输入数字";
    }
  }
  return "";
}
