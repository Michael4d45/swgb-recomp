# Performance

Where the CPU goes, what was changed, and how to measure it. Measured
headless (`--headless --multi`, pcrecomp's private desktop) on 2026-11-22,
v1.1, a 20-thread machine, the display at 180 Hz; the scripted skirmish of
[testing.md](testing.md) at 800x600 and at `--res 2560x1440 --fullscreen`
(what `play.ps1` runs on a 2560x1440 monitor). Headless runs normally never
draw into the window; these were run with `SWGB_PAINT_HEADLESS=1`, so the
presenter's scaling and GDI copy are in the numbers too.

## In short

| Scenario | | CPU (process, % of a core) | frames drawn/s | shown/s | CPU ms a drawn frame |
|---|---|---|---|---|---|
| Menus, idle | before | 97% | 4 | 4 | (idle loop: ~130,000 passes/s) |
| | after | 10% (game thread 6%) | 4 | 4 | (idle loop: ~1,000 passes/s) |
| Skirmish 800x600 | before, default | 97% | 901 | 180 | 1.08 |
| | before, `--fps 180` | 39% | 184 | 179 | 2.12 |
| | **after, default** | **18%** | 184 | 181 | 0.98 |
| | after, `--fps off` | 97% | 876 | 180 | 1.11 |
| Skirmish 2560x1440 fullscreen | before, default | 99% | 150 | 96 | 6.6 |
| | before, `--fps 180` (`play.ps1`) | 98% | 115 | 111 | 8.5 |
| | **after, default** | **38%** (55% with `--fps-log`) | 185 | 180 | 2.1 |
| | after, `--fps off` | 97% | 335 (530-800 not painting) | 179 | 2.9 (1.2-1.8) |
| Loading a map | before / after | 97% / 69-77% | (coalesced) | | under a second either way |

"Before" is `main` at c4eed56 plus the profiler and the `--fps-log` fix;
"after" is this track. `--fps-log`'s own frame compare costs ~15% at
2560x1440, so the 1440 "after" is given without it as well. The uncapped
1440 rows vary with the random map (the view's contents). A drawn frame is
one Blt to the primary; "shown" is what the presenter drew into the window
(one a refresh at most).

So: in the menus the game no longer spins a core; in game it draws at the
display's refresh by default (it drew 5 frames for every one shown); and at
2560x1440 the player gets the full 180 frames a second for 38% of a core,
where `play.ps1`'s `--fps 179` got 111 for a whole core.

## What was changed

1. **The idle loop waits** (`framerate.c`). The game's message loop calls
   `PeekMessageA` and, when there is no message, its idle, with no `Sleep`
   anywhere. In the menus that was ~130,000 idle passes a second, each
   polling every DirectSound buffer's status (`IDirectSoundBuffer::GetStatus`,
   vtable +0x24, from `sub_00544540`) and `timeGetTime` (~600,000 calls a
   second from `0x00428A80`). The host now waits up to 1 ms for input
   between passes (`MsgWaitForMultipleObjects`, so a key or a click ends the
   wait at once): 1,000 passes a second, input never later than before.
2. **The frame rate defaults to the refresh** (`framerate.c`, `present.c`).
   Track 5's `--fps N` pacing is the default, at the refresh the presenter
   paces to: a frame drawn faster than that is never shown. The simulation
   steps on the wall clock (every 50 ms, [framerate.md](framerate.md)), so
   game speed is unchanged from 10 frames a second up. `--fps N` still sets
   it; `--fps off` is the old behaviour. The refresh is looked up again
   every 2 s (a window moved to another monitor) instead of on every frame.
3. **Indirect calls are cached** (`resolve.c`). Every C++ virtual call and
   function pointer of the lifted code resolves its guest address through
   `recomp_lookup`, a binary search of 20,802 functions: 31% of the game
   thread in the menus, 13% in game. The host's `recomp_lookup_manual`
   (asked first) answers from a 4,096-entry direct-mapped table filled from
   `recomp_lookup` itself; only answers that are the dispatch table's for
   that address are kept, and the cache is bypassed while the caller is a
   `__local_unwind2` (native32 answers those differently). pcrecomp has a
   cache of its own (`RECOMP_RESOLVE_CACHE`), but it is compiled into the
   generated code. `SWGB_NO_RESOLVE_CACHE=1` turns this one off.
4. **The presenter draws only dirty bands** (`scaler.c`, `present.c`,
   `present_d3d.c`). Each shown frame was converted to 32 bits, scaled and
   copied to the window whole: at 2560x1440 that was 57% of the game thread
   (`scale` 27%, `to32` 15%, the GDI copy 15%). Now the frame is compared with
   the last row by row and each changed source row is converted (and, when
   scaled, horizontally resampled) immediately while still in cache; unchanged
   interior rows are skipped even when distant bands change on the same frame
   (e.g. a unit near the top and another near the bottom, or `--smooth`
   updating 80-90 frames/s). Changed picture rows are coalesced into up to 16
   `[y0, y1)` bands (gaps under 16 rows merged; >16 spans or a fresh frame
   collapse to `[0, dh)`), and both GDI (`SetDIBitsToDevice`) and Direct3D 11
   (`UpdateSubresource`) upload only those bands (DWM keeps the rest of the
   window's picture). The scaler is separable (picture rows copied or blended
   with SSE2, touching only rows whose vertical filter taps read a changed
   source row); at 1:1 the converted frame is the picture. Output and banded
   uploads are bit for bit the old scaler's across all four filters
   (`tools/present_bench.c`). The whole picture is drawn at a resize, a mode
   or display change, a filter change, and once a second.
5. **A WM_PAINT is not damage** (`host.c`, `present.c`). The game draws
   every frame through its own `UpdateWindow` -> `WM_PAINT`, and the host
   treated each one as damage: it killed and re-armed the pacing timer
   (4.5% + 1.4% of the game thread) and asked the monitor's refresh again
   (`EnumDisplaySettings`) on every frame. A paint now only asks that the
   current frame be shown again (the 100 ms timer does it if nothing new
   comes); a resize or display change still lays out and draws everything.
6. **`--fps-log` measures less of itself**: it found changed frames with a
   64-bit hash of every word (`_allmul` on 32-bit), 41% of the game thread
   at 2560x1440; it now compares with a copy of the last frame.

### The presenter, per frame (`tools/present_bench.c`)

The scaler alone, milliseconds a frame on this machine (old = the one-pass
scaler before this track; "1-band" = 40 changed rows, a cursor moving;
"2-band" = 20 rows at the top + 20 rows at the bottom, where a bounding box
would convert and copy the whole frame; "same" = an unchanged frame). "gdi all"
and "gdi 2bd" are `SetDIBitsToDevice` into a memory DC for the whole picture vs
the two coalesced bands.

| frame | picture | filter | old | new, all | 1-band | 2-band | same | gdi all | gdi 2bd |
|---|---|---|---|---|---|---|---|---|---|
| 800x600 | 1440x1080 | sharp | 2.98 | 1.43 | 0.13 | 0.13 | 0.03 | 0.31 | 0.02 |
| 800x600 | 1920x1440 | sharp | 5.13 | 2.12 | 0.17 | 0.16 | 0.03 | 0.78 | 0.02 |
| 800x600 | 2880x2160 | sharp | 10.80 | 3.71 | 0.23 | 0.21 | 0.03 | 2.13 | 0.06 |
| 1024x768 | 1920x1440 | sharp | 5.85 | 2.49 | 0.17 | 0.16 | 0.05 | 0.78 | 0.01 |
| 2560x1440 | 2560x1440 | sharp | 3.63 | 1.02 | 0.27 | 0.27 | 0.25 | 1.05 | 0.01 |
| 2560x1440 | 3840x2160 | sharp | 16.19 | 8.72 | 0.54 | 0.46 | 0.25 | 3.25 | 0.03 |
| 2560x1440 | 3840x2160 | smooth | 23.68 | 11.72 | 0.52 | 0.48 | 0.20 | 3.09 | 0.03 |

In paired headless A/B runs at 2560x1440 fullscreen (`SWGB_PAINT_HEADLESS=1`,
`--profile`) against the bounding-box presenter:

- **`sk1440`** (1v1 skirmish): `present_paint` fell from 18.7% to 10.0% of
  active game-thread samples (-47%), 8->32-bit conversion fell 5.0x (2.76% to
  0.56%), and `win32u.dll` GDI copies fell 48% (5.57% to 2.90%).
- **`late1440`** (7 AIs): `present_paint` fell from 9.3% to 6.0% (-36%),
  conversion fell 2.15x (3.44% to 1.60%), `win32u.dll` fell 35% (5.04% to
  3.30%), and whole-frame CPU ms/frame improved 4.9% (ratio 0.951, 0.932-0.970).
- **`late1440` with `--smooth`**: `present_paint` fell from 9.0% to 5.9%
  (-34%), conversion fell 2.0x (3.36% to 1.68%), `win32u.dll` fell 29% (4.58%
  to 3.23%), and whole-frame CPU ms/frame improved 7.3% (ratio 0.927,
  0.877-0.976).

In game 9 to 30 frames a second differ from the one before (the world steps
20 times a second; the cursor, which the game draws itself, moves more
often), so most shown frames cost a compare. Scaled `nearest` and `integer` are
drawn by GDI (`StretchDIBits`), cheap at any size, and skipped when nothing
changed; at 1:1 they use banded `SetDIBitsToDevice`.

## Where the time goes now

`--profile` (below), the game thread, while it runs:

- **Menus:** 6% of a core; what is left is the idle's own work (x87 helpers
  `fp_push_impl`/`fp_pop_impl` and `sub_00629DA0` and its neighbours).
