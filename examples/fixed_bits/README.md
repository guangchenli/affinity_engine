# Fixed / tied operand bits (scenario A)

Scenario-A examples: an unsigned `A*B` netlist where some logical operand bits are
**already tied off in the circuit**, so the tied primary inputs no longer exist and
the remaining free inputs are renumbered LSB-first over `A|B` (compact PI layout).

- `and-4x3-a0fixed.aig` + `spec-a0fixed.json` — A[0]=0, B free (PO5 = product[5]).
- `and-4x3-a3set.aig` + `spec-a3set.json` — A[3]=1 (top operand bit).
- `and-4x3-b0-a3.aig` + `spec-b0-a3.json` — B[0]=0, A[3]=1 (PO6 = product[6]).
- `and-4x3-a-const.aig` + `spec-a-const.json` — the whole A operand is constant
  (`A = 0b1010`), so the product is a constant multiple of B.

Regenerate the files (needs `PYTHONPATH=search`):

```bash
PYTHONPATH=search python3 scripts/make_fixed_examples.py examples/fixed_bits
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
