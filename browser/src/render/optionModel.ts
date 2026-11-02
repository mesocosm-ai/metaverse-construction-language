/**
 * 输入组件(select / radio / checkbox)的 option 归一化模型。
 *
 * options 支持三种形态:
 * 1. 字符串/数字原语          → { label: String(v), value: v }   (label = value, 旧行为兼容)
 * 2. { label, value } 对象    → { label: String(label), value }  (推荐形态,value 保留原始类型)
 * 3. { code, name } 对象      → { label: String(name), value: code } (doc 中的旧形态)
 *
 * DOM 属性(option value / input value / el.value)一律使用 String(value),
 * 但"提交值"永远是原始 value,不经 String() 转换。
 */

export interface OptionModel {
  label: string;
  value: any;
}

export function normalizeOptionList(options: any): OptionModel[] {
  if (!Array.isArray(options)) {
    return [];
  }
  return options.map((opt: any): OptionModel => {
    if (opt !== null && typeof opt === "object" && !Array.isArray(opt)) {
      if ("label" in opt && "value" in opt) {
        return { label: String(opt.label), value: opt.value };
      }
      if ("code" in opt && "name" in opt) {
        return { label: String(opt.name), value: opt.code };
      }
      return { label: String(opt), value: opt };
    }
    return { label: String(opt), value: opt };
  });
}

/** String(value) → 原始 value,用于 select/radio 把 DOM 字符串回查为提交值。后插入者胜。 */
export function buildValueMap(options: OptionModel[]): Map<string, any> {
  const map = new Map<string, any>();
  for (const opt of options) {
    map.set(String(opt.value), opt.value);
  }
  return map;
}

/** 选中态/勾选态比较:跨类型(数字 vs 字符串)统一按字符串归一比较。 */
export function sameValue(a: any, b: any): boolean {
  return String(a) === String(b);
}