- **In game, 800x600, 180 frames a second:** 18% of a core. The compare of
  the frame (`scaler_run`, 14% of the samples), softdd's Blt of the frame to
  the primary (`memmove`, 13%), the flag helpers of the generated code
  (`recomp_cond`, `recomp_cond_cf`: 17%), the lifted code itself (24%),
  window calls (10%).
- **In game, 2560x1440:** 38% of a core; the game's own frame is about
  2 ms: lifted code and its flag helpers (`sub_006094D0`, the map view's
  drawing, is 21% on its own), softdd's Blt, the compare.

`recomp_cond` and `recomp_cond_cf` are `static inline` in pcrecomp's
`recomp_types.h`, compiled into every generated file; at `/O1` they are not
inlined, so every lifted conditional branch whose flags come from another
block is a call. The experiment below tried `/O2` on the hot files, and
`__forceinline`.

## The generated code at /O2

The 53 generated files (5.4M lines) were built at `/O1` because `/O2` on all
of them stalled a build farm (Shogo's lift); since 2026-11-26 they are `/O2`
(the next section). First tried here on what the profiles say is hot:

- `profile_report.py --hot` lists the lifted functions that cover 90% of
  the lifted code's own time (with the helpers they call): 186 functions
  over both resolutions, 86,000 lines, in 32 of the files; 4 files
  (`recomp_0040.c`, `0051`, `0050`, `0022`) hold 93% of it at 2560x1440.
- **Compile time is not the problem for these:** at `/O2 /Ob2` the four
  whole files took 27 s (`recomp_0040.c`, 224,000 lines), 20 s, 11 s and 4 s
  each, single-threaded (the 186 functions alone: 128 s, one chunk of them
  taking most of it).
- **The gain is small.** With the 186 functions at `/O2` (linked first) the
  flag helpers' time fell by 60% (0.31 to 0.12 and 0.66 to 0.27 ms a frame
  at 2560x1440, uncapped) and the whole frame by 6% and 23% in two runs; at
  800x600 nothing measurable (1.17 to 1.18 ms). With the four files at
  `/O2` in a lib of its own, capped at 180 at 2560x1440 with the presenter:
  38% (36, 41, 37) against 35% (39, 32, 35) of a core, helpers 0.49 to
  0.30 ms a frame on average: within the run-to-run spread of the random
  maps.
- So `CMakeLists.txt` gets `GEN_HOT_FILES` (generated file names) and
  `GEN_HOT_OPT` (`/O2`), set to those four files. It applies only to a full
  build of the generated code (not with `SWGB_GEN_LIB`), costs nothing in
  compile time (at `/O1` the four took 31, 29, 17 and 5 s; at `/O2` 27,
  20, 11 and 4 s) and buys a few percent at 2560x1440. A re-lift moves
  functions between files: pick them again with `--hot`
  (`-DGEN_HOT_FILES=` to turn it off). The Windows build has dropped them
  since the whole lift became `/O2` (next section). The Linux build keeps
  them (`cmake/native.cmake`): its lift is `-O1`, its hot files `-O2`.
- **`__forceinline` on the helpers is worse:** with it, `recomp_0040.c` at
  `/O1` took 237 s to compile instead of 31 (tried in a pcrecomp worktree,
  not kept). `/O1` inlining big functions is what is slow; `/O2` is not.
  These numbers also suggested `/O2` for the whole lift may no longer stall:
  the next section is that build.

## The whole lift at /O2 (2026-11-26): now the default

`GEN_OPT` is `/O2` (`-DGEN_OPT=/O1` for the old build). Measured headless on
the same machine as above, while up to nine other agents' builds and games
shared it: the noise is why every figure is several runs, and why the two
builds ran side by side (`tools/perf_ab.py --pairs`, below).

**The build** (a full build of the generated C, Ninja on 20 threads, the
64-bit-hosted `cl`; the 4 `GEN_HOT_FILES` are `/O2` in both):

