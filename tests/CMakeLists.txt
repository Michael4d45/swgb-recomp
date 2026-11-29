# Unit tests for swgb-recomp (L0).
#
# Built standalone without game data or lifted C:
#   Windows: cmake -S . -B build-units -G Ninja -DCMAKE_BUILD_TYPE=RelWithDebInfo -DSWGB_BUILD_HOSTS=OFF -DPCRECOMP=...
#   Linux:   cmake -S . -B build-units -G Ninja -DCMAKE_TOOLCHAIN_FILE=cmake/linux-i386.cmake -DSWGB_BUILD_HOSTS=OFF -DPCRECOMP=...
#   Run:     ctest --test-dir build-units --output-on-failure
#
# Target names intentionally start with unit_ (never swgb*) so tools/compile_hosts.sh's
# host target filter only selects swgb and swgbrecomp_cc objects.

get_filename_component(_swgb_pcrecomp "${PCRECOMP}" ABSOLUTE BASE_DIR "${CMAKE_SOURCE_DIR}")

set(_swgb_posix OFF)
if(CMAKE_SYSTEM_NAME STREQUAL "Linux" OR APPLE)
  set(_swgb_posix ON)
  set(_pc_rt_header "${_swgb_pcrecomp}/runtime/win32hle/win32hle.h")
  set(_pc_rt_inc "${_swgb_pcrecomp}/runtime/win32hle")
else()
  set(_pc_rt_header "${_swgb_pcrecomp}/runtime/native32/native32.h")
  set(_pc_rt_inc "${_swgb_pcrecomp}/runtime/native32")
endif()

if(NOT EXISTS "${_pc_rt_header}")
  message(FATAL_ERROR "missing pcrecomp runtime header ${_pc_rt_header} (set -DPCRECOMP=...)")
endif()

function(swgb_add_unit_test)
  cmake_parse_arguments(ARG "" "NAME" "SOURCES;DEFS;LIBS;ARGS;LINK_OPTS;OPTS" ${ARGN})
  set(_target "unit_${ARG_NAME}")
  set(_full_srcs "")
  foreach(_s IN LISTS ARG_SOURCES)
    set(_abs "${CMAKE_SOURCE_DIR}/${_s}")
    list(APPEND _full_srcs "${_abs}")
    if(_s STREQUAL "third_party/miniz/miniz.c")
      if(MSVC)
        set_source_files_properties("${_abs}" PROPERTIES COMPILE_OPTIONS "/w")
      else()
        set_source_files_properties("${_abs}" PROPERTIES COMPILE_OPTIONS "-w")
      endif()
    else()
      if(MSVC)
        set_source_files_properties("${_abs}" PROPERTIES COMPILE_OPTIONS "/W3;/wd4996")
      else()
        set_source_files_properties("${_abs}" PROPERTIES COMPILE_OPTIONS "-Wall;-Wno-unused-parameter")
      endif()
    endif()
  endforeach()

  add_executable(${_target} ${_full_srcs})
  target_include_directories(${_target} PRIVATE
    "${CMAKE_SOURCE_DIR}/src/runtime"
    "${CMAKE_SOURCE_DIR}/third_party/miniz"
    "${_pc_rt_inc}"
    "${_swgb_pcrecomp}/runtime/recomp32"
  )
  if(ARG_DEFS)
    target_compile_definitions(${_target} PRIVATE ${ARG_DEFS})
  endif()
  if(ARG_OPTS)
    target_compile_options(${_target} PRIVATE ${ARG_OPTS})
  endif()
  if(ARG_LIBS)
    target_link_libraries(${_target} PRIVATE ${ARG_LIBS})
  endif()
  if(MSVC)
    target_link_options(${_target} PRIVATE /INCREMENTAL:NO ${ARG_LINK_OPTS})
  elseif(ARG_LINK_OPTS)
    target_link_options(${_target} PRIVATE ${ARG_LINK_OPTS})
  endif()

  add_test(NAME "unit/${ARG_NAME}" COMMAND ${_target} ${ARG_ARGS})
  set_tests_properties("unit/${ARG_NAME}" PROPERTIES TIMEOUT 300)
endfunction()

if(_swgb_posix)
  set(_hle_defs SWGB_WIN32HLE RECOMP_LOCAL_REGS)
  if(CMAKE_SIZEOF_VOID_P EQUAL 4)
    list(APPEND _hle_defs RECOMP_FLAT_MEMORY)
  endif()

  swgb_add_unit_test(NAME coverage
    SOURCES tools/coverage_test.c src/runtime/coverage.c
    DEFS ${_hle_defs})
  swgb_add_unit_test(NAME inflate
    SOURCES tests/unit/inflate_test.c src/runtime/inflate.c third_party/miniz/miniz.c
    DEFS ${_hle_defs})
  swgb_add_unit_test(NAME films
    SOURCES tests/unit/films_test.c src/runtime/movie_core.c
    LIBS m)
  swgb_add_unit_test(NAME keys
    SOURCES tests/unit/keys_test.c src/runtime/keyscript.c
    LIBS pthread)
  swgb_add_unit_test(NAME profile
    SOURCES tests/unit/profile_test.c src/runtime/profile_core.c
    DEFS ${_hle_defs})
  swgb_add_unit_test(NAME cdaudio
    SOURCES tests/unit/cdaudio_test.c
    DEFS ${_hle_defs} "SWGB_TEST_DATA_DIR=\"${CMAKE_CURRENT_SOURCE_DIR}/data\""
    LIBS pthread m)
  swgb_add_unit_test(NAME faststart
    SOURCES tests/unit/faststart_test.c src/runtime/faststart.c
    DEFS ${_hle_defs})
  swgb_add_unit_test(NAME faststart_cc
    SOURCES tests/unit/faststart_test.c src/runtime/faststart.c
    DEFS ${_hle_defs} SWGB_CC)
  swgb_add_unit_test(NAME dplay_wire
    SOURCES tests/unit/dplay_wire_test.c src/runtime/dplay_wire.c)
