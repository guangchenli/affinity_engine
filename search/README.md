# AffinityEngine Booth8 search prototype

This prototype starts from a combinational binary AIG, its operand widths
(two consecutive LSB-first unsigned operands), and the selected output
index/product bit. It does not read an input-specific cut hint, literal list,
or saved proof. It is an experimental Python search runner around the C++
local compressor matcher. **An independently checked Lean theorem and a
fresh run that regenerates all evidence are separate acceptance criteria.**

## Stage 1: rediscover the weighted frontier

From a checkout with `aiglean_core` already built:

```sh
g++ -std=c++20 -O2 -I aiglean_cpp/include \
  search/affine_extract.cpp \
  aiglean_cpp/build-cmake/libaiglean_core.a \
  -lgmpxx -lgmp -lcrypto -o /tmp/affinity_engine-affine-search

python3 search/run_raw_frontier.py INPUT.aig \
  --a-width 32 --b-width 32 --product-bit 63 --output-index 0 \
  --solver /path/to/cadical --affine-extractor /tmp/affinity_engine-affine-search \
  --out /tmp/fresh-frontier
```

The 32×32 reference run rediscovered 344 physical row aliases and 38
two-literal/wire repairs. All alias groups produced and passed fresh
textual RUP evidence. Two unmatched slots remain explicit virtual bits;
they are not assumed equal to arbitrary nodes. The program rechecked 136
local compressor identities, reduced the 487 weighted terms to 354 using
signed modular normalization, and cross-checked the fresh reference on
900 independently generated inputs. The full resulting before/after
frontier equals the frontier used by the theorem. Simulations do not
prove the retained circuit correct.

## Stage 2: choose cuts without a manifest

```sh
python3 search/run_carry_discovery.py INPUT.aig /tmp/fresh-frontier \
  --out /tmp/fresh-candidates --jobs 5
/tmp/affinity_engine-affine-search INPUT.aig --four > /tmp/fresh-frontier/affine-four.jsonl
python3 search/carry_edges.py INPUT.aig /tmp/fresh-frontier \
  /tmp/fresh-candidates/candidate-roster.json \
  --solver /path/to/cadical --extra-affine /tmp/fresh-frontier/affine-four.jsonl \
  --out /tmp/fresh-edges
```

The sparsity fit is not trusted. `carry_edges.py` tests candidate pairs
against the arithmetic relation between adjacent quotient boundaries, either
by rechecking the local affine moves and bounding the result, or by
generating an exact AIG mismatch CNF and checking the resulting RUP trace.
Accepted edges start at the known zero carry and record the exact source
state, destination state, and receipts for each bound.

The strict edge conditions deliberately overapproximate one-unit
carry intervals. A local SAT witness may show that the abstraction is too
weak without refuting the original AIG. `carry_refine.py` is an
experimental recursion over the two troublesome endpoints. It can learn a
guard from regenerated samples, prove endpoint ⇒ guard exactly, then
prove the remaining condition against an earlier interval. Treat timeout,
overbroad local counterexamples and absence of a candidate as distinct
from a counterexample to the multiplier.

Once an exact cut at the observed output column is reachable, the terminal
equivalence is checked by `check_terminal.py`: parity of that carry plus
the column terms is compared with the retained original output.

## One command, external evidence

```sh
python3 search/run_search.py INPUT.aig \
  --a-width 32 --b-width 32 --product-bit 63 --output-index 0 \
  --solver /path/to/cadical --affine-extractor /tmp/affinity_engine-affine-search \
  --out /tmp/search-one-command --external-only
```

The original run completed after about 560 s and reported
`external_terminal: screened`, `lean_end_to_end: not_run`. It deliberately
allowed the last actual cut (62) to close the observed bit using a two-column
terminal window. Proving a stronger exact carry at 63 was not necessary.
Without `--external-only`, the driver does not return a success code as long
as the integrated Lean proof is outstanding.

## No-certificate (speed-first) mode

Set `AFFINITY_ENGINE_NO_CERT=1` (the wrappers expose this as `--no-cert`) to skip
certificate production entirely. SAT screens call the solver without `--lrat`
and skip the RUP checker, trusting the solver's UNSAT verdict directly; the
Lean source generation and kernel audit are skipped. Search decisions are
unchanged, but `rup_checked` / `exact_RUP` then mean *solver-trusted,
unchecked*; the top-level `status.json` records `cert_mode: "none"` and
`lean_end_to_end: "skipped_no_cert"`, and no `.lrat` or `.lean` artifacts are
written.

```sh
python3 search/run_with_lean.py INPUT.aig --no-cert \
  --solver /path/to/cadical --affine-extractor /path/to/affine-extract \
  --out /tmp/nocert
```

## Lean replay

`emit_row_aliases.py`, `emit_booth_math.py`, and `emit_math_join.py` generate
the typed Booth portion and connect it to the previously checked raw
frontier lemma. This is a replay/rebuild path for the reference artifact, not an
automatic Lean composer for arbitrary outputs or previously unproved
carry graphs.

Never count a sample survivor, unverified solver status, or external
RUP screen as a complete Lean proof. A final claim needs a freshly
checkable theorem from the exact frozen source output to multiplication,
including arithmetic and transport of every local obligation.

## Regression harness

`python3 tests/regression.py --fast` runs the short currently-passing
set as three layers: L1 unit tests, L2 an end-to-end search through the no-cert
screen, and L3 a certified search plus an independent Lean audit on the small
cases. `--full` selects the whole catalog, including the long-running corpus
cases. Search is capped at four workers per case by default (`--jobs`).

The catalog in `tests/regression_cases.json` records each case as
currently `pass` or `fail` at the tier's budget; only the `pass` set runs by
default, and `--expected fail` or `--expected all` exercises the rest
explicitly. Observed outcomes are compared against and refreshed into
`tests/baseline.json` with `--update-baseline`. L3 needs the bundled
toolchain and `scripts/build.sh`; the affine extractor is built on demand.

