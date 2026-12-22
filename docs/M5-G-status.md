# M5 G status — port candidate discovery / fitting to C++

Branch: `guangchenli/m5-candidates` (this worktree). Base: `docs/M5-plan.md`
P2 (item 2) and P2.1 checkpoint “样本 → 候选”, the P1.1 numerical selection
(Eigen / LAPACKE+OpenBLAS / HiGHS), and `docs/M5-P2-status.md` §5.1/§5.2, which
recorded the LP/MILP/OMP candidate layer as the remaining Python front end.
Single core throughout: `--jobs 1`, `AFFINITY_ENGINE_CPUS=1`, no `taskset`.

## 1. What changed

The candidate front end (`search/run_carry_discovery.py` →
`search/fit_sparse_carry_ranked.py` → `search/find_bracket.py`) is now executed
in-process by the C++ library and produces the same `candidate-roster.json`.

### 1.1 New internal module `affinity_engine::detail::candidates`

`cpp/include/affinity_engine/detail/candidates.hpp` +
`cpp/src/candidates.cpp`:

- **Sampling** — `detail::PyRandom` (`cpp/include/affinity_engine/detail/
  pyrng.hpp`, `cpp/src/pyrng.cpp`) is a byte-exact re-implementation of CPython
  `random.Random`: MT19937 with `init_by_array` seeding from the integer's
  little-endian key words and the `getrandbits` word assembly. `search::
  make_points` now draws its random tail from it, so the C++ fitter trains and
  validates on the **same** sample vectors as the Python roster (the P1.1
  “different generator” caveat is resolved for this path and pinned by a golden
  oracle).
- **Signature set** — `bits(n, ga, points)` as `BitVec` truth tables, the
  `u`/`mask`/`support` arrays, literal complement and arrival (`carry_*`).
- **Prefix bound** — `prefix_carry_is_zero` (`carry_bound.py`), still preferred
  over any sample-only fit.
- **Local LP fit** — `fit_sparse_carry_ranked.local_fit`: exact affine equalities
  `W x = y[:L]`, free offset, Dantzig dual simplex, integer-exact replay.
- **OMP + greedy integer** — column centering, correlation ranking
  (`np.argsort(-x, kind='stable')`), the DGELSD least-squares step, the integer
  rescue and the `max_l1` / `max_coeff` budget.
- **MILP fit** — split `+X/-X` model, three growing-selected-row turns and the
  `node_limit=1` root rescue, exactly the `fit_sparse_carry_ranked.py` structure.
- **find_bracket** — the 640/8192-sample two-set regression, the 18-step OMP
  bracket and the 4-round MILP with the stress-row refinement.
- **run_carry_discovery** — the width split, the mid/grid interval passes, the
  adaptive and gap retries, and the roster assembly
  (`input_sha256`/identity/`status_by_job`/`exact`)/`interval`/`qualification`).

### 1.2 Driver

`cpp/tools/ae_discover.cpp` (`ae-discover`) runs the whole discovery over a
Python-built frontier package (`original.aig`, `augmented.aig`,
`weighted-frontiers.json`, `summary.json`) and writes `candidate-roster.json`.
Not installed; the public library stays entry-point free.

### 1.3 Numerical dependencies (P1.1 rows now wired)

| Python | C++ | Call site |
| --- | --- | --- |
| `numpy` linalg / `packbits` | Eigen dense (`MatrixXd`, `Matrix<long long>`) and sparse (`SparseMatrix<double, ColMajor/RowMajor>`) | OMP, fit assembly |
| `numpy.linalg.lstsq(rcond=None)` | LAPACKE `DGELSD` (`rcond = max(m,n)*eps`) | OMP basis |
| `scipy.optimize.linprog` | HiGHS continuous LP (`presolve`, dual simplex, Dantzig pivot, `simplex_iteration_limit`) | local fit |
| `scipy.optimize.milp` | HiGHS MIP (`mip_max_nodes`, `mip_rel_gap=0`, `random_seed=0`) | fit / bracket |

`cpp/cmake/AffinityEngineNumerics.cmake` and `scripts/fetch_m5_deps.sh` stage the
pinned host packages (no root) into a local sysroot; every `.deb` is verified
against a recorded SHA-256.

| Package | Version | SHA-256 |
| --- | --- | --- |
| libhighs1 / libhighs-dev | 1.12.0+ds1-3ubuntu1 | `2ef189bc…1996fd` / `10aff864…3f1f282` |
| liblapacke / liblapacke-dev | 3.12.1-7ubuntu1 | `8253a8d6…6b31f` / `275844f2…7de8e` |
| libopenblas0-pthread / -dev | 0.3.32+ds-5 | `50b0ff9c…d1d48` / `437e836…1e3e` |

Eigen 3.4.0 is the system header-only package. LAPACKE is linked **static** so a
single provider (OpenBLAS) satisfies both the `DGELSD` calls and BLAS, avoiding
the two-BLAS hazard of P1.2.

## 2. Determinism budget (P3 root cause)

Every solver call is bounded by **node count / iteration count** and a **fixed
seed**, never by wall clock:

- LP: `simplex_iteration_limit = 100000`, `simplex_dual_edge_weight_strategy =
  Dantzig`, no `time_limit`.
- MIP: `mip_max_nodes = {4000 exact, 8000 retry, 4000 bracket}`, `mip_rel_gap =
  0`, `random_seed = 0`, no `time_limit`.
- Sampling seed and the OMP step count are explicit (`budget.omp_steps`).

