#!/usr/bin/env python3
"""One test runner for the recomp, in levels (docs/testing.md, "Test levels").

    py -3 tools/test.py --level unit|smoke|functional|soak|real
                        [--build DIR] [--cc | --no-cc] [--jobs N] [--only PATTERN,...]
                        [--results DIR] [--baselines DIR] [--update-baselines]
                        [--port-base N] [--soak-scale F] [--list] [--real-screen]

  unit        L0  seconds   no game files, no lift: the host's C units (CMake/CTest)
                            and the tools' own tests. Runs on GitHub Actions (.github/workflows/unit.yml).
  smoke       L1  ~2 min    + conformance (base and Clone Campaigns), a menu and a
                            skirmish shot each, no ICALL, no fault; the lift's function
                            count, errors and byte-identical C against its baseline
  functional  L2  ~20 min   + present_check's five groups, the game's three resolutions,
                            --res 1920x1080, the films, --record with its sound (a film,
                            a skirmish, a victory), a short skirmish per set of
                            civilizations with a save and a load, the frame-rate figures
                            (CPU and presents a second) of a fixed skirmish against
                            thresholds, menu shots against stored baselines, multiplayer
  soak        L3  hours     + tools/soak.py's modes for both games: skirmish, monkey,
                            campaigns, defeat, allied, victory then load, chain, fight
  real        L4  ~5 min    the real screen: tools/present_check_real.ps1. It takes over
                            the mouse and keyboard; it runs only with --real-screen.

A level runs the levels below it too; --just runs only its own checks. Every
game is --headless --multi, in a game folder of its own under GAMES/testing-*
(hard links to the shared install, as worktree_env.ps1 makes them), at most
--jobs at once. Only the processes this tool starts are ever stopped, by PID.

Out of it: RESULTS\\<time>-<level>\\summary.json, report.md and report.html
(the screenshots beside them), one folder per check with its logs. Exit 0
when nothing failed, 1 otherwise. A SKIP (no Clone Campaigns host, no lift,
no game data) does not fail a run; the report lists it.

Baselines (screenshots, the lift's hashes, the frame-rate figures) are kept
outside the repository (--baselines; the defaults of every path come from
tools/swgb/runner.py's paths()): they are made from the game's files. A check
with no baseline is NEW, not a pass: it fails functional and up unless
--update-baselines, which records them all from this run (after an intended
change, or on a new machine).

--retry: a failed game check runs again; it is FLAKY (the run passes) only
when every failure before the pass was timing alone (a timeout, the
watchdog). A wrong picture, a fault or an unresolved call stays FAIL.
"""
import argparse
import concurrent.futures
import datetime
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

# Import check modules in level order so CHECKS preserves deterministic ordering.
from checks import common as _common  # noqa: E402
from checks import unit as _unit  # noqa: E402
from checks import smoke as _smoke  # noqa: E402
from checks import functional as _functional  # noqa: E402
from checks import soak as _soak  # noqa: E402
from checks import report as _report  # noqa: E402

from checks.common import (  # noqa: E402, F401
    ALIASES, CHECKS, DEFAULT_TEST_PORT_BASE, FPS, GAMES, LAYOUT, LEVELS,
    MAIN_SINGLE, PATHS, ROOT, SETUP_START, WIN, Check, Ctx, Result, Script,
    baseline, blank, check, compare, diff_frac, events, expect_exit,
    fps_figures, git, merge_tries, png_of, read_text, resolve_port_base,
    retry_failed, run, run_check, run_host, select, sha256, take_lock, try_status,
)
from checks.unit import POSIX_UNITS, UNITS, find_pcrecomp, msvc_env, unit_check, unit_tools  # noqa: E402, F401
from checks.smoke import conformance_fn, lift_check_fn, skirmish_fn, skirmish_steps  # noqa: E402, F401
from checks.functional import (  # noqa: E402, F401
    CIV_SETS, MP_FUNCTIONAL, PRESENT_GROUPS, audio_db_per_second, civ_skirmish,
    civs_fn, enter_fn, faststart_fn, films_fn, fixed_setup, hud_band, hud_sides,
    layout_text, load_steps, mp4_streams, mp_fn, music_fn, perf_fn, present_fn,
    record_fn, res_fn, res_mode_fn, side_column, sides_crop, sliders_fn,
    smooth_fn, stereo_windows, view_marker_moved, widescreen_fn,
)
from checks.soak import (  # noqa: E402, F401
    MP_SOAK, SOAKS, real_present, soak_budget, soak_fn, soak_missions,
)
from checks.report import attention, report  # noqa: E402, F401

