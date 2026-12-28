# M5 deps phase2: vendored, version-locked third-party dependencies.
#
# Every dependency is a committed upstream release tarball under
# deps/<name>/ (with VERSION + source.json carrying the URL and SHA-256).  This
# subdirectory extracts and builds them into a single vendored prefix
# (${CMAKE_CURRENT_BINARY_DIR}/prefix) as *static + PIC* artefacts, so the C++
# library links no system GMP/Eigen/HiGHS and no numeric sysroot:
#
#   eigen   header-only (extracted; no build)
#   gmp     autotools .configure (static, --with-pic --enable-cxx)
#   highs   CMake           (static, examples/tests/zlib/threads off)
#   cadical ./configure     (static, -fPIC)
#   zstd    lib/Makefile    (static single-file libzstd.a, -fPIC)
#
# The build steps are single-core (-j1) throughout (M5 deps single-core rule).
include(ExternalProject)
include(GNUInstallDirs)

set(M5_DEPS_ROOT "${CMAKE_CURRENT_SOURCE_DIR}")
set(M5_DEPS_PREFIX "${CMAKE_CURRENT_BINARY_DIR}/prefix")
# Visible to cpp/, which ships the static archives inside the SDK.
set(M5_DEPS_PREFIX "${M5_DEPS_PREFIX}" PARENT_SCOPE)
# The imported targets below declare these directories as INTERFACE include dirs
# (M5Deps::highs also needs the highs/ internal path and M5Deps::cadical the
# cadical/ path).  CMake's generate step rejects INTERFACE_INCLUDE_DIRECTORIES
# that do not exist yet, so create them here at configure time before the
# ExternalProject install steps populate them on the first build.
file(MAKE_DIRECTORY "${M5_DEPS_PREFIX}/include" "${M5_DEPS_PREFIX}/lib"
     "${M5_DEPS_PREFIX}/include/highs" "${M5_DEPS_PREFIX}/include/cadical")

# ---------------------------------------------------------------------------
# Eigen 3.4.0 (header-only): extract at configure time and expose an interface
# target.  No public header exposes Eigen (M5 P1.3), so it stays build-local.
# ---------------------------------------------------------------------------
set(M5_DEPS_EIGEN_SRC "${CMAKE_CURRENT_BINARY_DIR}/eigen-src")
if(NOT EXISTS "${M5_DEPS_EIGEN_SRC}/eigen-3.4.0/Eigen/Core")
    file(ARCHIVE_EXTRACT
        INPUT "${M5_DEPS_ROOT}/eigen/eigen-3.4.0.tar.gz"
        DESTINATION "${M5_DEPS_EIGEN_SRC}")
endif()

add_library(M5Deps::eigen INTERFACE IMPORTED GLOBAL)
set_target_properties(M5Deps::eigen PROPERTIES
    INTERFACE_INCLUDE_DIRECTORIES "${M5_DEPS_EIGEN_SRC}/eigen-3.4.0")

# ---------------------------------------------------------------------------
# GMP / GMPXX 6.3.0 (autotools).  GCC 15 defaults to C23, under which the 6.3.0
# configure reliability probe no longer compiles; pin the C/C++ dialects it was
# written for.  --with-pic keeps the objects PIC so they can enter the phase4
# shared library.
# ---------------------------------------------------------------------------
ExternalProject_Add(m5_ep_gmp
    URL "file://${M5_DEPS_ROOT}/gmp/gmp-6.3.0.tar.xz"
    URL_HASH SHA256=a3c2b80201b89e68616f4ad30bc66aee4927c3ce50e33929ca819d5c43538898
    DOWNLOAD_EXTRACT_TIMESTAMP TRUE
    CONFIGURE_COMMAND ${CMAKE_COMMAND} -E env
        "CFLAGS=-O2 -std=gnu17"
        "CXXFLAGS=-O2 -std=gnu++17 -fPIC"
        <SOURCE_DIR>/configure
        --prefix=${M5_DEPS_PREFIX}
        --enable-static --disable-shared --with-pic --enable-cxx
    BUILD_COMMAND ${CMAKE_MAKE_PROGRAM} -j1
    INSTALL_COMMAND ${CMAKE_MAKE_PROGRAM} install
    UPDATE_COMMAND "")

# ---------------------------------------------------------------------------
# HiGHS 1.12.0 (CMake, static).  Optional surfaces off; default multithreading
# disabled (single-core rule).
# ---------------------------------------------------------------------------
ExternalProject_Add(m5_ep_highs
    URL "file://${M5_DEPS_ROOT}/highs/highs-1.12.0.tar.gz"
    URL_HASH SHA256=cd0daddaca57e66b55524588d715dc62dcee06b5ab9ad186412dc23bc71ae342
    DOWNLOAD_EXTRACT_TIMESTAMP TRUE
    CMAKE_ARGS
        -DCMAKE_C_COMPILER=gcc -DCMAKE_CXX_COMPILER=g++
        -DCMAKE_BUILD_TYPE=Release
        -DBUILD_SHARED_LIBS=OFF
        -DBUILD_CXX=ON -DBUILD_CXX_EXE=OFF
        -DBUILD_TESTING=OFF -DBUILD_EXAMPLES=OFF
        -DZLIB=OFF -DFAST_BUILD=ON
        -DHIGHS_NO_DEFAULT_THREADS=ON
        -DCMAKE_POSITION_INDEPENDENT_CODE=ON
        -DCMAKE_INSTALL_PREFIX=${M5_DEPS_PREFIX}
    BUILD_COMMAND ${CMAKE_COMMAND} --build <BINARY_DIR> -j 1
    INSTALL_COMMAND ${CMAKE_COMMAND} --install <BINARY_DIR>
    UPDATE_COMMAND "")

