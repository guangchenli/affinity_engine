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
# The numerics are exported as imported targets (AffinityEngine::m5_*), so the
# installed AffinityEngine link interface carries relocatable target names rather
# than absolute library paths.  The soname-named artefacts are shipped inside the
# SDK package and the consumer-side imported targets are (re)defined by
# AffinityEngineConfig.cmake relative to the package prefix.  Eigen stays a
# build-time local include because no public header exposes it (M5 P1.3).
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
if(AFFINITY_ENGINE_NUMERIC_SYSROOT)
    set(_ae_inc "${AFFINITY_ENGINE_NUMERIC_SYSROOT}/usr/include")
    set(_ae_lib "${AFFINITY_ENGINE_NUMERIC_SYSROOT}/usr/lib/${_ae_arch}")
    list(APPEND M5_NUMERIC_INCLUDE_DIRS "${_ae_inc}" "${_ae_inc}/highs")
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

# The soname-named artefacts the SDK ships with and the loader resolves at
# runtime (a shared dependency's NEEDED entry is its soname, not the path the
# consumer linked against).
get_filename_component(M5_HIGHS_REALPATH "${M5_HIGHS_LIBRARY}" REALPATH)
get_filename_component(M5_OPENBLAS_REALPATH "${M5_OPENBLAS_LIBRARY}" REALPATH)
get_filename_component(M5_LAPACKE_REALPATH "${M5_LAPACKE_LIBRARY}" REALPATH)
set(M5_NUMERIC_SHIP_DIR "${CMAKE_INSTALL_LIBDIR}/affinity_engine/numerics")
set(M5_HIGHS_SONAME "libhighs.so.1")
set(M5_OPENBLAS_SONAME "libopenblas.so.0")
set(M5_LAPACKE_SONAME "liblapacke.a")

# Imported targets, so the exported AffinityEngine target references these names
# (redefined by the package config) rather than absolute paths.
add_library(AffinityEngine::m5_highs SHARED IMPORTED GLOBAL)
set_target_properties(AffinityEngine::m5_highs PROPERTIES
    IMPORTED_LOCATION "${M5_HIGHS_LIBRARY}"
    IMPORTED_SONAME "${M5_HIGHS_SONAME}")

add_library(AffinityEngine::m5_openblas SHARED IMPORTED GLOBAL)
set_target_properties(AffinityEngine::m5_openblas PROPERTIES
    IMPORTED_LOCATION "${M5_OPENBLAS_LIBRARY}"
    IMPORTED_SONAME "${M5_OPENBLAS_SONAME}")

add_library(AffinityEngine::m5_lapacke STATIC IMPORTED GLOBAL)
set_target_properties(AffinityEngine::m5_lapacke PROPERTIES
    IMPORTED_LOCATION "${M5_LAPACKE_LIBRARY}")

set(M5_NUMERIC_LIBRARIES
    "AffinityEngine::m5_highs"
    "AffinityEngine::m5_lapacke"
    "AffinityEngine::m5_openblas")
message(STATUS "M5 numerics: sysroot='${AFFINITY_ENGINE_NUMERIC_SYSROOT}' libs='${M5_NUMERIC_LIBRARIES}'")