MP_CHECKS = MP_FUNCTIONAL + MP_SOAK
# Keep references to submodules visible for inspection.
_MODULES = (_common, _unit, _smoke, _functional, _soak, _report)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--level', default='smoke', help='unit, smoke, functional, soak or real (L0-L4)')
    ap.add_argument('--just', action='store_true', help='only this level\'s checks, not the ones below it')
    ap.add_argument('--with-lower', action='store_true', help='--level real: the lower levels too')
    ap.add_argument('--build', default=PATHS.build,
                    help='the folder with swgbrecomp.exe (and swgbrecomp_cc.exe) or CMake unit build; Linux: build-linux/')
    ap.add_argument('--build-cc', default=None, help='the folder with swgbrecomp_cc.exe, when not --build')
    cc = ap.add_mutually_exclusive_group()
    cc.add_argument('--cc', dest='cc', action='store_true', default=None, help='Clone Campaigns too (a missing host fails)')
    cc.add_argument('--no-cc', dest='cc', action='store_false', help='the base game only')
    ap.add_argument('--jobs', type=int, default=0,
                    help='games at once, and the units\' builds (default: 5, at most %d: SWGB_MAX_JOBS or local.json\'s max_jobs)' % PATHS.max_jobs)
    ap.add_argument('--only', default='', help='checks by name or glob, comma-separated (e.g. "skirmish/*,unit/keys")')
    ap.add_argument('--list', action='store_true', help='list the checks and stop')
    ap.add_argument('--results', default=None, help='the results folder (default %s)' % os.path.join(PATHS.results, '<time>-<level>'))
    ap.add_argument('--baselines', default=PATHS.baselines)
    ap.add_argument('--update-baselines', action='store_true', help='record every baseline from this run (NEW, not compared); without it a gate level fails on a missing one')
    ap.add_argument('--main', default=PATHS.main, help='the main checkout: the lift (src/recomp/gen*) and work/lift_stats*.json')
    ap.add_argument('--exe', default=PATHS.exe('base'))
    ap.add_argument('--exe-cc', default=PATHS.exe('cc'))
    ap.add_argument('--game-template', default=PATHS.template, help='the shared install the game folders link to')
    ap.add_argument('--games', default=PATHS.games, help='where the testing-* game folders go')
    ap.add_argument('--prefix', default='testing', help='the game folders are GAMES/PREFIX-<base|cc>-<k>: a second run at once needs another')
    ap.add_argument('--cc-profiles', default=PATHS.cc_profiles,
                    help='Clone Campaigns: the player.nf* (an 800x600 profile) its game folders start with')
    ap.add_argument('--pcrecomp', default=None)
    ap.add_argument('--port-base', type=int, default=None,
                    help='base UDP/TCP port for multiplayer checks (default: SWGB_PORT_BASE or %d)' % DEFAULT_TEST_PORT_BASE)
    ap.add_argument('--soak-scale', type=float, default=1.0, help='soak: each run\'s minutes times this')
    ap.add_argument('--civ-minutes', type=float, default=2.5, help='functional: minutes of each civilization skirmish')
    ap.add_argument('--perf-minutes', type=float, default=2.5, help='functional: minutes of the frame-rate skirmish')
    ap.add_argument('--seed', type=int, default=20261122, help='soak.py --seed')
    ap.add_argument('--retry', type=int, default=1, help='run a failed game check again this many times: FLAKY if it then passes and every failure '
                         'was timing alone, else it stays FAIL (docs/testing.md, "Flaky checks")')
    ap.add_argument('--real-screen', action='store_true',
                    help='L4: the user said the screen, mouse and keyboard may be taken over now')
    a = ap.parse_args()
    a.level = ALIASES.get(a.level.lower(), a.level.lower())
    if a.level not in LEVELS:
        ap.error('--level: one of %s' % ', '.join(LEVELS))
    try:
        a.port_base = resolve_port_base(a.port_base)
    except ValueError as exc:
        ap.error(str(exc))
    a.only = [p for p in a.only.split(',') if p]
    a.jobs = min(PATHS.max_jobs, a.jobs or 5)
    a.build = os.path.abspath(a.build)
    stamp = datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
    a.results = os.path.abspath(a.results or os.path.join(PATHS.results, '%s-%s' % (stamp, a.level)))
    checks = select(a)
    if a.list:
        for c in checks:
            print('%-28s %-10s %-4s %5.1f min  %s' % (c.name, c.level, c.game or '', c.minutes, c.doc))
        print('%d checks, about %.0f game-minutes' % (len(checks), sum(c.minutes for c in checks if c.game)))
        return 0
    sys.stdout.reconfigure(line_buffering=True)
    if any(c.game for c in checks) and not take_lock(a):
        return 2
    os.makedirs(a.results, exist_ok=True)
    ctx = Ctx(a)
    print('test: %s, %d checks, %d games at once, build %s -> %s' % (a.level, len(checks), a.jobs, a.build, a.results))
    t0 = time.time()
    results = []
    # the units and the lift first (no game folder), then the games, longest first
    plain = [c for c in checks if not c.game]
    games = sorted((c for c in checks if c.game), key=lambda c: -c.minutes)
    ctx.selected_c_units = [
        c.name.split('/', 1)[1] for c in plain
        if c.name.startswith('unit/') and c.name != 'unit/tools' and (WIN or c.name.split('/', 1)[1] in POSIX_UNITS)
    ]
    lock = threading.Lock()

    def one(c, attempt=0):
        r = run_check(ctx, c, attempt)
        with lock:
            if not attempt:                  # a retry replaces its first try (retry_failed)
                results.append(r)
            print('  %-5s %-28s %6.0f s  %s' % (r.status, r.name + ('  (retry %d)' % attempt if attempt else ''), r.seconds,
                                               next((l for l in r.lines if l.startswith(('FAIL', 'NEW', 'SKIP'))), '')[:110]))
        return r

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=a.jobs) as ex:
            list(ex.map(one, plain))
        # a thread per game slot: each kind has --jobs folders, and at most --jobs games run at once
        with concurrent.futures.ThreadPoolExecutor(max_workers=a.jobs) as ex:
            list(ex.map(one, games))
        # a game check that failed is run again (--retry), in a folder of its own
        retry_failed(ctx, results, a.retry, one)
    except KeyboardInterrupt:
        print('interrupted: ending the processes this run started')
        ctx.stop_all()
    order = {c.name: k for k, c in enumerate(checks)}
    results.sort(key=lambda r: order.get(r.name, 1 << 30))
    meta = {'level': a.level, 'started': datetime.datetime.fromtimestamp(t0).isoformat(timespec='seconds'),
            'seconds': round(time.time() - t0), 'jobs': a.jobs, 'build': a.build, 'host': os.environ.get('COMPUTERNAME') or ('' if WIN else os.uname().nodename),
            'commit': git('rev-parse', '--short', 'HEAD'), 'branch': git('rev-parse', '--abbrev-ref', 'HEAD'),
            'dirty': bool(git('status', '--porcelain', '--untracked-files=no')),
            'hosts': {k: sha256(ctx.host(k)) for k in GAMES}, 'results': a.results,
            'port_base': a.port_base}
    ok = report(ctx, results, meta)
    for head, rows in attention(ctx, results, meta):
        print(head)
        for n, why in rows:
            print('  %-28s %s' % (n, '; '.join(why)[:110]))
    c = meta['counts']
    print('%s: %d passed, %d new, %d flaky, %d failed, %d errors, %d skipped in %.1f min; %s' % (
        'PASS' if ok else 'FAIL', c['PASS'], c['NEW'], c['FLAKY'], c['FAIL'], c['ERROR'], c['SKIP'], meta['seconds'] / 60,
        os.path.join(a.results, 'report.html')))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