| | `/O1` (the old default) | `/O2` |
|---|---|---|
| Base game, wall time | 30.6 min (1,833 s for the 53 files) | 34.0 min (2,036 s) |
| ... compile time summed over the files | 5,653 s | 7,113 s (+26%) |
| ... the slowest file, `recomp_0039.c` | 1,771 s | 1,970 s |
| ... then `recomp_0035.c` | 572 s | 908 s |
| Compilers' memory at once (private bytes, peak) | 5.5 GB | 6.8 GB |
| One compiler's peak | 2.6 GB | 2.8 GB |
| `swgb_gen.lib` / `swgbrecomp.exe` | 351 MB / 105.7 MB | 396 MB / 124.3 MB (+18%) |
| Clone Campaigns, wall time | 17.4 min (integration's, 2026-11-22) | 32.5 min (8,548 s summed) |
| ... memory at once, one compiler | | 7.8 GB, 2.7 GB |
| `swgbrecomp_cc.exe` | 110.4 MB | 126.6 MB |

`/O1` and `/O2` of the base game were built the same day, an hour apart; the
Clone Campaigns `/O1` figure is from another day's load and is not a fair
comparison. Either way one file, `recomp_0039.c`, is most of the wall time
(it starts with the others and finishes alone); `/O2` adds about 10% to the
wall time of a build and nothing stalled. Peak memory stays far below the
machine's 32 GB.

### Balanced C chunking (2026-11-28)

Fixed 400-function chunking (`--split 400`) clustered large switch-heavy
alias functions together (`recomp_0039.c`: 17.90 MB, 416k lines, 53 bodies
over 3k lines), leaving 19 of 20 threads idle for most of the build.
`run_lift.py` now packs functions with Longest-Processing-Time-first (LPT)
line-budget chunking (`--max-lines 75000`, isolating any function
`>= --solo-lines 15000` into its own file, sorting chunks heaviest
`sum(lines^2)` first so Ninja starts long poles at t=0, and keeping
`--split` as a deprecated override) and lifts across parallel worker
processes (`--jobs`, default auto up to 8):

| | `--split 400` (`main`) | Balanced (`--max-lines 75000`) |
|---|---|---|
| Base generated files / size range | 53 files (`0.23-17.90 MB`) | 72 files (`3.33-3.53 MB`, `74,649-74,665` lines) |
| Clone Campaigns files / size range | 53 files (`0.24-16.74 MB`) | 74 files (`3.33-3.55 MB`, `74,277-74,292` lines) |
| Base lift wall time (`run_lift.py`) | 77.2 s (`--jobs 1`) | 22.7 s (parallel default, byte-identical) |
| Base `/O2` wall time (`swgb`) | 34.0 min (`2,036 s`, `-j 20`) | 20.6 min (`1,234.0 s`, `-j 10`*) |
| ... summed compile time (`swgb_gen`) | 7,113 s (17.5% avg thread util) | 11,893.4 s across 73 objs (96.4% of `-j 10`*) |
| ... slowest file / 2nd slowest | `recomp_0039.c` (1,970 s) / `0035` (908 s) | `recomp_0001.c` (741.8 s, ends 492 s early) / `0015` (563.1 s) |
| One compiler's peak / all active `cl.exe`s | 2.8 GB / 6.8 GB | 1.02 GB / 7.61 GB |
| `swgb_gen.lib` / `swgbrecomp.exe` | 396 MB / 124.3 MB | 398.7 MB / 124.5 MB |

\* `-j 10` was sized dynamically from 12.32 GB free commit on a pagefile-less
32 GB machine after probing `recomp_0000.c` (`0.82 GB`, `22.4 s`), and ran
concurrently with external `cl.exe` activity (up to 32 `cl.exe` processes
at once, inflating per-file times; ~12.3 min uncontended `-j 10` equivalent
at the `7,113 s` baseline sum). All 20,820 base and 21,069 CC function
bodies remain byte-identical (`tools/lift_check.py`).

**The game** (`tools/perf_ab.py --pairs --runs 5`: both builds at once in
each round, the first build first in even rounds; figures are medians of the
seconds, from 20 s into the game to its end; "ms a frame" is the process's
CPU time over the window divided by the frames drawn in it; the last column
is the median of `/O2` over `/O1` round by round, and its range):

| Scenario | build | CPU % of a core | frames drawn/s | shown/s | CPU ms a frame | `/O2` / `/O1` |
|---|---|---|---|---|---|---|
| Menus, 50 s | `/O1` | 2.5 (2-3) | 4 | 4 | | |
| | `/O2` | 2.5 (2-3) | 4 | 4 | | |
| Skirmish 800x600 (one Easiest computer, Tiny Savannah) | `/O1` | 12 (11-14) | 184 | 181 | 0.66 (0.60-0.80) | |
| | `/O2` | 12 (11-14) | 184 | 181 | 0.64 (0.63-0.72) | 0.99 (0.80-1.15) |
| ... `--fps off` | `/O1` | 92 | 944 (929-948) | 180 | 0.97 (0.93-1.03) | |
| | `/O2` | 91 | 945 (930-961) | 180 | 0.95 (0.93-1.03) | 1.00 (0.98-1.01) |
| Skirmish 2560x1440 fullscreen | `/O1` | 52 (39-61) | 185 | 179 | 2.81 (2.11-3.37) | |
| | `/O2` | 47 (44-70) | 185 | 180 | 2.56 (2.33-3.77) | 0.92 (0.69-1.34) |
| ... `--fps off` | `/O1` | 97 | 472 (426-518) | 180 | 2.04 (1.85-2.30) | |
| | `/O2` | 97 | 504 (432-536) | 180 | 1.89 (1.83-2.23) | 1.02 (0.80-1.09) |
| **Late game, 7 computers**, 800x600 | `/O1` | 58 (56-61) | 152 (150-154) | 136 (135-138) | 3.81 (3.71-4.06) | |
| | `/O2` | 56 (55-58) | 159 (158-163) | 142.5 (141-145) | 3.54 (3.32-3.64) | **0.92 (0.89-0.95)** |
| ... `--fps off` | `/O1` | 95 | 340 (307-343) | 150 (145-152) | 2.81 (2.76-3.06) | |
| | `/O2` | 95 | 357 (319-365) | 157 (154-158) | 2.67 (2.62-2.91) | **0.95 (0.90-0.98)** |
| **Late game, 7 computers**, 2560x1440 | `/O1` | 62 (58-64) | 144 (141-148) | 122 (120-125) | 4.32 (3.97-4.44) | |
| | `/O2` | 56 (56-69) | 153 (144-155) | 130 (128-131) | 3.74 (3.70-4.73) | **0.89 (0.84-1.09)** |

The late game is a save (`perf_ab.py --make-save 16`): me and two allies
against five computers, Moderate, a Normal Savannah map, 16 minutes at Fast
(about 24 minutes of game, every computer at Tech Level 3), loaded from
Saved Game and played 3 minutes by an idle player, the view on my base. It is
where the game is heaviest, and the only place it cannot keep to the
refresh: about 150 frames drawn a second at 800x600, 122-130 shown at
2560x1440. There `/O2` costs 8-11% less a frame, in four of the five rounds
or all five, and shows 5-7% more frames (122 to 130 a second at 2560x1440,
ranges that do not meet). A light skirmish is unchanged: its frame is mostly
the host's (the presenter, softdd's Blt), and the 1440 skirmish's random map
makes its rounds spread more than any difference between the builds.

The profile of the late game at 2560x1440 (`--profile`, one run each, the
same 155 s): the game thread ran 58,191 samples at `/O1` for 144 frames a
second, 53,975 at `/O2` for 153: about 13% less a frame. pcrecomp's helpers
in the generated code (`recomp_cond`, `fp_push_impl`, `fp_pop_impl`, ...)
fell from 13,070 samples to 8,694 (-33%): at `/O2` they are inlined into the
lifted functions. The lifted code itself fell 5% (19,582 to 18,651); the
host's share is the same work.

**Correctness.** `/O2` changes no result: `mp_pair.py --run b=EXE` played a
25-minute busy LAN game with A on the `/O1` host and B on the `/O2` one
(`SWGB_MP_ANY_BUILD=1` lets the join accept another build): 156 checkpoints
(312 sync records, 46.9 minutes of game, turn 6,210), none different; no
fault, drop or out-of-sync message. Clone Campaigns the same way, 20
minutes: 127 checkpoints (254 records, 38.2 minutes of game, turn 5,050),
none different. Soaks of the `/O2` hosts (`soak.py`): two 25-minute base
skirmishes (1 and 2 computers, Giant and Medium maps) and a 20-minute Clone
Campaigns one against 7 computers (Large Sea), no fault, stub or unresolved
call. The functional gate on the `/O2` build (both hosts):
`test.py --level functional --cc`, 35 passed, 0 flaky, 0 failed (17.9 min);
its frame-rate check at `--fps 60`: 6% and 5% of a core.

## Inline `recomp_cond` fast paths and MSVC tail calls (2026-11-28)

