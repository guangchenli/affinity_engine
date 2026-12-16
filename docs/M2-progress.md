# M2 progress: constant input bits (scenario A)

Status of the M2 milestone (`docs/new_feature_constant_input_bits.md`, roadmap
stage 2). M2 adds operand bits that are **fixed to 0/1 and already effective in the
circuit** (tie-off / cofactor), producing an **unconditional** theorem over the
remaining free inputs. Scenario B (a free PI assumed fixed, conditional theorem)
stays out of scope.

## Delivered

- **Spec layer** (`search/input_spec.py`): `operand_literals`,
  `operand_is_contiguous`, `lean_operand_word`, `parse_fixed_assignment`,
  `apply_fixed_bits`, `fixed_unsigned` (`keep` / `compact` layouts),
  `load_input_spec` (strict loader: rejects unknown fields and duplicate JSON keys),
  and `sample_batch` (assignments, operand values and packed physical-PI vectors
  from one shared source, covering unreferenced inputs).
- **Reference construction** (`booth_candidates`, `booth_splice`,
  `run_raw_frontier`, `column_peel`, `row_pairs`, `peel_miter`, `emit_*`,
  `prepare_lean`) now takes `InputSpec`/`Operand` and reads every bit through
  `pu_literal`, so constants and sparse layouts work and contiguous specs are
  byte-identical to before.
- **CLI**: `run_with_lean.py` / `run_example.py` accept repeatable
  `--fixed OP:BIT=VAL` (with `--layout keep|compact`) and `--input-spec FILE`
  (canonical `InputSpec` JSON). `run_with_lean` writes one `input-spec.json` and
  threads it through `run_search → run_raw_frontier → booth_candidates/booth_splice`.
- **Identity / resume**: `spec_sha256` (already covering fixed bits) is written to
  `frontier/summary.json`, `search/status.json`, candidate/splice/repair summaries
  and the build manifest. `--resume-lean` reconstructs the saved spec and rejects a
  mismatched `--input-spec`/`--fixed`/width/bit (`different proof specification`).
- **Lean certificate**: for the `simple` model the emitters are fixed-aware — a
  generated `wordOf`/`wordOf_wh`/`wordFun_wordOf` lets `product`, `xSpec`, `ySpec`
  and `aInput` read constant and sparse operand bits without reading the
  unconstrained `i 0`/`i 1`. Verified end to end (LRAT + independent audit) on
  `examples/fixed_bits/`.

## Scope boundary

- Fixed-bit **search** works for every model (`--no-cert`), exercised by the Python
  exhaustive test over all four models × swap × math-sign.
- Fixed-bit **certified Lean** is currently emitted only for the `simple` model
  without an addend; `prepare_lean` rejects other fixed cases with an explicit
  error instead of emitting an unsound certificate. Extending the fixed-aware
  emission to Booth models and to `A*B+C` is follow-up work.
- Scenario B (conditional theorem / cofactor transfer) is deferred to stage 3 line B.

## Tests

- `tests/test_constant_spec.py` — spec adapters, layouts, `sample_batch`, strict
  loader, zero-PI handling.
- `tests/test_partial_products.py::test_tied_positions_for_each_model_swap_and_math_sign`
  — fixed LSB/middle/MSB, values 0/1, over `MODELS × swap × math-sign`.
- `tests/test_constant_cli.py` — `--input-spec` closing run, wrong spec unprovable,
  resume rejection, contradictory/conflicting flags rejected.
- `tests/regression_cases.json` — 4×3 `fixed-simple-4x3-a0-b5` / `fixed-const-a-4x3-b5`
  (fast, l2 + l3); 8×8 / 16×16 / 32×32 `fixed-simple-*` and Booth/MAC `fixed-radix*` /
  `fixed-mac-*` cases (full; l3 opt-in for the simple ones); the multi-fixed-bit
  `fixed-multi-*` cases; and the once-hard `fixed-hard-multi-ab-*` /
  `fixed-hard-*` cases, now `full` + l3 (pass).
  Corpus in `examples/fixed_bits/` spans 4×3 to 32×32 over `simple`, `radix4`, `radix8`
  and MAC structures, including several-fixed-bit cases (across operands and C).
- `tests/test_recover_compressors.py` — peel-effectiveness threshold and the
  recovered half/full-adder rows (orientation and leaves).
- `examples/fixed_bits/optimized/` — ABC-synthesized 16×16/32×32 fixtures
  (`fixed-opt-*`, `full`, l3), all closing and auditing end to end.
