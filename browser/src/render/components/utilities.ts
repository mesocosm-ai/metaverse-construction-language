import { VirtualElement, VirtualTree } from "../virtualTree";

export interface ColumnModel {
  key: string;
  label: string;
  align: "left" | "center" | "right";
  width: string;
  sortable: boolean;
}

export interface TabModel {
  key: string;
  label: string;
  disabled: boolean;
  panelId: string;
}

export interface MenuItemModel {
  key: string;
  label: string;
  disabled: boolean;
  icon: string;
}

export function el(
  tag: string,
  props: Record<string, any> = {},
  children: VirtualTree[] = [],
  key?: string,
  instanceKey?: string,
): VirtualElement {
  return {
    tag,
    key: key ?? instanceKey,
    instanceKey,
    props,
    styles: {},
    children,
  };
}

export function part(base: string, suffix: string): string {
  return `${base}:${suffix}`;
}

export function mergeClass(...values: any[]): string {
  const parts = values
    .flatMap((value) => String(value ?? "").split(/\s+/))
    .map((value) => value.trim())
    .filter(Boolean);
  return Array.from(new Set(parts)).join(" ");
}

export function asString(value: any, fallback = ""): string {
  if (value === null || value === undefined) return fallback;
  return String(value);
}

export function asBoolean(value: any, fallback = false): boolean {
  if (typeof value === "boolean") return value;
  if (value === "true" || value === "1" || value === 1) return true;
  if (value === "false" || value === "0" || value === 0) return false;
  return fallback;
}

export function asNumber(value: any, fallback = 0): number {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : fallback;
}

export function asArray(value: any): any[] {
  return Array.isArray(value) ? value : [];
}

export function asRecord(value: any): Record<string, any> {
  return value && typeof value === "object" && !Array.isArray(value) ? value : {};
}

export function valueOf(row: any, key: string): any {
  if (!row || typeof row !== "object") return "";
  return Object.prototype.hasOwnProperty.call(row, key) ? row[key] : "";
}

export function rowKeyOf(row: any, keyName: string, index: number): string {
  const value = valueOf(row, keyName);
  if (value !== "" && value !== null && value !== undefined) return String(value);
  return `row-${index}`;
}

export function normalizeColumns(columns: any): ColumnModel[] {
  return asArray(columns)
    .map((column: any): ColumnModel | null => {
      if (typeof column === "string" || typeof column === "number") {
        return { key: String(column), label: String(column), align: "left", width: "", sortable: true };
      }
      const record = asRecord(column);
      const key = String(record.key ?? record.field ?? record.id ?? record.name ?? "");
      if (!key) return null;
      const alignValue = String(record.align ?? "left").toLowerCase();
      const align: ColumnModel["align"] =
        alignValue === "center" || alignValue === "right" ? alignValue : "left";
      return {
        key,
        label: String(record.label ?? record.title ?? record.name ?? key),
        align,
        width: String(record.width ?? ""),
        sortable: asBoolean(record.sortable, true),
      };
    })
    .filter((column): column is ColumnModel => Boolean(column));
}

export function normalizeTabs(tabs: any): TabModel[] {
  return asArray(tabs)
    .map((tab: any): TabModel | null => {
      if (typeof tab === "string" || typeof tab === "number") {
        return { key: String(tab), label: String(tab), disabled: false, panelId: "" };
      }
      const record = asRecord(tab);
      const key = String(record.key ?? record.id ?? record.value ?? record.name ?? "");
      if (!key) return null;
      return {
        key,
        label: String(record.label ?? record.title ?? record.name ?? key),
        disabled: asBoolean(record.disabled, false),
        panelId: String(record.panel_id ?? record.panelId ?? ""),
      };
    })
    .filter((tab): tab is TabModel => Boolean(tab));
}

export function normalizeMenuItems(items: any): MenuItemModel[] {
  return asArray(items)
    .map((item: any): MenuItemModel | null => {
      if (typeof item === "string" || typeof item === "number") {
        return { key: String(item), label: String(item), disabled: false, icon: "" };
      }
      const record = asRecord(item);
      const key = String(record.key ?? record.id ?? record.value ?? record.name ?? "");
      if (!key) return null;
      return {
        key,
        label: String(record.label ?? record.title ?? record.name ?? key),
        disabled: asBoolean(record.disabled, false),
        icon: String(record.icon ?? ""),
      };
    })
    .filter((item): item is MenuItemModel => Boolean(item));
}

export function selectedSet(value: any): Set<string> {
  return new Set(asArray(value).map((item) => String(item)));
}

export function clampPage(page: any, pages: any): number {
  const total = Math.max(1, Math.trunc(asNumber(pages, 1)));
  return Math.min(total, Math.max(1, Math.trunc(asNumber(page, 1))));
}

export function focusableElements(root: HTMLElement): HTMLElement[] {
  const selector = [
    "a[href]",
    "button:not([disabled])",
    "textarea:not([disabled])",
    "input:not([disabled])",
    "select:not([disabled])",
    "[tabindex]:not([tabindex='-1'])",
  ].join(",");
  return Array.from(root.querySelectorAll<HTMLElement>(selector)).filter(
    (element) => element.getAttribute("aria-hidden") !== "true",
  );
}

export function emit(props: Record<string, any>, eventName: string, payload: Record<string, any> = {}): void {
  const emitter = props?.__mclEmit;
  if (typeof emitter === "function") {
    void emitter(eventName, payload);
  }
}
