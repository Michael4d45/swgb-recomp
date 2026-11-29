# Changelog

All notable changes. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versions follow [SemVer](https://semver.org/).

## [Unreleased]

### Added
- Native Linux/macOS `--record out.mp4` audio capture and muxing
  (`src/linux/recaudio.c`, `src/linux/main.c`, `cmake/native.cmake`,
  win32hle `hle_dsound_mix_hook` / `hle_dsound_stats`): captures the
  pre-master 44.1 kHz stereo mix (DirectSound SFX/MP3s, films, and CD music)
  on muted headless runs, aligns to the shared monotonic recording clock,
  trims/pads to exact video length, and muxes AAC into the mp4; enabled
  `record/base`, `record/cc`, and `audio/base` on Linux in
  `tools/checks/functional.py`.
- Linux host multiplayer and text fixes: wired `DrawTextA` rendering in
  win32hle (`hle_gdi_draw_text` with 8bpp live-palette matching, word wrap,
  alignment, and clipping) so in-game chat lines and HUD tooltips render on
  Linux; updated `cd_pick` in `src/linux/main.c` to auto-detect
  `dirname(exe)/disc` and complete/Steam game installs so Linux hosts show
  `CD 1.1` and start Linux-vs-Linux multiplayer without `--cd` / `SWGB_CD`;
  re-verified Linux `soak.py --mode fight` and `--mode victory` pass.
- `pcrecomp` performance pin (`c9c3741` / `d8e8965`, `tools/pcrecomp_pin.sh`,
  [docs/performance.md](docs/performance.md)): cross-block CFG live-flags
  analysis (dead flag elimination) and reaching-flag-state propagation with
  automatic static jump-table / IAT thunk resolution (`recomp_cond_*` calls
  `-96.1%`, dead flag writes `-32.7%`, combined base + CC `/O2` build
  `37.2 min → 1.1 min`, late-game 2560×1440 `-16.0%` ms/frame paced and
  `-24.6%` uncapped / `316.5 → 426.5` FPS), plus direct 16-byte executable
  WndProc callback thunks in `native32.c` bypassing VEH (`4,844 → 160 ns/call`,
  `30.3×` faster, `0` VEH callback faults, `PCRECOMP_FAULTTRACE` cached once).
- Opt-in MSVC Whole Program Optimization (`-DSWGB_LTCG=ON` / `SWGB_LTCG=ON`:
  `/GL` + `/LTCG`) and Profile-Guided Optimization (`-DSWGB_PGO=OFF|GEN|USE`,
  `-DSWGB_PGO_DIR=DIR`, and matching env vars in `build.cmd`) in
  `CMakeLists.txt` and `cmake/clone_campaigns.cmake`, including automatic
  32-bit `pgort140.dll` staging for `SWGB_PGO=GEN`; both stay `OFF` by
  default. Measured same-machine on a 5800X3D ([docs/performance.md](docs/performance.md)):
  PGO cuts `late1440` CPU ms/frame by `18.5%` (`0.815`, `86 -> 94` drawn/s)
  and `late1440-off` by `20.5%` (`0.795`, `214 -> 264` drawn/s) while
  shrinking `swgbrecomp.exe` `27.0%` (`39.81 -> 29.07 MB`).
- Interactive window preference persistence (`src/runtime/hostprefs.h`,
  `host.c`, `softdd.c`, `softdd.h`): remembers client window size, scaler
  `--filter`, and `--fullscreen`/`--windowed` state across interactive runs
  under `HKCU\Software\swgb-recomp\HostPrefs`; adds `--size WxH` and
  `--windowed` CLI flags; explicit CLI options always override stored
  preferences and `--headless`/test runs never read or write prefs (tested in
  `tests/unit/reg_isolate_test.c`).
- Live monitor refresh-rate query (`src/runtime/softdd.c`, `softdd_int.h`):
  `d_GetMonitorFrequency` now queries the window's active monitor via
  `MonitorFromWindow`/`GetMonitorInfoA`/`EnumDisplaySettingsA` (with
  primary-display fallback, `[24..1000]` clamping, `60` under `--headless`,
  and `DDERR_INVALIDPARAMS` on `NULL`), with unit tests in
  `tests/unit/softdd_test.c`.
- Setup-screen host migration discovery & setup-chat logging
  (`src/runtime/dplay.c`, `dplay_wire.c`, `dplay_wire.h`): binds UDP/TCP
  discovery on migration when previously unbound (with backoff retry),
  refreshes stale `S_FOUND` addresses after `DPLAY_FOUND_STALE_MS` (2500 ms)
  in `dpw_found_should_update_addr` (`tests/unit/dplay_wire_test.c`), keeps
  `g_sd.dwCurrentPlayers` synced across migration/joins/leaves, and logs
  setup-screen chat packets (`d[1] == 1`). Verified across two Windows hosts
  over LAN (3 min busy + bidirectional chat: 58/58 shared sync records, 0
  diffs) and Windows–Linux `--mp-cross` (8 min: 114/114 shared records, 0
  diffs).
- Expanded multiplayer and Clone Campaigns test coverage (`tools/soak.py`,
  `tools/mp_pair.py`, `tools/checks/soak.py`, `tools/checks/common.py`):
  adds `--cc --screen 1024|1280` with centered HUD panel clicks in `monkey()`
  plus `soak/cc-monkey-1024` and `soak/cc-monkey-1280`; adds `mp_pair.py`
  `--ai`, `--setup-chat`, `--victory`, and `--setup-drop` scenarios plus
  four corresponding `MP_SOAK` checks (`MP_MAX_OFFSET = 44`).
- Deferred CI checks in `tests/unit/test_tools.py`: `DuplicateHelpers` (AST
  check preventing duplicate helper definitions across `tools/`) and
  `HostCliFlags` (verifies every parsed CLI flag in `host.c` and
  `src/linux/main.c` appears in its `usage()` string), plus updating
  `host.c` `usage()` with `--size`, `--windowed`, and `--mp-cross`.
- Live `--smooth` toggle hotkey (`Alt+F11`) on Windows (`host.c`, `smooth.c`)
  and native Linux (`src/linux/main.c`, `src/linux/shims.c`), printing
  `[smooth] on` / `[smooth] off`, dropping stale history on re-enable, and
  keeping `smooth_hooked` unhooked at zero CPU cost when disabled on Windows
  (and documenting the `RECOMP_ICALL_SITE_CACHE` tail-call bypass on Linux);
  expanded `tests/unit/smooth_test.c` for toggle state.
- `--vsync` for the Direct3D 11 presenter (`src/runtime/present_d3d.c`,
  `host.c`): passes sync interval `1` (`Present(1, 0)`) instead of `0`
  (`Present(0, 0)`), with swap-interval unit tests in `tools/present_test.c`
  (`unit/present`).
- Scroll smoothing research spike documented in
  [docs/framerate.md](docs/framerate.md) with verified base and Clone
  Campaigns camera/scroll addresses, offsets, and why draw-time sub-step
  interpolation is deferred due to the 0.5-tile (48 px) scroll quantization
  and `RGE_View::draw`'s 8-pixel terrain scroll-blit cache.
- `src/runtime/dplay_wire.c` / `dplay_wire.h` and `tests/unit/dplay_wire_test.c`
  (`unit/dplay_wire` on Windows and Linux): extracted DirectPlay wire
  framing, TCP fragmentation/reassembly (`dpw_rx`), UDP discovery probes and
  replies, `[sync]` record stability/comparison helpers (`dpw_sync`), and
  overflow-safe `rb_str` length checking from `dplay.c`.
- Multiplayer port isolation (`--port-base` / `SWGB_PORT_BASE`): configurable
  base ports across `tools/test.py` (`tools/checks/functional.py` & `soak.py`,
  default `2340`), `tools/mp_pair.py` (`--port-base` / `--port`, default `2300`),
  and `src/runtime/dplay.c` (`--mp-port` > `SWGB_PORT_BASE` > `2300`);
  documented `--port-base`, `SWGB_PORT_BASE`, and `gate_run.py --lock quiet` in
  `docs/testing.md`.
- `tests/CMakeLists.txt` and `linux-unit` CI job (`.github/workflows/unit.yml`):
  all Windows MSVC (19 C + `unit/tools`) and POSIX win32hle (9 C + `unit/tools`)
  unit tests are built and registered via CMake (`SWGB_BUILD_HOSTS=OFF`,
  `SWGB_BUILD_TESTS=ON`) and executed via `ctest`, with `tools/checks/unit.py`
  delegating C unit builds and runs to CMake/`ctest`.
- `--fast-start`: opt-in host flag (`src/runtime/faststart.c`) skipping the
  ~7 s single-player skirmish launch audio sting on Windows and Linux (base
  and Clone Campaigns).
- Event-driven load waits (`on:LoqMaps.dat`) and clean `stop` keyscript
  termination across `tools/swgb/runner.py`, `tools/test.py`,
  `tools/present_check.py`, `tools/res_check.py`, `tools/soak.py`, and
  `tools/perf_ab.py`, plus `800x600` setup and 5v3 teams in
  `tools/perf_ab.py --make-save`.
- `--fps N`: the in-game frame rate, the host waiting between frames
  (9% of a core at 60 against 98%); game speed unchanged from 10 up.
- `--fps-log`: frames, changed frames, world steps and the game clock a
  second ([docs/framerate.md](docs/framerate.md)); `rclick:X:Y` in `--keys`.
- The game's three resolutions checked in a skirmish (`tools/res_check.py`);
  with `--multi`, a private copy of the game's HKCU options per `--game`
  folder; the window takes each mode's shape.
- `--res WxH` and `--res desktop`: any resolution, widescreen included (the
  map fills the screen, the interface centred), `src/runtime/widescreen.c`.
- A presenter (`present.c`): aspect-correct letterbox, `--filter
  sharp|smooth|nearest|integer` (Alt+F12), borderless `--fullscreen`
  (Alt+Enter), presents paced to the display; `--present d3d11`, opt-in;
  `tools/present_check.py` and `present_check_real.ps1`.
- The films: MCIWnd answered by the host, Indeo 5 decoded by FFmpeg, with
  sound, `--films DIR` ([docs/movies.md](docs/movies.md)).
- Clone Campaigns: a second lift (`run_lift.py --build cc`) and host,
  `swgbrecomp_cc.exe`, on the same runtime (`src/runtime/guest_addrs.h`).
- Performance ([docs/performance.md](docs/performance.md)): a sampling
  profiler (`--profile`, `tools/profile_report.py`), menus that wait for
  input, the display's refresh as the default frame rate, an indirect-call
  cache (`resolve.c`), a change-only presenter and a faster scaler
  (`scaler.c`), the four hot generated files at `/O2`.
- Coverage: `tools/code_ptr_seeds.py` (19 entries the catalog dropped), an
  unresolved indirect call stops the run and names the address (exit 5),
  `tools/seeds_from_logs.py`, `tools/soak.py` (long games, games to the
  end, campaigns, `--mode fight`); `--keys` drags, `ctrl+`/`shift+` and
  `--keys-live`.
- Multiplayer (LAN): a DirectPlay 4 of the host's own (`dplay.c`, TCP and
  UDP discovery on 2300; `--dplay native` keeps Windows'), `[sync]`
  checkpoints and `tools/mp_pair.py` ([docs/multiplayer.md](docs/multiplayer.md)).
- `tools/test.py`: one test runner in levels (`unit`, `smoke`,
  `functional`, `soak`, `real`), reports in Markdown and HTML, `--retry`
  (a failed game check run again: FLAKY), `--prefix`; `keyscript.c` (the
  `--keys` parser) with a unit test.
- Linux: a native host on pcrecomp's `win32hle` (`src/linux`,
  `cmake/native.cmake`, `./build-linux.sh`), no Wine; it plays, and the
  harness, `test.py`, `soak.py` and `mp_pair.py` run there
  ([docs/linux-macos.md](docs/linux-macos.md)).