Even with the whole lift at `/O2`, `recomp_cond (gen)` remained the single
largest CPU hotspot (~25–26% of all game-thread samples in `sk1440`,
`late1440`, and `late1440-off`). `pcrecomp`'s `recomp_cond` / `recomp_cond_cf`
was an 83-line helper with three switches that computed all five flags
(including `recomp_parity8()`) before testing `cc`, so MSVC `/O2` refused to
inline it into large lifted functions. 99.3% of the 70,220 `recomp_cond`
calls in SWGB sit inside indirect-jump (`_ljump`) functions where every
instruction has a label.

In `pcrecomp` (pinned at `bf4a7a1` in `tools/pcrecomp_pin.sh`):

- **Per-condition inline fast paths (`recomp_types.h`, `lift32.py`):** split
  rare kinds (`FK_EFLAGS`, `FK_FCOM`, `FK_BT`) and rare conditions (`CC_O`,
  `CC_NO`, `CC_P`, `CC_NP`) into a cold out-of-line `recomp_cond_slow()`,
  compute `recomp_parity8()` only for `CC_P`/`CC_NP`, pack the hot `FK_*`
  kinds into contiguous ranges, and emit tiny per-condition helpers
  (`recomp_cond_e`, `recomp_cond_ne`, ..., `recomp_cond_b_cf`, ...) that
  compute only the 1–2 flags `cc` reads. Compile times on the hot files stay
  modest (`recomp_0051.c` 12.4 s, `recomp_0040.c` 42.5 s at `/O2`).
- **MSVC sibling tail calls (`recomp_types.h`, `generate.py`):** changed the
  non-`musttail` `RECOMP_TAIL_CALL(fn)` fallback to `do { (fn)(); return; } while (0)`
  (and added `RECOMP_ITAIL_EH` to pop `_ehf` before tail-jumping in the 13
  EH-framed functions). Previously, trailing `RECOMP_REGS_IN()` /
  `RECOMP_REGS_OUT()` after `(fn)()` defeated MSVC sibling tail-call
  elimination (`call ecx` instead of `jmp ecx`), causing `THIS_COD` sprite
  draw chains to recurse deep on the host stack; with larger inlined frames
  that recursion overflowed into guest `.data` (`0x007A2044`). With the fix,
  both `sub_006463D8` and `sub_0064F3C0` emit `jmp ecx` (`O(1)` stack).

**The game** (`tools/perf_ab.py --pairs --runs 3 --profile --scenario sk1440,late1440,late1440-off`,
`old` = integration `/O2` at `e70a0ab`, `new` = `/O2` at `bf4a7a1`, 0 bad runs):

| Scenario | build | CPU % of a core | frames drawn/s | shown/s | CPU ms a frame | `new` / `old` |
|---|---|---|---|---|---|---|
| Skirmish 2560x1440 (`sk1440`) | `old` | 61 (56-62) | 186 (186-186) | 169.5 (167-171) | 3.25 (3.033-3.375) | |
| | `new` | **42 (41-44)** | 185 (185-185) | 165 (164-170) | **2.24 (2.214-2.336)** | **0.692 (0.681-0.738)** |
| Late game 2560x1440 (`late1440`) | `old` | 80 (80-81) | 120 (119-124) | 115 (113-115) | 6.65 (6.579-6.710) | |
| | `new` | **64 (64-64)** | **139 (139-142)** | **121 (119-121.5)** | **4.67 (4.627-4.815)** | **0.709 (0.696-0.718)** |
| Late game 2560x1440 `--fps off` (`late1440-off`) | `old` | 98 (98-100) | 179 (174-195) | 122 (120-128) | 5.52 (5.173-5.866) | |
| | `new` | 98 (98-100) | **318 (309-327)** | **132 (132-134)** | **3.36 (3.237-3.523)** | **0.609 (0.552-0.681)** |

**Profile sample share** (mode 4, `--profile`):

- `sk1440`: `recomp_cond` fell from **26.28%** (13,823 samples) to **~1.2%** (`recomp_cond_l` 1.19%); total `lifted helper` **26.58% -> 2.73%**.
- `late1440`: `recomp_cond` fell from **25.63%** (14,566 samples) to **~1.7%** (`recomp_cond_l` 0.75%, `recomp_cond_ne` 0.49%, `recomp_cond_be_cf` 0.48%); total `lifted helper` **28.64% -> 5.74%**.
- `late1440-off`: `recomp_cond` fell from **26.32%** (17,399 samples) to **~1.4%** (`recomp_cond_l` 1.37%); total `lifted helper` **28.69% -> 5.03%**.

**Correctness.** 15-minute mixed-build LAN determinism check (`mp_pair.py --minutes 15 --activity busy`, A on `old` integration, B on `new` build, `SWGB_MP_ANY_BUILD=1`): **PASS**, 206 shared sync records across 103 turns checked, 0 differences, 0 faults. Full functional gate (`test.py --level functional --cc --retry 1`): **61 passed, 0 flaky, 0 failed, 0 errors, 0 skipped**.

## Shared-body alias deduplication (2026-11-29)

Nearly two-thirds of catalogued functions (`13,409` of `20,820` in base; `13,635` of `21,069` in Clone Campaigns) are `entry_kind == "alias"` entries (plus splits and subset starts) whose basic blocks are a subset of a containing function. Previously each alias was lifted as a full duplicate copy (e.g. `sub_004DA830` lifted 330 times in base and 444 times in Clone Campaigns), inflating the generated C to ~5.4M lines and the executables to ~130 MB.

In `pcrecomp` (pinned at `a767085` in `tools/pcrecomp_pin.sh`) and `run_lift.py`:

- **Shared bodies (`generate.py`, `recomp_types.h`, `run_lift.py`):** `group_alias_clusters()` groups every non-HLE, non-EH entry whose walked instructions are a subset of a containing body (preferring non-EH hosts, then smallest host). Each cluster emits one `static void RECOMP_SHARED_CC body_XXXXXXXX(uint32_t entry_va)` with a top-level `switch (entry_va)` and 1-line `void sub_XXXXXXXX(void)` wrappers in the same `.c` file within balanced `--max-lines 75000` chunks.
- **Runtime semantics & sibling tail calls:** `RECOMP_ENTER(entry_va)` preserves the true entry VA in `g_cur_func` for crash dumps, `coverage.c`, and `__local_unwind2`; static flag state resets at every alias entry label; MSVC EH frames (`RECOMP_EH_FRAME_INIT` / `RECOMP_EH_LEAVE`) are guarded by `const int _eh_active = (entry_va == host_va)`; `RECOMP_SHARED_CC` (`__fastcall` on 32-bit MSVC) and `RECOMP_ITAIL_SHARED` / `RECOMP_ITAIL_SHARED_EH` keep O(1)-stack sibling `jmp` tail calls across `THIS_COD` chains on both MSVC `/O2` and Clang `-m32 -fno-pie`.
- **Tooling:** `tools/lift_check.py` hashes each wrapped `sub_*` together with its file-local `body_*` and checks that no wrapper misses its local body; `tools/profile_report.py` classifies `body_*` / `@body_*` alongside `sub_*` as lifted code.

**Code size & full `/O2` build** (`-j 8`, MSVC `amd64_x86`, against `integration` balanced `/O2`):

