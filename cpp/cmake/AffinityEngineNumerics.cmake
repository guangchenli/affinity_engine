# M5 G: the numeric layer of the candidate-discovery port.
#
#   Eigen      3.4.0  header-only          MPL2
#   LAPACKE    3.12.1 (netlib, static)    BSD-3   -> DGELSD
#   OpenBLAS   0.3.32                     BSD-3   -> BLAS/LAPACK symbols
#   HiGHS      1.12.0                     MIT     -> continuous LP + MIP
#
# On the verification host these are unpacked from pinned .deb packages into a
# local sysroot by scripts/fetch_m5_deps.sh and located via the cache variable
# AFFINITY_ENGINE_NUMERIC_SYSROOT (or the M5_NUMERIC_SYSROOT environment
# variable); without a sysroot the system copies are used.  The LAPACKE *static*
# archive is preferred so a single BLAS/LAPACK provider (OpenBLAS) satisfies both
# the LAPACKE calls and the Eigen BLAS paths, avoiding the two-provider hazard of
# P1.2.
#
# This module exports variables (not targets): the installed AffinityEngine
# package must not depend on imported targets that a consumer cannot find, so
# the numerics are carried as absolute link items (non-relocatable, documented in
# docs/M5-G-status.md) plus an interface rpath.  Eigen stays a build-time local
# include because no public header exposes it (M5 P1.3).
include_guard(GLOBAL)

find_package(Eigen3 3.4 REQUIRED NO_MODULE)
get_target_property(EIGEN3_INCLUDE_DIRS Eigen3::Eigen INTERFACE_INCLUDE_DIRECTORIES)

if(NOT AFFINITY_ENGINE_NUMERIC_SYSROOT AND DEFINED ENV{M5_NUMERIC_SYSROOT})
    set(AFFINITY_ENGINE_NUMERIC_SYSROOT "$ENV{M5_NUMERIC_SYSROOT}")
endif()

set(_ae_arch "${CMAKE_LIBRARY_ARCHITECTURE}")
if(NOT _ae_arch)
    set(_ae_arch "x86_64-linux-gnu")
endif()

set(M5_NUMERIC_INCLUDE_DIRS "")
set(M5_NUMERIC_RPATH "")
if(AFFINITY_ENGINE_NUMERIC_SYSROOT)
    set(_ae_inc "${AFFINITY_ENGINE_NUMERIC_SYSROOT}/usr/include")
    set(_ae_lib "${AFFINITY_ENGINE_NUMERIC_SYSROOT}/usr/lib/${_ae_arch}")
    list(APPEND M5_NUMERIC_INCLUDE_DIRS "${_ae_inc}" "${_ae_inc}/highs")
    set(M5_NUMERIC_RPATH "${_ae_lib}")
    if(EXISTS "${_ae_lib}/liblapacke.a")
        set(M5_LAPACKE_LIBRARY "${_ae_lib}/liblapacke.a")
    else()
        find_library(M5_LAPACKE_LIBRARY NAMES lapacke)
    endif()
    if(EXISTS "${_ae_lib}/libopenblas.so")
        set(M5_OPENBLAS_LIBRARY "${_ae_lib}/libopenblas.so")
    else()
        find_library(M5_OPENBLAS_LIBRARY NAMES openblas)
    endif()
    if(EXISTS "${_ae_lib}/libhighs.so")
        set(M5_HIGHS_LIBRARY "${_ae_lib}/libhighs.so")
    else()
        find_library(M5_HIGHS_LIBRARY NAMES highs)
    endif()
else()
    find_library(M5_LAPACKE_LIBRARY NAMES lapacke)
    find_library(M5_OPENBLAS_LIBRARY NAMES openblas)
    find_library(M5_HIGHS_LIBRARY NAMES highs)
endif()

foreach(_lib M5_LAPACKE_LIBRARY M5_OPENBLAS_LIBRARY M5_HIGHS_LIBRARY)
    if(NOT ${_lib})
        message(FATAL_ERROR "M5 numeric dependency not found: ${_lib}; run scripts/fetch_m5_deps.sh and set AFFINITY_ENGINE_NUMERIC_SYSROOT")
    endif()
endforeach()

set(M5_NUMERIC_LIBRARIES "${M5_HIGHS_LIBRARY}" "${M5_LAPACKE_LIBRARY}" "${M5_OPENBLAS_LIBRARY}")
message(STATUS "M5 numerics: sysroot='${AFFINITY_ENGINE_NUMERIC_SYSROOT}' libs='${M5_NUMERIC_LIBRARIES}'")
