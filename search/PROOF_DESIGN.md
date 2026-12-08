# From a cropped multiplier AIG to an arithmetic proof

## Inputs and acceptance

The run gets a combinational AIG, the sizes and bit order of the two
operands, and the mapping from one retained primary output to a product
bit. The example has unsigned 32-bit operands and keeps product bit 63 as output 0.
It does not need the multiplier before ABC optimization or the discarded
output bits. Width and output mapping are the specification, not proof
hints. The experiment is evidence about that example, not a convergence
guarantee for every Booth multiplier.

We distinguish four results:

1. Candidate found by simulation or MILP. This is not evidence.
2. Local goals checked externally, including a verified RUP trace for every
   SAT-based exclusion and a checked integer identity for every rewrite.
3. Local roots, input frontier and terminal interface checked by Lean.
4. A fresh Lean import of the composed, unconditional raw-output theorem.
   Only this is the end-to-end Lean result.

## Recovering a weighted frontier

Booth radix 8 uses four overlapping bits and multiples in the range
−4…4. Radix 4 uses three overlapping bits and multiples in the range
−2…2. The plain partial product model uses an AND for each pair of
operand bits. Discovery ranks the models by the fraction of expected
slots found in the AIG simulation. For the selected Booth model,
discovery tests both operand orders and compares inversion by the
highest control bit with inversion only for negative digits. The two
representations differ for the zero digit encoded by all ones.
The search ranks the representations by the
number of slots confirmed by the local certificate checker.
The generator constructs the reference rows from the specification.
A bit-parallel simulation of the raw AIG and the new reference locates
possible aliases. SAT rejects spurious aliases, and a checked LRAT proof
decides each accepted group. Missing gates can be represented as a proven
two-wire expression or kept as explicit synthesized virtual bits.

The C++ matcher proposes short local compressor identities. A local
truth-table check confirms their arithmetic weights. A move consumes term
occurrences at a given column and adds its sum and carry occurrences.
For product bit `k`, combine coefficients modulo 2^(k+1) after the moves. A negative
coefficient can be represented by a complemented AIG edge and a constant
offset; expand coefficients only into a bounded signed-power basis.
None of those steps assume a physically intact Booth row or a recoverable
final-adder boundary.

## Carry-state search

Let \(q_b\) be the integer carry into column \(b\) obtained from the
weighted frontier below that column. A state proposes either an exact
affine function \(L_b\) of original gates or a two-value interval
\([L_b,L_b+1]\). Sparse simulation and MILP propose states. They do not
certify them. Each state is immutable; its accepted proof edges reference
prior states instead of replacing their hypotheses.

Between \(a\) and \(b\), set \(D=2^{b-a}\), and let \(W\) be the sum of
frontier weights in that window after shifting the lowest column to
weight 1. The exact relation is \(q_b=\lfloor(q_a+W)/D\rfloor\).
To prove it, subtract \(D L_b\) and compute
\(T=L_a+W-DL_b\). Cancel signed terms and run a bounded beam search over
locally valid affine rewrites, separately ranking the lower- and upper-
bound obligations. Establish the resulting bounds by a checked numeric
interval or checked LRAT over a small packed comparator.

For an interval state, \(q_a=L_a+\delta_a\), with
\(\delta_a\in\{0,1\}\). If the rough bounds give \(-1\le T<D\), there are
only two problematic endpoint combinations: \(T=-1,\delta_a=0\), and
\(T=D-1,\delta_a=1\). Learn a small AIG guard from endpoint samples, prove
the implication from the exact endpoint to the guard, and recursively
constrain \(\delta_a\) through a previously certified carry window. This
avoids turning the whole product comparison back into one Boolean SAT
query. A counterexample to the loose interval may be spurious; it
triggers a refinement, not a report that the multiplier is wrong.

If the first terminal check cannot close, recovery searches additional
columns within one edge window of the furthest screened carry. Each
successful refinement adds a new exact state and makes all later
candidates within reach available for screening. Recovery keeps its new
receipts alongside the original ones and skips previously checked pairs.

The terminal check can start from any exact carry with a small enough
window to the selected bit. The lowest columns can start from the known
zero carry. In the reference example, the exact carry into column 62 gives a
two-bit window. The terminal check builds that modular window and checks
its selected bit against the raw retained output.

## Compiling the evidence

Check the solver's actual CNF against its actual AIG cone before using
the LRAT. Verify all prefix relationships against the same raw graph.
The typed layer uses local structural Boolean reflection, a weighted
compressor trace, and bounded finite comparison checks. Lean does not
choose cuts or invoke the SAT solver as part of this workflow. The input
side checks that the Booth rows' signed weights equal the unsigned product
modulo 2^(k+1). The carry side follows the terminal candidate's checked
predecessors, including any interval refinements on that path, and proves
the selected output bit of the same frontier.

The single-command experiment ran in approximately 560 s excluding Lean.
Its observed route did not match the earlier development route; it
skipped the exact cut at 32 and connected 56 directly to 62. The 33 local
LRAT proofs from that actual run passed an independent Lean check.
Keep the audit log for the final theorem separate from the local LRAT
audit and the search status.
