"""Serialization of the component contract for browser/T3 consumers.

Both artifacts are generated from :class:`ComponentRegistry.contract_table` and
are checked into the repository so the browser build never needs Python at
runtime.  ``scripts/generate-component-contract.py --check`` and the SDK test
suite keep them in sync.
"""

from __future__ import annotations

import json
from typing import Any, Dict

from .registry import ComponentRegistry

TS_HEADER = """/* eslint-disable */
// GENERATED FILE - DO NOT EDIT.
// Source: sdk/src/mcl_sdk/domain/parser/registry.py
// Regenerate: python scripts/generate-component-contract.py
"""

TS_TYPES = """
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
"""

TS_HELPERS = """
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
"""


def contract_table() -> Dict[str, Any]:
    return ComponentRegistry.contract_table()


def render_contract_json() -> str:
    return json.dumps(contract_table(), ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def render_contract_ts() -> str:
    table = contract_table()
    version = int(table.get("version") or 1)
    components = json.dumps(table.get("components") or {}, ensure_ascii=False, indent=2, sort_keys=True)
    aliases = json.dumps(table.get("aliases") or {}, ensure_ascii=False, indent=2, sort_keys=True)
    return (
        TS_HEADER
        + TS_TYPES
        + f"\nexport const COMPONENT_CONTRACT_VERSION = {version};\n"
        + f"\nexport const COMPONENT_CONTRACTS: Record<string, ComponentDescriptor> = {components} as Record<string, ComponentDescriptor>;\n"
        + f"\nexport const COMPONENT_ALIASES: Record<string, string> = {aliases} as Record<string, string>;\n"
        + TS_HELPERS
    )
