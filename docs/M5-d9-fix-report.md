# M5 line D9 — CPP search-chain fix report

Audit object: `docs/M5-cpp-search-audit-report.md`, HEAD `4f06491` (report branch
`guangchenli/m5-cpp-search-audit`).  This work tree is `guangchenli/m5-fix-d9`
(base `e14b6ea`, which contains the report).  Scope: the C++ search
implementation only (`frontier` / `candidates` / `search_*` / `carry` / `refine` /
`recovery`).  Lean is required only to keep the three search outputs
independently auditable.

Single core throughout: `--jobs 1 --cpus 1`, `-j1`,
`AFFINITY_ENGINE_CPUS=1`; no affinity changes.  The frozen baseline
(`schemas/`, `tests/schema/validator.py`, `search/lean_build_graph.py`) is
untouched (`git diff 4f06491 -- schemas tests/schema/validator.py
search/lean_build_graph.py` is empty).

## Priority 1 — blocking correctness

### A · state round-trip lost `width` (blocking)

- `cpp/src/search.cpp` `Carry::from_record`: now reads the explicit `width`
  first and only falls back to `bracket_only` for roster records.  `to_json`
  writes `width` and never `bracket_only`, so decoding a screened unit interval
  from its own encoding previously defaulted it to `0` and reported it as an
  exact value.
- `cpp/src/run.cpp` terminal selection: every candidate must be reachable from
  the zero state through a recorded provenance chain
  (`edges base→target` and the `endpoint src→dst` bridges); a state whose width
  was defaulted keys differently and is not reachable.  The exactness filter
  (`select_terminal`, `width == 0`) can no longer be bypassed by a default read.
- Regression (appendix A): the 2×2 all-zero AIG, third bit → `ae-carry` now
  returns `terminal: unclosed` with attempts
  `[(1, counterexample_to_local_abstraction), (0, counterexample_to_local_abstraction)]`,
  byte-identical to the Python reference.  It no longer reports `terminal:
  screened`.
- Side effect (wanted): the signed-MAC last-edge difference is gone — the C++
  terminal now closes at `cut 4 offset 1`, matching Python.

## Priority 2 — high

### H1 · group-fit rewrite direction and scale / residual fallback

`cpp/src/search.cpp` `Rewriter::span` was rewritten:

- The elimination residual is now negated, so the replayed rule combination
  sums to `reduced - initial` and replaying it from `initial` lands on
  `reduced` (previously it landed on `2*initial - reduced`).
- The elimination runs over `mpq` and records the common denominator of the
  rule factors as `scale` (capped at 16, as Python).
- When no rule can cancel a residual literal it is left unmatched — the
  ±identity residual fallback — instead of returning `nullopt`.

Probe C (H1) now agrees with Python: rule `v8-v16` → step `(0,+1)` giving `T`,
required empty; rule `2v8-2v16` → `scale 2`, step `(0,+1)`; rule `v8-v18` →
initial row, empty step, required nodes `{4,8}`.

### H2 · stall split literal/node confusion and held reference

`cpp/src/search_edges.cpp`:

- `try_carry_cofactors` passes `cut >> 1` to `gate_cofactors` (which indexes by
  AIG node); previously it passed the literal `cut`, causing
  `gate_cofactors: expected an internal AND gate`.
- `gate_cofactors` now copies its fanin `Pair` by value; `builder.land`
  appends to the gate vector and could dangle a held reference.

Probe: the `/bin/false` stall edge returns `accepted=0` (no throw), matching
Python's `(False, {lower: solver_no_verdict, upper: arithmetic_screen_checked})`.

### H3 · merge writeback dropped the bridges

`cpp/src/search_recovery.cpp` `merge_receipts` now writes the accumulated
`refinements_and_tail_edges` back into the tail index (previously only the state
array was replaced, so the endpoint bridges appended by the recovery pass were
lost; `receipt_route.py` reads that array).  The state list also preserves
insertion order (direct, then tail, then endpoint), matching Python.

Probe: states `2,0,3` and `tail / refinements_and_tail_edges` length `1`,
identical to Python.

### H4 · main-flow multi-round recovery — NOT DONE

The full `run_search.py` / `carry_recovery.py` orchestration (delayed last
edges, early terminal, extend, endpoint, tail, the default four recovery rounds,
relax/probe/bracket/onward retry) is still absent from `cpp/src/run.cpp`.  The
`merge_receipts`/`probe_cuts`/`relax_exact_candidates` helpers exist and are now
correct, but the main driver does not yet call the `find_bracket` recovery path.
**Impact:** a search that only closes after a recovery round (A's Python log shows
`edges-final`, `recovery-1-brackets`, `bridge`, `onward`) can still return
`unclosed` in C++.  This is a completeness gap, not a soundness hole: no wrong
terminal is reported.  The A sample rejects in both languages.

### H5 · external recovery rules were not step-verified

`cpp/src/frontier.cpp` `run_peel` now calls a new `verify_peel_step` before
applying any candidate rule: the adder relation
`sum(consumed) == sum + 2*sum(carry_terms)` must hold over every assignment of
the rule's boundary leaves (`peel_miter.verify_step`).  An incorrect
`--recover` rule is rejected (`ae-frontier` exits `3`) instead of being replayed
by shape/token/count.  All default compressor/four-input banks still verify
(`golden_frontier` and the M5I frontier artefacts stay byte-identical).

## Priority 3 — medium