The candidate set is therefore independent of the clock and of host cores. Two
cold runs produce a **byte-identical** roster (see §4).

## 3. P2.1 checkpoint “samples → candidates”

| Property (plan P2.1) | This cut |
| --- | --- |
| Special vectors + `make_points` (`2 + 2n >= dim` fills all-random) | Ported; random tail now byte-reproducible (`PyRandom`), pinned by `candidates.json` |
| Exact candidate sample error zero | Enforced: every `exact` record has `errors == 0` |
| Interval candidate training **and** stress error zero | Enforced before an interval entry is emitted |
| Fit offset minus one (`run_carry_discovery`) | Interval `offset = fit.offset - 1` |
| Seeds / tolerances / tie order / actual choice | Recorded per run (`--exact-nodes/--retry-nodes/--bracket-nodes/--lp-iterations`, `random_seed=0`, stable sorts) |

## 4. Verification performed (this worktree)

```bash
scripts/fetch_m5_deps.sh /tmp/opencode/m5deps/root          # pinned .debs, SHA-256 checked
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release \
  -DAFFINITY_ENGINE_BUILD_TESTS=ON -DAFFINITY_ENGINE_BUILD_TOOLS=ON \
  -DAFFINITY_ENGINE_BUILD_AUDIT=OFF \
  -DAFFINITY_ENGINE_NUMERIC_SYSROOT=/tmp/opencode/m5deps/root
cmake --build build -j1                                     # single core
(cd build && ctest --output-on-failure)                     # 9/9 (incl. candidates_golden)
PYTHONPATH=search python3 -m unittest discover -s tests/schema   # 170 OK, 40 skipped
cmake --install build --prefix /tmp/opencode/ae_inst        # export carries the numerics
```

Candidate-roster differential (`scripts/m5_g_candidate_diff.py`) on two
representative frozen frontier packages — Python `run_carry_discovery.py` vs
C++ `ae-discover`, both `--jobs 1`:

| Case | exact (cut, method, evidence) | interval (cut, offset) | result |
| --- | --- | --- | --- |
| `mac/mac-u-2x3-c4` simple 2×3+C4, bit 5 | (1,·,alias) (2,local-lp,affine) (3,local-lp,affine) (4,local-lp,affine) (5,·,alias) | (3,1) (4,0) | **PASS** |
| `unsigned_mult_partial_out/simple-area-p8` simple 32×32, bit 8 | (1,prefix-bound,prefix-bound) (2–4,·,alias) (5–8,·,affine) | (4,0) (5,0) (6,1) | **PASS** |

The differential is semantic by design (the plan does not require identical
candidate bytes): the exact cut/method/evidence set, the interval `(cut, offset)`
set, the qualification and the identity hashes must agree; every exact record must
be sample-exact and every interval record bracket-only. Two accepted deviations
are reported, never failed, because both sides are zero-sample-error solutions
of the same LP/MILP model:

- `mac-u-2x3-c4` exact cut 4: `[[130,-1],[132,1]]` (Python) vs
  `[[134,-1],[140,1]]` (C++) — alternate optimum (degenerate reduced LP).
- `simple-area-p8` exact cut 6: `[[378,1],[380,1],[386,-1],[406,-1]]` vs
  `[[204,1],[382,1],[386,-1],[406,-1]]` — alternate MILP incumbent.

Determinism evidence:

```bash
build/cpp/ae-discover examples/mac/mac-u-2x3-c4.aig FRONTIER --out /tmp/det1
build/cpp/ae-discover examples/mac/mac-u-2x3-c4.aig FRONTIER --out /tmp/det2
sha256(candidate-roster.json)  run1 = run2 = fd672aaf6de396dc…89fc8d99
```

## 5. Assumptions and deviations (uncertain points)

1. **HiGHS is driven through its stable C interface** (`interfaces/
   highs_c_api.h`) from the C++ adapter, not the C++ class API of the plan’s
   table. The C interface is ABI-stable, keeps the solver type out of every
   header (M5 P1.3) and avoids the template-assert mismatch between the
   assertions-on library build (`CMAKE_BUILD_TYPE "None"`) and our `-DNDEBUG`
   translation unit. The LP/MIP models, options and status mapping match
   `scipy` (`_linprog_highs` / `_milp`).
2. **Alternate sample-exact solutions.** The C++ and Python HiGHS builds are
   different versions and the reduced models are degenerate, so an occasional
   `exact`/`interval` record selects a different optimal basis. The roster stays
   semantically equivalent (§4). If byte-identical candidates are ever required,
   pin the same HiGHS and compare the raw incumbent.
3. **The frontier front end stays Python.** AIG signatures, Booth splice,
   repairs and column peel (`run_raw_frontier.py`) are unchanged; the differential
   pairs both candidate discoverers on one frozen frontier.
4. **Numerics are exported as absolute link items.** The installed
   `AffinityEngineTargets.cmake` carries the resolved HiGHS/LAPACKE/OpenBLAS
   paths (non-relocatable) plus an interface `-rpath`; Eigen stays a
   build-time-only include because no public header exposes it. A fully
   relocatable SDK would need `find_dependency` providers, deferred with the P5
   packaging.
5. **Not in scope here:** `carry_groups` / `recover_group_expression`, endpoint
   refinement and recovery (P2.3), the full L2 differential and E negatives.

## 6. Deferred

- `run_raw_frontier.py` and the compressors/recovery layer (line F).
- `carry_edges.Rewriter` group path (`carry_groups`) and endpoint refinement.
- A relocatable numeric export and the P5 packaging.