- `docs/parallel-work.md` and `tools/worktree_env.ps1`: several worktrees on
  one machine, linking one prebuilt `swgb_gen.lib`; `--multi`.
- `--smooth`: units drawn between simulation steps, so they glide at high
  frame rates instead of moving once a step; drawing only, multiplayer sync
  unchanged (`mp_pair.py` with it on one side only: 86 of 86 records equal).
  `--record-fps N`; `SWGB_SMOOTH_LOG` and `tools/smooth_check.py`.
- `--hud-sides fill` (the default) beside the interface at a `--res` size:
  each row continues the art's outermost columns mirrored, in the
  civilization's colours; `--hud-sides black` keeps the bars.
- Screen Size switched in a game, from the game menu's Options, at every
  pair of sizes and `--res` WxH (`res_check.py ingame`); Save Game and Load
  at WxH laid out at the largest of the game's sizes that fits, centred
  (`res_check.py popups`). The old lead "after an in-game switch to
  1024x768 the Menu button no longer answers" did not reproduce.
- The in-game music: MCI `cdaudio` over the Steam release's
  `Music\TrackNN.ogg` (stb_vorbis), the mixer's CD line as the music slider,
  on both hosts (`src/runtime/cdaudio.c`, `--music off|native|DIR`).
- `--record` has the sound: a proxy over DirectSound (`recaudio.c`) mixes the
  game's buffers again with the films' PCM on the video's clock, cut to the
  video's length and muxed in.
