# M5 P1 status — C++ public library and specification boundary

Branch: `guangchenli/m5-p1` (this worktree). Base plan: `docs/M5-plan.md` P1
(P1.1–P1.4) and the maintainer decision of 2026-12-21 to implement only the
"modification parts" without re-running the full P0/G1 remeasurement.

This report records what was delivered, how it was verified, the assumptions
made where the plan is open, and what is deliberately deferred to P2.

## 1. What changed

### 1.1 Public library and namespace isolation (P1.3)

- New public headers, installed:
  - `cpp/include/affinity_engine/version.hpp` — `AFFINITY_ENGINE_` version and
    Lean-naming macros (`AffinityEngine.End2End.mult` / `.mac` preserved).
  - `cpp/include/affinity_engine/types.hpp` — `Model`, `CertMode`, `Stage`,
    `Error`, `Result<T>`, `Request`, `CancelToken`, `Budget`, `RunConfig`,
    `SearchResult`, `UnauditedProof`.
  - `cpp/include/affinity_engine/engine.hpp` — `affinity_engine::Engine`.
- Internal headers under `cpp/include/affinity_engine/detail/`, **not installed**:
  `aig.hpp`, `affine.hpp`, `bitvec.hpp`, `io.hpp`, `json.hpp`, `sha256.hpp`,
  `spec.hpp`, `util.hpp`.
- The former `aiglean::` code was migrated: AIG entities live in
  `affinity_engine::detail::aig`, affine entities in
  `affinity_engine::detail::affine`. `search/affine_extract.cpp` call sites were
  updated; the removed files are `cpp/include/aiglean/`, `cpp/affine.cpp` and
  `cpp/file_io.cpp` (their content moved to `cpp/src/aig.cpp`,
  `cpp/src/affine.cpp`, `cpp/src/io.cpp`).
- Verify: `nm -C --defined-only libaffinity_engine.a` has no `aiglean::` symbol
  and no bare global project function; every project symbol carries the
  `affinity_engine` root namespace.

### 1.2 Interface draft and call sample (P1.4)

- `search` / `emit_proof` / `prove_unaudited` are wired with the frozen call
  shape (Request + RunConfig, cancellation, `Result<T>` error surface).
- `cpp/examples/minimal_consumer.cpp` depends on
  `<affinity_engine/engine.hpp>` only and compiles/links against
  `AffinityEngine::affinity_engine` (verified both in-tree and from an installed
  `find_package` consumer).
- The three operations validate the request and recompute the proof identity
  (`raw_sha256` + canonical `spec_sha256` + `spec_version`), then return a
  structured `Stage::Tool` / `Stage::Emit` error: the search and proof-emitter
  backends are M5 P2. Returning an error rather than a fake result keeps
  `lean_end_to_end` unclaimed by the library.

### 1.3 Build, install and golden differential (P1.1/P1.2)

- Top-level `CMakeLists.txt` + `cpp/CMakeLists.txt`: static library built with
  `-fPIC`, exported as `AffinityEngine::affinity_engine`, with
  `AffinityEngineConfig.cmake` / `AffinityEngineConfigVersion.cmake`.
- `cpp/tests/golden_diff.cpp` reads the frozen oracles in
  `tests/schema/golden/` and checks AIGER round-trip, affine coefficient
  rewrite + bounds, canonical spec bytes/hashes and the Python/C++ semantic
  differences. Registered as four CTest cases.
- `tests/schema/test_cpp_golden.py` is the Python side of the same
  differential: it runs the C++ binary when built (`AE_GOLDEN_DIFF` or the
  build tree) and skips otherwise, so `unittest` and CTest share one program.
- `scripts/build_affine.sh` still produces `./affine-extract` for the Python
  search, now compiling the migrated sources.

### 1.4 Implemented C++ components

- `detail::aig` — binary AIGER parse/encode (mirrors `search/aigio.py`), the
  structurally hashed `Builder` (`land/lor/lxor/full_adder/ripple/encode`), the
  cone and Tseitin DIMACS (mirrors `certify_sparse_carry.dimacs`).
- `detail::BitVec` — dynamic bitset, little bit order, pack/unpack.
- `detail::Json` — strict integer-only JSON reader (duplicate-key rejection,
  exact `mpz` integers) and Python-compatible canonical writer.
- `detail` — self-contained SHA-256 and hex.
- `detail::spec` — strict `InputSpec` / `WordSpec` / `AssumedSpec` parsing,
  canonical serialisation, SHA-256 identity and the legacy adapters
  (`legacy_unsigned`, `mac_unsigned`, `signed_mult`, `mac_signed`,
  `fixed_unsigned`) mirroring `input_spec.py` / `word_spec.py` /
  `assumed_spec.py`.
- `detail::affine` — the migrated exact local-affine matcher.

## 2. Verification performed (this worktree)

This worktree is pinned to a single CPU core; every build, test and harness run
uses one core (`cmake --build ... -j1`, no `--jobs >1`, `AFFINITY_ENGINE_CPUS`
left unset, no `taskset`). The commands below are recorded as run.

