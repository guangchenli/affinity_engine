# M5 deps phase2 — vendored, version-locked dependencies

Every C++ runtime dependency that used to come from the system or from a
numeric sysroot is now a **committed upstream release tarball** under
`deps/<name>/`, built **static + PIC** from source into a single vendored prefix
by `deps/CMakeLists.txt` (single-core, `-j1`).  A subdirectory holds:

- `VERSION`     — the pinned version string;
- `source.json` — source URL, upstream tag, SHA-256, licence, artifacts and the
  exact build recipe;
- the release tarball itself.

`deps/CMakeLists.txt` extracts and builds each dependency (checking the
committed SHA-256) and exposes imported targets `M5Deps::{eigen,gmp,gmpxx,highs,cadical,zstd}` consumed
by `cpp/`:

| Dependency | Version | Upstream URL | SHA-256 | Licence | Build |
| --- | --- | --- | --- | --- | --- |
| GMP / GMPXX | 6.3.0 | `https://gmplib.org/download/gmp/gmp-6.3.0.tar.xz` | `a3c2b80201b89e68616f4ad30bc66aee4927c3ce50e33929ca819d5c43538898` | LGPLv3+ / GPLv2+ | autotools: `./configure --enable-static --disable-shared --with-pic --enable-cxx` |
| HiGHS | 1.12.0 | `https://github.com/ERGO-Code/HiGHS` tag `v1.12.0` | `cd0daddaca57e66b55524588d715dc62dcee06b5ab9ad186412dc23bc71ae342` | MIT | CMake: `BUILD_SHARED_LIBS=OFF BUILD_CXX_EXE=OFF BUILD_TESTING=OFF BUILD_EXAMPLES=OFF ZLIB=OFF FAST_BUILD=ON HIGHS_NO_DEFAULT_THREADS=ON CMAKE_POSITION_INDEPENDENT_CODE=ON` |
| Eigen | 3.4.0 | `https://gitlab.com/libeigen/eigen/-/archive/3.4.0/eigen-3.4.0.tar.gz` | `8586084f71f9bde545ee7fa6d00288b264a2b7ac3607b974e54d13e7162c1c72` | MPL2 | header-only |
| CaDiCaL | 2.1.3 | `https://github.com/arminbiere/cadical` tag `rel-2.1.3` | `abfe890aa4ccda7b8449c7ad41acb113cfb8e7e8fbf5e49369075f9b00d70465` | MIT | `CXXFLAGS=-fPIC ./configure` then `make -C build libcadical.a` |
| zstd | 1.5.7 | `https://github.com/facebook/zstd` tag `v1.5.7` | `37d7284556b20954e56e1ca85b80226768902e2edabd3b649e9e72c0c9012ee3` | BSD-3-Clause | `make -C lib libzstd.a CFLAGS='-O2 -fPIC'` (single-threaded) |

Notes.

- `gmplib.org` is unreachable from the verification host; the identical release
  is fetched from the GNU mirror `https://ftp.gnu.org/gnu/gmp/gmp-6.3.0.tar.xz`
  (recorded as `mirror` in `gmp/source.json`).  The committed tarball and its
  SHA-256 are the source of truth, so the URL is provenance only.
- GMP 6.3.0 is the source release matching the host ABI `libgmp.so.10.5.0`
  (64-bit limbs).  GCC 15 defaults to the C23 dialect, under which GMP 6.3.0's
  `configure` reliability probe no longer compiles; the build pins
  `CFLAGS=-std=gnu17` / `CXXFLAGS=-std=gnu++17`.  This is baked into
  `deps/CMakeLists.txt`.
- zstd is locked to **1.5.7** (the host `zstd` / `libzstd.so.1.5.7` release) so
  the phase3 in-process compression reproduces the reference CLI byte-for-byte.
- CaDiCaL and zstd have no upstream install target / CMake install; small helper
  scripts (`deps/install_cadical.cmake`, `deps/install_zstd.cmake`) copy their
  static archive and public headers into the vendored prefix.
- Only GMP/GMPXX, Eigen and HiGHS are linked by the phase2 library; CaDiCaL and
  libzstd are built here and linked in phase3.
- `scripts/fetch_m5_deps.sh` and the `AFFINITY_ENGINE_NUMERIC_SYSROOT` cache
  variable are superseded: the numeric sysroot is no longer used.