- Every campaign: `soak.py --mode missions` plays any campaign's missions in
  a row from a table of mission boxes, `ingame-load`, `--screen 1024|1280`.
  57 missions won headless at least once (the six base campaigns and both
  Episode II ones), 13.5 game-hours of soak with no unresolved call, fault
  or stub.
- Multiplayer: three and four players, chat, a joiner dropped, the host
  dropped (host migration, `DPSESSION_MIGRATEHOST`), quit and resign, a
  multiplayer save restored; `--mp-cross` lets a Windows and a Linux host
  play together (15 minutes of three players in sync). `mp_pair.py`
  `--players`, `--chat`, `--drop`, `--quit`, `--resign`, `--save
  --restore`, `--wsl`; `test.py` runs short games at the functional level
  and long ones at the soak level.
- Linux: `./setup.sh` does the whole setup natively (tools through apt when
  asked, a venv, the Steam copy or a disc install, catalog, lift, build,
  `play.sh`), tested from a fresh clone in WSL2 Ubuntu 24.04; pcrecomp
  pinned in `tools/pcrecomp_pin.sh`; Enter in text fields as on Windows
  (`test.py enter/*`).
- `docs/building.md`: one table of every environment variable the hosts and
  tools read, and which pcrecomp each host builds against;
  `tests/unit/test_tools.py` fails when a variable the sources read is
  missing from the table.
