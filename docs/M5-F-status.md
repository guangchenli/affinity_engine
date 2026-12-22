# M5 F status — weighted-frontier / row-geometry front end in C++

Branch: `guangchenli/m5-frontier` (this worktree). Base: `docs/M5-plan.md` P2
(§3 item 1, P2.1/P2.2), `docs/M5-P2-status.md` §5.1 and the existing P1/P2 C++
(`cpp/`, `cpp/include/affinity_engine/`). The maintainer decision of 2026-12-21
implements the "modification parts" without the full P0/G1 remeasurement. **CPU:
single core throughout** (`cmake --build build -j1`, `AFFINITY_ENGINE_CPUS=1`,
`--jobs 1`, `--cpus 1`, no `taskset`). The frontier's Python front end is pinned
with `OPENBLAS/OMP/MKL_NUM_THREADS=1` by `run_carry_discovery.py`.

## 1. What changed

### 1.1 `cpp/src/frontier.cpp` + `detail/frontier.hpp` (new internal module)

Ports the deterministic front end of `search/partial_product_model.py`,
`booth_splice.make_rows`/`apply_repairs`, `column_peel.frontier_tokens` + peel
loop, `sign_tail.py` (`normalize_weighted_frontier` / `modular_signature`),
`input_spec.signed_addend_terms`, `run_raw_frontier.make_frontier` and
`prepare_lean.reconstruct_rows`:

- **Row geometry** — `row_count`, `row_width`, `cross_term_row`, `row_kinds`,
  `row_geometry`, `row_layout`.
- **`make_rows`** — the `simple` AND rows, `radix2/4/8` Booth rows
  (`control_pins`/`selectors`), the signed `corr_recoder`/`corr_data`
  correction rows, the positive cross row `q = s_a ∧ s_b` and Booth
  `math_sign_rows`.
- **`frontier_tokens`** — the pre-compression weighted frontier with the single
  per-row `dict(aliases)` semantics, `physical`/`repaired` slots and stats.
- **`normalize_weighted_frontier` + `modular_signature`** — the NAF signed-digit
  normalization (`signed_pow2`, `constant_terms`) and the independently-checked
  modular signature.
- **`orient` + `run_peel`** — the rule orientation and the greedy ranked
  compressor peel (`column`/`reverse`/`topology`/`high-output`/`reuse`/
  `half-first`), reproducing Python's `min(candidates)` tie order exactly.
- **`make_frontier`** — the trace replay, the `+Counter` drop of non-positive
  counts, the signed-addend join, the modular-preservation assertion, the heap
  full-adder ripple and the augmented `b.encode([orig, spliced, orig⊕spliced])`.
- **`affine_jsonl`**, **`arithmetic_rows`**, **`compressors_document`**.

### 1.2 `cpp/tools/ae_frontier.cpp` (new thin driver)

`ae-frontier RAW.aig --out DIR --splice splice/summary.json [--repairs
repairs/summary.json] [--input-spec spec.json | widths] [--recover
affine-recover.jsonl]` consumes the frozen candidate-stage records (M5 P2.1
"fixed upstream inputs") and writes the evidence pack: `weighted-frontiers.json`,
`row-aliases.json`, `augmented.aig`, `compressors.json`, `summary.json`,
`affine.jsonl`, `affine-four.jsonl`, `affine-repair.jsonl`,
`arithmetic-rows.json`, `input-spec.json`.  The affine banks are produced
in-process by `detail::affine::compressor_relations` /
`four_input_relations` (the same library functions the Python-driven
`affine-extract` CLI links), so `affine.jsonl`/`affine-four.jsonl` are the
`run_search.py:129-143` aggregates and `affine-repair.jsonl` is
`run_raw_frontier.py:189-191`.

### 1.3 `detail::Json` (Python `json.dumps` compatibility)

`real_literal` remembers the original decimal text of a parsed Real so the
frontier summary's `model_coverage` floats (`0.75`, `0.2727…`, `0.2857…`) re-emit
byte for byte.

