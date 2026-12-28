# M5 G: the numeric layer of the candidate-discovery port.
#
#   Eigen      3.4.0  header-only          MPL2   -> dense/sparse + SVD least squares
#   HiGHS      1.12.0                     MIT    -> continuous LP + MIP
#
# On the verification host HiGHS is unpacked from a pinned .deb package into a
# local sysroot by scripts/fetch_m5_deps.sh and located via the cache variable
# AFFINITY_ENGINE_NUMERIC_SYSROOT (or the M5_NUMERIC_SYSROOT environment
# variable); without a sysroot the system copy is used.  The least-squares step
# is Eigen's own SVD (no LAPACKE / OpenBLAS), so HiGHS is the only shipped
# numeric library.
#
# The numerics are exported as imported targets (AffinityEngine::m5_highs), so
# the installed AffinityEngine link interface carries relocatable target names
# rather than absolute library paths.  The soname-named artefact is shipped
# inside the SDK package and the consumer-side imported target is (re)defined by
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
    if(EXISTS "${_ae_lib}/libhighs.so")
        set(M5_HIGHS_LIBRARY "${_ae_lib}/libhighs.so")
    else()
        find_library(M5_HIGHS_LIBRARY NAMES highs)
    endif()
else()
    find_library(M5_HIGHS_LIBRARY NAMES highs)
endif()

if(NOT M5_HIGHS_LIBRARY)
    message(FATAL_ERROR "M5 numeric dependency not found: M5_HIGHS_LIBRARY; run scripts/fetch_m5_deps.sh and set AFFINITY_ENGINE_NUMERIC_SYSROOT")
endif()

# The soname-named artefact the SDK ships with and the loader resolves at
# runtime (a shared dependency's NEEDED entry is its soname, not the path the
# consumer linked against).
get_filename_component(M5_HIGHS_REALPATH "${M5_HIGHS_LIBRARY}" REALPATH)
set(M5_NUMERIC_SHIP_DIR "${CMAKE_INSTALL_LIBDIR}/affinity_engine/numerics")
set(M5_HIGHS_SONAME "libhighs.so.1")

# Imported target, so the exported AffinityEngine target references this name
# (redefined by the package config) rather than an absolute path.
add_library(AffinityEngine::m5_highs SHARED IMPORTED GLOBAL)
set_target_properties(AffinityEngine::m5_highs PROPERTIES
    IMPORTED_LOCATION "${M5_HIGHS_LIBRARY}"
    IMPORTED_SONAME "${M5_HIGHS_SONAME}")

set(M5_NUMERIC_LIBRARIES
    "AffinityEngine::m5_highs")
message(STATUS "M5 numerics: sysroot='${AFFINITY_ENGINE_NUMERIC_SYSROOT}' libs='${M5_NUMERIC_LIBRARIES}'")
