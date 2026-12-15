# components — the T2 component library

A minimal gallery of the built-in components added in SDK 0.5.0. Every prop and
event comes from the single source of truth in
`sdk/src/mcl_sdk/domain/parser/registry.py`; the generated contracts are
`contracts/components.json` and
`browser/src/render/componentContract.generated.ts`.

## What the page shows

- `badge`, `avatar`, and `progress` from the P1 set.
- `notice` with `dismissible` and an `onClose` handler.
- `tab_view` with the active tab owned by page state; the panels are rendered
  with `{when: ...}`, not hidden inside the component.
- `form_field` wrapping an `input`, plus a button that reads the input's
  `input_context` through `self.get_view_component`.
- `table` bound to a state list, and `pagination` bound to page state.
- `dialog` opened and closed by page state.
- Theme tokens (`--mcl-radius`, `--mcl-info`) set on the page container.

## Run

From the repository root, after `pip install -e 'sdk[dev]'`:

```sh
python -m mcl_sdk.server --spaces-root examples --port 8765
curl -s http://127.0.0.1:8765/api/space/spaces/components/runtime/start
```

Expected result: the start payload compiles with no `Error` diagnostics and
contains the IR for the gallery. Render it with `@mcl/browser-renderer` (see
<https://www.mesocosm.im/docs/sdk/renderer>) or inspect the returned IR.

The component reference, events, a11y behavior, and diagnostics are documented
at <https://www.mesocosm.im/docs/mcl/components>. To check generated artifacts
after changing a descriptor:

```sh
python scripts/generate-component-contract.py --check
```

## One-click check

```sh
python scripts/verify_examples.py
```
