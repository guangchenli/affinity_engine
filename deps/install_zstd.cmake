# Install the zstd single-file static library and its public headers into the
# vendored prefix (M5 deps phase2).  Invoked as:
#   cmake -DSRC=<zstd source dir> -DPREFIX=<prefix> -P install_zstd.cmake
if(NOT DEFINED SRC OR NOT DEFINED PREFIX)
  message(FATAL_ERROR "install_zstd.cmake needs -DSRC=<dir> and -DPREFIX=<dir>")
endif()

file(MAKE_DIRECTORY "${PREFIX}/include" "${PREFIX}/lib")
file(COPY "${SRC}/lib/libzstd.a" DESTINATION "${PREFIX}/lib")

foreach(header zstd.h zdict.h zstd_errors.h)
  if(EXISTS "${SRC}/lib/${header}")
    file(COPY "${SRC}/lib/${header}" DESTINATION "${PREFIX}/include")
  endif()
endforeach()

message(STATUS "install_zstd: ${SRC}/lib/libzstd.a -> ${PREFIX}/lib")
