# MCL examples

Five small Spaces that run with the MCL core SDK and the reference host. None of
them needs a plugin, an account, a database, or a network connection.

New to MCL? Start with the official
[getting started guide](https://www.mesocosm.im/docs/mcl/getting-started), or
try the dedicated MCL harness in [Mesocosm](https://www.mesocosm.im/download)
for a faster start.

| Example | What it shows |
| :--- | :--- |
| [`hello/`](hello/) | One page, one MCS method, one click handler. Start here. |
| [`board/`](board/) | A two-page Space with a `db` collection and a status flow. |
| [`components/`](components/) | The T2 component library and theme tokens. |
| [`schedule/`](schedule/) | A declarative MCS schedule manifest. |
| [`capabilities/`](capabilities/) | A files-port call that fails closed until the host allowlists a root. |

## Run one example

From the repository root, after `pip install -e 'sdk[dev]'`:

```sh
python -m mcl_sdk.server --spaces-root examples --port 8765
```

Open another terminal and call the example:

```sh
curl -s http://127.0.0.1:8765/api/space/spaces
curl -s http://127.0.0.1:8765/api/space/spaces/hello/runtime/start
curl -s -X POST http://127.0.0.1:8765/api/internal/mcl/invoke \
  -H 'content-type: application/json' \
  -d '{"workspaceId":"hello","type":"TRIGGER_ACTION","elementId":"hello_btn","event":"click"}'
```

The last response should carry `statePatch.message` equal to
`Hello, MCL from MCS`.

Every example has its own README with the exact commands, expected result, and a
short code walkthrough.

## Verify all examples

```sh
python scripts/verify_examples.py
```

The verifier starts an in-process reference host on a free loopback port, uses
no network, and exits non-zero if an example fails. It is also run by
`scripts/verify-runtime-v2.sh`, by `pytest sdk/tests/test_examples.py`, and by
the CI workflow.

## Space layout

```text
examples/
  hello/
    SPACE.md
    main.mcl
    main.mcs
  board/
    SPACE.md
    main.mcl
    main.mcs
    sub_pages/
      stats.mcl
```

`SPACE.md` names the Space and selects a runtime mode; `main.mcl` is the entry
route; every other `.mcl` file's relative path is its route. Data written
through `db` is persisted by the reference host to the Space's `data.json`
only after a mutating call.
