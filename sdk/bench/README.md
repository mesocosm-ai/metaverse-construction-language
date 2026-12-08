# Runtime V2 benchmarks and PoCs

| Script | Purpose |
| --- | --- |
| `runtime_bench.py` | legacy vs strict latency/size baseline on the kanban chain |
| `kanban_poc.py` | end-to-end kanban PoC (`--compare` runs strict and legacy; `--serve` hosts the PoC Space for the jsdom click test) |
| `capability_audit.py` | per-Space structured-interpreter coverage and gaps |
| `kanban_harness.py` | shared harness: copy sources (no `data.json`), rewrite `runtime:`, boot a reference host, drive the chain |

The source Space defaults to `~/mcl-spaces/sample-board` and can be changed with
`--source` or `MCL_POC_SPACE`. `data.json` is never copied: the Space's own
`bootstrap` writes the deterministic seed into each isolated copy, so both
runtime modes start from the same data.

See `docs/runtime-v2-baseline.zh.md` for the recorded results and attribution.
