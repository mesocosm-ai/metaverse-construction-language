# hello — the smallest Space

One page (`main.mcl`), one service method (`main.mcs`), and one button. The
page state starts as `Ready`; clicking the button calls the page method
`say_hello`, which calls the MCS method `hello` and writes the greeting back to
page state.

## Run

From the repository root, after `pip install -e 'sdk[dev]'`:

```sh
python -m mcl_sdk.server --spaces-root examples --port 8765
```

In another terminal:

```sh
curl -s http://127.0.0.1:8765/api/space/spaces/hello/runtime/start

curl -s -X POST http://127.0.0.1:8765/api/internal/mcl/invoke \
  -H 'content-type: application/json' \
  -d '{"workspaceId":"hello","type":"TRIGGER_ACTION","elementId":"hello_btn","event":"click"}'
```

Expected result:

- `/runtime/start` returns the compiled page for `hello`, `runtime.mode` `strict`,
  and initial state `message: "Ready"`.
- The `TRIGGER_ACTION` response has `ok: true` and
  `statePatch.message == "Hello, MCL from MCS"`.

## Code walkthrough

- `main.mcl` declares `state.message` and binds the text node with
  `"$self.message"`.
- The button's `onClick` names the page method `say_hello`.
- `say_hello` calls `mcs.hello(name="MCL")`; the `hello` service method is in
  the separate **service** namespace (`main.mcs`). The page and service
  namespaces never fall back to one another.
- The result is written to `self.message`, which the runtime returns as a state
  patch for the renderer.

Next: [`../board/`](../board/) adds a `db` collection and a second page. The
language reference is at
<https://www.mesocosm.im/docs/mcl/pages>.

## One-click check

```sh
python scripts/verify_examples.py
```
