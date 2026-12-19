# M4 D2 baseline report — G6/G5/G8 evidence and candidate measurement

Line D (`m4-contract`), after `git merge --ff-only main` to `bd14b05`
(the D2 integration gate reported 294 OK skipped=22; the W4 l1 gate is **360 OK
skipped=27**).  This report is the candidate
measurement: the frozen `tests/baseline.json` is **not** overwritten; the
coordinator runs the final `--update-baseline` after sign-off.
`tests/baseline_summary.json` is written as a **candidate** (`"candidate": true`,
confirmed at the W4 HEAD).  Sections marked **W4** were added by the evidence fix
line (rebuilt G6/G8 table, reconciliation, M3 full-word re-verification).

Environment (recorded `environment.source_sha` = `2dcd60a2ab83ff6ea5998900a46e73aee42d146c`):

```
python 3.14.4  ·  Linux-7.0.0-43-generic-x86_64  ·  cpu_count 16  ·  RAM ~30.3 GiB
cadical /usr/bin/cadical  ·  lean /usr/bin/lean
```

> **Provenance / SHA reconciliation (audit M6).** The candidate summary records the
> literal HEAD at generation time, `2dcd60a` (the D3 branch before its merge into
> main). The D3 merge tip is `7857071` and the D2 measurement base is `bd14b05`;
> the earlier prose here cited `bd14b05` (the D2 base) while the sign-off note cited
> `7857071`. No core search code differs between `2dcd60a` and `7857071` (they are
> the same D3 branch state), so the three SHAs are the same measured code at three
> points of the same merge; the recorded value is `2dcd60a`. See
> `tests/baseline_summary.json:environment.source_sha_note`.

