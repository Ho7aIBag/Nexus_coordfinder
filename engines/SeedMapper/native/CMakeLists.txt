cmake_minimum_required(VERSION 3.20)
project(nexus_seedmapper C)

if(NOT DEFINED CUBIOMES_ROOT)
  message(FATAL_ERROR "CUBIOMES_ROOT is required.")
endif()
file(TO_CMAKE_PATH "${CUBIOMES_ROOT}" CUBIOMES_ROOT)

if(NOT EXISTS "${CUBIOMES_ROOT}/biomes.h" OR
   NOT EXISTS "${CUBIOMES_ROOT}/generator.h")
  message(FATAL_ERROR "Invalid Cubiomes source directory.")
endif()

include(CheckCSourceCompiles)
set(CMAKE_REQUIRED_INCLUDES "${CUBIOMES_ROOT}")

check_c_source_compiles(
  "#include <biomes.h>\nint main(void) { int v = MC_26_4; return v == 0; }"
  NSM_HAS_MC_26_4
)

if(NOT NSM_HAS_MC_26_4)
  message(FATAL_ERROR "MC_26_4 support was not detected.")
endif()

file(GLOB_RECURSE CUBIOMES_SOURCES CONFIGURE_DEPENDS
  "${CUBIOMES_ROOT}/*.c"
)

set(FILTERED_SOURCES "")

foreach(src ${CUBIOMES_SOURCES})
  file(TO_CMAKE_PATH "${src}" normalized_src)

  get_filename_component(source_name "${src}" NAME)
  if(source_name STREQUAL "tests.c" OR
     source_name STREQUAL "xradv.c" OR
     normalized_src MATCHES "/tests/" OR
     normalized_src MATCHES "/benchmark/" OR
     normalized_src MATCHES "/mapview/" OR
     normalized_src MATCHES "/main\\.c$")
    continue()
  endif()

  list(APPEND FILTERED_SOURCES "${src}")
endforeach()

add_library(nexus_seedmapper SHARED
  nexus_seedmapper.c
  ${FILTERED_SOURCES}
)

target_include_directories(nexus_seedmapper PRIVATE "${CUBIOMES_ROOT}")
target_compile_features(nexus_seedmapper PRIVATE c_std_11)

if(MINGW)
  target_compile_options(nexus_seedmapper PRIVATE -O3 -fwrapv)
  target_link_options(nexus_seedmapper PRIVATE -static-libgcc)
  target_link_libraries(nexus_seedmapper PRIVATE m)
elseif(MSVC)
  message(FATAL_ERROR "Use MinGW-w64 for this build.")
elseif(UNIX)
  target_compile_options(nexus_seedmapper PRIVATE -O3 -fwrapv)
  target_link_libraries(nexus_seedmapper PRIVATE m)
endif()

set_target_properties(nexus_seedmapper PROPERTIES
  OUTPUT_NAME "nexus_seedmapper"
  PREFIX ""
  RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}"
  LIBRARY_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}"
)



