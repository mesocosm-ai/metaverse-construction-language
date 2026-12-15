# Third-party notices and licenses

This repository is distributed under the MIT License (see `LICENSE`). The packages listed below are third-party components with their own licenses; their license terms continue to apply.

## Python SDK

- Runtime dependencies: none. `mcl-sdk` uses only the Python standard library.
- Development dependency: `pytest>=8.0` (MIT), installed only through the `dev` extra.

## Browser package (`@mcl/browser-renderer`)

Direct dependencies:

| Package | Version | License | Scope |
| :--- | :--- | :--- | :--- |
| `dompurify` | 3.4.10 | MPL-2.0 OR Apache-2.0 | runtime |
| `echarts` | 6.0.0 | Apache-2.0 | runtime |
| `marked` | 18.0.5 | MIT | runtime |
| `pyodide` | 0.23.4 | Apache-2.0 | runtime |
| `@types/dompurify` | 3.0.5 | MIT | development |
| `@types/jsdom` | 28.0.3 | MIT | development |
| `@types/marked` | 5.0.2 | MIT | development |
| `jsdom` | 29.1.1 | MIT | development |
| `ts-node` | 10.9.2 | MIT | development |
| `typescript` | 5.9.3 | Apache-2.0 | development |

Resolved transitive dependencies from `browser/package-lock.json`:

| Package | Version | License | Scope |
| :--- | :--- | :--- | :--- |
| `@asamuzakjp/css-color` | 5.1.11 | MIT | dev |
| `@asamuzakjp/dom-selector` | 7.1.1 | MIT | dev |
| `@asamuzakjp/generational-cache` | 1.0.1 | MIT | dev |
| `@asamuzakjp/nwsapi` | 2.3.9 | MIT | dev |
| `@bramus/specificity` | 2.4.2 | MIT | dev |
| `@cspotcode/source-map-support` | 0.8.1 | MIT | dev |
| `@csstools/color-helpers` | 6.0.2 | MIT-0 | dev |
| `@csstools/css-calc` | 3.2.1 | MIT | dev |
| `@csstools/css-color-parser` | 4.1.1 | MIT | dev |
| `@csstools/css-parser-algorithms` | 4.0.0 | MIT | dev |
| `@csstools/css-syntax-patches-for-csstree` | 1.1.4 | MIT-0 | dev |
| `@csstools/css-tokenizer` | 4.0.0 | MIT | dev |
| `@exodus/bytes` | 1.15.0 | MIT | dev |
| `@jridgewell/resolve-uri` | 3.1.2 | MIT | dev |
| `@jridgewell/sourcemap-codec` | 1.5.5 | MIT | dev |
| `@jridgewell/trace-mapping` | 0.3.9 | MIT | dev |
| `@tsconfig/node10` | 1.0.12 | MIT | dev |
| `@tsconfig/node12` | 1.0.11 | MIT | dev |
| `@tsconfig/node14` | 1.0.3 | MIT | dev |
| `@tsconfig/node16` | 1.0.4 | MIT | dev |
| `@types/dompurify` | 3.0.5 | MIT | dev |
| `@types/jsdom` | 28.0.3 | MIT | dev |
| `@types/marked` | 5.0.2 | MIT | dev |
| `@types/node` | 25.7.0 | MIT | dev |
| `@types/tough-cookie` | 4.0.5 | MIT | dev |
| `@types/trusted-types` | 2.0.7 | MIT | runtime |
| `acorn` | 8.16.0 | MIT | dev |
| `acorn-walk` | 8.3.5 | MIT | dev |
| `arg` | 4.1.3 | MIT | dev |
| `base-64` | 1.0.0 | MIT | runtime |
| `bidi-js` | 1.0.3 | MIT | dev |
| `create-require` | 1.1.1 | MIT | dev |
| `css-tree` | 3.2.1 | MIT | dev |
| `data-urls` | 7.0.0 | MIT | dev |
| `decimal.js` | 10.6.0 | MIT | dev |
| `diff` | 4.0.4 | BSD-3-Clause | dev |
| `dompurify` | 3.4.10 | (MPL-2.0 OR Apache-2.0) | runtime |
| `echarts` | 6.0.0 | Apache-2.0 | runtime |
| `entities` | 8.0.0 | BSD-2-Clause | dev |
| `html-encoding-sniffer` | 6.0.0 | MIT | dev |
| `is-potential-custom-element-name` | 1.0.1 | MIT | dev |
| `jsdom` | 29.1.1 | MIT | dev |
| `lru-cache` | 11.3.6 | BlueOak-1.0.0 | dev |
| `make-error` | 1.3.6 | ISC | dev |
| `marked` | 18.0.5 | MIT | runtime |
| `mdn-data` | 2.27.1 | CC0-1.0 | dev |
| `node-fetch` | 2.7.0 | MIT | runtime |
| `parse5` | 8.0.1 | MIT | dev |
| `punycode` | 2.3.1 | MIT | dev |
| `pyodide` | 0.23.4 | Apache-2.0 | runtime |
| `require-from-string` | 2.0.2 | MIT | dev |
| `saxes` | 6.0.0 | ISC | dev |
| `source-map-js` | 1.2.1 | BSD-3-Clause | dev |
| `symbol-tree` | 3.2.4 | MIT | dev |
| `tldts` | 7.0.30 | MIT | dev |
| `tldts-core` | 7.0.30 | MIT | dev |
| `tough-cookie` | 6.0.1 | BSD-3-Clause | dev |
| `tr46` | 0.0.3 | MIT | runtime |
| `tr46` | 6.0.0 | MIT | dev |
| `tr46` | 6.0.0 | MIT | dev |
| `ts-node` | 10.9.2 | MIT | dev |
| `tslib` | 2.3.0 | 0BSD | runtime |
| `typescript` | 5.9.3 | Apache-2.0 | dev |
| `undici` | 7.25.0 | MIT | dev |
| `undici-types` | 7.21.0 | MIT | dev |
| `undici-types` | 7.25.0 | MIT | dev |
| `v8-compile-cache-lib` | 3.0.1 | MIT | dev |
| `w3c-xmlserializer` | 5.0.0 | MIT | dev |
| `webidl-conversions` | 3.0.1 | BSD-2-Clause | runtime |
| `webidl-conversions` | 8.0.1 | BSD-2-Clause | dev |
| `webidl-conversions` | 8.0.1 | BSD-2-Clause | dev |
| `whatwg-mimetype` | 5.0.0 | MIT | dev |
| `whatwg-url` | 16.0.1 | MIT | dev |
| `whatwg-url` | 16.0.1 | MIT | dev |
| `whatwg-url` | 5.0.0 | MIT | runtime |
| `ws` | 8.20.1 | MIT | runtime |
| `xml-name-validator` | 5.0.0 | Apache-2.0 | dev |
| `xmlchars` | 2.2.0 | MIT | dev |
| `yn` | 3.1.1 | MIT | dev |
| `zrender` | 6.0.0 | BSD-3-Clause | runtime |

The full license text for each package is shipped in its npm package. Apache-2.0 and MPL-2.0 components retain their own notices and attribution. In particular, `dompurify` is dual-licensed under MPL-2.0 or Apache-2.0; this repository relies on the Apache-2.0 option. No third-party code is vendored into the source tree.
