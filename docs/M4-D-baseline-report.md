# M4 D2 baseline report — G6/G5/G8 evidence and candidate measurement

Line D (`m4-contract`), after `git merge --ff-only main` to `bd14b05`
(the integration gate reports 294 OK skipped=22).  This report is the candidate
measurement: the frozen `tests/baseline.json` is **not** overwritten; the
coordinator runs the final `--update-baseline` after sign-off.
`tests/baseline_summary.json` is written as a **candidate** (`"candidate": true`).

Environment (source SHA `bd14b05e9782a3bac6ccc65efe6eaf3c18d211ae`):

```
python 3.14.4  ·  Linux-7.0.0-43-generic-x86_64  ·  cpu_count 16  ·  RAM ~30.3 GiB
cadical /usr/bin/cadical  ·  lean /usr/bin/lean
```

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

Direct `run_word --aggregate` replays (per-case evidence):

| case | claim | bits audited / bit_count | aggregate theorem | status |
| --- | --- | --- | --- | --- |
| `word-s-2x2-full` | word | 4/4 | `Word.End2End.word` | audited |
| `word-s-2x3-full` | word | 5/5 | `Word.End2End.word` | audited |
| `word-s-2x2-c2-full` | word | 5/5 | `Word.End2End.wordMac` | audited |
| `word-s-2x3-c2-full` | word | 6/6 | `Word.End2End.wordMac` | audited |
| `word-s-fixed-2x3-full` | word | 5/5 | `Word.End2End.word` | audited |
| `word-s-fixed-c5-full` | word | 7/7 | `Word.End2End.wordMac` | audited |
| `word-s-2x2-partial` | conjunction | 3/3 | `Word.End2End.conjunction` | audited |
| `word-s-2x3-partial` | conjunction | 4/4 | `Word.End2End.conjunction` | audited |
| `word-s-2x2-c2-partial` | conjunction | 4/4 | `Word.End2End.conjunction` | audited |
| `word-s-2x3-c2-partial` | conjunction | 5/5 | `Word.End2End.conjunction` | audited |
| `word-s-fixed-2x3-partial` | conjunction | 4/4 | `Word.End2End.conjunction` | audited |
| `word-s-fixed-c5-partial` | conjunction | 6/6 | `Word.End2End.conjunction` | audited |

Per command: `python3 search/run_word.py examples/word/<case>.aig
examples/word/<case>.spec.json --out /tmp/… --aggregate --model simple --jobs 1
--cpus 4` (partial specs reuse the matching `-full` AIG).  Aggregate audit
index: `independently_audited = true`, `entry = Word.End2End`, `blocked = 0`;
axioms are `propext, Classical.choice, Quot.sound` plus the framework's
`*_native.native_decide.ax_*` stubs; **no `sorryAx`**.  Full words cover all W
bits including the highest carry; partial maps are `conjunction` only.

Unsigned/fixed controls (same suite): unsigned whole word, MAC c3/c4/c5, the
one-step `acc-next-u-4x4-a8` accumulation (`next_acc = A*B + acc_current`,
`Word.End2End.wordMac`), partial→`conjunction`, and the wrong result-bit mapping
refused (positive control passes).  **Blocked = 0.**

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
| `m4-signed-assumed-2x2-c2` | `End2EndAssuming.multAssuming` | 36.9 |
| `word-u-2x3-full` / `word-u-2x3-partial` | `Word.End2End.word` / `conjunction` | 91.5 / 63.5 |
| `acc-next-u-4x4-a8:po0` | `Word.End2End.wordMac` | 18.8 |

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

Every candidate record carries `meta` (bit, model, cert_mode, conflicts,
solver_seconds, recovery_rounds, jobs, cpus, search_seconds, lean_seconds from
`status.steps` and the Lean `proof_artifacts`), and the candidate document carries
the `environment` block (source SHA, python/cadical/lean, cpu_count, RAM,
thread counts).  `--cpus`/`--jobs` are passed through to the subprocess and read
back from the word report / status.

## Blockers / leftovers

1. **Signed/fixed whole word — resolved** by A4 (`6a1f487`): `resultNat_spec`
   now prefixes the generated `FreshRow` namespace under `--module-prefix`; every
   `word-s-*` case audits (G5 table above), audit-table blocked = 0.
2. `simple-area-p8:po0` needs a wall > the fast 180 s; full budget closes it
   (audited, `End2End.mult`) — a budget wart, not a regression.
3. E-specific "flipped augmented literal" negative control is exercised through
   the search's RUP re-certification (`frontier_augmented` whitelist) and the
   P6 LRAT-tamper golden; there is no dedicated checked-in test in main (noted).

Final sign-off (`--update-baseline` into `tests/baseline.json`) is the
coordinator's action.
