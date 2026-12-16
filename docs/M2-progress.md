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
  `fixed-mac-*` cases (full; l3 opt-in for the simple ones); and the hard
  `fixed-hard-16x16-b0-a15-b31` / `fixed-hard-32x32-a31-b63` (`hard`, expected fail).
  Corpus in `examples/fixed_bits/` spans 4×3 to 32×32 over `simple`, `radix4`, `radix8`
  and MAC structures, including several-fixed-bit cases (across operands and C) and
  multiple retained output bits from one netlist.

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