- CI compiles both hosts on every push and pull request (`windows-host`,
  `linux-host` in `.github/workflows/unit.yml`, through
  `tools/compile_hosts.sh`: every object of `swgbrecomp` and
  `swgbrecomp_cc`, no lift), so a broken host source fails a check.
- `tests/unit/softdd_test.c` (`unit/softdd` in `tools/test.py` and CI):
  verifies `softdd.c` 1:1/clipped/scroll/color-key blits, COM lifetimes for
  back buffers, z-buffers, palettes and clippers with zero GDI handle leaks,
  and exit code 6 diagnostics.
### Changed
- Tick-aware in-game frame pacing (`src/runtime/framerate.c`, opt-out
  `SWGB_NO_TICK_PACE=1`): when `--smooth` is off and no explicit `--fps N` is
  set, single-player idle pacing now sleeps until the next 20 Hz simulation
  step (`[world + 0x20] + 50 ms`) instead of redrawing identical frames at the
  display's full refresh rate, while immediately waking to full display
  refresh for interactive input (250 ms grace window), edge/key scrolling,
  camera jumps, mode transitions, multiplayer, and live `--smooth` toggles
  (`Alt+F11`). Cuts 120 Hz skirmish CPU by `50%` (`sk800` `12% -> 6%`,
  `sk1440` `34% -> 17%`) and lowers `late1440` CPU (`69% -> 62%`) while
  improving late-game sim steps from `18` to `20/s` with zero overhead when
  `--smooth` is enabled (`1.005` on `late1440`; expanded `tests/unit/pacing_test.c`,
  [docs/performance.md](docs/performance.md)).
