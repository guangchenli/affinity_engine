"""Emit an affine replay for additions whose input wires may be correlated."""
from carry_edges import linear
from emit_booth_math import array, ast


def pack_replay(n, gates, steps, start, finish, graph, lemma):
    rows = []
    for column, a, b, c, total, carry in steps:
        pins = sorted({lit & ~1 for lit in (a, b, c) if lit > 1})
        equation = linear([(a, 1), (b, 1), (c, 1), (total, -1), (carry, -2)])
        terms = []
        for lit, coef in sorted(equation.items()):
            if lit == -1:
                terms.append(f'⟨0, {coef}, .ff⟩')
            else:
                terms.append(f'⟨{lit}, {coef}, {ast(n,gates,pins,lit)[0]}⟩')
        rows.append(f'({-(1<<column)}, ⟨{array(pins)}, [{", ".join(terms)}]⟩)')
    row_text = ',\n  '.join(rows)
    return f'''
private def packRelations : List (Int × PowerSCA.P63ColdAffineCertificate.Rel) := [
  {row_text}
]
private theorem {lemma} (i : Nat → Bool) : total {graph} i {start} = total {graph} i {finish} := by
  have H := PowerSCA.P63ColdAffineCertificate.traceSound {graph} i
    (wpLinear {start}) (normal (wpLinear {finish})) packRelations
    (by native_decide) (by native_decide)
  rw [evalNormal,wpSound,wpSound] at H
  exact Int.ofNat_inj.mp H
'''
