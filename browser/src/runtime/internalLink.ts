/**
 * Internal page links are Space routes; everything else keeps native behaviour.
 *
 * ``link_button`` renders a real ``<a>``. A href that starts with ``/`` (and is
 * not protocol-relative) addresses a page of the same Space, so the renderer
 * must hand it to the host instead of letting the iframe navigate away.
 */
const EXTERNAL_SCHEME = /^[A-Za-z][A-Za-z0-9+.-]*:/;

export function isInternalHref(href: unknown): href is string {
  if (typeof href !== "string") return false;
  const value = href.trim();
  if (!value.startsWith("/")) return false;
  if (value.startsWith("//")) return false;
  return !EXTERNAL_SCHEME.test(value);
}

export function resolveInternalHref(href: unknown): { path: string; query: Record<string, string> } | null {
  if (!isInternalHref(href)) return null;
  const [rawPath, rawQuery] = href.trim().split("?", 2);
  const path = rawPath || "/";
  const query: Record<string, string> = {};
  if (rawQuery) {
    for (const pair of rawQuery.split("&")) {
      if (!pair) continue;
      const [key, ...rest] = pair.split("=");
      const decodedKey = decodeURIComponent(key || "");
      if (!decodedKey || decodedKey in query) continue;
      query[decodedKey] = decodeURIComponent(rest.join("="));
    }
  }
  return { path, query };
}