- Split `tools/test.py` into focused modules under `tools/checks/` (`common.py`,
  `unit.py`, `smoke.py`, `functional.py`, `soak.py`, `report.py`), preserving
  CLI flags, exit codes, `summary.json` schema, and `tests/unit/test_tools.py`.
- Shared-body alias deduplication (`pcrecomp` pin `46c2b56`, `run_lift.py`,
  `tools/lift_check.py`, `tools/profile_report.py`, `cmake/linux-i386.cmake`):
  group subset aliases/splits into a single `static void RECOMP_SHARED_CC
  body_XXXXXXXX(uint32_t entry_va)` with a top-level `switch (entry_va)` and
  1-line `void sub_XXXXXXXX(void)` wrappers in the same balanced `.c` file,
  preserving true `g_cur_func` entry VAs, guarded EH frames (`_eh_active`),
  and O(1)-stack sibling tail calls on MSVC `/O2` and Clang `-m32 -fno-pie`.
  Cuts generated C by 3.0x (`5.42M -> 1.80M` lines / `248 -> 83.6 MB` base,
  `5.54M -> 1.82M` lines / `253 -> 84.2 MB` CC across `24` files each),
  shrinks `swgb*_gen.lib` by 2.9–3.0x (`409 -> 139 MB` base, `417 -> 140 MB`
  CC) and executables by 3.1–3.2x (`130.3 -> 41.8 MB` base, `133.5 -> 42.1 MB`
  CC), and cuts summed `/O2` compile CPU 2.1–3.6x with neutral runtime
  performance (`late1440` ratio `1.014`), 15-min mixed-build LAN determinism
  PASS (`206/206` sync records), and `66/66` Windows functional gate PASS
  ([docs/performance.md](docs/performance.md)).
- Presenter (`scaler.c`, `present.c`, `present_d3d.c`): convert and scale only
  changed rows inside the row-diff loop instead of the full `[y0, y1)` bounding
  box, and upload up to 16 coalesced dirty vertical bands (`SCALER_BAND_GAP` =
  16 rows) in both GDI (`SetDIBitsToDevice`) and Direct3D 11
  (`UpdateSubresource`). Cuts `present_paint` by 34-47% (conversion 2.0-5.0x,
  GDI copy 29-48%) at 2560x1440 and lowers late-game `--smooth` ms/frame by
  7.3%; `tools/present_bench.c` checks bit-exact banded uploads across all four
  filters including two distant bands, tap boundaries, coalescing and overflow.
- `run_lift.py`: balanced C chunking (`--max-lines 75000`, `--solo-lines 15000`)
  using LPT line-budget bin packing and heaviest-`sum(lines^2)`-first file
  ordering (deprecated `--split`), plus parallel lifting across worker
  processes (`--jobs`, default auto up to 8), and guarded hot-file properties
  in `cmake/native.cmake`. Base C spreads evenly across 72 files (3.33-3.53 MB
  each vs 0.23-17.90 MB; CC 74 files, 3.33-3.55 MB) with byte-identical
  function bodies, cutting single-compiler peak `/O2` RAM 2.7x (2.8 GB to
  1.02 GB), lifting `/O2` thread utilization from 17.5% to 96.4% without a
  single-file tail stall, and speeding up the base lift 3.4x (77.2 s to
  22.7 s).
- Bumped `pcrecomp` pin (`tools/pcrecomp_pin.sh`, `1c4bc34`) to split
  `recomp_cond` into inline per-condition fast paths with an out-of-line
  `recomp_cond_slow()` fallback and fix MSVC sibling tail-call elimination in
  `RECOMP_TAIL_CALL` (`RECOMP_ITAIL_EH` for EH-framed functions), cutting
  `recomp_cond` from ~26% of game-thread samples to <2%, reducing 2560x1440
  CPU ms/frame by 29–39% (`late1440-off` 179 -> 318 drawn fps), and adding
  `late1440-off` to `tools/perf_ab.py` ([docs/performance.md](docs/performance.md)).
