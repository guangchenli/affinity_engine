# M3 progress: line D — integration verification, regression & differential harness

Status of `docs/M3-handover-D-regression.md`. Line D verifies the merged M3 tree
(lines A signed / B assumed / C word) and grows the regression/differential
infrastructure. Boundary: this is a dedicated worktree; **no `push`, no `main`
change**; every heavy command runs under `taskset -c 3`.

Base commit: `0b03b90` (merge of `m3-signed` / `m3-assumed` / `m3-word`).

## Environment

```
export PYTHONPATH=search:.
export PAC_SAT_LEAN_DIR=$PWD/toolchain     # needs .lake/build/lib/lean
export LEAN=/usr/bin/lean
```

The Orca setup hook links `toolchain/.lake/packages` from the primary checkout
but not `.lake/build`; line D linked the built `PacSat` oleans the same way so
`PAC_SAT_LEAN_DIR=$PWD/toolchain` resolves (both are gitignored).

## Task 1 — full regression including the opt-in heavy suites

`bash scripts/build_foundation.sh` → **PASS** (exit 0; only `unusedSimpArgs` /
`unusedTactic` warnings, no errors).

Baseline (no opt-in flags), `python3 -m unittest discover -s tests -p 'test_*.py'`:

| suite | result | wall |
| --- | --- | --- |
| full unit discovery | **OK**, 177 tests, skipped=6 | 185.5 s |

Opt-in / line-scoped suites, each under `taskset -c 3`, `AFFINITY_ENGINE_CPUS=1`:

| suite | flag | result | wall | maxRSS |
| --- | --- | --- | --- | --- |
| `tests.test_signed_products` (line A) | — | **OK** | 24.4 s | 0.14 GiB |
| `tests.test_conditional_end_to_end` (line B) | — | **OK** | 1 m 43 s | 2.10 GiB |
| `tests.test_word_bridge_naming` (line C bridge) | `AE_BRIDGE_NAMING=1` | **OK** | 10 m 11 s | 0.46 GiB |
| `tests.test_word_end_to_end` (line C word, 5 cases) | `AE_WORD_E2E=1` | **OK**, 5 tests | 13 m 24 s | 2.13 GiB |

`test_word_end_to_end` sub-cases: whole word, MAC narrow/equal/wide C, `acc-next`
accumulation word, partial map (conjunction), and the wrong result-bit mapping
(negative control). All green — no integration regression after the three-line
merge.
