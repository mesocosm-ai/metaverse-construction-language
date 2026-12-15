# capabilities — deny by default, allowlist by configuration

The `files` port is disabled until the host names an allowed root. This Space
demonstrates both states with a local file and no credentials.

## Run with the default (denied)

From the repository root, after `pip install -e 'sdk[dev]'`:

```sh
python -m mcl_sdk.server --spaces-root examples --port 8765
```

Start the Space and invoke `read_note` through the tool channel:

```sh
curl -s http://127.0.0.1:8765/api/space/spaces/capabilities/runtime/start

curl -s -X POST http://127.0.0.1:8765/api/internal/mcl/invoke \
  -H 'content-type: application/json' \
  -d '{"workspaceId":"capabilities","type":"CALL_MCS","methodName":"read_note","inputParameters":{}}'
```

Expected result: `returnData.ok` is `false` and `returnData.code` is
`CAPABILITY_UNAVAILABLE`. Nothing is read and no host path is exposed.

## Run with an allowlist

Restart the host with the examples directory as the only readable root:

```sh
MCL_CAP_FILES_ROOTS="$PWD/examples" \
  python -m mcl_sdk.server --spaces-root examples --port 8765
```

Invoke `read_note` again. Expected result: `returnData.ok` is `true` and
`returnData.text` contains both lines of `capabilities/note.txt`.

The allowlist is host configuration, not Space code. `http`, `env`, and `tasks`
ports follow the same deny-by-default pattern; see
`docs/runtime-capabilities.zh.md` and
<https://www.mesocosm.im/docs/mcl/runtime>.

## One-click check

```sh
python scripts/verify_examples.py
```

The verifier calls the method twice: once on a host with no allowlist and once
with the examples root allowlisted. It asserts the denied and allowed results.