- Shared platform-neutral host code across Windows (`src/runtime`) and native
  Linux/macOS (`src/linux`): `keyscript.c` (window places, script runner and
  `--keys-live`), `profile_core.c` (`--profile` scan, sample table, file
  output and options), `movie_core.c` (AVI header probe, `--films` names,
  palette/dither and A/V clock), `guest.h`'s `guest_read32()`, `guest_addrs.h`
  offsets (`G_GAME_MODE`, `G_GAME_WORLD`, `G_GAME_SCREEN`) and `hostargs.h`
  (`host_int_arg`, `host_is_test_run`). Both `films` and `profile` unit tests
  now run on Linux (`tests/unit/profile_test.c`, `films_test.c`, `keys_test.c`).
- Unified test-run detection (`--headless || --keys || --keys-live || --watchdog`)
  across message boxes and audio muting on both hosts, and unified disc/stack
  environment variables to `SWGB_CD` (keeping `CD_DRIVE` as an alias) and
  `SWGB_FPS_STACK` (keeping `FPS_STACK` as an alias).
- CI's pcrecomp is the commit `tools/pcrecomp_pin.sh` names, the Linux
  build's, instead of a second hash in the workflow.
- The hosts' warning levels (`/W3`, `-Wall`) come from each target's own
  sources instead of a second list, which had missed `coverage.c` on
  Windows and `eh.c`, `fields.c` on Linux. The Windows build's
  `GEN_HOT_FILES` and `GEN_HOT_OPT` (and Clone Campaigns' `CC_GEN_HOT_FILES`)
  are gone: the whole lift is `/O2` there. The Linux build keeps them.
- The README's status brought up to date (the lift, campaigns, Linux,
  multiplayer, tests) and its documentation list completed.
- `tests/unit/recaudio_test.c` and `tests/unit/cdaudio_test.c` moved off
  wall-clock waits onto an injectable clock (`recaudio_test_clock_ms`) and
  output sink (`cdaudio_test_sink`), split one function per case; `cdaudio.c`'s
  bare `g_out_kind` test mode replaced by `out_kind` enum; added
  the `audio/base` functional check (`tools/test.py`).
- The tools share one home, `tools/swgb/`: `screens.py` (each game's and
  screen size's places as a frozen `Layout`, the routes through the menus)
  and `runner.py` (what fails a run, exit codes, game folders, `--keys`
  scripts, shots, and every default path from one `paths()`: `SWGB_STAR` or
  a git-ignored `tools/local.json`, else the checkout). `test.py`, `soak.py`,
  `res_check.py`, `present_check.py`, `perf_ab.py` and `mp_pair.py` use it;
  no tool has a machine path in it any more (`tools/machine_paths.py`, a CI
  step, fails on one), and `soak.py` no longer rewrites its globals for
  `--cc` or `--screen`. The HUD places the copies disagreed on are the
  panels' centres from `SWGB_RES_DUMP` (the 800x600 minimap is at 586,528).
- `mp_pair.py`: `--host-arg WHO=SWITCHES` and `--run [WHO=]EXE` (WHO a-d or
  all) replace `--extra`, `--extra-a`, `--extra-b`, `--wsl-extra` and
  `--run-b`.
- `test.py`: `--jobs` is capped by `max_jobs` (`SWGB_MAX_JOBS`, local.json,
  else the cores), not a fixed 8.
- The lifted C is built at `/O2` by default (was `/O1`; `-DGEN_OPT=/O1`
  keeps it): a late game with 7 computers is 8-11% cheaper a frame; the
  build takes 34 minutes against 30.6 and 6.8 GB of compilers at once
  against 5.5. Builds at `/O1` and `/O2` stay in sync with each other (25
  minutes, 312 records, none differ). The native host stays at `-O1`.
- `ROADMAP.md` lists only what is next; its dated journal moved here and
  into git history. `docs/testing.md` and `docs/multiplayer.md` keep the
  reference and drop the dated lab notes. `CONTRIBUTING.md` names the real
  merge gate (`test.py --level functional --cc --retry 1`) and the review's
  habits. The lift's size is 5.4M lines everywhere (it said 3.9M in places).

### Fixed
- `tools/swgb/screens.py` (`Layout.load_list`): keep the `Saved Game` list row
  step at 21 px instead of scaling it by `fh / 600` on `1280x1024` and
  widescreen Save/Load screens, preventing `res_check.py load` and `soak.py`
  from clicking below row 0 when earlier saves exist.
- `softdd.c` COM lifetimes and resource-failure diagnostics: release attached
  back buffers and z-buffers via `s_Release` instead of freeing the back
  buffer unconditionally, release attached palettes and clippers in
  `surf_free`, AddRef handles returned by `GetPalette`/`GetClipper`, deselect
  the previous `g_comp_hbm` before `DeleteObject` in `compose`, handle
  horizontal right-overlapping color-keyed blits, and separate surface
  allocation / `--record` `ffmpeg` launch failures from exit code 5 to exit
  code 6 (`GetLastError` + `GetGuiResources` GDI/USER handle counts).
- `--res`: the Technology Tree background and Tech Level markers stopped halfway
  down at 2560 x 1440 (leaving lower unit rows over black), and the Hotkeys
  menu opened as a small 800 x 600 box centred in the widescreen frame.
  `widescreen.c` now switches DirectDraw temporarily to native `fit(W, H)` for
  the Tech Tree and native 800 x 600 for Hotkeys so the presenter scales them
  to fill the window with accurate mouse mapping, restoring `W x H` on close
  (both games, Windows and Linux). `res_check.py popups` verifies Tech Tree
  lower-half rendering/scrolling and Hotkeys sizing, group switching and return
  to gameplay.
- Linux host: the minimap was black and the terrain plain (the game's temp
  folder did not exist: each run now has its own as `T:`); the game stopped
  drawing after a chat line (win32hle's `DestroyWindow` now moves the focus
  first); the game's cursor was not drawn (`GetClipper` now returns
  `DDERR_NOCLIPPERATTACHED`). The Linux host computes doubles in SSE2, as
  MSVC does: with the x87 they rounded differently.