### 1.4 Two deterministic fixes to shared P1 code (found by the port)

The port exposed two places where the C++ `aig::Builder` did not reproduce
Python's gate *creation order*, which changes `augmented.aig` numbering:

- **`set_gates_with_canon` must keep the *last* duplicate gate index.** Python's
  `b.canon = {g: 2*(n+i+1) for i,g in enumerate(gates)}` maps a structurally
  repeated gate to its last index; `emplace` kept the first. Imported netlists
  (`mac-u-2x3-c4.aig` has 11 duplicate AND gates) diverged because of this.
- **`lxor`/`full_adder` must evaluate their sibling AND builds left to right.**
  C++ leaves sibling-argument evaluation order unspecified; the reference must
  build `land(x, y^1)` before `land(x^1, y)` (and the `mag`-then-`lxor`
  correction rows build all ANDs before all XORs), matching Python.

## 2. Golden differential

`cpp/tests/gen_frontier_oracles.py` emits `tests/schema/golden/frontier.json`
from the Python reference; `cpp/tests/frontier_golden.cpp`
(`affinity-frontier-golden`, CTest `golden_frontier`) replays the pure
geometry/`make_rows`/addend/normalize/orient functions **and** three frozen
end-to-end pipelines (fixed-simple-4x3 with a compressor trace, unsigned MAC
with an addend, signed MAC); `tests/schema/test_cpp_frontier_golden.py` runs both
the oracle-sync check and the binary from `unittest`, and adds the live per-file
differential below.

```
cmake --build build -j1 ; ( cd build && ctest --output-on-failure )   # 9/9 incl. golden_frontier
AFFINITY_ENGINE_CPUS=1 PYTHONPATH=search python3 -m unittest discover -s tests/schema -v  # 171 OK, 40 skipped
```

## 3. Per-file differential (representative cases)

Python reference: `run_raw_frontier.py` + the `run_search.py`/`run_hybrid.py`
affine aggregation.  C++: `ae-frontier` on the same frozen records.  Every file
below is **byte-identical** (summary compared on its deterministic fields; its
`stage_wall_seconds`/`python` are resource/version metadata, M5 P2.2):

| artefact | irr-simple-1x1-b0 | fixed-simple-4x3-a0-b5 | mac-u-2x3-c4 | signed-mac-2x2-c2 |
| --- | --- | --- | --- | --- |
| `weighted-frontiers.json` | OK | OK | OK | OK |
| `row-aliases.json` | OK | OK | OK | OK |
| `augmented.aig` | OK | OK | OK | OK |
| `compressors.json` | OK | OK | OK | OK |
| `input-spec.json` | OK | OK | OK | OK |
| `affine.jsonl` | OK | OK | OK | OK |
| `affine-four.jsonl` | OK | OK | OK | OK |
| `affine-repair.jsonl` | OK | OK | OK | OK |
| `arithmetic-rows.json` | OK | OK | OK | OK |
| `summary.json` (deterministic) | OK | OK | OK | OK |

Coverage notes: `simple` + `radix2/4/8` and `swap` are pinned by the golden's
geometry matrix (6 specs × 4 models × swap, plus `math_sign_rows`); the four
representatives exercise the sign correction rows (`signed-mac-2x2-c2`), the
cross term (`signed-mac…` and the wide signed golden), a signed/unsigned addend,
the fixed/constant rows (`fixed-simple-4x3-a0-b5`), a live compressor trace
(`fixed-simple-4x3-a0-b5`, 6 steps) and duplicate raw gates (`mac-u-2x3-c4`).

### 3.1 Deterministic fixes caught by the differential

Before the §1.4 fixes the differential first diverged in `augmented.aig` for the
two addend cases; after them all ten artefacts match on all four cases.  The
discovery sequence is reproducible with
`python3 tests/schema/test_cpp_frontier_golden.py` (live section) and the
committed golden.