# ---------------------------------------------------------------------------
# CaDiCaL 2.1.3 (./configure + make).  No upstream install target; a helper
# script copies libcadical.a and the public headers into the prefix.
# ---------------------------------------------------------------------------
ExternalProject_Add(m5_ep_cadical
    URL "file://${M5_DEPS_ROOT}/cadical/cadical-rel-2.1.3.tar.gz"
    URL_HASH SHA256=abfe890aa4ccda7b8449c7ad41acb113cfb8e7e8fbf5e49369075f9b00d70465
    DOWNLOAD_EXTRACT_TIMESTAMP TRUE
    BUILD_IN_SOURCE TRUE
    CONFIGURE_COMMAND ${CMAKE_COMMAND} -E env
        "CXXFLAGS=-fPIC"
        <SOURCE_DIR>/configure
    BUILD_COMMAND ${CMAKE_MAKE_PROGRAM} -j1 -C <SOURCE_DIR>/build libcadical.a
    INSTALL_COMMAND ${CMAKE_COMMAND}
        -DSRC=<SOURCE_DIR> -DPREFIX=${M5_DEPS_PREFIX}
        -P ${M5_DEPS_ROOT}/install_cadical.cmake
    UPDATE_COMMAND "")

# ---------------------------------------------------------------------------
# zstd 1.5.7 (lib/Makefile, single-file static libzstd.a).  Locked to the host
# release so the proof compression bytes match the reference `zstd` CLI.
# ---------------------------------------------------------------------------
ExternalProject_Add(m5_ep_zstd
    URL "file://${M5_DEPS_ROOT}/zstd/zstd-1.5.7.tar.gz"
    URL_HASH SHA256=37d7284556b20954e56e1ca85b80226768902e2edabd3b649e9e72c0c9012ee3
    DOWNLOAD_EXTRACT_TIMESTAMP TRUE
    BUILD_IN_SOURCE TRUE
    CONFIGURE_COMMAND ""
    BUILD_COMMAND ${CMAKE_MAKE_PROGRAM} -j1 -C <SOURCE_DIR>/lib libzstd.a "CFLAGS=-O2 -fPIC"
    INSTALL_COMMAND ${CMAKE_COMMAND}
        -DSRC=<SOURCE_DIR> -DPREFIX=${M5_DEPS_PREFIX}
        -P ${M5_DEPS_ROOT}/install_zstd.cmake
    UPDATE_COMMAND "")

# ---------------------------------------------------------------------------
# Vendored imported targets consumed by the C++ library.  The STATIC archives
# live in the vendored prefix; GMP/HiGHS/zstd/cadical are PIC static libraries
# so a later shared lib can absorb them (M5 deps phase4).
# ---------------------------------------------------------------------------
add_library(M5Deps::gmp STATIC IMPORTED GLOBAL)
set_target_properties(M5Deps::gmp PROPERTIES
    IMPORTED_LOCATION "${M5_DEPS_PREFIX}/lib/libgmp.a"
    INTERFACE_INCLUDE_DIRECTORIES "${M5_DEPS_PREFIX}/include")

add_library(M5Deps::gmpxx STATIC IMPORTED GLOBAL)
set_target_properties(M5Deps::gmpxx PROPERTIES
    IMPORTED_LOCATION "${M5_DEPS_PREFIX}/lib/libgmpxx.a"
    INTERFACE_INCLUDE_DIRECTORIES "${M5_DEPS_PREFIX}/include"
    INTERFACE_LINK_LIBRARIES "M5Deps::gmp")

add_library(M5Deps::highs STATIC IMPORTED GLOBAL)
set_target_properties(M5Deps::highs PROPERTIES
    IMPORTED_LOCATION "${M5_DEPS_PREFIX}/lib/libhighs.a"
    # highs/interfaces/highs_c_api.h includes internal "lp_data/..." paths, so
    # both the header root and its highs/ subdirectory must be on the path.
    INTERFACE_INCLUDE_DIRECTORIES "${M5_DEPS_PREFIX}/include;${M5_DEPS_PREFIX}/include/highs")

add_library(M5Deps::cadical STATIC IMPORTED GLOBAL)
set_target_properties(M5Deps::cadical PROPERTIES
    IMPORTED_LOCATION "${M5_DEPS_PREFIX}/lib/libcadical.a"
    INTERFACE_INCLUDE_DIRECTORIES "${M5_DEPS_PREFIX}/include/cadical")

add_library(M5Deps::zstd STATIC IMPORTED GLOBAL)
set_target_properties(M5Deps::zstd PROPERTIES
    IMPORTED_LOCATION "${M5_DEPS_PREFIX}/lib/libzstd.a"
    INTERFACE_INCLUDE_DIRECTORIES "${M5_DEPS_PREFIX}/include")

# A single ordering target: anything that links the vendored archives must wait
# for every ExternalProject to finish producing them.
add_custom_target(m5_vendored_deps DEPENDS
    m5_ep_gmp m5_ep_highs m5_ep_cadical m5_ep_zstd)

message(STATUS "M5 deps: vendored prefix '${M5_DEPS_PREFIX}' (eigen/gmp/highs/cadical/zstd; static+PIC)")
