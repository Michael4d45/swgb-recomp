"""L1 smoke checks: lift_check, conformance, and scripted skirmish."""
import json
import os
import re
import sys

from .common import (
    CHECKS, GAMES, HERE, LAYOUT, ROOT, Check, Script,
    baseline, blank, compare, events, expect_exit, png_of, run, run_host,
)


def lift_check_fn(kind):
    def fn(ctx, r):
        import lift_check
        gen = os.path.join(ctx.a.main, 'src', 'recomp', GAMES[kind]['gen'])
        stats = os.path.join(ctx.a.main, 'work', GAMES[kind]['stats'])
        if not os.path.isdir(gen):
            return r.skip('no lift at %s' % gen)
        rep = {}
        base = baseline(ctx, r, os.path.join('lift', kind + '.json'),
                        lambda p: rep.update(lift_check.check(gen, stats, p, save=True)))
        if base:
            rep = lift_check.check(gen, stats, base)
        for l in rep['lines']:
            r.log(l)
        for p in rep['problems']:
            r.fail(p)
        for k in ('functions', 'bodies', 'identical', 'changed', 'gone', 'new'):
            if k in rep:
                r.metrics[k] = rep[k]
        os.makedirs(r.dir, exist_ok=True)
        with open(os.path.join(r.dir, 'lift.json'), 'w') as fh:
            json.dump(rep, fh, indent=1)
    fn.__doc__ = 'the %s lift: function count, 0 errors and stubs, each function\'s C byte-identical to the baseline' % GAMES[kind]['title']
    return fn


for _k in GAMES:
    CHECKS.append(Check('lift/' + _k, 'smoke', lift_check_fn(_k), None, 0.1, needs=('cc',) if _k == 'cc' else ()))


def conformance_fn(kind):
    def fn(ctx, r):
        cmd = [sys.executable, os.path.join(HERE, 'conformance.py'), ctx.host(kind), '--game', r.game, '--exe', ctx.exe(kind)]
        if kind == 'cc':
            cmd.insert(2, '--cc')
        rc, out = run(ctx, r, cmd, 180, 'conformance.log', cwd=ROOT)
        for l in out.splitlines():
            if re.match(r'(PASS|FAIL|SKIP): |\d+/\d+', l):
                r.log(l)
        if 'SKIP' in out:
            return r.skip('conformance.py found no game data')
        if rc:
            r.fail('conformance: exit %d' % rc, timing=rc == -1)
    fn.__doc__ = 'conformance.py: boot, genie, directdraw, menu, exit (%s)' % GAMES[kind]['title']
    return fn


for _k in GAMES:
    CHECKS.append(Check('conformance/' + _k, 'smoke', conformance_fn(_k), _k, 0.4))


def skirmish_steps(kind, out, t_menu=18, stop=True):
    """The main menu's shot, Single Player, Standard Game, Start Game, on:LoqMaps.dat, the
    map's shot, the command center clicked and shot (docs/testing.md, "Into a skirmish")."""
    from swgb import screens
    lay = LAYOUT[kind]
    s = Script()
    s.shot(t_menu, os.path.join(out, 'menu.bmp'))
    t_start = screens.to_skirmish(s, lay, 21, 800)
    s.shot(t_start - 8, os.path.join(out, 'setup.bmp'))       # 10 s after Standard Game
    t = s.on()
    s.shot(t, os.path.join(out, 'map.bmp'))
    s.click(t + 3, lay.command_center)
    s.shot(t + 6, os.path.join(out, 'selected.bmp'))
    if stop:
        s.stop(t + 7)
    return s.steps, (s.budget() if stop else t + 10)


def skirmish_fn(kind):
    def fn(ctx, r):
        os.makedirs(r.dir, exist_ok=True)
        steps, end = skirmish_steps(kind, r.dir)
        rc, text = run_host(ctx, r, kind, steps, end)
        expect_exit(r, rc)
        events(r, text)
        modes = re.findall(r'SetDisplayMode\((\d+)(?:, |x)(\d+)', text)
        if not modes or modes[0] != ('800', '600'):
            r.fail('the first SetDisplayMode is %s, not 800x600' % ('x'.join(modes[0]) if modes else 'none'))
        menu, setup, mp, sel = (png_of(os.path.join(r.dir, n + '.bmp')) for n in ('menu', 'setup', 'map', 'selected'))
        for p, cap in ((menu, 'the main menu'), (setup, 'Standard Game'), (mp, 'the map, loaded'), (sel, 'the command center selected')):
            r.image(p, cap)
            if not p:
                r.fail('no shot: %s' % cap)
            elif blank(p):
                r.fail('%s is blank' % cap)
        compare(ctx, r, menu, '%s/menu' % kind, tol=0.02)
        # the setup screen keeps the folder's last settings: only its title and buttons
        compare(ctx, r, setup, '%s/setup' % kind, tol=0.03, region=(0, 480, 400, 600))
        # the map and the HUD's art (each civilization has its own) differ every game: not compared
        if not re.search(r'open data[\\/]%s\.dat -> ok' % GAMES[kind]['genie'], text, re.I):
            r.fail('data\\%s.dat was not read' % GAMES[kind]['genie'])
    fn.__doc__ = 'menu -> Standard Game -> a skirmish, its shots, no ICALL, no fault (%s)' % GAMES[kind]['title']
    return fn


for _k in GAMES:
    CHECKS.append(Check('skirmish/' + _k, 'smoke', skirmish_fn(_k), _k, 1.9))