| Item | Fix |
|---|---|
| M1 | `cpp/src/candidates.cpp` local LP sample set now uses `make_random_points` (two independent random blocks) and appends `special_vectors` **once**, matching `fit_sparse_carry_ranked.make_local_fit`; the random prefix of the first `min(m,320)` equations is no longer crowded out by repeated special vectors. New `search::make_random_points` in `search.cpp`/`search.hpp`. |
| M2 | `Rewriter::limit` returns immediately for `width <= 0` (empty beam stops, as Python's `nsmallest(0, …)`); `ae-frontier` validates `--output-index` against the AIG output list; `make_frontier` and `run.cpp` re-check it; `ae-carry --beam 0` no longer crashes (returns a verdict). |
| M3 | `cpp/src/candidates.cpp` reads external integers through `checked_si`/`checked_int` (rejecting values that do not fit a machine word / `int`) before `get_si` for frontier weight/literal/coefficient, `width`, `product_bit`, `cut`.  The 2^64+1 coefficient and the 2^32+1 width are rejected instead of silently truncated. |
| M4 | `run_carry_search` verifies `roster["input_sha256"] == sha256(raw)` before searching (previously only refinement checked it); a bad roster is refused. |
| M5 | The relaxed unit-interval window is now gated on `--allow-relaxed-window` (`run.cpp`); `--max-window 1` without the flag no longer widens to 16. |
| M6 | `cpp/src/search_refine.cpp` builds the parent map first-wins (`emplace`) and `stable_sort`s the work list with the `src.terms` tie-break, matching `carry_refine.py:227,243`. |
| M7 | `cpp/src/search_edges.cpp` runs the solver and checker through an `argv` vector (`execvp`), not a shell string; solver/checker paths containing spaces pass intact.  `zstd --rm` likewise. |
| M8 | `ae-discover` parses budgets with a named diagnostic, rejects negative limits and non-integer values (exit 2); `solve_highs` rejects a budget that does not fit `HighsInt` instead of narrowing. |
| M9 | `cpp/src/candidates.cpp` writes the `candidate-input` symlinks to absolute targets, so a relative `raw`/`frontier` argument no longer dangles relative to `candidate-input`. |

## Priority 4 — low and completeness

| Item | Fix / status |
|---|---|
| L1 | `run_carry_discovery` retries deduplicate proposed exact records (`exact_sigs`); the gap branch's known-cut alias test is corrected to `evidence == "alias"` (was `!=`). |
| L2 | Candidate rosters use `stable_sort` by cut (mid before grid); `run.cpp` deduplicates decoded candidates by state key before the stable total-order sort. |
| L3 | `EndpointInputs.no_cert` carries `--no-cert` into refinement; the F0 `--refine --no-cert` run now emits zero `*.lrat.zst`. |
| L4 | `ae-frontier` rejects unknown `--model` / `--rank` (exit 2) instead of silently defaulting while keeping the bad name. |
| L5 | `sampled` (in `search_groups.cpp`) now draws from `PyRandom` seeded 901735, reproducing CPython `random.Random.getrandbits`; the L5 carry word is byte-identical (`0000010001010010`). |

### Completeness gaps (not implemented this round)

Per the audit §3 matrix, the following remain unported; each is a
search-completeness gap with no soundness impact (no wrong terminal is
reported):

- **Booth raw auto-discovery / group selection** (`booth_candidates.py`,
  `booth_splice.py` ↔ `ae-frontier`).  `--model auto` still only reads a splice.
- **`row_pairs` signed pairing / re-screening** (`frontier.cpp:414-444`).
- **`recover_compressors` automatic recovery** (`ae_frontier.cpp:189-208`) —
  only an external `--recover` file is consumed.
- **Recovery-period `find_bracket` calls** (part of H4).
- **`probe_terminal_split.py` independent terminal probe** — Python's
  `run_search.py` does not call it on the default path either, so this is not a
  default-path regression.

**H4** (multi-round recovery) is the most material gap: a search that needs a
recovery round can return `unclosed` in C++ where Python closes.  It is
documented here rather than implemented.

## Verification (single core)

| Gate | Command | Result |
|---|---|---|
| Build | `cmake -S . -B build -DCMAKE_BUILD_TYPE=Release && cmake --build build -j1` | rc 0 |
| CTest | `ctest --test-dir build -j1` | 10/10 passed |
| Auditor POC | `python3 scripts/m5_fix_audit_poc.py` | `ALL PASS` (positive audited; 5 negative cases refused) |
| Freeze | `python3 scripts/freeze_inputs.py --check` | F2 27/27, rc 0 |
| **A** (must reject) | `ae-carry` on the 2×2 zero AIG, bit 3 | `terminal: unclosed`, two `counterexample_to_local_abstraction` — matches Python |
| M5I edges/terminal (4 cases) | `m5_i_chain_diff.py` + B1 `diff.py` probe | all four: `edges match True`, `term match True`; signed-MAC last edge now closes at cut 4 offset 1 (difference eliminated) |
| Candidate diff | `python3 scripts/m5_g_candidate_diff.py --work …` | `RESULT: PASS` |
| Lean minimum | `scripts/run_cpp.py` for U/signed-MAC/fixed | all rc 0, `independently_audited=true` |
| Foundation | `bash scripts/build_foundation.sh` (+ `--check`) | rc 0 |
| H1/H2/H3/H5/L5 probes | appendix C/E probes | match Python (see per-item notes) |

The `m5_i_chain_diff.py` `proof_mismatched=["End2End.lean"]` for signed-MAC is
the pre-existing emitter naming difference (`AffinityEngine.FreshWord.F` vs `F`)
that the audit already accepts; it is not a search difference and emit is out of
scope for this line.

## Honest unfinished items

1. **H4** multi-round recovery orchestration (see above).
2. The five completeness gaps listed in the previous section.
3. `merge_receipts` preserves state order but is still not wired into the main
   driver (that wiring is H4).
4. The signed-MAC `End2End.lean` naming mismatch (emit, out of scope).
