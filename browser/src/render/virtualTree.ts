/**
 * Renderer-neutral virtual tree node produced by RenderKernel.
 *
 * The DOM adapter consumes it today; a Canvas/native adapter (T3) can consume
 * the same shape plus the component descriptor table.  Keep this type free of
 * DOM-only fields; `styles` is the already-resolved inline style map.
 */

export type VirtualTree = string | number | null | VirtualElement;

export interface VirtualElement {
  tag: string;
  key?: string;
  instanceKey?: string;
  componentName?: string;
  renderRole?: string;
  props: Record<string, any>;
  styles: Record<string, any>;
  children: VirtualTree[];
  dangerouslySetInnerHTML?: string;
  chartSpec?: Record<string, any>;
}