- Music and sound volume sliders ([docs/music.md](docs/music.md)): `cdaudio.c`
  now owns both the CD and wave-out mixer lines with a cubic gain taper so
  the bottom step (1%) is digital silence (-120 dB) and the sound slider scales
  only DirectSound secondary buffers (`recaudio.c`'s always-on proxy on
  Windows, `hle_dsound_set_buffer_gain` in win32hle on Linux via pcrecomp pin
  `e70a0ab`), leaving CD music, films, and the Windows volume untouched;
  in-game CD music is also tapped into `--record`.
- Strict host option parsing: `--record-fps` (1..1000), `--frames`
  (1..`INT_MAX`, rejecting overflow) and `--scale` (1..16 on Windows; valid
  filter name on Linux) exit 1 with an error message on invalid values, and
  Windows missing-value or unknown options match `-h`/`--help` strictly instead
  of exiting 0.
- `softdd.c` checks `fwrite` / `fflush` to the `--record` ffmpeg pipe: if
  ffmpeg exits early, recording closes cleanly with one message and the game
  continues.
- `--res`: a game loaded or restarted from the game menu kept the 800 x 600
  layout in the top-left corner of the screen, with uncleared memory around
  it, because the mode was already WxH and the game never asked for a new
  layout. `widescreen.c` lays the new screen out itself, and clears to black
  whatever a game screen leaves of a WxH frame. `res_check.py load` and the
  `res/load/*` checks save, load, switch Screen Size, load again and
  restart at 2560x1440, in both games.
