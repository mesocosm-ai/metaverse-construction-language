## Summary

<!-- What problem does this change solve? Link the issue or discussion. -->

## Scope check

- [ ] This change is in the MCL core SDK repository (language, Python SDK,
      browser renderer, reference host, contracts, docs, examples).
- [ ] No host-specific plugin or adapter content is included.
- [ ] No secrets, credentials, machine-specific paths, or private Space data
      are included.

## Verification

- [ ] `pytest sdk -q`
- [ ] `python sdk/tests/run_golden_cases.py`
- [ ] `python scripts/verify_examples.py`
- [ ] `python scripts/check_repo_hygiene.py`
- [ ] `cd browser && npm test && npm run build` (when `browser/` changed)
- [ ] Generated artifacts regenerated and checked (when descriptors changed)

## Documentation and examples

- [ ] Relevant docs under `docs/` or the website are updated.
- [ ] Example READMEs still match the code and expected result.
- [ ] I ran the commands on a clean checkout and recorded the versions I used.

## Notes for reviewers

<!-- Anything a reviewer should know, including known limitations. -->