- **Constant retained output** — `and-4x3-a-zero.aig` (whole A tied to 0, product 0)
  and `and-4x3-const-one.aig` (`a:0=1, b:0=1`, product bit 0 = 1) emit a constant
  AIG output literal and certify end to end (`fixed-constpo-*`, l2 + l3).

## Search fix: structural zero-carry bound

Fixed MSBs on both operands used to stall with `no_exact_carry_in_terminal_window`
even though the residual carry above the tied columns is identically zero. Root
cause: `fit_sparse_carry_ranked.py` emitted a *sample-exact* direct alias whenever
the sampled carry took values in `{0,1}`. For a constant-zero target a rare internal
gate matches those samples but is not the constant carry; `run_carry_discovery.py`
then treated the cut as discovered and skipped the retries that would have found the
real candidate, while the alias itself was refuted by the external screen.

Three changes:

- **Prefix bound (sound, structural)** — `search/carry_bound.py`: the carry out of a
  prefix is provably zero when its total lower-column weight is below `2**k`. The
  fitter emits this candidate before any sample-only fit, so a constant carry is never
  displaced by a sample alias. Unit-tested in `tests/test_prefix_bound.py`.
- **Constant-candidate retention** — a sampled-constant target also emits the constant
  carry as an explicit alternative, leaving the external screen to decide.
- **Unverified aliases do not settle a cut** — aliases are tagged `evidence="alias"`
  and are excluded from the "known" set, so their cuts stay eligible for retries that
  can recover a provable or affine candidate (candidates are now kept per cut, and a
  refuted alias can be replaced instead of ending discovery).

All four previously-hard cases now close and certify (search + LRAT + Lean audit):
`fixed-hard-multi-ab-16x16-b31` (~2 s), `fixed-hard-multi-ab-32x32-b63` (~8 s),
`fixed-hard-16x16-b0-a15-b31`, `fixed-hard-32x32-a31-b63`. Soundness is unchanged:
every candidate is still discharged by the independent external screen.

## Synthesis robustness: bounded compressor recovery + leaf-verified certificate

The raw `examples/fixed_bits/` cases keep the partial-product structure, so the
structural compressor peel fires and the buses reduce. A real ABC rewrite
(`strash; balance; rewrite; refactor; rewrite -z; balance`) reassociates the
partial products (`p12·p21 = p11·p22`), the extractor's structural cuts vanish, the
peel drops to zero applications, and the prefix bound alone is too weak.

Three changes restore the search and the certificate:

- **Bounded functional compressor recovery** (`search/recover_compressors.py`) —
  when the simple-model peel fires on fewer than a quarter of the named slots,
  enumerate same-column partial products, locate candidate sum/carry literals by
  simulation signature, expand their cones to the operand primary inputs and verify
  the full-adder relation with the shared truth-table checker (`peel_miter`).
  Simulation only proposes; the truth table proves. The recovered rows (extractor
  format) are appended to a fresh bank and the peel is re-run.
- **Leaf-verified certificate** (`lean-foundation/AffineFrontier.lean`) — a
  `Rel` separates the consumed arithmetic operands from the verification leaves: for
  a recovered step the sum/carry are checked by exhaustive truth table over the
  operand primary inputs instead of assuming a three-way structural cut.
  `emit_frontier_bound.py` emits structural rows when the cut exists and leaf-verified
  rows otherwise; both share the same weighted-frontier replay (`replaySound`).
- **Peel-effectiveness diagnostic** — `run_raw_frontier` records
  `peel_applications` / `peel_slots` / `peel_recovered_identities` in the frontier
  summary and `run_search` reports them in `status.json` before the expensive carry
  discovery.

The synthesized fixtures in `examples/fixed_bits/optimized/` (16×16 and 32×32,
a0-fixed and multi-ab) all close and pass LRAT + independent Lean audit. The
historical aggressive flow also works now; `search/build_simple_examples.py` gains a
`synthesis` flow (`strash; balance; rewrite; refactor; balance`) that omits
`rewrite -z` as the cheapest synthesis-friendly option.

## Reproduce

```sh
# search-level fixed run (no certificate)
python3 search/run_with_lean.py examples/fixed_bits/and-4x3-a0fixed.aig \
    --input-spec examples/fixed_bits/spec-a0fixed.json --model simple --no-cert \
    --out /tmp/fixed-a0

# certified fixed run (LRAT + independent Lean audit)
python3 search/run_with_lean.py examples/fixed_bits/and-4x3-a0fixed.aig \
    --input-spec examples/fixed_bits/spec-a0fixed.json --model simple \
    --out /tmp/fixed-a0-cert

# regression
python3 tests/regression.py --fast --layers l1,l2 --cpus 4
python3 tests/regression.py --fast --layers l3 --cpus 4   # needs the Lean toolchain
```
