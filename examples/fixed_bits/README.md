# Fixed / tied operand bits (scenario A)

Scenario-A examples: an unsigned `A*B` netlist where some logical operand bits are
**already tied off in the circuit**, so the tied primary inputs no longer exist and
the remaining free inputs are renumbered LSB-first over `A|B` (compact PI layout).

- `and-4x3-a0fixed.aig` + `spec-a0fixed.json` — A[0]=0, B free (PO5 = product[5]).
- `and-4x3-a3set.aig` + `spec-a3set.json` — A[3]=1 (top operand bit).
- `and-4x3-b0-a3.aig` + `spec-b0-a3.json` — B[0]=0, A[3]=1 (PO6 = product[6]).
- `and-4x3-a-const.aig` + `spec-a-const.json` — the whole A operand is constant
  (`A = 0b1010`), so the product is a constant multiple of B.
- `and-4x3-a-zero.aig` / `and-4x3-const-one.aig` — constant retained output: the
  whole A operand tied to 0 (product identically 0) and `a:0=1, b:0=1` (product
  bit 0 identically 1). Both emit a constant AIG output literal and certify end to
  end (`fixed-constpo-*`, l2 + l3).
- `and-8x8-a0fixed-8x8.aig` / `and-8x8-a7set-8x8.aig` — 8×8, top product bit 15,
  with A[0]=0 / A[7]=1 (fixed MSB).
- `and-16x16-a0fixed-16x16.aig` — 16×16, top bit 31, A[0]=0 (passes LRAT + Lean).
- `and-32x32-a0fixed-32x32.aig` — 32×32, top bit 63, A[0]=0 (passes LRAT + Lean).
- `and-16x16-b0-a15-16x16.aig` / `and-32x32-a31set-32x32.aig` — 16×16 / 32×32 top
  bit with two fixed bits incl. the top operand bit. These used to stall
  (`no_exact_carry_in_terminal_window`) until the structural zero-carry bound
  below; they now close and certify.
- `and-8x8-radix4-*` / `and-8x8-radix8-*` / `and-16x16-radix8-*` — Booth-model
  netlists with a fixed A bit (incl. a fixed MSB). Search-level (`--no-cert`);
  the certified (LRAT + Lean) path for fixed bits is `simple`-only.
- `and-8x8-mac-radix8-*` / `and-16x16-mac-simple-*` — MAC `A*B + C` with a fixed
  A bit. Search-level (`--no-cert`).
- **Multiple fixed input bits at once** (across operands, and C for MAC):
  `and-8x8-multi-low-8x8` (a:0=0, b:0=0), `and-8x8-multi-ab-8x8`
  (a:0=0, a:7=1, b:3=0, b:4=1), `and-16x16-multi-ab-16x16`, `and-32x32-multi-ab-32x32`
  (LSB+MSB of both operands) and `and-8x8-mac-multi-c8` (a:0=0, b:0=0, c:0=1). The
  8×8 cases certify; the 16×16/32×32 four-bit cases certify too.

Sizes range from 4×3 (result width 7, 3–6 free inputs) up to 32×32 (result width
64, 60–63 free inputs), across `simple`, `radix4`, `radix8` and MAC structures.

## Synthesized fixtures (`optimized/`)

The files above are built directly by the project's reference constructor, so the
partial-product structure survives. `optimized/` rewrites four of them with a real
ABC flow (`strash; balance; rewrite; refactor; balance`) that reassociates the
partial products while preserving the primary inputs and outputs:

- `and-16x16-multi-ab-16x16-opt.aig`, `and-16x16-a0fixed-16x16-opt.aig`,
- `and-32x32-multi-ab-32x32-opt.aig`, `and-32x32-a0fixed-32x32-opt.aig`

plus the matching `spec-*-opt.json`. These stress the synthesis-robust search:
ABC's rewrite defeats the structural compressor cut, so all of them rely on the
bounded functional compressor recovery (`search/recover_compressors.py`) and the
leaf-verified `AffineFrontier` certificate. All four close and pass LRAT +
independent Lean audit.

Regenerate the files (needs `PYTHONPATH=search` and an ABC binary):

```bash
PYTHONPATH=search python3 scripts/make_fixed_examples.py examples/fixed_bits
PYTHONPATH=search python3 scripts/make_optimized_examples.py \
    examples/fixed_bits examples/fixed_bits/optimized --abc "$ABC" \
    --tag multi-ab-16x16 a0fixed-16x16 multi-ab-32x32 a0fixed-32x32
```

Run one certified (search + LRAT + independent Lean audit):

```bash
python3 search/run_with_lean.py examples/fixed_bits/and-4x3-a0fixed.aig \
    --input-spec examples/fixed_bits/spec-a0fixed.json \
    --model simple --out /tmp/fixed-a0
```

`--model simple` is required: fixed bits are currently emitted end-to-end only for
the plain AND-array (`simple`) reference. The search itself (`--no-cert`) supports
every model; see `docs/M2-progress.md` for the exact scope.