else()
  set(_flat_defs RECOMP_FLAT_MEMORY RECOMP_LOCAL_REGS _CRT_SECURE_NO_WARNINGS)
  set(_crt_defs _CRT_SECURE_NO_WARNINGS)
  set(_high_link /BASE:0x00400000 /DYNAMICBASE:NO /FIXED)
  set(_gdi_libs user32 gdi32 d3d11 dxgi dxguid)

  swgb_add_unit_test(NAME scaler
    SOURCES tools/present_bench.c src/runtime/present.c src/runtime/scaler.c src/runtime/present_d3d.c
    OPTS "$<$<NOT:$<CONFIG:Debug>>:/O2>"
    LIBS ${_gdi_libs}
    ARGS --quick)
  swgb_add_unit_test(NAME present
    SOURCES tools/present_test.c src/runtime/present.c src/runtime/scaler.c src/runtime/present_d3d.c
    LIBS ${_gdi_libs})
  swgb_add_unit_test(NAME coverage
    SOURCES tools/coverage_test.c src/runtime/coverage.c
    DEFS ${_flat_defs}
    LIBS user32)
  swgb_add_unit_test(NAME resolve
    SOURCES tests/unit/resolve_test.c src/runtime/resolve.c
    DEFS ${_flat_defs}
    LIBS user32)
  swgb_add_unit_test(NAME inflate
    SOURCES tests/unit/inflate_test.c src/runtime/inflate.c third_party/miniz/miniz.c
    DEFS ${_flat_defs})
  swgb_add_unit_test(NAME pacing
    SOURCES tests/unit/pacing_test.c
    DEFS ${_flat_defs}
    LIBS user32 winmm
    LINK_OPTS ${_high_link})
  swgb_add_unit_test(NAME pacing_cc
    SOURCES tests/unit/pacing_test.c
    DEFS ${_flat_defs} SWGB_CC
    LIBS user32 winmm
    LINK_OPTS ${_high_link})
  swgb_add_unit_test(NAME smooth
    SOURCES tests/unit/smooth_test.c
    DEFS ${_flat_defs}
    LIBS user32 winmm
    LINK_OPTS ${_high_link})
  swgb_add_unit_test(NAME smooth_cc
    SOURCES tests/unit/smooth_test.c
    DEFS ${_flat_defs} SWGB_CC
    LIBS user32 winmm
    LINK_OPTS ${_high_link})
  swgb_add_unit_test(NAME films
    SOURCES tests/unit/films_test.c src/runtime/movie_core.c
    DEFS ${_crt_defs}
    LIBS user32 gdi32 winmm shlwapi)
  swgb_add_unit_test(NAME keys
    SOURCES tests/unit/keys_test.c src/runtime/keyscript.c
    DEFS ${_crt_defs}
    LIBS user32)
  swgb_add_unit_test(NAME reg_isolate
    SOURCES tests/unit/reg_isolate_test.c src/runtime/reg_isolate.c
    DEFS ${_crt_defs}
    LIBS advapi32)
  swgb_add_unit_test(NAME profile
    SOURCES tests/unit/profile_test.c src/runtime/profile_core.c
    DEFS ${_flat_defs})
  swgb_add_unit_test(NAME cdaudio
    SOURCES tests/unit/cdaudio_test.c
    DEFS ${_crt_defs} "SWGB_TEST_DATA_DIR=\"${CMAKE_CURRENT_SOURCE_DIR}/data\""
    LIBS winmm)
  swgb_add_unit_test(NAME recaudio
    SOURCES tests/unit/recaudio_test.c src/runtime/recaudio.c
    DEFS ${_crt_defs}
    LIBS user32 ole32)
  swgb_add_unit_test(NAME softdd
    SOURCES tests/unit/softdd_test.c src/runtime/softdd.c
    DEFS ${_crt_defs}
    LIBS user32 gdi32 dxguid uuid)
  swgb_add_unit_test(NAME faststart
    SOURCES tests/unit/faststart_test.c src/runtime/faststart.c
    DEFS ${_flat_defs})
  swgb_add_unit_test(NAME faststart_cc
    SOURCES tests/unit/faststart_test.c src/runtime/faststart.c
    DEFS ${_flat_defs} SWGB_CC)
  swgb_add_unit_test(NAME dplay_wire
    SOURCES tests/unit/dplay_wire_test.c src/runtime/dplay_wire.c
    DEFS ${_crt_defs})
endif()

set(Python3_FIND_STRATEGY LOCATION)
find_package(Python3 COMPONENTS Interpreter)
if(Python3_Interpreter_FOUND)
  add_test(NAME "unit/tools"
    COMMAND "${Python3_EXECUTABLE}" -m unittest -v tests.unit.test_tools
    WORKING_DIRECTORY "${CMAKE_SOURCE_DIR}")
  set_tests_properties("unit/tools" PROPERTIES TIMEOUT 120)
endif()
