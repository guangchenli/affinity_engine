# MAC corpus: `R = A*B + C`

Combined unsigned multiply-add cases. All netlists use the contiguous
LSB-first layout `PI 0..na-1 = A`, `PI na..na+nb-1 = B`,
`PI na+nb..na+nb+nc-1 = C`, with `PO` indexed by result bit.

Sources in this directory:

- **Small generated cases** (`mac-u-*`): `A*B+C` for tiny widths covering C
  narrower/equal/wider than the product and the overflow bit. Regenerate with
  `python3 scripts/make_mac_examples.py` (requires Yosys); the generator merges
  its rows into `outputs.csv`.
- **Imported arithmicon cases** (`mac_unsigned_*`): real MultGen/ABC netlists
  from the `MAC-AIG-16-32-64-ABC` corpus at 16/32/64-bit widths. Provenance,
  gate counts and SHA-256 are in `manifest_subset.csv`. These heavy netlists are
  cataloged `expected: fail` (not guaranteed to close within the default
  budget).
- **Accumulator next-state slices** (`acc-next-*`): combinational
  `next_acc = A*B + acc_current` with `acc_current = C`. The generated
  end-to-end theorem is named `AffinityEngine.End2End.nextState` and marked as a
  one-step combinational relation. This does not prove registers, initial
  state, reset/enable or multi-cycle behaviour (see
  `docs/new_feature_accumulation.md`).
