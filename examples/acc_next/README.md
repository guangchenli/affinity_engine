# Combinational accumulator next-state slices (M1)

Each netlist is a purely combinational slice of an accumulator's next-state
logic:

```text
next_acc = A * B + acc_current   (mod 2**W)
```

The current accumulator value `acc_current` is the standalone addend `C` of the
MAC layout (`PI 0..na-1 = A`, `PI na..na+nb-1 = B`, `PI na+nb.. = acc_current`),
so a MAC proof is exactly the one-step combinational relation. The generated
end-to-end theorem is named `AffinityEngine.End2End.nextState` and carries a
docstring stating it is a one-step combinational relation.

This does **not** prove registers, initial state, reset/enable, multi-cycle
behaviour or the word-level N-cycle sum; native temporal accumulation is out of
scope (see `docs/new_feature_accumulation.md`).

`acc-next-u-4x4-a8.aig` is the `4x4` multiplier with an `8`-bit current
accumulator (`A=4`, `B=4`, `acc_current=8`, `next_acc=9` bits).
