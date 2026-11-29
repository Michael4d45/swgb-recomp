# Building and the command line

`Setup.cmd` (`tools/setup.ps1`) runs exactly the steps below, skipping the ones
already done, and logs everything to `setup.log`. It clones pcrecomp main if it is not beside this folder; main
carries the toolkit work this game needs (MSVC `__try/__except`,
frame-pointer-omitted C++ frames, throws from a statically linked CRT,
`VirtualQuery` on lifted images, the headless desktop).

Linux: a native host on pcrecomp's `win32hle` (no Wine): `src/linux`,
`cmake/native.cmake`, `build-linux.sh`. `./setup.sh` does this page's steps
there (tools, game, catalog, lift, build). It needs pcrecomp's
`swgb-linux-palette` branch of the fork at the commit
`tools/pcrecomp_pin.sh` names, which setup.sh and build-linux.sh fetch.
macOS: `build-macos.sh`, untried. [linux-macos.md](linux-macos.md) has the
design, the build and the state.

**Which pcrecomp each host builds against:**

| Host | pcrecomp | Kept by |
|---|---|---|
| Windows (`native32`) | upstream `sp00nznet/pcrecomp`, branch `main`, not pinned (`a67767b` on the integration machine, 2026-11-27) | `tools/setup.ps1` clones `main` and checks that it has the features above |
| Linux, macOS (`win32hle`) | the fork `Michael4d45/pcrecomp`, branch `swgb-linux-palette`, pinned to one commit (`e70a0ab`) | `tools/pcrecomp_pin.sh` (`show`, `check`, `fetch`), sourced by `setup.sh`, `build-linux.sh` and `build-macos.sh` |
| CI (`.github/workflows/unit.yml`: `unit`, `windows-host`, `linux-host`) | the fork `Michael4d45/pcrecomp` pinned to `tools/pcrecomp_pin.sh`'s commit (`e70a0ab`) | the workflow reads `tools/pcrecomp_pin.sh` directly |

The fork's branch carries win32hle changes that are not upstream yet (8-bit
GDI text, the EDIT paint and keys, `hle_lookup_manual_hook`, `GetClipper`'s
error). Once they are, the pin moves to upstream `main` and both hosts
build against one pcrecomp.

## Step by step

Prerequisites: Windows 10 or 11; Python 3.10+ (`py -3 --version` should say
`Python 3.1x`; if `python` opens the Microsoft Store, that is the Store alias:
use `py -3` or turn the alias off in Settings); `py -3 -m pip install
capstone`; Visual Studio 2022 or its Build Tools with "Desktop development
with C++" (CMake and Ninja come with it); ffmpeg on `PATH` for `--record`
and the films ([movies.md](movies.md)).

1. Fetch the toolkit beside this folder:
   ```
   git clone https://github.com/sp00nznet/pcrecomp ..\pcrecomp
   ```