Protocol (§10.3): `jobs=1, cpus=1, conflicts=5000000, recovery_rounds=4`; fast
`solver_seconds=8, timeout=180`, full `16/1200`, hard `16/1800`.  The heavy
E high-bit and M4 certificate runs used `cpus=4` (the line's allowance) and are
labelled as such.

## Denominator (§10.3)

`python3 tests/regression.py --full --denominator /tmp/…` enumerates **339**
cases after the D3 flip (was 331 in D2; +8 signed/fixed whole-word `word-s-*`
cases registered at `pass`), covering every `examples/*/outputs.csv` corpus, the
`irregular`/word catalog entries and the static M4 `examples/signed_mac/` corpus,
with `aig_sha256` /
`input_spec_sha256` / `word_spec_sha256`, tiers, l3 flag and expected value, plus
the explicit exclusion list.  Excluded (recorded, not silently dropped):

- conditional word (multi-PO under `--assume`) — deferred in M4, must be
  rejected at the entry, never downgraded to an unconditional aggregate;
- `radix4_mux`/`radix8_mux *-high` — expected fail in M3 (mux models outside the
  retained-output certificate).

### Denominator ↔ summary reconciliation (audit M6)

Re-enumerated at this W4 HEAD with
`python3 tests/regression.py --full --denominator /tmp/denom.json` → **339 cases**
(2 recorded exclusions), of which **68 are l3-marked**.

| quantity | value |
| --- | ---: |
| denominator cases | 339 |
| denominator l3-marked | 68 |
| `tests/baseline_summary.json` records | 64 |
| … measured this pass (carry `search_outcome`/`proof_outcome`) | 49 |
| … history-only records with no dims | 15 |
| summary records new vs the frozen `baseline.json` | 18 |
| l3-marked denominator cases **absent** from the summary (not run this pass) | 20 |

The 64 summary records are therefore **not** the denominator: 15 records are the
frozen `tests/baseline.json` history carried through the merge (they have `l2`/`l3`
but no independent dims, and predate the `jobs`/`cpus` meta keys), and 20 l3-marked
denominator cases were not run in the candidate pass. The 20 not-run ids and the 15
history ids are listed verbatim under
`tests/baseline_summary.json:reconciliation`. The 49 measured records split as
`proof_outcome` `audited=35 · solver_only=10 · none=3 · timeout=1`.

**`blocked=0` boundary.** `blocked=0` covers only the `independently_audited`/proof
layer of the **49 measured** records. It does **not** mean the 20 not-run l3 cases
were verified, nor that every necessary capability is closed — the corpus-missing
skips below are exactly such an open capability.

## G6 — integration regression

### Old unsigned l1/l2 unchanged (same budget)

`--fast --expected all --layers l2,l3 --fresh-baseline` re-measured 29 fast-tier
cases.  Comparing the fresh `l2` outcome against `tests/baseline.json`:

- every historical `l2` is reproduced **except** `simple-area-p8:po0`, which in
  certified mode exceeds the fast 180 s wall.  A direct run with a 900 s budget
  **audits** (`external_terminal=screened`, `lean_end_to_end=audited`,
  `End2End.mult`; search 2.6 s / Lean 116.7 s) — so this is a **budget wart, not
  a regression** (M3's own entry shows 244.8 s > 180 s).  Marked in the report,
  not silently classified as closed.
- l1 gate: `python3 -m unittest discover -s tests` → **294 OK (skipped=22)**.

### M3 line E high bits

| case | bit | model | external | lean | search s | lean s | artifacts |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `signed-bms…16bit-BP-AR-BL` | 31 | radix4 | screened | **audited** | 220.7 | 129.6 | 123 |
| `signed-bms…32bit-BP-AR-BL` | 63 | radix4 | screened | **audited** | 291.9 | 406.7 | 206 |

Both top-level theorems are `AffinityEngine.End2End.mult`; the 32-bit run closed
at cut 62 with 0 blocked modules.  Enhanced/augmented frontier signals are
consumed through the E whitelist (`frontier_augmented`); the search re-certifies
every augmented-fit candidate by RUP, so a sample that fits but is wrong is
rejected at the terminal/edge screen (the mechanism the negative-control tests
exercise, see below).

> **32-bit PO63 reproduction.** The `signed_multipliers` corpus defaults to
> `expected=fail, l3=false`; only the 16-bit PO16/PO31 ids carry an `l3=true`
> override.  The 32-bit PO63 command therefore needs `--l3-all` to force the Lean
> flow (otherwise `l3=False` and the run never re-enters Lean), as in the evidence
> table row below.

### legacy unsigned Lean text byte-identical

Replayed `mac-u-2x3-c4` (`po0` and `po5`) through `run_search` + `prepare_lean`
at the identical logical `/tmp/d2-legacy/…` path from the pre-A/B commit
`6671a87` and from `bd14b05`: **all 13 generated `.lean` files, 0 byte
differences**, both cases.  (A first attempt with different output directories
showed diffs only in the embedded absolute `include_str`/leaf paths, i.e. path-
dependent, not semantic — hence the same-logical-path replay.)

Canonical hash: `mac_unsigned(2,3,4,0,0).spec_sha256()` is stable across both
commits (`legacy_fixtures.json` golden).

## G5 — whole-word / acc audit (β) — after the A4 prefix fix

`git merge --ff-only main` to `6a1f487` (A4: `resultNat_spec` uses the
`--module-prefix` for the generated `FreshRow` namespace).

`AE_WORD_E2E=1 … python3 -m unittest discover -s tests -p test_word_end_to_end.py`
→ **7 tests, 2007 s, OK** (all green: unsigned + signed + fixed + partial +
wrong-mapping refusal + acc-next).

Direct `run_word --aggregate` replays. **All 12 signed/fixed whole-word cases
(6 full + 6 partial) are preserved as audited word-reports** under
`/tmp/d3-w-*` (full) and `/tmp/d3-wp-*` (partial); the per-bit search/lean seconds
below are re-read from those `word-report.json` artifacts
(`meta.search_seconds` / `meta.lean_seconds`).  An earlier revision of this report
said "6 full + 1 representative partial"; the frozen summary and the preserved
artifacts both show 12/12, so the wording is unified here to the evidence.

| case | claim | bits audited / bit_count | aggregate theorem | search s | lean s | spec sha256 / aig sha256 |
| --- | --- | --- | --- | ---: | ---: | --- |
| `word-s-2x2-full` | word | 4/4 | `Word.End2End.word` | 8.7 | 205.9 | `5ae35a42278a` / `6bebb4b80998` |
| `word-s-2x3-full` | word | 5/5 | `Word.End2End.word` | 12.9 | 277.4 | `502e66c15bb6` / `adbe7ef2582f` |
| `word-s-2x2-c2-full` | word | 5/5 | `Word.End2End.wordMac` | 15.8 | 306.7 | `ff26ec444b36` / `4146c8a0bc3b` |
| `word-s-2x3-c2-full` | word | 6/6 | `Word.End2End.wordMac` | 19.8 | 388.9 | `a581f40cb537` / `63075e8c2feb` |
| `word-s-fixed-2x3-full` | word | 5/5 | `Word.End2End.word` | 11.8 | 271.1 | `ac9d4f011de3` / `0f2682653a5d` |
| `word-s-fixed-c5-full` | word | 7/7 | `Word.End2End.wordMac` | 26.5 | 507.6 | `cb8ac6feaa19` / `0b07f88c6ba2` |
| `word-s-2x2-partial` | conjunction | 3/3 | `Word.End2End.conjunction` | 5.9 | 143.0 | `f6fbb88b3e7e` / `6bebb4b80998` |
| `word-s-2x3-partial` | conjunction | 4/4 | `Word.End2End.conjunction` | 8.5 | 203.7 | `f3773ddd5d42` / `adbe7ef2582f` |
| `word-s-2x2-c2-partial` | conjunction | 4/4 | `Word.End2End.conjunction` | 10.6 | 219.7 | `c3f06f8a7ac8` / `4146c8a0bc3b` |
| `word-s-2x3-c2-partial` | conjunction | 5/5 | `Word.End2End.conjunction` | 14.4 | 296.6 | `acf18dfa929f` / `63075e8c2feb` |
| `word-s-fixed-2x3-partial` | conjunction | 4/4 | `Word.End2End.conjunction` | 8.1 | 199.6 | `2409d702e74c` / `0f2682653a5d` |
| `word-s-fixed-c5-partial` | conjunction | 6/6 | `Word.End2End.conjunction` | 9.9 | 173.3 | `e9e8f868589f` / `0b07f88c6ba2` |

The six **full** words are `word`×3 / `wordMac`×3 (all W bits incl. the highest
carry).  The six **partial** words prove `conjunction` (a subset of the W bits,
not a whole-word equality).

Per command: `python3 search/run_word.py examples/word/<case>.aig
examples/word/<case>.spec.json --out /tmp/… --aggregate --model simple --jobs 1
--cpus 4` (partial specs reuse the matching `-full` AIG).  Aggregate audit
index: `independently_audited = true`, `entry = Word.End2End`, `blocked = 0`;
axioms are `propext, Classical.choice, Quot.sound` plus the framework's
`*_native.native_decide.ax_*` stubs; **no `sorryAx`**.  Full words cover all W
bits including the highest carry; partial maps are `conjunction` only.

Unsigned/fixed controls (same suite): unsigned whole word, MAC c3/c4/c5, and the
one-step `acc-next-u-4x4-a8` accumulation.  **Note (audit §8):** `acc-next-u-4x4-a8`
is a **single-bit** MAC search case (`examples/mac/acc-next-u-4x4-a8.aig`,
a=4 b=4 c=8, unsigned), not a whole-word aggregate — its audited top theorem is
`AffinityEngine.End2End.mac`, **not** `Word.End2End.wordMac`.  The later
`word-u-2x3-full`/`word-u-2x3-partial` cases *are* the unsigned whole-word
aggregates (`Word.End2End.word` / `conjunction`).  Plus partial→`conjunction`,
and the wrong result-bit mapping refused (positive control passes).  **Blocked = 0.**

## G8 — two baseline tables (candidate)

Candidate files: `tests/baseline_summary.json` (`"candidate": true`) and the
frozen `tests/baseline.json` untouched.

### Search table (no-cert, fast tier, `--fresh-baseline`)

`… --fast --expected all --layers l2 --jobs 1 --cpus 1 --conflicts 5000000
--fresh-baseline --update-baseline --baseline-out /tmp/d2-baseline-fast-search.json`
→ **25 expected-pass ok, 0 failures**; the three `mac-negative` cases and
`simple-area-p63:po0` (fast budget) fail as expected.  Full-tier search is not
re-run in this measurement; the full-tier **M4 necessary certificates and the E
high bits** were run individually (below).

### Audit table (l3)

Measured this pass:

- fast tier `l2+l3`: 23 l3-ok (irr-simple-1x1, irr-radix4-swapped-b0,
  mac-u-2x3-c4, mac-u-4x4-c8:po8, mac-u-8x8-c16, signed-4x4, assumed ×3,
  m4-signed-mac-2x2, acc-next, fixed-*), `simple-area-p8` budget (l3) — audited
  under a larger budget;
- M4 necessary certificates (full tier, 7/7 ok + the 12 signed/fixed
  whole-word cases; the search/MAC/assumed set below):

| case | theorem | s |
| --- | --- | --- |
| `m4-signed-mac-2x2-c2:po4` | `End2End.mac` | 35.0 (fast) |
| `m4-signed-mac-3x2-c2:po5` | `End2End.mac` | 42.5 |
| `m4-signed-mac-2x2-c2-radix4:po4` | `End2End.mac` (Booth) | 35.1 |
| `m4-signed-mac-fixed-3x2-c2:po5` | `End2End.mac` (fixed a:0) | 42.3 |
| `m4-signed-assumed-2x2-c2` | `End2EndAssuming.macAssuming` | 36.9 |
| `word-u-2x3-full` / `word-u-2x3-partial` | `Word.End2End.word` / `conjunction` | 91.5 / 63.5 |
| `acc-next-u-4x4-a8:po0` | `End2End.mac` (single bit; **not** `Word.End2End.wordMac`) | 18.8 |

- E high bits 16-bit/32-bit (above);
- signed/fixed whole-word certificates (12 cases, D3) — the 6 full words audited
  (`Word.End2End.word`/`wordMac`) and the 6 partials `conjunction`; all
  `independently_audited = true`, no `sorryAx` (see the G5 table).
  **blocked = 0.**

Not re-run in this measurement (explicit exclusion, reasons): the remaining
full/hard-tier **legacy unsigned** l3 corpus (`simple-area-p63`, `irr-and-64x64`,
the five `mac_unsigned_*` hard cases, full signed RevSCA po16) — retained in the
frozen denominator; their historical classifications are preserved in
`tests/baseline.json`.  The coordinator may extend the audit table under the
full/hard budgets.

### Budget / environment readback

A record produced by `tests/regression.py` carries `meta` (bit, model,
cert_mode, conflicts, solver_seconds, recovery_rounds, jobs, cpus,
`budget_source`, `budget_requested_fields`, search_seconds, lean_seconds).  The
seconds come from the child (`status.steps` and the Lean `proof_artifacts`, or
the per-bit `word-report.json`); `budget_source` records where the cpu/thread
budget came from: `report` for a word case whose `word-report.json` budget block
carried both `cpus` and `jobs`, `status` when a status reports its own budget,
`report+requested` / `status+requested` when a cpu/thread field was *not* read
back, and plain `requested` when no child artifact was read back at all.  The
single-bit entry point records neither cpu nor jobs, and `search/run_word.py`'s
budget block omits `jobs`, so the harness's requested `--cpus`/`--jobs` is kept
only where it could not be read back and is *labelled* as requested (listed in
`budget_requested_fields`) rather than presented as a child read-back.  The
candidate document carries the `environment` block (source SHA,
python/cadical/lean, cpu_count, RAM, thread counts).

> **Frozen-summary caveat.** The checked-in `tests/baseline_summary.json` is a
> frozen historical snapshot generated *before* the `budget_source` /
> `budget_requested_fields` labelling was added.  Its 64 `meta` records carry the
> read-back fields above (`bit` … `lean_seconds`) but **not** the two labelling
> fields; re-running `tests/regression.py --update-baseline` on the reviewed
> revision is what emits them.  This note replaces the earlier claim that the
> checked-in records already carried `budget_source`.

The evidence table commands above each carry the `--cpus` that the recorded
metadata used (22 audited cases at `--cpus 4`, 13 at `--cpus 1`), so the table can
be replayed under the recorded budget rather than a uniform `--cpus 2`.

> **Hand-off to W10.** `search/run_word.py:57-64` (`aggregate_word`) does not pass
> the aggregate `--seconds`/`--lean-seconds` through to the aggregate
> `lean_build_graph.py` invocation, so the aggregate audit falls back to its
> default instead of the requested budget (the per-bit default is 225s while the
> aggregate builder default differs).  `search/run_word.py` is owned by W10, so
> this is recorded here and transferred to W10 rather than fixed on this line.

> **Whitespace hand-off (N2).** `git diff --check 8cd6a8f..HEAD` also reports
> trailing whitespace on `examples/signed_mac/manifest.csv:1-5`.  The root cause
> is not a stray space but CRLF line endings: the manifest is written by
> `scripts/make_signed_mac_examples.py:61` with `csv.DictWriter` under the default
> dialect (`\r\n` lineterminator), and `git` flags the trailing `\r`.  Both the
> corpus file and its generator are outside the W11 file scope (`examples/`,
> `scripts/`), so this is recorded as a hand-off rather than fixed on this line
> (stripping the file alone would be undone on the next regeneration).  The other
> W11 report item, `search/emit_cofactor_transfer.py:314`, was cleaned in this
> line.

## G6/G8 evidence table (rebuilt, W4)

Every denominator/summary entry is classified into exactly one category.  The
`command` column is the reproducible driver (`tests/regression.py --case …`
reconstructs the full search/word/assumed invocation and re-runs the independent
Lean audit).  `aig256`/`spec256` are the first 16 hex of `sha256`; the full
denominator with every hash is `python3 tests/regression.py --full --denominator
/tmp/denom.json`.

Categories: **audited** (independent Lean audit closed) · **solver-only**
(l2 screened, no l3 audit) · **terminal-fail** (search proved a counterexample) ·
**unsupported** (rejected at the spec layer) · **budget-fail** (wall timeout) ·
**history** (frozen `baseline.json` record carried through the merge without
independent dims) · **not-run** (l3-marked but not executed this pass) ·
**skip** (unit test with an explicit reason, table below).

| case id | category | closure | aig256 | spec256 | reproducible command |
| --- | --- | --- | --- | --- | --- |
| `acc-next-u-4x4-a8:po0` | audited | closed | `6ce2b54a204f9cc2` | `-` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 4 --case acc-next-u-4x4-a8:po0` |
| `assumed-simple-4x3-a0` | audited | closed | `13ae91a305423c4b` | `-` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 1 --case assumed-simple-4x3-a0` |
| `assumed-simple-4x3-a0-b0` | audited | closed | `04d897666818eed8` | `-` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 1 --case assumed-simple-4x3-a0-b0` |
| `assumed-simple-4x3-b0` | audited | closed | `e83feb4e0d185272` | `-` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 1 --case assumed-simple-4x3-b0` |
| `fixed-const-a-4x3-b5` | audited | closed | `25ea105beb093fac` | `185ed2436abc584b` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 1 --case fixed-const-a-4x3-b5` |
| `fixed-constpo-zero-4x3-b0` | audited | closed | `b94e87d2c582269c` | `9aa2eff80e85cc4d` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 1 --case fixed-constpo-zero-4x3-b0` |
| `fixed-simple-4x3-a0-b5` | audited | closed | `1dda8b14f2dee5ce` | `25e4e661c6808f09` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 1 --case fixed-simple-4x3-a0-b5` |
| `irr-radix4-4x3-swapped-b0` | audited | closed | `66c9db0cd799159c` | `-` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 1 --case irr-radix4-4x3-swapped-b0` |
| `irr-simple-1x1-b0` | audited | closed | `e80d6420bea09e36` | `-` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 1 --case irr-simple-1x1-b0` |
| `m4-signed-assumed-2x2-c2` | audited | closed | `d47dde424fd9233d` | `-` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 4 --case m4-signed-assumed-2x2-c2` |
| `m4-signed-mac-2x2-c2-radix4:po4` | audited | closed | `7095847a19b9c664` | `98bd23aa15bf0bab` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 4 --case m4-signed-mac-2x2-c2-radix4:po4` |
| `m4-signed-mac-2x2-c2:po4` | audited | closed | `d47dde424fd9233d` | `98bd23aa15bf0bab` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 1 --case m4-signed-mac-2x2-c2:po4` |
| `m4-signed-mac-3x2-c2:po5` | audited | closed | `0306fbd674a8a95e` | `6fde24f8f496908a` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 4 --case m4-signed-mac-3x2-c2:po5` |
| `m4-signed-mac-fixed-3x2-c2:po5` | audited | closed | `1d7ec7a4a6fe967a` | `e67b5a83ab869ea6` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 4 --case m4-signed-mac-fixed-3x2-c2:po5` |
| `mac-u-2x3-c4:po0` | audited | closed | `4b5d9bcfd65b8349` | `-` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 1 --case mac-u-2x3-c4:po0` |
| `mac-u-4x4-c8:po8` | audited | closed | `6ce2b54a204f9cc2` | `-` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 1 --case mac-u-4x4-c8:po8` |
| `mac-u-8x8-c16:po16` | audited | closed | `18fdd51fe5b17c0b` | `-` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 1 --case mac-u-8x8-c16:po16` |
| `signed-bms_signed_multipliers_16bit-BP-AR-BL:po31` | audited | closed | `6cb1d89c23b058c6` | `-` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 4 --case signed-bms_signed_multipliers_16bit-BP-AR-BL:po31` |
| `signed-bms_signed_multipliers_32bit-BP-AR-BL:po63` | audited | closed | `6b2cac6b208b0881` | `-` | `python3 tests/regression.py --full --expected all --layers l2,l3 --l3-all --jobs 1 --cpus 4 --case signed-bms_signed_multipliers_32bit-BP-AR-BL:po63` |
| `signed-genmul_4x4_signed:po4` | audited | closed | `1f82536fc58712f5` | `-` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 1 --case signed-genmul_4x4_signed:po4` |
| `simple-area-p8:po0` | audited | closed | `92e5b31a9a2f2a6d` | `-` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 4 --case simple-area-p8:po0` |
| `word-s-2x2-c2-full` | audited | closed | `4146c8a0bc3b6dde` | `ff26ec444b36611b` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 4 --case word-s-2x2-c2-full` |
| `word-s-2x2-c2-partial` | audited | closed | `4146c8a0bc3b6dde` | `c3f06f8a7ac80ec6` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 4 --case word-s-2x2-c2-partial` |
| `word-s-2x2-full` | audited | closed | `6bebb4b8099802ed` | `5ae35a42278a43c8` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 4 --case word-s-2x2-full` |
| `word-s-2x2-partial` | audited | closed | `6bebb4b8099802ed` | `f6fbb88b3e7e15c5` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 4 --case word-s-2x2-partial` |
| `word-s-2x3-c2-full` | audited | closed | `63075e8c2feb4e71` | `a581f40cb5375b05` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 4 --case word-s-2x3-c2-full` |
| `word-s-2x3-c2-partial` | audited | closed | `63075e8c2feb4e71` | `acf18dfa929fe8b4` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 4 --case word-s-2x3-c2-partial` |
| `word-s-2x3-full` | audited | closed | `adbe7ef2582fc1c2` | `502e66c15bb66a5b` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 4 --case word-s-2x3-full` |
| `word-s-2x3-partial` | audited | closed | `adbe7ef2582fc1c2` | `f3773ddd5d421ad8` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 4 --case word-s-2x3-partial` |
| `word-s-fixed-2x3-full` | audited | closed | `0f2682653a5dcb91` | `ac9d4f011de30cc4` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 4 --case word-s-fixed-2x3-full` |
| `word-s-fixed-2x3-partial` | audited | closed | `0f2682653a5dcb91` | `2409d702e74cbc4e` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 4 --case word-s-fixed-2x3-partial` |
| `word-s-fixed-c5-full` | audited | closed | `0b07f88c6ba2d60a` | `cb8ac6feaa19f99f` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 4 --case word-s-fixed-c5-full` |
| `word-s-fixed-c5-partial` | audited | closed | `0b07f88c6ba2d60a` | `e9e8f868589f683e` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 4 --case word-s-fixed-c5-partial` |
| `word-u-2x3-full` | audited | closed | `82c6ea8d25ebcae6` | `d18dfc8db71cedd1` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 4 --case word-u-2x3-full` |
| `word-u-2x3-partial` | audited | closed | `01af8992b034aeb1` | `ef9051ebd4eb0193` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 4 --case word-u-2x3-partial` |
| `irr-and-16x16-b0` | solver-only | closed | `35df0226c3c5e298` | `-` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 1 --case irr-and-16x16-b0` |
| `irr-and-16x16-b31` | solver-only | closed | `35df0226c3c5e298` | `-` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 1 --case irr-and-16x16-b31` |
| `irr-and-16x16-b8` | solver-only | closed | `35df0226c3c5e298` | `-` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 1 --case irr-and-16x16-b8` |
| `irr-radix4-4x3-swapped-b6` | solver-only | closed | `66c9db0cd799159c` | `-` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 1 --case irr-radix4-4x3-swapped-b6` |
| `irr-simple-2x63-b0` | solver-only | closed | `ec147684d2ef5b90` | `-` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 1 --case irr-simple-2x63-b0` |
| `irr-simple-2x63-b64` | solver-only | closed | `ec147684d2ef5b90` | `-` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 1 --case irr-simple-2x63-b64` |
| `mac-u-2x3-c4:po5` | solver-only | closed | `4b5d9bcfd65b8349` | `-` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 1 --case mac-u-2x3-c4:po5` |
| `mac_unsigned_16x16_USP_DT_BK:po31` | solver-only | closed | `56968c832b38c7ca` | `-` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 1 --case mac_unsigned_16x16_USP_DT_BK:po31` |
| `radix4-area-low:po0` | solver-only | closed | `4e813448a58e1a2f` | `-` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 1 --case radix4-area-low:po0` |
| `simple-area-p27:po0` | solver-only | closed | `b9cc4ee97fe0b992` | `-` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 1 --case simple-area-p27:po0` |
| `mac-neg-wrong-c-claim` | terminal-fail | terminal | `6ce2b54a204f9cc2` | `-` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 1 --case mac-neg-wrong-c-claim` |
| `mac-neg-wrong-output-mapping` | terminal-fail | terminal | `4b5d9bcfd65b8349` | `-` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 1 --case mac-neg-wrong-output-mapping` |
| `mac-neg-wrong-c-width` | unsupported | search | `4b5d9bcfd65b8349` | `-` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 1 --case mac-neg-wrong-c-width` |
| `simple-area-p63:po0` | budget-fail | budget | `c285b9f99350a8b8` | `-` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 1 --case simple-area-p63:po0` |
| `assumed-simple-8x8-a0` | history | closed | `34774d9164266083` | `-` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 2 --case assumed-simple-8x8-a0` |
| `bridge-radix8-area-high-b63` | history | closed | `3a17e6ff7cc1210a` | `-` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 2 --case bridge-radix8-area-high-b63` |
| `irr-and-64x64-b127` | history | budget | `c27a2d1459b0a546` | `-` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 2 --case irr-and-64x64-b127` |
| `signed-bms_signed_multipliers_16bit-BP-AR-BL:po16` | history | closed | `6cb1d89c23b058c6` | `-` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 2 --case signed-bms_signed_multipliers_16bit-BP-AR-BL:po16` |
| `signed-genmul_4x4_signed:po7` | history | closed | `1f82536fc58712f5` | `-` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 2 --case signed-genmul_4x4_signed:po7` |
| `word-u-2x2-c3-full` | history | closed | `2601d99987e1d059` | `630f6dab81ed3f33` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 2 --case word-u-2x2-c3-full` |
| `word-u-2x2-c3-order` | history | closed | `39e3366118bcaaed` | `8cd565c94a3a3ea6` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 2 --case word-u-2x2-c3-order` |
| `word-u-2x2-c3-partial` | history | closed | `b022a68dcd7eb7e7` | `baaba471b9942094` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 2 --case word-u-2x2-c3-partial` |
| `word-u-2x2-c4-full` | history | closed | `26b10a105cf5d48c` | `d71de28baf702ce6` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 2 --case word-u-2x2-c4-full` |
| `word-u-2x2-c4-order` | history | closed | `4431206cdd83e3f1` | `42e571e7304fbdd7` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 2 --case word-u-2x2-c4-order` |
| `word-u-2x2-c4-partial` | history | closed | `9be49ca9ed747931` | `7134a601bcf7177b` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 2 --case word-u-2x2-c4-partial` |
| `word-u-2x2-c5-full` | history | closed | `bee8477eff173f14` | `066d9150b799dd16` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 2 --case word-u-2x2-c5-full` |
| `word-u-2x2-c5-order` | history | closed | `4953c63339f8e6dc` | `139a19e32c54c694` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 2 --case word-u-2x2-c5-order` |
| `word-u-2x2-c5-partial` | history | closed | `63be2ca754f144c2` | `b665bc41f1ff3ffc` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 2 --case word-u-2x2-c5-partial` |
| `word-u-2x3-order` | history | closed | `d11a110010ed161d` | `a7c2122e23aa9b99` | `python3 tests/regression.py --full --expected all --layers l2,l3 --jobs 1 --cpus 2 --case word-u-2x3-order` |

Not run this pass (l3-marked denominator, absent from summary) — 20:

| case id | repro command |
| --- | --- |
| `acc-next-u-4x4-a8:po8` | `python3 tests/regression.py --full --expected all --layers l2,l3 --l3-all --jobs 1 --cpus 2 --case acc-next-u-4x4-a8:po8` |
| `fixed-constpo-one-4x3-b0` | `python3 tests/regression.py --full --expected all --layers l2,l3 --l3-all --jobs 1 --cpus 2 --case fixed-constpo-one-4x3-b0` |
| `fixed-hard-16x16-b0-a15-b31` | `python3 tests/regression.py --full --expected all --layers l2,l3 --l3-all --jobs 1 --cpus 2 --case fixed-hard-16x16-b0-a15-b31` |
| `fixed-hard-32x32-a31-b63` | `python3 tests/regression.py --full --expected all --layers l2,l3 --l3-all --jobs 1 --cpus 2 --case fixed-hard-32x32-a31-b63` |
| `fixed-hard-multi-ab-16x16-b31` | `python3 tests/regression.py --full --expected all --layers l2,l3 --l3-all --jobs 1 --cpus 2 --case fixed-hard-multi-ab-16x16-b31` |
| `fixed-hard-multi-ab-32x32-b63` | `python3 tests/regression.py --full --expected all --layers l2,l3 --l3-all --jobs 1 --cpus 2 --case fixed-hard-multi-ab-32x32-b63` |
| `fixed-multi-ab-8x8-b15` | `python3 tests/regression.py --full --expected all --layers l2,l3 --l3-all --jobs 1 --cpus 2 --case fixed-multi-ab-8x8-b15` |
| `fixed-multi-low-8x8-b15` | `python3 tests/regression.py --full --expected all --layers l2,l3 --l3-all --jobs 1 --cpus 2 --case fixed-multi-low-8x8-b15` |
| `fixed-opt-a0fixed-16x16-b31` | `python3 tests/regression.py --full --expected all --layers l2,l3 --l3-all --jobs 1 --cpus 2 --case fixed-opt-a0fixed-16x16-b31` |
| `fixed-opt-a0fixed-32x32-b63` | `python3 tests/regression.py --full --expected all --layers l2,l3 --l3-all --jobs 1 --cpus 2 --case fixed-opt-a0fixed-32x32-b63` |
| `fixed-opt-multi-ab-16x16-b31` | `python3 tests/regression.py --full --expected all --layers l2,l3 --l3-all --jobs 1 --cpus 2 --case fixed-opt-multi-ab-16x16-b31` |
| `fixed-opt-multi-ab-32x32-b63` | `python3 tests/regression.py --full --expected all --layers l2,l3 --l3-all --jobs 1 --cpus 2 --case fixed-opt-multi-ab-32x32-b63` |
| `fixed-simple-16x16-a0-b31` | `python3 tests/regression.py --full --expected all --layers l2,l3 --l3-all --jobs 1 --cpus 2 --case fixed-simple-16x16-a0-b31` |
| `fixed-simple-32x32-a0-b63` | `python3 tests/regression.py --full --expected all --layers l2,l3 --l3-all --jobs 1 --cpus 2 --case fixed-simple-32x32-a0-b63` |
| `fixed-simple-8x8-a0-b15` | `python3 tests/regression.py --full --expected all --layers l2,l3 --l3-all --jobs 1 --cpus 2 --case fixed-simple-8x8-a0-b15` |
| `mac-fixed-radix4-4x4-c8-b8` | `python3 tests/regression.py --full --expected all --layers l2,l3 --l3-all --jobs 1 --cpus 2 --case mac-fixed-radix4-4x4-c8-b8` |
| `mac-fixed-radix8-4x4-c8-b8` | `python3 tests/regression.py --full --expected all --layers l2,l3 --l3-all --jobs 1 --cpus 2 --case mac-fixed-radix8-4x4-c8-b8` |
| `mac_unsigned_16x16_UB2_DT_RP:po15` | `python3 tests/regression.py --full --expected all --layers l2,l3 --l3-all --jobs 1 --cpus 2 --case mac_unsigned_16x16_UB2_DT_RP:po15` |
| `mac_unsigned_16x16_UB2_DT_RP:po31` | `python3 tests/regression.py --full --expected all --layers l2,l3 --l3-all --jobs 1 --cpus 2 --case mac_unsigned_16x16_UB2_DT_RP:po31` |
| `mac_unsigned_16x16_USP_c42_RP:po32` | `python3 tests/regression.py --full --expected all --layers l2,l3 --l3-all --jobs 1 --cpus 2 --case mac_unsigned_16x16_USP_c42_RP:po32` |

### Skipped unit tests (l1 gate, explicit reasons)

At this W4 HEAD `python3 -m unittest discover -s tests` → **360 tests, OK
(skipped=27)**.  The 27 skips are all explicit; none is a silent pass:

| count | skip reason | class |
| ---: | --- | --- |
| 7 | set `AE_WORD_E2E=1` to run the whole-word end-to-end suite | opt-in |
| 5 | set `AE_SIGNED_ASSUME=1` for the signed conditional audits | opt-in |
| 2 | set `AE_WORD_FIX_E2E=1` to run the certified fix replay | opt-in |
| 2 | set `AE_SIGNED_MAC_AUDIT=1` to run the signed MAC Lean audit | opt-in |
| 2 | set `AE_M4_ROW_AUDIT=1` to run the signed MAC row audit | opt-in |
| 2 | set `AE_M4_AST_AUDIT=1` to run the AST cap audit | opt-in |
| 2 | set `AE_F2_REPLAY=1` for the Lean replay | opt-in |
| 1 | set `AE_M4_CERT=1` for the certified certificate layer | opt-in |
| 1 | set `AE_BRIDGE_NAMING=1` to run the bridge naming audit | opt-in |
| 1 | signed fixed/sparse corpora are not present yet (P3) … | **missing corpus** |
| 1 | signed fixed/sparse corpora are not present yet (P3); … covered by SignedMacModelLayerTest | **missing corpus** |
| 1 | signed assumed-bits corpora are not present yet (P4); certified coverage … | **missing corpus** |

24 are opt-in environment gates and **3 are missing-corpus skips** (the M6
necessary-certificate gap).  W4 removed the silent-pass paths: `test_signed_mac`
now asserts on the real `examples/signed_mac/*` corpus (its previously listed 4×4
files did not exist, so the loop passed vacuously); `test_fixed_mac_certificate`
and `test_signed_assumed_mac` skip **with a reason**; the signed-assumed test is
relabelled **search-only** (certified `macAssuming` coverage is
`tests/test_conditional_end_to_end.py::test_signed_mac_assuming_audits` under
`AE_SIGNED_ASSUME=1`); and `test_m4_matrix` now **fails** a certified run that
does not close instead of turning the proof failure into a skip.

## Blockers / leftovers

1. **Signed/fixed whole word — resolved** by A4 (`6a1f487`): `resultNat_spec`
   now prefixes the generated `FreshRow` namespace under `--module-prefix`; every
   `word-s-*` case audits (G5 table above), audit-table blocked = 0.
2. `simple-area-p8:po0` needs a wall > the fast 180 s; full budget closes it
   (audited, `End2End.mult`) — a budget wart, not a regression.
3. E-specific "flipped augmented literal" negative control is exercised through
   the search's RUP re-certification (`frontier_augmented` whitelist) and the
   P6 LRAT-tamper golden; there is no dedicated checked-in test in main (noted).

### W4 re-verification — M3 whole-word top carry (audit major, coordinator item)

W1 flagged that the **full** unsigned-sparse whole word's highest carry bit may
fail in `search/emit_terminal_bound.py::RawTerminal.closedFromCarry`
(`omega`/`sorryAx`) and truncated `tests/test_word_aggregate_identity.py::
test_unsigned_sparse_without_addend` to bits `0..3` to avoid it.  Re-verified at
this HEAD (W2 M1 row geometry merged, foundation built from the unmodified
`lean-foundation/`):

- **signed sparse / unsigned recoder, no addend** (`fixed_signed(2,2,['a:1=0'],
  False,True)`, `result_width=4`) — the **full 4-bit word now audits**
  (`Word.End2End.word`, `independently_audited=true`, no `sorryAx`).  It is already
  the opt-in regression `test_unsigned_sparse_recoder_without_addend`; the M1
  row-geometry fix does not regress it.
- **pure unsigned sparse, no addend** (`fixed_unsigned(2,3,['a:1=0'])`,
  `result_width=5`) — the **full 5-bit word still fails** on bit 4.  Exact
  blocker:
  - generated module `.../Bit4/proof-source/Bit4/RawTerminal.lean:75` (`omega`,
    emitted by `search/emit_terminal_bound.py:107` after the `simp only
    [wordTerms,total,weightAt,…]`);
  - Lean error: `omega could not prove the goal` (the modular top-carry identity
    is not derivable from the emitted `bitN ≤ 1` facts alone);
  - `#print axioms` shows `sorryAx`; the audit index reports
    `Bit4.RawTerminal: failed`, `independently_audited=false`.
  This is a **foundation/emitter arithmetic step**, not a row-geometry issue;
  closing it needs a better final step (or a segmented carry relation) in
  `emit_terminal_bound.py` — out of W4's doc/test scope.  **Handed to the
  coordinator / W5 foundation line.**  The partial mapping (0..3) remains the
  deliberate, documented boundary; no proof failure is turned into a skip.

### W4 data fixes

- `tests/baseline_summary.json`: added `reconciliation` (denominator 339 ↔ 64
  records ↔ 20 not-run ↔ 15 history), `environment.source_sha_note`, a corrected
  top-level `note`, and filled `meta.search_seconds`/`meta.lean_seconds` for all
  12 signed/fixed whole-word records from the preserved `d3-w-*`/`d3-wp-*`
  `word-report.json` artifacts.
- The 15 history-only records lack `jobs`/`cpus` because they were recorded by an
  earlier `case_meta` that did not include those keys and were not re-run; ids are
  listed under `reconciliation.history_only_meta_missing_jobs_cpus`.

Final sign-off (`--update-baseline` into `tests/baseline.json`) is the
coordinator's action.  `tests/baseline.json` was **not** overwritten during this
measurement.
