
####### Expanded from @PACKAGE_INIT@ by configure_package_config_file() #######
####### Any changes to this file will be overwritten by the next CMake run ####
####### The input file was AffinityEngineConfig.cmake.in                            ########

get_filename_component(PACKAGE_PREFIX_DIR "${CMAKE_CURRENT_LIST_DIR}/../../../" ABSOLUTE)

macro(set_and_check _var _file)
  set(${_var} "${_file}")
  if(NOT EXISTS "${_file}")
    message(FATAL_ERROR "File or directory ${_file} referenced by variable ${_var} does not exist !")
  endif()
endmacro()

macro(check_required_components _NAME)
  foreach(comp ${${_NAME}_FIND_COMPONENTS})
    if(NOT ${_NAME}_${comp}_FOUND)
      if(${_NAME}_FIND_REQUIRED_${comp})
        set(${_NAME}_FOUND FALSE)
      endif()
    endif()
  endforeach()
endmacro()

####################################################################################

include(CMakeFindDependencyMacro)

# Every package whose imported target the exported AffinityEngine link interface
# references must be found here, or find_package(AffinityEngine) fails in the
# consumer at generate time (M5 line H exported Eigen3::Eigen as PUBLIC; M5 line
# J declares it).  Threads::Threads and the Eigen3 headers are provided by the
# system/find_package; gmp/gmpxx are bare system libraries.
find_dependency(Threads)
find_dependency(Eigen3)

# The candidate-discovery numerics (HiGHS / LAPACKE / OpenBLAS) ship inside the
# SDK under their sonames; redefine the imported targets the exported interface
# references relative to the package prefix so the package is relocatable (no
# absolute paths leak into AffinityEngineTargets.cmake).
set(_ae_numerics_dir "${PACKAGE_PREFIX_DIR}/lib/affinity_engine/numerics")

if(NOT TARGET AffinityEngine::m5_highs)
    add_library(AffinityEngine::m5_highs SHARED IMPORTED)
    set_target_properties(AffinityEngine::m5_highs PROPERTIES
        IMPORTED_LOCATION "${_ae_numerics_dir}/libhighs.so.1"
        IMPORTED_SONAME "libhighs.so.1")
endif()

if(NOT TARGET AffinityEngine::m5_openblas)
    add_library(AffinityEngine::m5_openblas SHARED IMPORTED)
    set_target_properties(AffinityEngine::m5_openblas PROPERTIES
        IMPORTED_LOCATION "${_ae_numerics_dir}/libopenblas.so.0"
        IMPORTED_SONAME "libopenblas.so.0")
endif()

if(NOT TARGET AffinityEngine::m5_lapacke)
    add_library(AffinityEngine::m5_lapacke STATIC IMPORTED)
    set_target_properties(AffinityEngine::m5_lapacke PROPERTIES
        IMPORTED_LOCATION "${_ae_numerics_dir}/liblapacke.a")
endif()

include("${CMAKE_CURRENT_LIST_DIR}/AffinityEngineTargets.cmake")

check_required_components(AffinityEngine)
