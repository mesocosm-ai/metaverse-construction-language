# board — pages, a db collection, and a status flow

This Space has two routes and one `db` collection:

| File | Route | Role |
| :--- | :--- | :--- |
| `main.mcl` | `/` | Add a task, list tasks, advance a task |
| `sub_pages/stats.mcl` | `/sub_pages/stats` | Show the count of tasks per status |
| `main.mcs` | — | `add_task`, `list_tasks`, `advance_task`, `task_stats` |

The status flow is `backlog` → `doing` → `done`. Every stored record carries
`_version`; `advance_task` passes the version it read as `expected_version` so a
stale update fails with a conflict instead of overwriting a newer record.

## Run

From the repository root, after `pip install -e 'sdk[dev]'`:

```sh
python -m mcl_sdk.server --spaces-root examples --port 8765
```

Start the Space and invoke a service method directly:

```sh
curl -s http://127.0.0.1:8765/api/space/spaces/board/runtime/start

curl -s -X POST http://127.0.0.1:8765/api/internal/mcl/invoke \
  -H 'content-type: application/json' \
  -d '{"workspaceId":"board","type":"CALL_MCS","methodName":"add_task","inputParameters":{"title":"Write the docs"}}'
```

The response contains `returnData.rows` with the new record in `backlog`.
Advance it by id:

```sh
curl -s -X POST http://127.0.0.1:8765/api/internal/mcl/invoke \
  -H 'content-type: application/json' \
  -d '{"workspaceId":"board","type":"CALL_MCS","methodName":"advance_task","inputParameters":{"task_id":"<id>"}}'
```

The record moves to `doing`; a second call moves it to `done`. The host persists
the `db` changes to `examples/board/data.json` after the call; delete that file
to start from an empty board again.

To load the page state, trigger the Add button after typing into the input. The
renderer sends the input's `input_context` and the page method reloads the list
from the service:

```sh
curl -s -X POST http://127.0.0.1:8765/api/internal/mcl/invoke \
  -H 'content-type: application/json' \
  -d '{"workspaceId":"board","type":"CALL_MCL_SCRIPT","methodName":"init","route":"/"}'
```

## Code walkthrough

- `main.mcl` keeps `tasks` in page state and renders one row per item with
  `{each: self.tasks as item key item.id}`.
- The row button uses `advance($item.id)`. The event expression is evaluated in
  the loop scope, and the page method receives the id through its `@input`
  contract.
- `main.mcs` stores tasks through `db.insert`, `db.query`, `db.get`, `db.update`,
  and `db.count`. Page state and `db` state are separate; the page reloads the
  list after each mutation.
- `sub_pages/stats.mcl` is a second route. Its `init` method calls the same
  service namespace through `mcs.task_stats()`.
- Page and service methods have different names so the compiler does not emit a
  namespace collision (`MCL-DISPATCH-001`). Use `self.<page method>` and
  `mcs.<service method>` explicitly.

Docs: <https://www.mesocosm.im/docs/mcl/routing> and
<https://www.mesocosm.im/docs/mcl/services>.

## One-click check

```sh
python scripts/verify_examples.py
```
