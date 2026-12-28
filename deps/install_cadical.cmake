# Install the CaDiCaL static library and its public headers into the vendored
# prefix.  CaDiCaL has no `install` target of its own (M5 deps phase2).
# Invoked as:  cmake -DSRC=<cadical source dir> -DPREFIX=<prefix> -P install_cadical.cmake
if(NOT DEFINED SRC OR NOT DEFINED PREFIX)
  message(FATAL_ERROR "install_cadical.cmake needs -DSRC=<dir> and -DPREFIX=<dir>")
endif()

file(MAKE_DIRECTORY "${PREFIX}/include/cadical" "${PREFIX}/lib")
file(COPY "${SRC}/build/libcadical.a" DESTINATION "${PREFIX}/lib")

file(GLOB cadical_headers "${SRC}/src/*.hpp" "${SRC}/src/*.h")
if(cadical_headers)
  file(COPY ${cadical_headers} DESTINATION "${PREFIX}/include/cadical")
endif()

message(STATUS "install_cadical: ${SRC}/build/libcadical.a -> ${PREFIX}/lib")
