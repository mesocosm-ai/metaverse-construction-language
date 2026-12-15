# Bench and PoC results

Generated evidence for Runtime V2. Regenerate with:

```sh
MCL_PROFILE=1 python sdk/bench/runtime_bench.py --iterations 10 \
  --engines tree,compiled,legacy
python sdk/bench/kanban_poc.py --compare --out sdk/bench/results/kanban-poc-YYYYMMDD.json
PYTHONPATH=sdk/src python sdk/bench/capability_audit.py --spaces-root ./examples \
  --out sdk/bench/results/capability-audit-YYYYMMDD.json
PYTHONPATH=sdk/src python sdk/bench/capability_audit.py --spaces-root ./examples \
  --compat-imports --out sdk/bench/results/capability-audit-lowering-YYYYMMDD.json
PYTHONPATH=sdk/src python sdk/bench/differential_audit.py --spaces-root ./examples \
  --out sdk/bench/results/differential-YYYYMMDD.json
PYTHONPATH=sdk/src python sdk/bench/component_audit.py --spaces-root ./examples \
  --out sdk/bench/results/component-audit-YYYYMMDD.json
python scripts/generate-component-contract.py --check
python scripts/generate-renderer-capability.py --check
cd browser && npm run bench:adapter
cd .. && scripts/render-adapter-bench.sh
```

`render-adapter-YYYYMMDD.json` is the T3 DOM vs Canvas fixture benchmark
(jsdom + recording surface; see `docs/render-native-go-no-go.zh.md`).

`scripts/verify-runtime-v2.sh` writes the un-dated names. Result JSON files are
local evidence and are ignored by git; only this README is tracked.
`runtime_bench.py` measures latency in one pass and peak memory in a separate
`tracemalloc` pass so the memory overhead does not distort p50/p95.
Numbers are for same-machine comparison and attribution, not absolute
performance promises.