- `test.py`: a missing baseline (a shot, a `--res` layout, the `perf/*`
  figures, the lift's hashes) recorded itself and passed, so a new machine's
  first gate passed whatever it drew. It is now **NEW**: not compared, listed
  first, and it fails `functional` and up unless `--update-baselines`; this
  run's goes only into the check's folder. One helper, `baseline()`, for all
  four.
- `test.py --retry`: a failed check that passed on its retry was FLAKY, which
  passes, whatever the failure was. Only a timing failure (killed past its
  time limit, the watchdog, no crash) is retried into FLAKY now; a wrong
  picture, a fault or an unresolved call stays FAIL. NEW and FLAKY checks
  head the report ([docs/testing.md](docs/testing.md), "Flaky checks").
- `reg_isolate` (`src/runtime/reg_isolate.c`, `host.c`): seeds only missing
  HKCU keys and values into each `--game` folder's private registry hive so
  existing private settings persist across launches without touching real HKCU
  (`tests/unit/reg_isolate_test.c`).
- Test folder resolution isolation (`tools/swgb/runner.py` `ensure_game`):
  creating or completing a test `--game` folder resets its copied
  `player.nf*` profile and private HKCU hive `Screen Size` to `800x600`
  without modifying the source folder or real HKCU (`tests/unit/test_tools.py`).
- `test.py --retry`: a retry ran in the first try's folder and overwrote its
  `run.log` and shots (and could pass on a shot the first try left). Each
  retry now has a folder of its own, `<check>-retry1`, and the report lists
  every try with its folder, lines and shots.
- softdd: text in 8-bit surfaces' DCs in the palette in use; the game's
  EDIT controls composed into the frame with a caret, no ghost box, focus
  kept across a trip to another window; edge scrolling in a window.
- A THIS_COD span blitter that reads the byte before the back buffer
  faulted long games (13 and 25 minutes): softdd puts 4 KB of slack around
  every surface.
- `0x005648A0`, a vtable slot the catalog lost, ended skirmishes about two
  minutes in.

## [0.1.0] - 2026-11-20

- Builds against pcrecomp main; the `pcrecomp-ingame` branch is merged.

### Changed
- Brought in line with the other recomps: the README in their order (Getting
  Started, Status, Screenshots, Documentation, Contributors, License), the
  build steps and command line moved to `docs/building.md`, `NOTICE` renamed
  `NOTICE.md` and saying what the MIT license covers and what it doesn't.
- Setup and the launcher fetch pcrecomp on `pcrecomp-ingame` (was `pcrecomp-msvceh`, which lacks the headless desktop).

### Added
- `CONTRIBUTING.md`, `CONTRIBUTORS.md`, `docs/building.md`, `docs/testing.md`.
- `setup.sh`, which says Linux and macOS are not supported yet and stops.
- `.github/workflows/installer.yml`, the recomp-launcher installer for
  Windows, run by hand only (`workflow_dispatch`).

### Added
- Lift driver for `Battlegrounds.exe` v1.1 (`run_lift.py`): whole program,
  14,273 functions, 0 lift errors, 4.0M lines of C, with MSVC exception
  frames (needs pcrecomp branch `pcrecomp-msvceh`, now inside `pcrecomp-ingame`).
- Host on pcrecomp native32 (`src/runtime/host.c`): scripted mouse and
  keys (`--keys`), headless runs
  with `--record`, `--shot`, `--watchdog`, `--files`, muted test runs.
- `softdd`: X-Wing's software DirectDraw without Direct3D; 8-bit modes from
  800x600 to 1280x1024 enumerated, 8-bit recording through the palette.
- The game's deflate decoder done by the host with miniz
  (`src/runtime/inflate.c`; the original is a stack-copying coroutine).
- `tools/bgupdate.py`: unpacks LucasArts' `BGUpdate1_1.exe` without running it.
- `Setup.cmd`, launcher manifest, `tools/conformance.py` (5 milestones, 5/5),
  netlab recipe (`projects/swgb-recomp.env` in recomp-netlab).
- Reaches the main menu; hover and the Exit button work.
- In game: a random-map skirmish starts and plays headless (dialogs painted on
  the private desktop, scripted keys into the focused edit control, the
  `THIS_COD` blitter's jump tables
  seeded).

### Changed
- The CD check runs against a real CD-ROM drive: disc 2 in the drive or its
  image mounted (`CD_DRIVE` or `--cd E` names the drive; the host stores that
  letter in `CDPath`). Setup no longer copies disc 2 into `cd\`; it mounts an
  `.iso` or `.cue`/`.bin` of it and leaves it mounted.

### Fixed
- The lift read only `.text`, so functions in `THIS_COD` were empty bodies
  that never popped their return address (docs/lifting.md).