C++ build and golden differential (no full regression re-run, per the
maintainer note):

```bash
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build -j1                       # library, CLI, sample, tests
( cd build && ctest --output-on-failure )     # 4/4 golden tests pass
./build/cpp/affinity-minimal-consumer
cmake --install build --prefix /tmp/ae-install
```

Python differential skeleton and the affected golden suites:

```bash
AE_GOLDEN_DIFF="$PWD/build/cpp/tests/affinity-golden-diff" \
  PYTHONPATH=search python3 -m unittest tests.schema.test_cpp_golden -v
PYTHONPATH=search python3 -m unittest discover -s tests/schema -v   # 126 OK, 3 skipped
```

Clean consumer (installed package, no source tree):

```bash
# /tmp/ae-consumer with find_package(AffinityEngine) + AffinityEngine::affinity_engine
cmake -S /tmp/ae-consumer -B /tmp/ae-consumer/build -DCMAKE_PREFIX_PATH=/tmp/ae-install
cmake --build /tmp/ae-consumer/build && /tmp/ae-consumer/build/consumer
```

Results:

| Check | Expected | Observed |
| --- | --- | --- |
| CTest golden differential | 4/4 pass | 4/4 pass |
| `tests/schema` suite | 122 baseline + new, no regressions | 126 pass, 3 skipped |
| `nm` namespace check | no `aiglean::`, no bare global project symbol | as expected |
| Installed `find_package` consumer | builds and runs | builds and runs |

The CLI `./affine-extract` still builds via `scripts/build_affine.sh`.

## 3. Golden differential scope

`cpp/tests/golden_diff.cpp` validates, against the frozen Python oracles:

- `aiger_cases.json` — parse, gate/output equality and byte-exact re-encode.
- `affine_linear.json` — `add_literal` coefficient map and bounds, including
  the `-1` constant sentinel used by Python `linear()`.
- `legacy_fixtures.json` — canonical bytes and `spec_sha256` for all seven
  legacy adapters, plus the strict-loading negatives (unknown version, boolean
  version, explicit `"c": null`, duplicate key, out-of-order word map).
- `python_cpp_diff.json` — the C++ side of floor division, non-negative
  modulo, shifts wider than 64 bits, exact integers and exact JSON integer
  parsing, plus dynamic-bitset pack/unpack/popcount at widths 1/7/8/63/64/65.

## 4. Assumptions recorded (uncertain points)

1. **Request carries the specification as JSON text.** `Request` holds
   `aig_path` + `spec_json`; the kind (input/word/assumed) is sniffed by
   top-level keys. If the maintainer prefers a discriminated `Request` (or a
   parsed value type), this is a P1.4 interface change before the name freeze.
2. **Interface names provisional.** `search` / `emit_proof` /
   `prove_unaudited` and the `SearchResult` / `UnauditedProof` field names are
   the draft; frozen only after the first consumer passes.
3. **Backend stubs return structured errors** until P2, not synthetic results.
4. **Canonical JSON is ASCII by contract.** The writer escapes non-ASCII as
   `\u00XX` byte-wise; this is exact for every in-contract (ASCII) spec. A
   code-point-accurate non-ASCII path is only needed if a spec field can hold
   non-ASCII, which F2 excludes today.
5. **JSON integers are `mpz` exact**; fractional/exponent numbers are rejected
   outright rather than read through `double`. The receipt/integer bignum path
   is P2.
6. **SHA-256 is internal for now** (P1.1 step 1); OpenSSL EVP is the intended
   step-3 replacement behind the same `detail::sha256_hex` interface.
7. **`affine_extract.cpp` keeps its own `parse_sparse`** rather than switching
   to `detail::aig::Aig::parse`, to preserve byte-for-byte output for the
   existing Python-driven search. Unifying the two AIGER readers is a P2 item.
8. **`detail/` is not installed.** Tools/tests that need it are built in-tree;
   the installed consumer sees only the three public headers.

## 5. Deferred to P2 / later P1 steps

- Eigen / LAPACKE numerical layer; HiGHS LP/MIP; in-process CaDiCaL with
  certificate output, conflict cap, termination and the 512 MiB retry;
  libzstd streaming; OpenSSL EVP.
- The two M4 F2 artifact-level legacy profiles
  (`legacy_unsigned_summary`, `legacy_receipt_without_identity`) are reader
  behaviour on receipts/summaries, not the logic-spec boundary, and are
  implemented with the receipt store in P2.
- Search, carry discovery/refinement/recovery, terminal checks and the proof
  emitters themselves (P2/P4). Until then `search` and the emitters report a
  `Stage::Tool`/`Stage::Emit` error.
- `-fPIC` ASan/UBSan and LibFuzzer harnesses over AIGER/DIMACS/JSON/LRAT
  (P1.3/G3 follow-ups).

No maintainer decision in `docs/M5-plan.md` §7 was taken unilaterally here; the
compiler/ABI and audit-driver-language questions remain open as recorded there.
