# M1 progress: unsigned MAC certificate + next-state sample

Status of the M1 milestone (unsigned `R = A*B + C`, single result bit, full LRAT +
independent Lean audit, plus a combinational `acc_current = C` next-state sample).

## Implemented

- **Search path** for `R = A*B + C`: `--c-width` threaded through
  `run_with_lean.py`, `run_search.py`, `run_raw_frontier.py`, sampling
  (`booth_candidates.py`/`booth_splice.py`), and the spec layer
  (`input_spec.mac_unsigned`, result width `max(a+b, c) + 1`).
- **C enters after compression, before modular normalization** (`run_raw_frontier.make_frontier`);
  reference Booth rows are still built from A/B only; raw-AIG simulation drives every
  input, including C.
- **Lean certificate** with `result = product + C`: `emit_frontier_bound` mirrors C as
  extra start/finish terms, `emit_math_join` adds the C input word (`cLinear`) and
  retargets `spliceMod`/`normalized` at `result`, and `prepare_lean` names the top
  theorem `AffinityEngine.End2End.nextState` (one-step combinational relation).
- **Accumulator next-state sample** `examples/mac/acc-next-u-4x4-a8.aig`
  (`next_acc = A*B + acc_current`, `acc_current = C`).
- **CPU budget** (`--cpus N`, env `AFFINITY_ENGINE_CPUS`): pins the run's whole process
  tree to N CPUs and compiles at most N Lean modules at a time
  (`lean_build_graph.py`), so a build cannot oversubscribe the machine.
- Corpora merged into `examples/mac/` (63 small/accumulator cases + 44 imported
  arithmicon cases = 107 catalog rows).

## Lean certificate hang fix

Before the fix, MAC Lean builds for realistic widths hung in a single elaboration:

- Symptom: one `lean` compiling `InputSpec.lean` ran > 5.5 min at ~100% CPU with **flat
  RSS** (~2.2 GB); small widths (C = 16) finished in ~90 s.
- Root cause (audited with Codex): `arithC`'s final `norm_num` in `search/emit_math_join.py`.
  It tried to prove the cast-of-addition identity after `simp only [result, addend]`
  expanded the `result`/`addend` abbreviations. `norm_num` has no termination guarantee and
  was normalizing the large reducible terms; the operands also expand to `inputNat` sums.
- Fix (generator only, emitted only when `c_width != 0`):

  ```lean
  rw [full, evalAppend, arith i, cEval i]
  exact (Int.natCast_add (product i) (addend i)).symm
  ```

  Explicit arguments are essential: with `_ _` holes Lean infers/normalizes the operands
  and stalls again. Passing the arguments turns the goal into a shallow defeq check.

Result: files that previously never finished now compile in seconds, including
`spliceMod`'s `native_decide`, with no `sorryAx` in the axiom report.

## Booth radix-2 (UB2) model

The `mac_unsigned_*UB2_*` cases never closed in search: the auto model check
picked `simple` with `model_coverage` 0.022, `compressor_steps` 0, and the carry
search certified only cuts 0–4. The arithmicon vocabulary
(`vocab/architectures.json`) maps the generator code `UB2` to canonical `B02`,
"Modified Booth radix 2", but the codebase only had `radix4`/`radix8` (stride 2
and 3) plus `simple`. A simulation probe over the raw AIG confirmed the
structure: for digit `d_j = a_{j-1} - a_j` (stride 1), `sign = a_j & ~a_{j-1}`
matches 0.94 of slots and `invmath = (|d_j| & b_k) ^ sign` matches 0.90, while
`UB4`/`UB8`/`USP` score ~0 on those.

Added a `radix2` model (stride 1, `row_count = na+1` rows, `row_width = nb+1`);
the generic geometry formulas already yield those counts. The unsigned top row
`d_na = a_{na-1}` is produced by the existing stride-1 pin layout. Lean reuses
the radix-4 row machinery: feeding control pins `[a_{j-1}, a_j, 0, a_j]` makes
`code4` equal `digit2`, so `mux4`/`pickWord4`/`negative4` and the sign proofs are
shared; only the radix-2 telescope (`overlap2`/`block2`/`digit2`/
`productColumns2`) is new in `PartialProductModels.lean`.

Files touched: `search/partial_product_model.py`, `search/booth_candidates.py`
(`control_pins`, `mkref`), `search/booth_splice.py` (`make_rows`),
`search/emit_booth_math.py`, `search/emit_math_join.py`,
`search/PartialProductModels.lean`.

Verified with the new model:

- `16x16 UB2_DT_RP` po15: search now screened and **audited end to end**
  (`lean_end_to_end=audited`, 119 modules, no `blocked`, `AffinityEngine.End2End.nextState`).
- `16x16 UB2_DT_RP` po16 and `16x16 UB2_c42_HC` po15: search screened.
- No regression: `UB4_DT_KS`→`radix4` (0.958), `UB8_WT_RP`→`radix8` (0.980),
  `USP_c42_RP`→`simple` (1.0); all unit tests pass, including the model matrix
  test that now exercises `radix2`.

