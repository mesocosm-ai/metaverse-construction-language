# @mcl/browser-renderer

The browser rendering package for **MCL** (Metaverse Construction Language). It
takes the compiled IR and state patches produced by the MCL Python SDK and
renders them to a DOM surface, with Canvas and native surfaces behind the same
adapter contract.

This package **does not compile MCL source**. The Python runtime compiles source
into IR and returns state and data patches; this renderer consumes that output.

## Install

```sh
npm install @mcl/browser-renderer
```

The package is not on the public registry yet. Until the first release, install
it from this repository with a workspace or `file:` dependency, or build it
locally:

```sh
cd browser
npm ci
npm run build
```

Part of the [MCL core SDK](https://github.com/mesocosm-ai/metaverse-construction-language).
The Python side is the [`mcl-sdk`](https://pypi.org/project/mcl-sdk/) package.

## Use

You need an MCL host: it owns Spaces, storage, and the mount point. The
reference host in the MCL repository is the smallest working example of that
wiring.

```js
const { BrowserRenderSDK } = require("@mcl/browser-renderer");

const sdk = new BrowserRenderSDK({
  contractVersion: "2.2.0",         // the version your host broadcasts
  compatibilityProfileName: "strict",
  renderAdapterType: "dom",
  runtimeSnapshotId: snapshotId,    // from the host's runtime/start response
  serviceBridgeAdapter: {
    // The renderer never talks to your backend directly; it calls this.
    async call(request) {
      const response = await fetch("/api/internal/mcl/invoke", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({
          workspaceId: spaceId,
          type: "CALL_MCS",
          methodName: request.method,
          args: request.args,
        }),
      });
      return response.json();       // { isSuccess, returnData, ... }
    },
  },
});

document.getElementById("app").dataset.mclUserStyled = "true";
await sdk.mountToContainer(document.getElementById("app"));
```

The IR the renderer mounts comes from your host's `runtime/start` response; page
actions and service calls round-trip through the `serviceBridgeAdapter` you
supply.

## Versions

| Component | Version |
| :--- | :--- |
| `@mcl/browser-renderer` | 1.3.0 |
| `mcl-sdk` | 0.7.0 |
| Runtime contract | 2.2.0 |

Keep the renderer and the SDK on the same baseline; a newer contract loaded into
an older renderer is not supported.

## Documentation

- Language and getting started: <https://www.mesocosm.im/docs/mcl>
- Renderer guide: <https://www.mesocosm.im/docs/sdk/renderer>
- Runtime contract: <https://www.mesocosm.im/docs/mcl/runtime>
- Component reference: <https://www.mesocosm.im/docs/mcl/components>

## License

MIT. See the repository [`LICENSE`](https://github.com/mesocosm-ai/metaverse-construction-language/blob/main/LICENSE)
and [`THIRD-PARTY.md`](https://github.com/mesocosm-ai/metaverse-construction-language/blob/main/THIRD-PARTY.md)
for the licenses of bundled dependencies.
