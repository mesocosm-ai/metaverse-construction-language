# Bench and PoC results

Generated evidence for Runtime V2. Regenerate with:

```sh
MCL_PROFILE=1 python sdk/bench/runtime_bench.py --iterations 10
python sdk/bench/kanban_poc.py --compare --out sdk/bench/results/kanban-poc-YYYYMMDD.json
PYTHONPATH=sdk/src python sdk/bench/capability_audit.py --spaces-root ~/mcl-spaces \
  --out sdk/bench/results/capability-audit-YYYYMMDD.json
```

`scripts/verify-runtime-v2.sh` writes the un-dated names; the dated files here are
the runs quoted in `docs/runtime-v2-baseline.zh.md` (same machine, same seed).
Numbers are for same-machine comparison and attribution, not absolute
performance promises.
