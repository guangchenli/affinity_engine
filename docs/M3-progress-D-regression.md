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

## Task 2 — regression catalog carries the three-line corpora

`tests/regression.py` gains a `kind` field (default `search`, unchanged legacy
behaviour). New runners: `word` (`run_word.py --aggregate`), `assumed` (line-B
`run_with_lean.py --assume`, requires `scenario=B` + `lean_end_to_end=audited`),
and `bridge` (line-C guard/edge route: `run_search.py --external-only` then
`prepare_lean.py --module-prefix`, asserting the prefixed
`GuardBridge/Select/Bound/CheckedEdge` modules exist with no leaked template
tokens). Signed cases now pass `--signed-a/--signed-b` through the search runner.

`tests/regression_cases.json` append-only additions: 12 `word` cases (fast:
`word-u-2x3-full`, `word-u-2x2-c3-full`; full: the reordered/partial/MAC variants),
4 `assumed` cases, 1 `bridge` case, and signed overrides
(`signed-genmul_4x4_signed:po4|po7`, `signed-…16bit-BP-AR-BL:po16`; `po31` stays
the expected-fail budget case). The unsigned-only signed-corpus default is left
intact.

`tests/baseline.json` now records: 6 fast additions, 10 full word cases,
`assumed-simple-8x8-a0`, `signed-genmul_4x4:po7`, `signed-…16bit:po16`,
`bridge-radix8-area-high-b63` (926 s), and the expected-fail
`signed-…16bit:po31` (702 s, genuine `no_exact_carry_in_terminal_window`
terminal — see Task 4).

## Task 3 — differential / fault injection with positive controls

New `tests/test_differential_faults.py` adds the two missing matched pairs (both
Lean‑ and CADiCaL‑gated, cheap 1×1 fixtures, so they stay in the default suite):

| fault injected | must be rejected | positive control |
| --- | --- | --- |
| claimed result bit edited in the generated Lean certificate (`/ 1` → `/ 2`) | audit fails (`rc≠0` / not `independently_audited`) | clean certificate audits |
| one source AIG bit flipped before `--resume-lean` | resume refused (`different proof specification`) | pristine resume succeeds |

The other requested pairs were already present after the merge and are
referenced from the module docstring: wrong `result_bit` blocks the aggregate
(`test_word_end_to_end`, opt-in `AE_WORD_E2E`), mismatched assumption refuted by
the transfer query (`test_conditional_end_to_end`), signed swap correctness and
signed×fixed / signed‑MAC rejection (`test_signed_products`, positive signedness
control `test_signed_negative`).

Full discovery after Task 3: **181 tests OK, skipped=6** (349 s).

## Task 4 — baseline closure classification, budgets and summary

`tests/regression.py` now classifies every recorded case as
`closed`/`terminal`/`budget`/`search` and stores a `meta` budget record
(`bit`, `model`, `cert_mode`, `conflicts`, `solver_seconds`, `recovery_rounds`,
`search_seconds`, `lean_seconds`). Unclosed searches are read from
`<out>/search/status.json` (the top-level `status.json` is only written on
closure). `--summary` prints the classification; `--update-baseline` also writes
`tests/baseline_summary.json`.

Recorded (fast tier + full-tier M3 additions), 46 cases:

| closure | count | examples |
| --- | --- | --- |
| closed | 40 | `signed-genmul_4x4` (`po4/po7`), `signed-…16bit:po16`, 12 `word-*`, 4 `assumed-*`, `bridge-radix8-area-high-b63` |
| terminal | 3 | `signed-…16bit-BP-AR-BL:po31` (`no_exact_carry_in_terminal_window`), `mac-neg` counterexamples |
| budget | 2 | `irr-and-64x64-b127`, `simple-area-p63:po0` |
| search | 1 | `mac-neg-wrong-c-width` (spec-layer rejection) |

Summary narrative: `docs/M3-D-baseline-report.md`. Notable budget-bound result:
RevSCA-16bit **high bits** — the low bit (`po16`) closes and audits (radix4,
Lean 227 s), the MSB (`po31`) exhausts the exact-carry terminal window in budget
(818 s) and is classified `terminal`, exactly the "budget-unclosed" family the
baseline preserves.

Two word cases were moved from the fast tier to full-only: they need the full
1800 s wall-clock budget and would time out under the fast 180 s default.

