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

Closed later in M1 (see "Performance / coverage results"): the `UB2` high bits
and the two top `64x64 USP` bits now screen after the carry gap/scheduling, the
column-local fit and math-sign tie-break, the final-bit deferral, the wide-input
sampling fix, and the restricted OMP MILP rescue for fits without a sample-exact
candidate.

## Performance / coverage results

All runs used at most 4 CPU cores (`--cpus 4`, or 4 cases each pinned to one core).

### Arithmicon (real MultGen/ABC netlists), 44 cases

| outcome | count |
| --- | ---: |
| screened (l2) | **44 / 44** |

All 44 arithmicon rows now screen: every bit of 16x16 `UB2_DT_RP`, `UB2_c42_HC`,
`UB4_DT_KS`, `UB8_WT_RP`, `USP_DT_BK`, `USP_c42_RP`, plus 32x32 `UB2`/`UB8`/`USP`
and 64x64 `USP`. The historical batch that reported "31 audited / 12
search-unclosed / 1 unstable Lean error" ran **before** the radix-2 model and the
search fixes below; that `32x32 USP_c42_RP` po64 `rc=1` never reproduced in
isolation and is superseded.

Levers that closed the last holdouts (the `UB2` high bits, `32x32 UB2_DT_RP`
po64, and `64x64 USP` po64/po128):

- Booth radix-2 (UB2) partial-product model;
- split long carry edges at gap midpoints and prefer short edges;
- column-local affine fit + screened math-sign tie-break;
- defer the final-bit carry and screen with a nearby terminal first;
- fix wide-input sampling (the 2+2n special vectors exceed the 512-word batch at
  256 inputs and left zero random samples; `make_points` now returns exactly the
  requested count, filling wide batches with random words);
- a restricted OMP MILP rescue for any fit that produced no sample-exact
  candidate (removes roster flakiness), with a fixed dual-simplex iteration cap
  on the local LP instead of a wall-clock limit, so candidate selection no longer
  depends on machine speed or load.

l3 (LRAT + independent Lean) audits were run on representative bits: the
previously-hanging 16x16 `USP` cases audit in 17–192 s each; larger widths audit
(`32x32 USP` po0/31/32/63, `32x32 UB8` po0/63/64, `64x64 USP` po0); and the high-bit
representatives added here (`16x16 UB2_DT_RP` po15/po31, `16x16 USP_c42_RP` po32)
also audit.

### Small / accumulator corpus (63 cases)

- All small-MAC and accumulator bits screen (`external_terminal=screened`, l2); the full
  107-row MAC corpus sweep passes with zero failures.
- l3 (LRAT + Lean) is opted in for 13 representative rows
  (`tests/regression_cases.json`), spanning the small MAC, accumulator next-state, swapped
  radix4, and radix2/USP arithmicon high bits. A complete l3 sweep of every row was not run.

### Core usage note

`run_with_lean`'s Python is a single-threaded coordinator; the CPU work is in its
`lean`/`cadical` children (each module is `lean -j1`). With `--cpus 4` and serial cases the
dependency graph often leaves ~1 core busy; running 4 cases concurrently (one CPU each)
keeps ~4 cores busy. `ps %CPU` is a lifetime average and understates just-started processes.

## M1 acceptance

All roadmap stage-1 acceptance criteria are met:

| criterion | status |
| --- | --- |
| `C=0` legacy samples unchanged | ✅ (legacy path; unsigned corpora stay expected pass) |
| narrow / equal / wide C | ✅ (`mac-u-*`, C widths 2..16 across `max(a+b,c)+1`) |
| highest carry bit | ✅ (`mac-u-2x3-c4:po5`; arithmicon top bits) |
| ≥1 small MAC through LRAT + independent Lean audit | ✅ (`mac-u-2x3-c4:po0`, `mac-u-4x4-c8:po8`, `mac-u-8x8-c16:po16`, `acc-next` po0/po8) |
| `acc_current=C` next-state sample, theorem `AffinityEngine.End2End.nextState` | ✅ (`acc-next-u-4x4-a8`) |
| wrong C / wrong output mapping produce a counterexample | ✅ (see resolved item 2) |

The four items previously listed as unfinished are resolved:

1. `run_example.py` now forwards `--c-width` and lists the `mac` corpus.
2. Counterexample acceptance: catalog rows `mac-neg-wrong-output-mapping` and
   `mac-neg-wrong-c-claim` (same primary-input count, operands split so C is
   misplaced; the terminal reports `counterexample_to_local_abstraction`), both
   `expected: fail`, plus `tests/test_mac_negative.py`. A wrong C *width*
   (`mac-neg-wrong-c-width`) is a weaker check: it fails the spec layer's
   input-count validation before any counterexample is reached.
3. `booth_splice`'s top-level diagnostic now adds the C input word with a ripple
   carry up to the retained column, so it compares against `A*B+C`;
   `top_status`/`top_reference` reflect it. Diagnostic-only (`--top-budget 0`).
4. Small-MAC model coverage: `mac-fixed-radix4/radix8-4x4-c8-b0/b8` force the
   radix4/radix8 reference (high bits audited with l3), and the swapped 4x3
   radix4 case is now explicitly `model=radix4`.

### Post-review hardening

A kimi-k3.1 review of the `5fd618..M1` patch series then tightened three things:

- `run_search.final_edges` and `carry_refine` had loaded rules with an
  `affine*.jsonl` glob which, after the augmented/repair banks landed, also
  picked up component files already folded into `affine.jsonl` and
  `affine-four.jsonl`. Their concatenation order then differed from the two banks
  the Lean emitter replays, so a tail/refine receipt carrying rewrites could
  resolve to different positional rule IDs. All stages now share one helper
  (`run_raw_frontier.affine_rule_files`, guarded by `tests/test_rule_banks.py`).
- the carry fits use deterministic work limits: a fixed dual-simplex iteration
  cap on the local LP and an OMP rescue that fires on any fit without a
  sample-exact candidate instead of only on a wall-clock timeout.
- `make_points` returns exactly the requested sample count (wide inputs are
  random-filled).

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
