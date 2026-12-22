#----------------------------------------------------------------
# Generated CMake target import file for configuration "Release".
#----------------------------------------------------------------

# Commands may need to know the format version.
set(CMAKE_IMPORT_FILE_VERSION 1)

# Import target "AffinityEngine::affinity_engine" for configuration "Release"
set_property(TARGET AffinityEngine::affinity_engine APPEND PROPERTY IMPORTED_CONFIGURATIONS RELEASE)
set_target_properties(AffinityEngine::affinity_engine PROPERTIES
  IMPORTED_LINK_INTERFACE_LANGUAGES_RELEASE "CXX"
  IMPORTED_LOCATION_RELEASE "${_IMPORT_PREFIX}/lib/libaffinity_engine.a"
  )

list(APPEND _cmake_import_check_targets AffinityEngine::affinity_engine )
list(APPEND _cmake_import_check_files_for_AffinityEngine::affinity_engine "${_IMPORT_PREFIX}/lib/libaffinity_engine.a" )

# Commands beyond this point should not need to know the version.
set(CMAKE_IMPORT_FILE_VERSION)