| | Base before (`integration`) | Base after (`alias-dedup`) | CC before (`integration`) | CC after (`alias-dedup`) |
|---|---|---|---|---|
| Generated C lines / files | `5,417,179` / 72 files | **`1,803,509` / 24 files (-66.7%)** | `5,538,811` / 74 files | **`1,817,552` / 24 files (-67.2%)** |
| Generated C size (total / chunks) | `248.01 MB` (`246.76 MB`) | **`83.55 MB` (`82.30 MB`, 2.97x smaller)** | `253.46 MB` (`252.19 MB`) | **`84.20 MB` (`82.93 MB`, 3.01x smaller)** |
| Shared bodies / folded aliases | — | `1,093` / `11,077` | — | `1,081` / `11,313` |
| Lift wall time (`run_lift.py`) | `22.7 s` | **`17.2 s`** | — | **`17.0 s`** |
| `swgb*_gen.lib` size | `408.73 MB` | **`138.88 MB` (-66.0%, 2.94x smaller)** | `417.05 MB` | **`139.70 MB` (-66.5%, 2.99x smaller)** |
| `swgbrecomp*.exe` size | `130.26 MB` | **`41.78 MB` (-67.9%, 3.12x smaller)** | `133.54 MB` | **`42.08 MB` (-68.5%, 3.17x smaller)** |
| Full `/O2` build wall time (`-j 8`) | `20.6 min` (`-j 10`) / `34.0 min` (`--split 400`) | **`18.4 min`** (`1,105.2 s`, pole `recomp_0000.c`) | `32.5 min` (`--split 400`) | **`18.8 min`** (`1,123.4 s`, pole `recomp_0000.c`) |
| Summed `/O2` compile CPU (`swgb*_gen`) | `11,893.4 s` (`7,113 s` `--split 400`) | **`3,325.8 s` (2.1–3.6x less CPU)** | `8,548 s` (`--split 400`) | **`3,355.2 s` (2.55x less CPU)** |

**The game** (`tools/perf_ab.py --pairs --runs 3 --profile --scenario late1440`, `integ` = `integration` `/O2` at `1c4bc34`, `dedup` = `/O2` at `a767085`, 0 bad runs):

| Scenario | build | CPU % of a core | frames drawn/s | shown/s | CPU ms a frame | `dedup` / `integ` |
|---|---|---|---|---|---|---|
| Late game 2560x1440 (`late1440`) | `integ` | 62 (62-73) | 144 (141-145) | 125 (123-127) | 4.60 (4.507-5.524) | |
| | `dedup` | 64 (64-64) | 140 (139-144) | 120 (119-123) | 4.83 (4.665-4.876) | **1.014 (0.883-1.072)** |

In the paired `--profile` run (mode 4), active game-thread samples fell from `47,515` (`68%` thread / `71%` process) to `45,039` (`65%` thread / `68%` process, -5.2%), lifted self samples fell from `26,130` (`54.99%`) to `24,242` (`53.82%`), and `THIS_COD` blitter samples dropped from `8,589` across 5 duplicated copies to `5,793` across 3 shared bodies (`body_006501E0`, `body_0064EDE0`, `body_0064EBC0`).

**Correctness.** 15-minute mixed-build LAN determinism check (`mp_pair.py --minutes 15 --activity busy`, A on `integration`, B on `alias-dedup`, `SWGB_MP_ANY_BUILD=1`): **PASS**, 206 shared sync records across 103 turns checked, 0 differences, 0 faults. Full Windows functional gate (`test.py --level functional --cc --retry 1`): **66 passed, 0 new, 0 flaky, 0 failed, 0 errors, 0 skipped** (27.8 min). WSL Linux verification: `compile_hosts.sh` (90/90 objects, 0 warnings), `test.py --level unit` (9 passed, 0 failed), `flags_selftest.c`, and Clang `-m32 -O2 -Wall -Wextra` on heaviest/EH lifted `.c` files with verified sibling `jmp *%edx` tail calls in `body_0064EBC0`.

## Cross-block flag propagation and direct WndProc callback thunks (2026-11-29)

Two `pcrecomp` improvements (pinned at `c9c3741` in `tools/pcrecomp_pin.sh`, PR `Michael4d45/pcrecomp#4`) eliminate the remaining `label_all` / dead-flag overhead in lifted code and remove per-message VEH kernel exceptions on Windows callbacks:

