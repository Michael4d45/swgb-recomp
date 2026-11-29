# =============================================================================
# Star Wars: Galactic Battlegrounds - static recompilation host (32-bit, MSVC x86)
#
#   py -3 run_lift.py --all  # -> src/recomp/gen/  (needs work/functions.json)
#   build.cmd                # vcvarsall x86 + CMake + Ninja -> build/swgbrecomp.exe
#   build\swgbrecomp.exe --run --headless --record out.mp4 --watchdog 60
# =============================================================================
cmake_minimum_required(VERSION 3.20)
project(swgb C)

# Linux and macOS: the win32hle host (src/linux), docs/linux-macos.md.
if(CMAKE_SYSTEM_NAME STREQUAL "Linux" OR APPLE)
  include(cmake/native.cmake)
  return()
endif()

if(NOT CMAKE_SIZEOF_VOID_P EQUAL 4)
  message(FATAL_ERROR "the host must be 32-bit: use build.cmd (vcvarsall x86)")
endif()
if(NOT MSVC)
  message(FATAL_ERROR "runtime/native32 is MSVC x86 inline assembly")
endif()
if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE RelWithDebInfo)
endif()
# The C runtime linked in: a test VM has no 32-bit VC++ redistributable.
set(CMAKE_MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>")

set(PCRECOMP "${CMAKE_SOURCE_DIR}/../pcrecomp" CACHE PATH "pcrecomp checkout")
option(SWGB_BUILD_HOSTS "Build swgbrecomp / swgbrecomp_cc host executables" ON)
option(SWGB_BUILD_TESTS "Build unit test targets" ON)

if(SWGB_BUILD_HOSTS)
# The lifted C is its own static library, swgb_gen (5.4M lines, 30+ minutes).
# A checkout that only changes the host (a git worktree, a second agent)
# points GEN_DIR at another checkout's src/recomp/gen and SWGB_GEN_LIB at the
# swgb_gen.lib built there, and builds in seconds.
set(GEN_DIR "${CMAKE_SOURCE_DIR}/src/recomp/gen" CACHE PATH "the lifted C (run_lift.py's output)")
set(SWGB_GEN_LIB "" CACHE FILEPATH "a prebuilt swgb_gen.lib to link instead of compiling GEN_DIR")
set(SWGB_DEFS RECOMP_RETADDR=0u _CRT_SECURE_NO_WARNINGS RECOMP_FLAT_MEMORY RECOMP_LOCAL_REGS)
set(SWGB_INCS src/runtime ${GEN_DIR} third_party/miniz ${PCRECOMP}/runtime/native32 ${PCRECOMP}/runtime/recomp32)

if(SWGB_GEN_LIB)
  if(NOT EXISTS "${SWGB_GEN_LIB}")
    message(FATAL_ERROR "SWGB_GEN_LIB ${SWGB_GEN_LIB} does not exist")
  endif()
  add_library(swgb_gen STATIC IMPORTED)
  set_target_properties(swgb_gen PROPERTIES IMPORTED_LOCATION "${SWGB_GEN_LIB}")
else()
  file(GLOB GEN_SOURCES CONFIGURE_DEPENDS "${GEN_DIR}/*.c")
  if(NOT GEN_SOURCES)
    message(FATAL_ERROR "${GEN_DIR} is empty -- run `py -3 run_lift.py --all` first")
  endif()
  add_library(swgb_gen STATIC ${GEN_SOURCES})
  target_include_directories(swgb_gen PRIVATE ${SWGB_INCS})
  target_compile_definitions(swgb_gen PRIVATE ${SWGB_DEFS})
endif()

add_executable(swgb
  src/runtime/host.c
  src/runtime/softdd.c
  src/runtime/framerate.c
  src/runtime/profile.c
  src/runtime/profile_core.c
  src/runtime/resolve.c
  src/runtime/present.c
  src/runtime/scaler.c
  src/runtime/present_d3d.c
  src/runtime/inflate.c
  src/runtime/widescreen.c
  src/runtime/smooth.c
  src/runtime/faststart.c
  src/runtime/movie.c
  src/runtime/movie_core.c
  src/runtime/recaudio.c
  src/runtime/coverage.c
  src/runtime/keyscript.c
  src/runtime/reg_isolate.c
  src/runtime/dplay.c
  src/runtime/dplay_wire.c
  src/runtime/cdaudio.c
  third_party/miniz/miniz.c
  ${PCRECOMP}/runtime/native32/native32.c
  ${PCRECOMP}/runtime/recomp32/image_loader.c
  ${PCRECOMP}/runtime/recomp32/recomp_trace.c
)
target_include_directories(swgb PRIVATE ${SWGB_INCS})
target_compile_definitions(swgb PRIVATE ${SWGB_DEFS})
# Every object of the library, referenced or not: the dispatch table is the
# only way in, and nothing may be dropped from behind it.
target_link_libraries(swgb PRIVATE swgb_gen)
target_link_options(swgb PRIVATE "/WHOLEARCHIVE:$<IF:$<BOOL:${SWGB_GEN_LIB}>,${SWGB_GEN_LIB},$<TARGET_FILE:swgb_gen>>")
# Linked high and not relocatable, so the guest's 0x00400000..0x00A5A000 is free.
target_link_options(swgb PRIVATE /BASE:0x60000000 /FIXED:NO /DYNAMICBASE:NO
                                       /NXCOMPAT /LARGEADDRESSAWARE /STACK:0x1000000
                                       /MANIFESTUAC:NO /MANIFEST:NO)
# /O2 for all 5.4M lines of generated C (docs/performance.md, "The whole lift
# at /O2"): a late game is 8-11% cheaper a frame than at /O1 (pcrecomp's flag
# and x87 helpers get inlined), and the build takes 34 min instead of 31 (one
# file, recomp_0039.c, is most of either). -DGEN_OPT=/O1 for the old build.
set(GEN_OPT "/O2" CACHE STRING "optimization for the generated C")
if(GEN_SOURCES)
  set_source_files_properties(${GEN_SOURCES} PROPERTIES COMPILE_OPTIONS "/w;${GEN_OPT}")
endif()
# The host's own C (src/) at /W3, read from the target so a new file gets it;
# pcrecomp's and miniz's keep their own level. On the files, not the target:
# cl warns (D9025) on each file where a later /w overrides a target's /W3.
# swgbrecomp_cc compiles the same files, so it gets this too.
get_target_property(_host_sources swgb SOURCES)
list(FILTER _host_sources INCLUDE REGEX "^src/")
set_source_files_properties(${_host_sources} PROPERTIES COMPILE_OPTIONS "/W3")
set_source_files_properties(third_party/miniz/miniz.c PROPERTIES COMPILE_OPTIONS "/w;/O2")
target_link_libraries(swgb PRIVATE user32 gdi32 kernel32 ole32 uuid dxguid winmm ws2_32 shlwapi advapi32 d3d11 dxgi)

option(SWGB_TRACE "record a ring buffer of lifted function entries" OFF)
if(SWGB_TRACE)
  target_compile_definitions(swgb PRIVATE RECOMP_TRACE=1)
  if(NOT SWGB_GEN_LIB)
    target_compile_definitions(swgb_gen PRIVATE RECOMP_TRACE=1)
  endif()
endif()

# Opt-in Whole Program Optimization (/GL + /LTCG) and Profile-Guided Optimization
# (OFF, GEN, or USE). Both stay OFF by default so regular and integration builds
# remain fast and RAM-friendly.
option(SWGB_LTCG "enable MSVC Whole Program Optimization (/GL + /LTCG)" OFF)
set(SWGB_PGO "OFF" CACHE STRING "MSVC Profile-Guided Optimization mode: OFF, GEN, or USE")
set_property(CACHE SWGB_PGO PROPERTY STRINGS OFF GEN USE)
set(SWGB_PGO_DIR "${CMAKE_BINARY_DIR}" CACHE PATH "directory for PGO .pgd profile databases")

string(TOUPPER "${SWGB_PGO}" _swgb_pgo)
if(NOT _swgb_pgo MATCHES "^(OFF|GEN|USE)$")
  message(FATAL_ERROR "SWGB_PGO must be OFF, GEN, or USE (got '${SWGB_PGO}')")
endif()
set(_swgb_gl OFF)
if(SWGB_LTCG OR NOT _swgb_pgo STREQUAL "OFF")
  set(_swgb_gl ON)
endif()

if(_swgb_gl)
  target_compile_options(swgb PRIVATE /GL)
  if(NOT SWGB_GEN_LIB)
    target_compile_options(swgb_gen PRIVATE /GL)
    set_target_properties(swgb_gen PROPERTIES STATIC_LIBRARY_OPTIONS "/LTCG")
  endif()
  set(_swgb_pgd "${SWGB_PGO_DIR}/swgbrecomp.pgd")
  if(_swgb_pgo STREQUAL "GEN")
    target_link_options(swgb PRIVATE /INCREMENTAL:NO /LTCG "/GENPROFILE:PGD=${_swgb_pgd}")
    get_filename_component(_swgb_cl_dir "${CMAKE_C_COMPILER}" DIRECTORY)
    get_filename_component(_swgb_bin_dir "${_swgb_cl_dir}/../.." ABSOLUTE)
    set(_swgb_pgort "${_swgb_bin_dir}/Hostx86/x86/pgort140.dll")
    if(NOT EXISTS "${_swgb_pgort}")
      set(_swgb_pgort "${_swgb_cl_dir}/pgort140.dll")
    endif()
    if(EXISTS "${_swgb_pgort}")
      add_custom_command(TARGET swgb POST_BUILD
        COMMAND ${CMAKE_COMMAND} -E copy_if_different "${_swgb_pgort}" "$<TARGET_FILE_DIR:swgb>/pgort140.dll"
        COMMENT "Copying 32-bit pgort140.dll beside swgbrecomp.exe for PGO instrumentation")
    endif()
  elseif(_swgb_pgo STREQUAL "USE")
    target_link_options(swgb PRIVATE /INCREMENTAL:NO /LTCG "/USEPROFILE:PGD=${_swgb_pgd}")
  else()
    target_link_options(swgb PRIVATE /INCREMENTAL:NO /LTCG)
  endif()
endif()

# The output name keeps Windows' compatibility database off the host.
set_target_properties(swgb PROPERTIES OUTPUT_NAME swgbrecomp)

# Clone Campaigns' host, swgbrecomp_cc.exe: only when its lift is there.
include(cmake/clone_campaigns.cmake)
endif()

if(SWGB_BUILD_TESTS)
  enable_testing()
  add_subdirectory(tests)
endif()