Still open (capacity-bound under the default budget): `UB2` po31/po32 (the long
carry edge `cut27→14` and the terminal saturate `CONFLICT_HANG_SECONDS`=600 s per
query, and `c42_HC` po31 reports `no_exact_carry_in_terminal_window`), `32x32
UB2` po32/64, and the two top `64x64 USP` bits.

## Performance / coverage results

All runs used at most 4 CPU cores (`--cpus 4`, or 4 cases each pinned to one core).

### Arithmicon (real MultGen/ABC netlists), 44 cases

| outcome | count |
| --- | ---: |
| audited | **31** |
| search-unclosed | 12 |
| Lean error (`rc=1`, search screened; **not reproduced**) | 1 |

Non-audited cases (batch run **before** the radix-2 model; with it `UB2_DT_RP`
po15/po16 and `UB2_c42_HC` po15 now close — po15 audits — so the counts above are
conservative):

- search-unclosed (all fail in **search**, before Lean):
  - `16x16 UB2_DT_RP` po15 ✱, po16 ✱, po31, po32
  - `16x16 UB2_c42_HC` po15 ✱, po16, po31, po32
  - `32x32 UB2_DT_RP` po32, po64
  - `64x64 USP_c42_RP` po64, po128

  (✱ closes with the radix-2 model.)
- Lean error (not reproduced): `32x32 USP_c42_RP` po64. The batch run recorded
  `rc=1` after the search had already screened (787 s). Re-run in isolation on
  this commit the case **audits**: `--jobs 4 --cpus 4` finishes in 504 s and
  `--jobs 1 --lean-seconds 900` pinned to one CPU in 730 s, both ending
  `lean_end_to_end=audited` with no `sorryAx`. The failure was only ever seen in
  the 4-way concurrent stress run (`run_rest_par.py`), so it is treated as an
  environmental/resource result, not a Lean proof error. Flagged as unstable
  until it can be reproduced.

The 8 previously-hanging `16x16 USP` cases now audit (17–192 s each). Larger widths
also audit: `32x32 USP` po0/31/32/63, `32x32 UB8` po0/63/64, `64x64 USP` po0.

Interpretation: the `UB2` search failures were a **missing partial-product
model** (Booth radix-2), now added (see the section above); the remaining
non-audited results are **search** capacity failures (the high `UB2` bits and the
two hardest `64x64` bits), not Lean. The one earlier `rc=1` ("Lean error") did
not reproduce in isolation and is recorded above as unstable/environmental.
"Code supports MAC" and "netlist closes within budget" remain separate (as the
roadmap notes).

### Small / accumulator corpus (63 cases)

- All 60 small-MAC bits and the accumulator bits screen (`external_terminal=screened`, l2).
- Lean (l3) audit confirmed on the fast-suite subset and on all 16×16/32×32 cases tested;
  a complete l3 sweep of all 63 rows was not run end to end (a partial run reached 43/43
  before being stopped).

### Core usage note

`run_with_lean`'s Python is a single-threaded coordinator; the CPU work is in its
`lean`/`cadical` children (each module is `lean -j1`). With `--cpus 4` and serial cases the
dependency graph often leaves ~1 core busy; running 4 cases concurrently (one CPU each)
keeps ~4 cores busy. `ps %CPU` is a lifetime average and understates just-started processes.

## Unfinished M1 items

1. `run_example.py` does not forward `--c-width`, so the example runner cannot drive a MAC.
2. No counterexample acceptance test for MAC: the spec requires that a wrong C or a wrong
   output mapping produce a counterexample, but there is no explicit MAC negative case
   (`expected: fail`) exercising it.
3. `booth_splice` top-level diagnostic still compares the output against the **product**
   reference (`A*B`), not `A*B + C`. It is diagnostic-only (`--top-budget 0`, off the proof
   path), but the design doc says it should be `A*B + C` if solved.
4. Small-model coverage: tiny exhaustive cases run under `model=auto` (settles on `simple`);
   `radix4`/`radix8`/swapped are not explicitly forced on a small MAC.

## Out of scope for M1

Signed operands; constant-bit scenarios (M2); multi-output / full-word aggregation and the
word-level wrap theorem (stage 3 line C); native temporal accumulation and fixed-N
expansion.

## Reproduce

```sh
# one MAC bit, full certificate, <=4 cores
python3 search/run_with_lean.py examples/mac/mac-u-2x3-c4.aig \
  --a-width 2 --b-width 3 --c-width 4 --product-bit 0 --output-index 0 --cpus 4 --out /tmp/mac

# regression (legacy + MAC); --cpus bounds the CPU budget
python3 tests/regression.py --fast --layers l1,l2,l3 --cpus 4

# MAC corpus rows
python3 tests/regression.py --full --expected all --layers l1 --list | grep -E 'mac|acc-next'
```