### 3.2 Recall rate (run after every change)

`scripts/frontier_recall.py` (and `FrontierDifferentialTest.test_recall_rate`)
re-run the same four cases but count the *structured* elements — every
weighted-frontier term, row-alias record, compressor step/frontier token, affine
rule line, arithmetic row and deterministic summary field — so a partial
regression shows as a fraction below 1.0 rather than a whole-file mismatch.

```
AFFINITY_ENGINE_CPUS=1 PYTHONPATH=search python3 scripts/frontier_recall.py
  irr-simple-1x1-b0:      recall   30/30  = 100.0%
  fixed-simple-4x3-a0-b5: recall  152/152 = 100.0%
  mac-u-2x3-c4:           recall  264/264 = 100.0%
  signed-mac-2x2-c2:      recall  598/598 = 100.0%
  overall recall 1056/1056 = 100.0%
```

Non-zero exit when any case is below 100%.

## 4. G0 rebuild

```
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release \
  -DAFFINITY_ENGINE_BUILD_TESTS=ON -DAFFINITY_ENGINE_BUILD_TOOLS=ON -DAFFINITY_ENGINE_BUILD_AUDIT=OFF
cmake --build build -j1                       # all targets, single core
( cd build && ctest --output-on-failure )     # 9/9 (incl. golden_search, golden_frontier)
AFFINITY_ENGINE_CPUS=1 PYTHONPATH=search python3 -m unittest discover -s tests/schema -v   # 171 OK, 40 skipped
AFFINITY_ENGINE_CPUS=1 PYTHONPATH=search python3 -m unittest discover -s tests/differential -v  # 17 OK
AFFINITY_ENGINE_CPUS=1 LEAN=/usr/bin/lean PYTHONPATH=search python3 -m unittest discover -s tests -v
  # 595 ran: 1 failure + 87 skipped
```

The single failure is `test_signed_negative.SignedResumeTest.
test_resume_rejects_a_signedness_mismatch`; it fails **before any search** in
`run_with_lean.py` with "build the bundled toolchain first … or set
PAC_SAT_LEAN_DIR". `toolchain/.lake/build` is not built in this worktree, so this
is the documented P2 harness/toolchain quirk (`docs/M5-P2-status.md` §4), not a
F change.  With `PAC_SAT_LEAN_DIR` and `LEAN` absolute the suite is clean
(`docs/M5-P2-status.md` reports 553 OK/40 skipped at the older base).

## 5. Assumptions recorded

1. **The SAT screening stays Python.** `booth_candidates`/`booth_splice`/
   `row_pairs` (signature matching and `solve_group` LRAT screening) are the
   frozen candidate stage (M5 P2.1); `ae-frontier` consumes their records.
2. **The recovered rule bank is an input.** `recover_compressors.recover` is
   `random.Random`-driven and not reproducible across languages (M5 P1.1); the
   driver accepts `--recover affine-recover.jsonl` when it exists.  None of the
   four representatives recovers any rule (`peel_recovered_identities == 0`,
   `peel_is_weak` true for the two Booth-rejected simple cases but the recover
   list is empty), so the differential is unaffected.
3. **The independent simulation uses a C++ sample batch.** `make_frontier` runs
   900 deterministic samples (§3) and reports the same count as Python's
   `samples(spec, 900, …)`; the values differ but the reconstruction check is the
   same predicate.  Byte equality is established by the differential, not by the
   sampler.
4. **`summary.json` timing/version fields are resource metadata.** `ae-frontier`
   emits the deterministic summary fields only; `stage_wall_seconds` and `python`
   are compared-out.

## 6. Deferred

- A frozen C++↔Python differential for the full L2 corpus (maintainer decision
  skips the full remeasurement).
- Porting the SAT-screened candidate/splice/repair stages (the line-E scope).
- A `--recover` differential when a simple case actually recovers identities.