- **Cross-block flag propagation & static switch resolution (`tools/lift/lift32.py`, `generate.py`):**
  - Resolves static jump tables (`jmp [reg*4 + table]`, including external-arm tables such as `THIS_COD`'s `0x64C700`/`0x64DA00`) and IAT jump thunks (`jmp [iat_slot]`) automatically in `linear_disassemble_function` / `lift_function_linear`, avoiding `label_all` on 590 of 619 indirect-jump functions (including `body_006501E0`, `body_005F5A70`, `body_006094D0`, and `body_004BD170`).
  - Runs 2-bit (`LIVE_TUPLE` / `LIVE_CF`) backward CFG live-flags analysis to elide dead flag writes (`_flag_a`, `_flag_b`, `_cf`, `_flag_k`, `recomp_flags_pack`, `recomp_flags_adc/sbb`) across basic blocks while preserving `inc`/`dec` CF pass-through, variable-count shift/rotate count-0 semantics, `adc`/`sbb`, `pushfd`/`lahf`, `RECOMP_FLAGS_OUT()` at calls/exits/tail calls, and EH catch handlers.
  - Runs forward CFG reaching-flag-state propagation (`(setter, width)`) across single-predecessor and agreeing-predecessor block edges (resetting to unknown at entries, shared aliases, EH resume points, width/kind mismatches, and unresolved indirect jumps).
  - Across base SWGB: `recomp_cond_*` calls fell from **`15,539` → `605` (-96.1%)** (`body_006501E0` `51 → 0`, `body_005F5A70` `0`, `body_006094D0` `0`), `_flag_a`/`_flag_k` writes fell **`138,030` → `92,835` (-32.7%)**, and removing 1,000-case `label_all` switches cut full `/O2` build wall time for **both** base + Clone Campaigns from **37.2 min → 1.1 min (~34× faster)**.
- **Direct executable WndProc callback thunks (`runtime/native32/native32.c`, `native32.h`, `codepage.c`):**
  - Allocates deduplicated 16-byte executable thunks (`mov eax, guest_va; jmp cb_tramp`) bypassing VEH page faults for `RegisterClass*`, `Set/GetWindowLong*`, `Set/GetClassLong*`, `GetClassInfo*`, `CallWindowProc*`, `DialogBox*`, `CreateDialog*`, `SetTimer`, `Enum*Windows`, `SetWindowsHookEx*`, and `CreateThread`, unwrapping thunk addresses back to guest VAs on queries and caching `PCRECOMP_FAULTTRACE` once at init (`native32_veh` no longer calls `getenv()` per exception).
  - Standalone `CallWindowProcA` microbenchmark (`cb_bench`, 32-bit `/O2`): **`4,844.1 ns/call`** (20,000 VEH faults) → **`159.9 ns/call`** (500,000 calls, `0` VEH faults — **30.3× faster**).

**Code size & full `/O2` build** (`-j 8`, MSVC `amd64_x86`, against `integration` alias-dedup `/O2`):

| | Base before (`integration`) | Base after (`pcrecomp-perf`) | CC before (`integration`) | CC after (`pcrecomp-perf`) |
|---|---|---|---|---|
| Generated C lines / files | `1,803,509` / 24 files | **`1,388,602` / 18 files (-23.0%)** | `1,817,552` / 24 files | **`1,397,362` / 18 files (-23.1%)** |
| Lift wall time (`run_lift.py`) | `17.2 s` | **`16.5 s`** | `17.0 s` | **`16.9 s`** |
| `swgb*_gen.lib` size | `132.44 MB` | **`108.55 MB` (-18.0%)** | `133.23 MB` | **`108.96 MB` (-18.2%)** |
| `swgbrecomp*.exe` size | `39.85 MB` | **`33.96 MB` (-14.8%)** | `40.13 MB` | **`34.14 MB` (-14.9%)** |
| Combined full `/O2` wall time (`-j 8`) | `37.2 min` (`18.4 + 18.8 min`) | **`1.1 min`** (both hosts + 20 unit tests) | — | *(included in 1.1 min)* |

**The game** (`tools/perf_ab.py --pairs --runs 3 --profile --scenario sk1440,late1440,late1440-off`, `integ` = `integration` `/O2` at `26a884b`, `perf` = `/O2` at `c9c3741`):

| Scenario | build | CPU % of a core | frames drawn/s | shown/s | CPU ms a frame | `perf` / `integ` |
|---|---|---|---|---|---|---|
| Skirmish 2560x1440 (`sk1440`) | `integ` | 48 (42-78) | 185 (185-187) | 169 (166-174) | 2.65 (2.282-4.175) | |
| | `perf` | 67 (37-97)\* | 185 (158-186) | 171 (155-175) | 3.58 (1.994-5.439)\* | **0.874 (0.858-2.052)** |
| Late game 2560x1440 (`late1440`) | `integ` | 70 (67-72) | 138 (136-139) | 121 (120-124) | 5.36 (5.127-5.870) | |
| | `perf` | **61 (59-87)** | **148 (137-152)** | **129 (127-131)** | **4.31 (4.286-6.256)** | **0.840 (0.799-1.066)** |
| Late game 2560x1440 `--fps off` (`late1440-off`) | `integ` | 98 (98-98) | 316.5 (312-321) | 135 (134-136) | 3.34 (3.224-3.458) | |
| | `perf` | 98 (98-98) | **426.5 (400-453)** | **145.5 (143-148)** | **2.52 (2.360-2.681)** | **0.754 (0.732-0.775)** |

\* Random-map variance in round 2 of `sk1440` (`0.858` and `0.874` in the two matched runs).

**Profile sample deltas** (`--profile`, mode 4, `late1440` and `late1440-off`):
- `common_getenv_nolock` (previously called inside `native32_veh` on every WndProc exception): `21 → 0` (`late1440`) and `94 → 0` (`late1440-off`); unmapped `?` exception samples fell `37 → 2` (`late1440`) and `144 → 11` (`late1440-off`).
- `recomp_cond_*` helper samples fell **`1,251 → 121` (-90.3%)** in `late1440` and **`1,644 → 285` (-82.7%)** in `late1440-off` (remaining calls live inside `body_0064EBC0`'s dynamic `jmp [0x7A2044]` indirect jump).
- Hot lifted functions in `late1440`: `body_004BD170` `1,411 → 415` (-70.6%), `body_006094D0` `1,412 → 674` (-52.3%), `body_005F5A70` `2,415 → 1,291` (-46.5%), and `body_006501E0` `2,928 → 2,449` while drawing more frames (`138 → 145` FPS in the profile run).

**Correctness.** 15-minute mixed-build LAN determinism check (`mp_pair.py --minutes 15 --activity busy`, A on `integration`, B on `pcrecomp-perf`, `SWGB_MP_ANY_BUILD=1`): **PASS**, 206 shared sync records across 103 turns checked, `0` differences, `0` faults. Windows functional gate (`test.py --level functional --cc --retry 1`): **67/67 passed** (`65/65` runtime/unit/MP/gameplay/widescreen/smooth/record/audio/films/present/perf + `2/2` `lift/base` and `lift/cc` against the fresh worktree lift, `0` flaky, `0` failed, `0` errors). `pcrecomp` tests: 15/15 `tools/lift/test_*.py` + `generate.py --selftest` + `native32_selftest.exe` (0 VEH callback faults). WSL Linux verification: `compile_hosts.sh` (`92/92` Clang `-m32` objects), `flags_selftest.c`, `test.py --level unit`, full `build-linux.sh` (`56 s`), and `test.py --level smoke` (**13/13 passed**, including `conformance/base` and `skirmish/base`).

## Opt-in MSVC LTCG (`SWGB_LTCG`) and PGO (`SWGB_PGO`) (2026-11-29)

With alias deduplication shrinking the lift to 24 balanced `.c` files (`1.80M` lines), whole-program optimization (`-DSWGB_LTCG=ON`: `/GL` + `/LTCG`) and Profile-Guided Optimization (`-DSWGB_PGO=GEN` -> train -> `-DSWGB_PGO=USE`: `/GL` + `/LTCG /GENPROFILE` / `/USEPROFILE`, optional `-DSWGB_PGO_DIR`, and matching `SWGB_LTCG` / `SWGB_PGO` / `SWGB_PGO_DIR` env vars in `build.cmd`) are now practical. Both stay `OFF` by default so regular and integration builds remain fast and low-RAM.

**Build** (same-machine on a Ryzen 7 5800X3D, MSVC 19.32 `amd64_x86`, `-j 3` due to commit headroom, base `swgb` on the 24-file alias-deduped lift):

| Build | Compile (`swgb_gen`) | Link (`swgb`) | Total wall time | Peak `cl.exe` (all / 1) | Peak `link.exe` | `swgb_gen.lib` | `swgbrecomp.exe` |
|---|---|---|---|---|---|---|---|
| `/O2` baseline | `1,239.7 s` (20.7 min) | `5.7 s` | `1,245.4 s` (20.8 min) | `3.17 GB` / `1.48 GB` | `0.31 GB` | `132.85 MB` | `39.81 MB` |
| `/O2 + LTCG` (`-DSWGB_LTCG=ON`) | `8.2 s` (`/GL`) | `1,376.2 s` (22.9 min) | `1,384.4 s` (23.1 min) | `0.16 GB` / `0.03 GB` | **`5.04 GB`** | `145.99 MB` | **`33.27 MB` (-16.4%)** |
| `/O2 + PGO` (`GEN -> train -> USE`) | `8.7 s` (`/GL`) | GEN `1,356.4 s` + train `504 s` + USE `2,076.8 s` | `3,945.9 s` (65.8 min) | `0.15 GB` / `0.02 GB` | `3.10 GB` (GEN) / `3.00 GB` (USE) | `145.99 MB` | **`29.07 MB` (-27.0%)** |

PGO training ran one headless 2560x1440 `sk1440` and one `late1440` pass with live `pgosweep` sweeps (30 `.pgc` files merged with `pgomgr /merge`: `23,868` functions, `288,480` arcs, `1.067T` dynamic instructions; top hot bodies `_scale_row` 21.9%, `body_006501E0` 6.5%, `body_005F5A70` 5.1%, `_blend_row` 2.9%, `body_0064EBC0` 2.8%, `body_006094D0` 2.6%).

**The game** (same-machine `tools/perf_ab.py --pairs --runs 3 --scenario sk1440,late1440,late1440-off`, Ryzen 7 5800X3D, 120 Hz display, `0` bad runs across all 27 runs):

| Scenario | build | CPU % of a core | frames drawn/s | shown/s | changed/s | steps/s | CPU ms a frame | `vs o2` |
|---|---|---|---|---|---|---|---|---|
| Skirmish 2560x1440 (`sk1440`) | `o2` | 34 (33-87) | 124 (123-124) | 114 (111-118) | 19 (15-20) | 19 (19-19) | 2.76 (2.690-6.981) | — |
| | `ltcg` | 55 (30-94) | 123 (123-125) | 111 (106-112) | 14 (13-19) | 19 (19-19) | 4.43 (2.380-7.687) | 1.606 (0.341-2.858) |
| | `pgo` | 36 (30-59) | 124 (124-124) | 112 (108-117) | 19 (14-23) | 19 (19-19) | 2.88 (2.377-4.833) | 0.862 (0.692-1.070) |
| **Late game 2560x1440 (`late1440`)** | `o2` | 70 (70-72) | 86 (85-89) | 66 (66-68) | 20 (20-20) | 18 (18-18) | 8.68 (8.582-8.969) | — |
| | `ltcg` | 72 (70-72) | 87 (86-87) | 67 (67-68) | 20 (20-20) | 18 (18-18) | 8.87 (8.696-9.117) | 1.017 (1.002-1.033) |
| | **`pgo`** | **64 (64-64)** | **94 (94-95)** | **73 (73-74)** | 21 (21-21) | 18 (18-19) | **7.18 (6.992-7.234)** | **0.815 (0.801-0.834)** |
| **Late game `--fps off` (`late1440-off`)** | `o2` | 100 (100-100) | 214 (159-250) | 77 (76-82) | 22 (21-22) | 19 (19-20) | 5.00 (4.353-5.871) | — |
| | `ltcg` | 100 (100-100) | 241 (175-246) | 81 (78.5-82) | 22 (22-22) | 20 (19-20) | 4.49 (4.374-5.373) | 0.915 (0.897-1.005) |
| | **`pgo`** | 100 (100-100) | **264 (263-266)** | **90.5 (89-91)** | 22 (22-22) | 20 (20-20) | **3.97 (3.886-3.978)** | **0.795 (0.677-0.893)** |

**Recommendation:**
- **Keep `SWGB_LTCG=OFF` by default:** standalone `/LTCG` is neutral on `late1440` (`1.017`) and only ~8.5% faster uncapped (`0.915`), while spiking single-process `link.exe` RAM to `5.04 GB` and requiring a 23-minute link.
- **Keep `SWGB_PGO=OFF` by default for dev/integration, and recommend `SWGB_PGO` for release builds:** PGO delivers a clean, repeatable **18.5% per-frame speedup on `late1440`** (`0.815`, non-overlapping `0.801-0.834`; `+10.6%` shown fps, `70% -> 64%` CPU) and **20.5% uncapped on `late1440-off`** (`0.795`, `214 -> 264` drawn/s), while shrinking `swgbrecomp.exe` by **27.0%** (`39.81 -> 29.07 MB`) at lower link RAM (`3.00 GB`) than plain LTCG — at the cost of a ~66-minute two-pass GEN/train/USE workflow.

## Tick-aware pacing between 20 Hz simulation steps (2026-11-29)

When `--smooth` is off and no explicit `--fps N` is given, the single-player simulation steps at most every 50 ms (`20 Hz`, `[world + 0x20]`). Previously, default pacing drove `TRIBE_Screen_Game::handle_idle` (`sub_004F6EA0`) at the display's full refresh rate (120–180 Hz), redrawing the identical 20 Hz world state ~80–89% of the time.

`src/runtime/framerate.c` now sleeps until the next 50 ms simulation step (`[world + G_WORLD_STEP_T] + 50`) while idle between ticks, while immediately preserving full display-refresh responsiveness whenever anything can visually change:
- Any interactive Windows message (`WM_MOUSE*`, `WM_KEY*`, `WM_PAINT`, `WM_SIZE`, `WM_ACTIVATE*`, `WM_SETFOCUS`/`WM_KILLFOCUS`, `WM_SETCURSOR`, `WM_COMMAND`, `WM_HOTKEY`) wakes `MsgWaitForMultipleObjects` immediately and arms a 250 ms full-refresh grace window so software cursor movement, hovers, drags, clicks, dialogs, and chat paint at full display refresh.
- Active edge scrolling (`[main_view + 0xD44]`), arrow-key scrolling (`[main_view + 0xD60]`), camera origin jumps (`[main_view + 0xF8/+0xFC]`), and screen/mode transitions extend the full-refresh grace window.
- `--smooth` (including live `Alt+F11` toggles) and `SWGB_SMOOTH_LOG`, explicit `--fps N` / `--fps off`, multiplayer (`[game + 0x9AE]`), `--frames`, pending `wshot=`, and opt-out `SWGB_NO_TICK_PACE=1` bypass tick-locked sleep completely.
- Paused single-player games (where `[world + 0x20]` stops advancing) cap idle redraws at 20 Hz instead of spinning at full refresh while still waking immediately on input.

**The game** (same-machine `tools/perf_ab.py --pairs --runs 3` on Ryzen 7 5800X3D, 120 Hz display, `before` = `/O2` baseline vs `after` = `/O2` with tick-aware pacing linking the same `swgb_gen.lib`, `0` bad runs across all 36 runs):

| Scenario (`--smooth` off) | build | CPU % of a core | frames drawn/s | shown/s | changed/s | steps/s |
|---|---|---|---|---|---|---|
| Skirmish 800x600 (`sk800`) | `before` | 12 (11-14) | 124 (124-124) | 121 (121-121) | 14 (10-16) | 19 (19-19) |
| | **`after`** | **6 (6-8)** (**-50%**) | **24 (24-24)** | **24 (24-24)** | 13 (13-14) | **20 (20-20)** |
| Skirmish 2560x1440 (`sk1440`) | `before` | 34 (27-37) | 124 (124-124) | 116 (104-117) | 18 (18-20) | 19 (19-19) |
| | **`after`** | **17 (17-20)** (**-50%**) | **24 (24-24)** | **24 (24-24)** | 18 (15-20) | **20 (20-20)** |
| Late game 2560x1440 (`late1440`) | `before` | 69 (66-70) | 90 (89-90) | 69.5 (69-70) | 21 (20-21) | 18 (18-18) |
| | **`after`** | **62 (62-64)** (**-10%**) | **31 (25-32)** | **29 (25-31)** | 20 (20-20) | **20 (19-20)** |
| Late game `--fps off` (`late1440-off`) | `before` | 100 (100-100) | 219 (144-261) | 82 (78-83) | 22 (21-22) | 20 (19-20) |
| | `after` | 100 (100-100) | 204 (185-253) | 81 (80-84) | 22 (21-22) | 19 (19-20) |

| Scenario (`--smooth` on) | build | CPU % of a core | frames drawn/s | shown/s | changed/s | steps/s | CPU ms/frame (`vs before`) |
|---|---|---|---|---|---|---|---|
| Skirmish 2560x1440 (`--smooth`) | `before` | 41 (27-45) | 124 (124-124) | 110 (106-117) | 19 (12-60) | 19 (19-19) | 3.32 (—) |
| | `after` | 48 (45-92) | 124 (123-124) | 113 (112-116) | 73 (20-102) | 19 (19-19) | 4.08 (1.132, random map spread) |
| Late game 2560x1440 (`--smooth`) | `before` | 73 (72-75) | 88 (87-90) | 68 (67-69.5) | 77 (73-79) | 18 (18-18) | 8.89 (—) |
| | `after` | **73 (72-75)** | **89 (88-90)** | **68 (68-69)** | 68 (64-76) | 18 (18-18) | **8.94 (1.005, 0.976-1.031)** |

In `sk800` and `sk1440`, skipping redundant redraws cuts total process CPU in half (`12% -> 6%`, `34% -> 17%`) while preserving all changed frames (`18/s`) and locking simulation cadence to a cleaner `20/s` (and savings scale further on 180–240 Hz displays). In `late1440`, eliminating wasted software redraws lowers CPU (`69% -> 62%`) and frees enough headroom for the 7-AI simulation to rise from `18` to `20` steps/s. With `--smooth` on, `late1440` stays at full refresh rate with zero overhead (`1.005`).

**Correctness.** Unit tests (`unit/pacing`, `unit/pacing_cc`) verify idle 20 Hz tick-lock at 180 Hz, live `--smooth` toggling (`180 -> 20 -> 180`), interactive input bursts, edge/key scroll and camera jumps, pause ceiling, multiplayer bypass, hitch recovery, and `SWGB_NO_TICK_PACE`. Full Windows functional gate (`test.py --level functional --cc --retry 1` on `build-o2-pacing`): `present/A..E` 109/109 PASS, `perf/base` & `perf/cc` PASS (`64.0` presents/s), `smooth/base` & `smooth/cc` PASS, `widescreen/*`, `res/*`, `films/*`, `enter/*`, `music/*`, `record/*`, `audio/*`, `civs/*`, `faststart/*`, `mp/*`, and all 20 `unit/*` PASS (`popups/cc-1920x1080` passed 19/19 on retry 1 after a random-map `popup_box` brightness diff on try 0).

## The GPU: `--present d3d11`

Only the last step can move to the GPU: the game draws everything itself
into an 8-bit frame in memory (lifted software rendering). `present_d3d.c`
takes over from the converted frame: the changed rows are uploaded to a
texture, the GPU scales it into the letterbox (the `sharp` filter as a pixel
shader, `smooth` bilinear, `nearest`/`integer` point sampling), and a
flip-model swap chain hands it to DWM. Anything that fails (no Direct3D 11,
no `d3dcompiler_47.dll`, a lost device twice) falls back to GDI for the run.

On the real screen (2026-11-22) it passes `present_check_real.ps1` 38/38
(windowed shapes, bars, fullscreen, edge scrolling read from screen
captures), and a text field (New Player) shows what is typed. It does not
save CPU here, because after change-only drawing the presenter is a small
part of a frame:

| 2560x1440 fullscreen, in game, process CPU | GDI | Direct3D 11 |
|---|---|---|
| `--res 2560x1440` (1:1) | 34%, 38%, 40%, 40% | 34%, 38%, 40% |
| 1280x1024 scaled to 1800x1440 | 18%, 22%, 25% | 20%, 21%, 30% |
| the same, the view scrolling (~20 changed frames a second) | 19%, 20% | 20%, 22% |
| frames shown a second (of 180) | 176-180 | 178-180 |

So GDI stays the default and Direct3D 11 is opt-in: for flip-model
presentation (DWM shows the swap chain without its own copy), a 4K monitor
with a smaller frame (the CPU scaler's worst case, 8.5 ms for a whole frame),
or a machine where GDI is slow. The game thread's remaining cost is the game
itself (above).

## Measuring

```
build\swgbrecomp.exe --run --headless --multi --profile p.txt [--profile-window A:B] [--profile-hz N]
py -3 tools\profile_report.py p.txt [--mode 4] [--top 25] [--callers NAME] [--hot OUT] [--folded OUT]
```

`--profile FILE` (`src/runtime/profile.c`, `src/linux/profile.c`, sharing
`profile_core.c` for stack scanning, sample table, file output and
options): a thread of the host's own
suspends the game thread at a random point of every millisecond, reads EIP,
copies the top of its host stack and lets it go. The lifted code is C on the
host stack, one C function per guest function, so the stack holds the chain
of lifted callers: values just after a call instruction into the executable
are kept as frames (scanned: no frame pointers, so a few stale ones come
along). Each sample also records the game's mode, whether the thread ran
since the last sample (its cycle count), and the Windows call in progress
(`g_cur_import`). The file has raw addresses and the module list, rewritten
every 10 s and at the end (the watchdog, `ExitProcess`).
`--profile-window A:B`: only seconds A to B.

`tools/profile_report.py` names the addresses with DbgHelp: the host's PDB
(lifted functions are `sub_<VA>`, so the guest address is in the name;
`recomp_types.h` helpers compiled into the generated code are marked
`(gen)` by their source file) and the system DLLs' exports (the names of
syscall stubs in `win32u.dll` are only the nearest export: read them as "a
window or GDI call"). Tables: self and inclusive time by function, self time
by module (the executable split into lifted code, its helpers and the
host), the Windows call in progress, and the lifted functions. Samples
inside framerate.c's `wait_ms` count as waits. `--mode 4` keeps the game,
`--mode 2` the menus. Sampling costs the game thread a few percent.

Also: `--fps-log` (frames drawn, changed and steps a second, CPU) and
`--present-log` (presents and frames shown a second) from
[framerate.md](framerate.md) and [building.md](building.md);
`SWGB_PAINT_HEADLESS=1` to include the presenter in a headless run;
`SWGB_NO_RESOLVE_CACHE=1` and `--fps off` for the old behaviour;
`--fast-start` to skip the ~7 s single-player skirmish launch audio sting;
`--present d3d11` for the Direct3D presenter (`--vsync` for vblank-synced `Present(1, 0)`);
`tools/present_bench.c` for the scaler (its first lines have the `cl`
command; "OK" when the pictures match the old scaler's).

Two builds against each other (compiler flags, a pcrecomp change):

```
py -3 tools\perf_ab.py --build O1=DIR --build O2=DIR [--scenario menus,sk800,sk800-off,sk1440,sk1440-off,late,late-off,late1440,late1440-off]
                       [--runs N] [--pairs] [--profile] [--save late.gax] [--cc] [--out DIR]
py -3 tools\perf_ab.py --build O1=DIR --make-save 16 --out DIR      # the late game's save
```

The same scripted headless games (`SWGB_PAINT_HEADLESS=1`, `--fps-log
--present-log`) wait on `on:LoqMaps.dat` and exit cleanly on `stop`, slicing
metrics relative to `first_mode4` for each build, in turn or (`--pairs`) at once, each in a
game folder of its own; every game sets its Screen Size in Options first
(the 1440 scenarios pick the third, `--res 2560x1440 --fullscreen`, and `--make-save`
forces `800x600` with 5v3 teams): a folder
remembers it. `report.md` and `summary.json` in `--out`: per scenario and
build the median and range of CPU, frames drawn, shown and changed a second,
steps a second and CPU ms a frame, and each build's ratio to the first, round
by round. `--profile` adds a `--profile` run of each and its
`profile_report.py`.

## Not done, or left

- **On the real screen** (2026-11-22, with the user's go-ahead):
  `tools/present_check_real.ps1` passes 38/38 on this build (edge scrolling
  in every window shape and fullscreen, the cursor, 180 shown a second at
  180 Hz). The scripted 2560x1440 fullscreen skirmish, in game: before,
  with `--fps 180`, 95% of a core for 143 frames drawn and 128 shown a
  second; after, 45% for 185 drawn and 180 shown.
- Callbacks into the game's window procedure now bypass VEH through direct
  16-byte executable thunks in `native32.c` (`c9c3741`, above; 30.3× faster
  per callback, `0` VEH faults, and `PCRECOMP_FAULTTRACE` cached once at init).
- `/O2` for the whole lift: done (above), the default now. Opt-in `/GL` LTCG (`SWGB_LTCG`) and PGO (`SWGB_PGO`) are implemented and measured above (`PGO` cuts `late1440` ms/frame by 18.5–20.5% and shrinks the exe 27%; both stay `OFF` by default). Not tried: `/Ob3`.
- Loading: a map loads in under a second here; its progress presents are
  held back by the pacing and cost little.