2. Copy the installed `Game` folder to `game\` (it has `Battlegrounds.exe`
   and `Data\GENIE.DAT`). To play, put disc 2 in the drive or mount its image
   (double-click the `.iso`; a `.cue`/`.bin` becomes one with
   `py -3 tools\cue2iso.py disc2.cue disc2.iso`). `SWGB_CD=E` (`CD_DRIVE=E`
   alias) or `--cd E` names the drive if there is more than one.
3. If `game\Battlegrounds.exe` is v1.0, apply the update without running it:
   ```
   py -3 tools\bgupdate.py path\to\BGUpdate1_1.exe work\patch
   copy work\patch\Eng\Game\Battlegrounds.exe game\
   copy work\patch\Common\Game\Data\GENIE.DAT game\Data\
   ```
   Expected: `unpacked the v1.1 update into work\patch`.
4. `copy game\Battlegrounds.exe work\`, then catalog it (about ten minutes):
   ```
   py -3 ..\pcrecomp\tools\disasm\disasm32.py work\Battlegrounds.exe -o work\functions.json
   ```
   Expected, at the end: `Functions: 20802` and `Wrote work/functions.json`.
5. Lift it:
   ```
   py -3 run_lift.py --all
   ```
   Expected: `lifted 20820   not-lifted stubs 0   errors 0` and about 5.4M
   lines of C in `src\recomp\gen\` (balanced across 72 files by default via
   `--max-lines 75000` and `--solo-lines 15000`, using up to 8 worker
   processes with `--jobs`; `--split` is kept as a deprecated override).
6. Build it (30 minutes or more on one machine): `build.cmd`. Expected, at
   the end: `Linking C executable swgbrecomp.exe`.
7. Check it without starting the game: `build\swgbrecomp.exe` maps and binds
   the image and prints `(dry run: image mapped and bound; ...)`.
8. Run: `build\swgbrecomp.exe --run`.

Trip-ups: a different build of `Battlegrounds.exe` is refused by `run_lift.py`
by its PE timestamp; a pcrecomp checkout older than its MSVC EH support
fails the lift with `AttributeError: module 'eh32' has no attribute
'frame'` (update it to `main`).

## The command line

```
build\swgbrecomp.exe --run                                    windowed, with sound
build\swgbrecomp.exe --run --headless --record out.mp4        no window, record the frames and the sound
build\swgbrecomp.exe --run --headless --shot 20 menu.bmp      save the frame after 20 s
build\swgbrecomp.exe --run --keys "10:move:330:240,11:click:330:240"   scripted mouse and keys
build\swgbrecomp.exe --run --headless --watchdog 60 --files   stop after 60 s, log every file opened
build\swgbrecomp.exe --run --fps 60                           60 frames a second in game (default: the refresh)
build\swgbrecomp.exe --run --fps off                          the game's own rate: ~900 a second, a whole core
build\swgbrecomp.exe --run --headless --fps-log               frames, game clock, steps a second
build\swgbrecomp.exe --run --smooth                           units drawn between steps; Alt+F11 toggles live (framerate.md)
build\swgbrecomp.exe --run --fast-start                       skip the single-player skirmish launch sting
build\swgbrecomp.exe --run --headless --record out.mp4 --record-fps 120   record at 120 frames a second (1..1000, default 30)
build\swgbrecomp.exe --run --headless --profile p.txt         where the game thread's time goes (performance.md)
build\swgbrecomp.exe --run --films "<Steam>\Game"            films the game cannot find, from there
build\swgbrecomp.exe --run --fullscreen --filter integer      borderless fullscreen, whole-number scaling
build\swgbrecomp.exe --run --windowed --size 1280x960         windowed at 1280x960 client size, overriding saved prefs
py -3 tools\conformance.py                                    the milestones, PASS/FAIL
build\swgbrecomp.exe --run --mp-join 192.168.1.7             multiplayer: also look for games there (docs/multiplayer.md)
```

### The picture: scaling, fullscreen, pacing

The game draws a fixed frame (800x600, 1024x768, 1280x1024: always 4:3); the
window can be any shape. The frame is fitted into the client area with its
aspect kept and black bars, and the mouse is mapped through that same
rectangle (a click in a bar lands on the nearest edge of the picture).

| Flag | Hotkey | What |
|---|---|---|
| `--filter sharp\|smooth\|nearest\|integer` | `Alt+F12` cycles | `sharp` (default): nearest inside a texel, a one-pixel blend at its edges, so no shimmer and no blur at fractional scales. `smooth`: bilinear. `nearest`: nearest neighbour at any size (uneven pixels at odd scales). `integer`: nearest, whole multiples only (bars around, falls back to a fit when the window is smaller than the frame). The window title shows the filter. |
| `--fullscreen` / `--windowed` | `Alt+Enter` toggles | Borderless fullscreen across the monitor the window is on (`--windowed` overrides a saved fullscreen state). The desktop's display mode is never changed, so Alt+Tab and other monitors behave as for any window. |
| `--scale N` | | The window starts at N times the game's mode (1..16; default: 85% of the screen height), overriding any saved `--size`. Resize it freely after that. |
| `--size WxH` | | Start with a `W`x`H` client area (`320x240..8192x8192`), overriding `--scale` and any saved size. |
| `--refresh HZ` | | Pace frames to HZ instead of the monitor's refresh rate. `IDirectDraw::GetMonitorFrequency` also reports the window's live monitor refresh rate (clamped to `24..1000` Hz, or `60` headless). |
| `--present gdi\|d3d11` | | How the picture reaches the window: GDI (default) or a Direct3D 11 flip-model swap chain that scales on the GPU (falls back to GDI if it cannot start); [performance.md](performance.md). |
| `--vsync` | | With `--present d3d11`, wait for vblank in `IDXGISwapChain::Present(1, 0)` instead of `Present(0, 0)`. |
| `--smooth` | `Alt+F11` toggles | Draw units interpolated between simulation steps ([framerate.md](framerate.md#--smooth-drawn-between-steps)); prints `[smooth] on` / `[smooth] off`. |
| `--present-log` | | Once a second on stderr: presents, frames shown, the refresh rate and filter, and how many frames the timer showed (held back, window damage, a text field up). |

Interactive runs remember your last client window size (`320x240..8192x8192`),
scaler `--filter`, and `--fullscreen`/`--windowed` state under
`HKCU\Software\swgb-recomp\HostPrefs` (`hostprefs.h`). Explicit CLI flags
(`--windowed`, `--fullscreen`, `--size`, `--scale`, `--res`, `--filter`) always
override saved preferences, and scripted/headless test runs (`--headless`,
`--keys`, `--keys-live`, `--watchdog`, or `--run` omitted) never read or write
saved preferences so tests stay isolated.

The game presents far more often than a display refreshes (every
`Unlock`/`ReleaseDC` of a primary without a back buffer: tens of thousands a
second while loading, a handful in an idle menu). A frame is drawn when a
refresh interval has passed since the last one; otherwise it is held, and a
one-shot timer draws the latest after the interval, so the last frame before
the game goes quiet is never lost. `--shot`, `--record` (30 fps by the wall
clock, with the sound: [recording.md](recording.md)) and `--frames` (1..INT_MAX) still see every frame they need, and the game's text
fields are composed into the frame that is drawn. (Invalid values for `--record-fps`, `--frames`, `--scale` or `--filter`, and options missing a value, exit 1.)

The mouse and the map's edge scrolling follow the letterbox: the game scrolls
when the cursor is within a few pixels of its window's edge, so the game
window's rectangle is reported as the game's own `0,0,W,H`, and the cursor
(clamped to the picture) reaches `0` and `W-1` at the window's or monitor's
edge on all four sides, in any window shape, fullscreen and at any `--res`.
The bars count as the edge. While another window is active the game sees the
cursor in the middle of its picture (no scrolling), and in fullscreen the
cursor is confined to the window while the game is active. The game's own
cursor is restored when the pointer comes back from another window. Fullscreen
survives the game's own window changes at a mode change (Standard Game
start, back to the menus).

The game sees its window as it saw a real fullscreen mode: at 0,0 and exactly
the mode's size (`GetWindowRect` and `GetClientRect`), and its own
`MoveWindow` and `SetWindowPos` of it do not move or size it. Windowed, the
window is yours: at a mode change it keeps its height and takes the new
mode's shape (1280 x 1024 is 5:4), unless you have sized it yourself, when
it stays as you left it.

For scripted tests (`--keys`, see testing.md), all headless: the cursor is a
virtual one, read back by the game as a real cursor is (screen, client,
letterbox, game pixels). `size:W:H` resizes the window's client area,
`wshot=FILE` writes the window as it would be drawn (bars and all, any filter),
`wmove:X:Y` and `wclick:X:Y` take window pixels, each a number or a place
(`L R C`, `T B C`, `PL PR PT PB` for the picture's edges, `BL BR BT BB` for the
middle of a bar, with an offset: `wmove:R:C`, `wmove:PL+60:C`), `alt+enter` and
`alt+f12` press the hotkeys, `setcursor` has the pointer come back into the
window (the game's cursor must survive), and `--keys @FILE` reads the script
from a file, a step to a line. `ldown:X:Y` and `lup:X:Y` press the left button
and release it, with any `move:` steps between them sent as a drag (the
game's box select). `ctrl+KEY` and `shift+KEY` hold the modifier around the
key, so the game's `GetKeyState` sees it (`ctrl+1` makes a control group).
`--keys-live FILE` runs steps appended to FILE while the game runs (`0:what`,
one a line), as they are read: a controller can look at a shot and answer it
(`tools/soak.py --mode fight`).

`--args "..."` passes switches to the game itself; `--game`, `--cd` and
`--exe` point at other folders; `--films DIR` is where the films are when
neither the game folder's `avi\` nor disc 2 has them ([movies.md](movies.md)).
`NATIVE32_TRACE_EH=1` logs every guest exception and where it lands.
`--fps N` and `--fps-log` are in [framerate.md](framerate.md); `--profile` and
what costs what in [performance.md](performance.md).

### Any resolution: `--res`

```
build\swgbrecomp.exe --run --res 1920x1080     the 1280 x 1024 Screen Size becomes 1920 x 1080
build\swgbrecomp.exe --run --res desktop       ... the desktop's size
```

The game's third Screen Size (Options) becomes
the size given, and the Options dialog names it ("1920 x 1080"). Choose it
once: the game keeps the choice in the registry as 1280, so a later run
without `--res` plays at 1280 x 1024. 800 x 600 and 1024 x 768 are
unchanged, and so are the menus, which are always 800 x 600. The width is
rounded down to a multiple of 4 (1366 becomes 1364); sizes from 800 x 600 to
4096 x 4096.

In a game, the interface is laid out at the largest of the game's own
sizes that fits (1280 x 1024 from 1280 wide and 720 high, else
1024 x 768, else 800 x 600): its art and panels sit at the bottom,
centred, and the map view takes all the rest of the screen. Beside the
interface, `--hud-sides fill` (the default) continues the interface art
itself: each row goes on with the art's outermost 12 columns (10 at the
1024 layout, 8 at 800), mirrored back and forth, so its top and bottom rims
run across the screen and the frame becomes a ribbed plate in the
civilization's own colours, with no seam and no copied button.
`--hud-sides black` leaves the sides black, as before. Neither moves a
panel: the map's clickable area and the minimap are the same either way.
Dialogs centre on the whole screen. Save Game and Load (the Saved Game
screen), screens of their own, are the largest of the game's sizes that
fits, centred, with black around them. The Technology Tree switches
temporarily to the largest native size that fits (1280 x 1024 at 1920 x 1080
and 2560 x 1440) and Hotkeys switches to its native 800 x 600 so the
presenter scales them to fill the window with exact mouse mapping, restoring
W x H when closed; the Scenario Editor uses the whole screen. Tested at 1024x600,
1280x720, 1366x768, 1600x900, 1920x1080, 2560x1440 and 3440x1440:
selection, the command buttons, the minimap, scrolling at the right edge,
the menu and its dialogs, switching between every size and WxH from the
in-game Options, saving and loading, and quitting to the menus and playing
again.

A game loaded or restarted from the game menu at WxH is laid out like the
first one. Until 2026-11-27 it was not: the game makes the new game's screen
while the mode is already WxH, and its `set_screen_size` asks the screen to
lay itself out only when the size changes, so the new screen kept the 800 x
600 layout in the top-left corner, with whatever was in memory around it.
The host now keeps such a screen at the base size until its interface
exists, then lays it out itself. Whenever a game screen still leaves part of
a WxH frame (one not laid out for WxH), the host clears the rest to black
and logs `[res] game screen ... covers WxH of WxH: the rest cleared`.

![A skirmish at 1920 x 1080, command center selected](screenshots/widescreen-1920x1080.png)

How it works is in `src/runtime/widescreen.c`. In short: the game's
virtual `set_screen_size` call (and the game screen's own resize, draw
and paint methods) are indirect calls, so the host takes them over
(`recomp_lookup_manual`) and lays the screen out at the base size before
moving the panels. `SWGB_RES_DUMP=FILE` writes the game screen's panel
tree after each layout. `SWGB_RES_TRACE=FILE` logs every new indirect
call, with its target, caller, vtable and arguments, from the first mode
change on; use it to find more of them.

## Environment variables

Every variable the hosts and tools read, in one place.
`tests/unit/test_tools.py` (`EnvVars`) checks that each name the sources in
`src/` and `tools/` read is in this section, so a new one has to be added
here. Unset means off unless the row says otherwise.

| Variable | Read by | What it does |
|---|---|---|
| `SWGB_CD` (alias `CD_DRIVE`) | both hosts | The play disc: a drive letter on Windows (`E`), a folder on Linux (disc 2's mount point, or `work/disc` for a Steam copy). `--cd` overrides it. Linux falls back to the Steam Saga under `~/.steam` or `~/.local/share/Steam` ([linux-macos.md](linux-macos.md)). |
| `SWGB_FPS_STACK` (alias `FPS_STACK`) | Windows host, `framerate.c` | `<n>[:VA]` with `--fps-log`: every 3 s, the lifted callers of `--fps-log`'s counter `n` (only calls from function `VA`, if given) ([framerate.md](framerate.md)). |
| `SWGB_RES_DUMP` | both hosts, `widescreen.c` | `FILE`: the game screen's panel tree after each layout (`test.py`'s `widescreen/*` layout check reads it). |
| `SWGB_RES_TRACE` | both hosts, `widescreen.c` | `FILE`: every new indirect call from the first mode change on, with its target, caller, vtable and arguments (`--res` above). |
| `SWGB_SMOOTH_LOG` | both hosts, `smooth.c` | `FILE`: every object draw `--smooth` moved, for `tools/smooth_check.py` ([framerate.md](framerate.md#--smooth-drawn-between-steps)). |
| `SWGB_ICALL_CONTINUE` | both hosts, `coverage.c` | Not `0`: an unresolved indirect call is reported once and the run carries on instead of stopping with exit 5 ([lifting.md](lifting.md)). |
| `SWGB_MP_ANY_BUILD` | both hosts, `dplay.c` | `1` on the hosting side: a joiner with another build is let in. For tests only (`mp_pair.py --run b=EXE` sets it) ([multiplayer.md](multiplayer.md)). |
| `SWGB_PORT_BASE` | both hosts (`dplay.c`), `tools/mp_pair.py`, `tools/test.py` (`tools/checks/common.py`) | Base UDP/TCP port for DirectPlay discovery and multiplayer tests when `--mp-port` / `--port-base` is not passed (default `2300` in hosts/`mp_pair.py`, `2340` in `test.py`; [testing.md](testing.md)). |
| `SWGB_NO_RESOLVE_CACHE` | Windows host, `resolve.c` | Set: the indirect-call cache is off, every call goes through the dispatch table's search ([performance.md](performance.md)). |
| `SWGB_NO_TICK_PACE` | Windows host, `framerate.c` | Set (and not `0`): default in-game pacing draws at the display's refresh even when `--smooth` is off, instead of skipping redundant redraws between 20 Hz simulation steps ([performance.md](performance.md)). |
| `SWGB_PAINT_HEADLESS` | Windows host, `present.c` | Set: a headless run still scales and paints into its window, so the presenter's cost is in the figures (`perf_ab.py` sets it) ([performance.md](performance.md)). |
| `SWGB_MSG_TRACE` | Linux host | Set: logs the focus, key and paint messages the game window gets. |
| `SWGB_CHILD_TRACE` | Linux host, `fields.c` | Set: logs the visible child windows (text fields, films) once a second. |
| `PCRECOMP_MUTE` | pcrecomp `native32`; the Windows host sets it | `1` mutes the game's sound. `--headless` sets it to `1` unless it is already set, so `PCRECOMP_MUTE=0` keeps a headless run's sound. |
| `NATIVE32_HEADLESS` | pcrecomp `native32`; the Windows host | Set by `native32_headless()` in the run it starts on the private desktop. The host reads it to know that its window may be shown there. Not set by hand. |
| `NATIVE32_TRACE_EH` | pcrecomp `native32` | `1`: logs every guest exception and where it lands ([exceptions.md](exceptions.md)). |
| `PCRECOMP` | `run_lift.py`, `build-linux.sh`, `setup.sh`, `tools/setup.ps1`, `tools/test.py`, `tools/steamstub_swgb.py` | The pcrecomp checkout. Default: `..\pcrecomp` beside this folder. |
| `BUILD_DIR`, `BUILD_TYPE`, `CMAKE_ARGS` | `build.cmd`, `build-linux.sh` | The build folder (default `build`, `build-linux`), the CMake build type (default `RelWithDebInfo`) and more CMake options (`-DGEN_OPT=/Od`). |
| `SWGB_LTCG`, `SWGB_PGO`, `SWGB_PGO_DIR` | `build.cmd` | Opt-in MSVC Whole Program Optimization (`SWGB_LTCG=ON`: `/GL` + `/LTCG`) and Profile-Guided Optimization (`SWGB_PGO=OFF\|GEN\|USE`, `.pgd` directory `SWGB_PGO_DIR`, default `BUILD_DIR`). Both default to `OFF`. |
| `CC` | `build-linux.sh`, `setup.sh`, `tools/test.py` | The C compiler for the native host and the Linux units (default clang). |
| `SWGB_STAR` | `tools/swgb/runner.py` (`test.py`, `soak.py`, `mp_pair.py`) | The folder that holds the test game folders, baselines and results. Default: `"star"` in git-ignored `tools/local.json`, else `work/` in this checkout ([testing.md](testing.md)). |
| `SWGB_MAX_JOBS` | `tools/swgb/runner.py` (`test.py`) | Caps `--jobs` in `test.py` (else `max_jobs` in `tools/local.json`, or the machine's CPU cores) ([testing.md](testing.md)). |
| `WSL_DISTRO`, `WSL_CHECKOUT` | `tools/mp_pair.py` | For `--wsl`: the WSL distribution (default `Ubuntu`) and the Linux path of the checkout that has `build-linux/`, `game/` and `work/` ([multiplayer.md](multiplayer.md)). |
| `RECOMP_LAUNCHER` | `tools/setup.ps1` | `1` under recomp-launcher: never waits for Enter, never clears the console. |
| `SUDO_ASKPASS` | `setup.sh` | The password helper when there is no terminal. |

Read from the system, never set for this project: `HOME` and `TMPDIR` (the
Linux host: the Steam fallback above, and its per-run temp drive),
`TEMP`, `SystemRoot`, `COMPUTERNAME`, `ProgramFiles`, `ProgramFiles(x86)`,
`LOCALAPPDATA`, `USERPROFILE`, `Path` and `VSCMD_ARG_TGT_ARCH` (the tools,
finding Windows, Python, Visual Studio and a temp folder, and naming the
machine in a report).

## Build options

`build.cmd` configures CMake with Ninja for 32-bit MSVC and builds
`build\swgbrecomp.exe`. `-DGEN_OPT=/Od` (in `CMAKE_ARGS`) compiles the
generated C unoptimized, much faster; the default is `/O2` (`/O1` until
2026-11-26: [performance.md](performance.md#the-whole-lift-at-o2-2026-11-26-now-the-default),
`-DGEN_OPT=/O1` for it: 10% shorter, 8-11% slower in a late game).
Whole Program Optimization (`-DSWGB_LTCG=ON` or `SWGB_LTCG=ON`) and
Profile-Guided Optimization (`-DSWGB_PGO=GEN` to instrument with
`/LTCG /GENPROFILE`, train and merge `.pgc` files with `pgomgr /merge`, then
reconfigure with `-DSWGB_PGO=USE` for `/LTCG /USEPROFILE`; optional
`-DSWGB_PGO_DIR=DIR` for the `.pgd` location, default `BUILD_DIR`) are
supported and `OFF` by default. On a
[recomp-netlab](https://github.com/sp00nznet/recomp-netlab) farm:
`netlab build swgb-recomp` (recipe `projects/swgb-recomp.env`, `/Od`), which
lands the build in `build-farm\`.

Layout: `run_lift.py` (lift driver), `src/runtime/` (host, `softdd`
DirectDraw, `present` for scaling, fullscreen and pacing, the deflate decoder), `tools/` (setup, the update unpacker, the
conformance harness), `third_party/miniz` (MIT) and `third_party/stb_vorbis`
(public domain or MIT; both in [NOTICE.md](../NOTICE.md)), and the
gitignored `game/`, `cd/`, `work/` and `src/recomp/gen/`.

## Clone Campaigns

The expansion is a second lift and a second host, `swgbrecomp_cc.exe`,
from Steam's install (its `Game` folder has the `_x1` data and
`battlegrounds_x1.exe`):

```
py -3 tools\steamstub_swgb.py game\battlegrounds_x1.exe work\battlegrounds_x1.exe
py -3 ..\pcrecomp\tools\disasm\disasm32.py work\battlegrounds_x1.exe -o work\functions_x1.json
py -3 run_lift.py --build cc --all
build.cmd
build\swgbrecomp_cc.exe --run
```

Expected: `Functions: 21057` (about two minutes), then `lifted 21069
not-lifted stubs 0   errors 0` and 5.5M lines of C in `src\recomp\gen_cc\`
(74 balanced files).
`build.cmd` builds `swgbrecomp_cc.exe` beside `swgbrecomp.exe` whenever
`src\recomp\gen_cc` has a lift in it. Its default `--exe` is
`work\battlegrounds_x1.exe`. Lift `battlegrounds_x1.exe`, not
`battlegrounds_cc.exe`: that one is the same build with a community
widescreen mod in it, and `run_lift.py` refuses it ([lifting.md](lifting.md#clone-campaigns)).

It is built as the base game is: `GEN_OPT` (`/O2`; it was `/O1`, with
`/O2` for the seven files the base game's four hot ones became in x1, a
list that went when the whole lift became `/O2`). At `/O2` it took 32.5 minutes here on a busy
machine, 7.8 GB for the compilers at once and 2.7 GB for one. The full build took 25 minutes here: 11 for 52 files at
`-j 6`, then 14 for `recomp_0039.c` alone, whose compiler peaks near 4 GB
of commit (the base game's own large files are alike). Windows without a
pagefile limits commit to the size of RAM whatever is free, so on a busy
machine a few compilers at once fail with `C1002: compiler is out of heap
space`: build with fewer jobs (`build.cmd -j 4`, then `-j 1` for what is
left). Do not fall back to `/Od` to play: its frames are about eight times
larger, and the sprite decoder's nesting then overflows the 16 MB stack
([lifting.md](lifting.md#clone-campaigns)).

To play it, as the base game but with its own host and exe, and the game
folder for its films (`xlogo1.avi`, `xintro.avi` are at the top of Steam's
`Game`):

```
build\swgbrecomp_cc.exe --run --sound --exe work\battlegrounds_x1.exe --game game --films game --res desktop --fullscreen
```
