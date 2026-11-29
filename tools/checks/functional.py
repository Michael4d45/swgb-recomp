"""L2 functional checks: presenter, resolutions, popups, widescreen, films, enter, music, record, audio, civs, perf, smooth, faststart, and functional multiplayer."""
import json
import os
import re
import shutil
import subprocess
import sys
import time

from swgb import runner, screens
from swgb.screens import MAIN_SINGLE, SETUP_START

from .common import (
    CHECKS, GAMES, HERE, LAYOUT, ROOT, WIN, Check, Script,
    baseline, blank, compare, diff_frac, events, expect_exit,
    fps_figures, png_of, read_text, run, run_host,
)
from .smoke import skirmish_steps

PRESENT_GROUPS = {'A': 6, 'B': 3.4, 'C': 2.7, 'D': 3.7, 'E': 4.3}     # minutes, measured


def present_fn(group):
    def fn(ctx, r):
        cmd = [sys.executable, os.path.join(HERE, 'present_check.py'), '--only', group, '--run', ctx.host('base'),
               '--game', r.game, '--exe', ctx.exe('base'), '--out', r.dir]
        rc, out = run(ctx, r, cmd, 40 * 60, 'present_check.log', cwd=ROOT)
        cases = re.findall(r'^(PASS|FAIL): (.*)$', out, re.M)
        r.metrics['cases'] = len(cases)
        r.metrics['passed'] = sum(1 for s, _ in cases if s == 'PASS')
        for s, c in cases:
            if s == 'FAIL':
                r.fail(c)
        r.log('%d/%d cases passed' % (r.metrics['passed'], len(cases)))
        if rc or not cases:
            r.fail('present_check.py --only %s: exit %d' % (group, rc), timing=rc == -1)
        events(r, '\n'.join(open(os.path.join(dp, f), encoding='utf-8', errors='replace').read()
                            for dp, _, fs in os.walk(r.dir) for f in fs if f.endswith('.log') and f != 'present_check.log'))
    fn.__doc__ = 'present_check.py group %s (the presenter headless: letterbox, edge scrolling, fullscreen, pacing)' % group
    return fn


for _g, _m in PRESENT_GROUPS.items():
    CHECKS.append(Check('present/' + _g, 'functional', present_fn(_g), 'base', _m, needs=('win',)))


def res_fn(size):
    def fn(ctx, r):
        cmd = [sys.executable, os.path.join(HERE, 'res_check.py'), str(size), '--out', r.dir, '--game', r.game,
               '--exe', ctx.exe('base'), '--run', ctx.host('base')]
        rc, out = run(ctx, r, cmd, 600, 'res_check.log', cwd=ROOT)
        for l in out.splitlines():
            if l.startswith(('SetDisplayMode', 'menus restored', 'PASS', 'FAIL')):
                r.log(l)
        if rc:
            r.fail('res_check.py %d: exit %d' % (size, rc), timing=rc == -1)
        if size != 800 and 'menus restored to 800x600 after Quit: yes' not in out:   # 800: no mode change at all
            r.fail('the menus did not come back at 800x600')
        log = os.path.join(r.dir, 'run.log')
        if os.path.exists(log):
            events(r, open(log, encoding='utf-8', errors='replace').read())
        for name in ('a_start', 'b_selected', 'g_minimap', 'h_menu', 'j_menus'):
            p = os.path.join(r.dir, name + '.png')
            if os.path.exists(os.path.join(r.dir, name + '.bmp')):
                os.remove(os.path.join(r.dir, name + '.bmp'))
            r.image(p, name)
            if not os.path.exists(p):
                r.fail('no shot %s' % name)
        jm = os.path.join(r.dir, 'j_menus.png')
        # Main Menu on the score screen leads to the Single Player menu
        compare(ctx, r, jm if os.path.exists(jm) else None, 'base/sp_menu', tol=0.03)
    fn.__doc__ = 'res_check.py %d: the game\'s own Screen Size in a skirmish, the menus back at 800x600' % size
    return fn


for _s in (800, 1024, 1280):
    CHECKS.append(Check('res/%d' % _s, 'functional', res_fn(_s), 'base', 4.0))


def res_mode_fn(kind, what, args, shots, doc):
    """res_check.py ingame or popups: its PASS and FAIL lines, its shots in the report."""
    def fn(ctx, r):
        cmd = [sys.executable, os.path.join(HERE, 'res_check.py'), what, '--out', r.dir, '--game', r.game,
               '--exe', ctx.exe(kind), '--run', ctx.host(kind)] + list(args) + (['--cc'] if kind == 'cc' else [])
        rc, out = run(ctx, r, cmd, 600, 'res_check.log', cwd=ROOT)
        lines = re.findall(r'^(PASS|FAIL): (.*)$', out, re.M)
        for s, l in lines:
            r.log('%s: %s' % (s, l))
            if s == 'FAIL':
                r.fail(l)
        r.metrics['passed'] = sum(1 for s, _ in lines if s == 'PASS')
        if rc or not lines:
            r.fail('res_check.py %s: exit %d' % (what, rc), timing=rc == -1)
        log = os.path.join(r.dir, 'run.log')
        if os.path.exists(log):
            events(r, open(log, encoding='utf-8', errors='replace').read())
        for f in os.listdir(r.dir) if os.path.isdir(r.dir) else []:
            if f.endswith('.bmp') and os.path.exists(os.path.join(r.dir, f[:-4] + '.png')):
                os.remove(os.path.join(r.dir, f))
        for name in shots:
            r.image(os.path.join(r.dir, name + '.png'), name)
    fn.__doc__ = doc
    return fn


# In-game switches (the Menu button after each), and every window over the map at sizes where
# the game places it itself (1024x768) and where the host does (--res: widescreen.c).
for _k in GAMES:
    CHECKS.append(Check('res/ingame/' + _k, 'functional', res_mode_fn(
        _k, 'ingame', ['--res', '1920x1080'],
        ['01_1024x768_menu', '02_1920x1080_menu', '03_800x600_menu', 'i_score'],
        'res_check.py ingame: Options in the game to 1024x768, 1920x1080, 800x600; the Menu button '
        'answers after each, its menu centred (%s)' % GAMES[_k]['title']), _k, 3.5))
for _k, _args, _tag in (('base', ['--size', '1024'], '1024'), ('base', ['--res', '2560x1440'], '2560x1440'),
                        ('cc', ['--res', '1920x1080'], '1920x1080')):
    CHECKS.append(Check('popups/%s-%s' % (_k, _tag), 'functional', res_mode_fn(
        _k, 'popups', _args,
        ['b_menu', 'b_objectives', 'b_chat', 'b_diplomacy', 'b_techtree', 'b_techtree_scrolled',
         'c_save_typed', 'd_load', 'e_about', 'f_hotkeys', 'f_hotkeys_group', 'f_options_back'],
        'res_check.py popups at %s: menu, Objectives, Chat, Diplomacy, About centred; Tech Tree (native mode, '
        'lower-half legend and scroll); Save and Load screens centred; Hotkeys (800x600 under --res, group switch, '
        'Back to Options) (%s)' % (_tag, GAMES[_k]['title'])), _k, 4.0))
# Games made while the mode is already WxH: the in-game Load (before and after a Screen Size
# round trip) and Restart, laid out as the first game (widescreen.c, lay_out_skipped).
for _k in GAMES:
    CHECKS.append(Check('res/load/' + _k, 'functional', res_mode_fn(
        _k, 'load', ['--res', '2560x1440'],
        ['a_map', 'b_loaded', 'd_loaded', 'e_restarted', 'e_restarted_menu'],
        'res_check.py load at 2560x1440: save, Load, Screen Size 1024x768 and back, Load, Restart; each '
        'new game laid out as the first, its menu centred (%s)' % GAMES[_k]['title']), _k, 7.5))


def hud_band(w, h):
    """The interface at --res WxH: (its base width, its rows under the map)."""
    bw = screens.hud_base(w, h)
    return bw, screens.HUD[bw]['rows']


def side_column(d, band):
    """widescreen_side_column: the art's column (0 = its edge) shown d columns out from it."""
    k = d % (2 * band)
    return k if k < band else 2 * band - 1 - k


def hud_sides(png):
    """The interface band of a --res shot: its mean grey, the sides' mean grey, their share of
    black pixels, and the share of side pixels equal to the art's pixel that --hud-sides fill
    mirrors there (1.0: every side pixel is the art's own)."""
    import numpy as np
    from PIL import Image
    a = np.asarray(Image.open(png).convert('RGB'), dtype=np.int16)
    h, w, _ = a.shape
    bw, bh = hud_band(w, h)
    dx, band = (w - bw) // 2, bw // 100
    rows = a[h - bh:]
    hud, left, right = rows[:, dx + 10:dx + bw - 10], rows[:, :dx], rows[:, dx + bw:]
    grey = rows.mean(axis=2)
    sides = np.concatenate([grey[:, :dx], grey[:, dx + bw:]], axis=1)
    lsrc = [dx + side_column(d, band) for d in range(dx)][::-1]            # the left side, x = 0..dx-1
    rsrc = [dx + bw - 1 - side_column(d, band) for d in range(w - dx - bw)]
    match = np.concatenate([(left == rows[:, lsrc]).all(axis=2), (right == rows[:, rsrc]).all(axis=2)], axis=1)
    return {'hud_mean': round(float(hud.mean()), 1), 'sides_mean': round(float(sides.mean()), 1),
            'sides_black': round(float((sides < 8).mean()), 4), 'sides_mirror': round(float(match.mean()), 4),
            'base': bw, 'rows': bh, 'dx': dx}


def sides_crop(png, out):
    """The two sides of the interface band side by side, as a PNG."""
    from PIL import Image
    im = Image.open(png).convert('RGB')
    w, h = im.size
    bw, bh = hud_band(w, h)
    dx = (w - bw) // 2
    c = Image.new('RGB', (w - bw, bh))
    c.paste(im.crop((0, h - bh, dx, h)), (0, 0))
    c.paste(im.crop((dx + bw, h - bh, w, h)), (dx, 0))
    c.save(out)
    return out


def view_marker_moved(png_a, png_b, x0, y0, x1, y1):
    """The minimap's view frame (its pure-white outline, and the cursor beside it) in two
    shots: the median x of pure-white (> 245) pixels only shot A has, and of those only shot
    B has (the art's own white is in both; median ignores stray off-white/beacon pixels).
    None for a shot with fewer than 20."""
    import numpy as np
    from PIL import Image
    wa, wb = [(np.asarray(Image.open(p).convert('RGB'), dtype=np.int16)[y0:y1, x0:x1] > 245).all(axis=2) for p in (png_a, png_b)]
    out = []
    for m in (wa & ~wb, wb & ~wa):
        xs = np.nonzero(m)[1]
        out.append(float(np.median(xs)) + x0 if len(xs) >= 20 else None)
    return tuple(out)


def layout_text(path):
    """SWGB_RES_DUMP's panel tree without the panels' addresses: vtable and rect per panel."""
    if not path or not os.path.exists(path):
        return None
    with open(path) as f:
        return ''.join(re.sub(r'^(\s*)[0-9A-F]{8} ', r'\1', l.rstrip()) + '\n' for l in f if l.strip())


def widescreen_fn(kind, res='1920x1080', sides='fill'):
    def fn(ctx, r):
        W, H = map(int, res.split('x'))
        lay = screens.layout(kind, (W, H))
        out = r.dir
        os.makedirs(out, exist_ok=True)
        bw = lay.base
        # two points on the minimap, left and right of its centre: its view frame follows them
        mx, my, _ = lay.minimap
        ma, mb = (mx - 120, my), (mx + 120, my)
        s = Script()
        screens.to_skirmish(s, lay, 13, 1280)
        s.shot(18, os.path.join(out, 'options.bmp'))     # Options, the Screen Size buttons
        t = s.on()
        s.shot(t, os.path.join(out, 'map.bmp'))
        s.shot(t + 2, os.path.join(out, 'map2.bmp'))
        s.click(t + 4, ma)
        s.shot(t + 6, os.path.join(out, 'mini_a.bmp'))
        s.click(t + 8, mb)
        s.shot(t + 10, os.path.join(out, 'mini_b.bmp'))
        s.stop(t + 11)
        dump = os.path.join(out, 'layout_dump.txt')
        env = dict(os.environ, SWGB_RES_DUMP=dump)
        extra = ['--res', res] + (['--hud-sides', sides] if sides != 'fill' else [])
        rc, text = run_host(ctx, r, kind, s.steps, s.budget(), extra=extra, env=env)
        expect_exit(r, rc)
        events(r, text)
        modes = ['%sx%s' % m for m in re.findall(r'SetDisplayMode\((\d+)(?:, |x)(\d+)', text)]
        r.log('SetDisplayMode: ' + ', '.join(modes))
        if res not in modes:
            r.fail('no SetDisplayMode(%d, %d)' % (W, H))
        opt = png_of(os.path.join(out, 'options.bmp'))
        shots = [png_of(os.path.join(out, n + '.bmp')) for n in ('map', 'map2', 'mini_a', 'mini_b')]
        mp = shots[0]
        r.image(opt, 'Options: the third size reads %s' % res.replace('x', ' x '))
        r.image(mp, 'a skirmish at %s, --hud-sides %s' % (res, sides))
        compare(ctx, r, opt, '%s/options_%s' % (kind, '1920' if res == '1920x1080' else res), tol=0.03)
        if not mp:
            r.fail('no shot of the map')
            return
        from PIL import Image
        if Image.open(mp).size != (W, H):
            r.fail('the shot is %dx%d' % Image.open(mp).size)
            return
        if blank(mp):
            r.fail('the map is blank')
            return
        # the HUD at the bottom, centred; beside it the art's own edges, mirrored (or black). The
        # civilization (so the art) is random each game: the sides are checked against the art
        # in the same shot, not against a stored picture.
        f = hud_sides(mp)
        r.metrics.update({k: f[k] for k in ('hud_mean', 'sides_mean', 'sides_black', 'sides_mirror')})
        r.log('interface: base %d, mean grey %.0f; sides: mean grey %.0f, %.1f%% black, %.1f%% the art mirrored'
              % (f['base'], f['hud_mean'], f['sides_mean'], f['sides_black'] * 100, f['sides_mirror'] * 100))
        if f['hud_mean'] < 20:
            r.fail('no HUD at the bottom (mean grey %.0f)' % f['hud_mean'])
        if sides == 'black':
            if f['sides_mean'] > 8:
                r.fail('--hud-sides black: the sides are not black (mean grey %.0f)' % f['sides_mean'])
        else:
            if f['sides_black'] > 0.3 or f['sides_mean'] < 20:   # the art's own outlines: 7-12% black
                r.fail('--hud-sides fill: the sides are black (%.0f%% black, mean grey %.0f)' % (f['sides_black'] * 100, f['sides_mean']))
            if f['sides_mirror'] < 0.97:   # a panel drawn over the art's last columns (800 wide: 2%)
                r.fail('--hud-sides fill: only %.1f%% of the sides are the art mirrored' % (f['sides_mirror'] * 100))
        # steady: the sides the same two seconds later
        if shots[1]:
            import numpy as np
            a1 = np.asarray(Image.open(sides_crop(mp, os.path.join(out, 'sides1.png'))))
            a2 = np.asarray(Image.open(sides_crop(shots[1], os.path.join(out, 'sides2.png'))))
            same = float((a1 == a2).all(axis=2).mean())
            r.metrics['sides_steady'] = round(same, 4)
            if same < 0.999:
                r.fail('the sides changed between two frames (%.2f%% the same)' % (same * 100))
        else:
            r.fail('no second shot of the map')
        # the minimap answers where it is drawn: its view frame follows a click left, then right
        if bw == 1280:
            if shots[2] and shots[3]:
                px, py, pw, ph = lay.minimap_panel
                xa, xb = view_marker_moved(shots[2], shots[3], px, py, px + pw, py + ph)
                r.image(shots[3], 'the minimap clicked right of its centre')
                r.log('minimap view frame: x %s after the click at x %d, %s after the click at x %d'
                      % (xa and round(xa), ma[0], xb and round(xb), mb[0]))
                if xa is None or xb is None or abs(xa - ma[0]) > 30 or abs(xb - mb[0]) > 30:
                    r.fail('the minimap view frame is not where it was clicked (x %s for %d, %s for %d)' % (xa, ma[0], xb, mb[0]))
            else:
                r.fail('no shots after the minimap clicks')
        # every panel's place (so every click): the same with --hud-sides fill and black
        lay_dump = layout_text(dump)
        if lay_dump is None:
            r.fail('no layout dump (SWGB_RES_DUMP)')
            return

        def record(p):
            with open(p, 'w') as fo:
                fo.write(lay_dump)
        key = baseline(ctx, r, os.path.join(kind, 'layout_%s.txt' % res), record)
        if key and read_text(key) != lay_dump:
            r.fail('the panels are not where the baseline has them (%s against %s)' % (dump, key))
        elif key:
            r.log('layout: %d panels, as the baseline' % lay_dump.count('\n'))
    fn.__doc__ = '--res %s --hud-sides %s: Options names it, the HUD centred, %s beside it, the minimap answers, the layout (%s)' % (
        res, sides, 'the art mirrored' if sides == 'fill' else 'black', GAMES[kind]['title'])
    return fn


for _k in GAMES:
    CHECKS.append(Check('widescreen/' + _k, 'functional', widescreen_fn(_k), _k, 2.1))
CHECKS.append(Check('widescreen/base_black', 'functional', widescreen_fn('base', '1920x1080', 'black'), 'base', 2.1))
CHECKS.append(Check('widescreen/base_3440', 'functional', widescreen_fn('base', '3440x1440'), 'base', 2.1))
CHECKS.append(Check('widescreen/cc_2560', 'functional', widescreen_fn('cc', '2560x1440'), 'cc', 2.1))


def films_fn(kind):
    def fn(ctx, r):
        if not shutil.which('ffmpeg'):
            return r.skip('no ffmpeg on PATH: the films are skipped by the host')
        films = r.game
        if not any(os.path.exists(os.path.join(films, f)) for f in ('xlogo1.avi', 'xintro.avi')):
            return r.skip('no xlogo1.avi or xintro.avi in the game folder')
        out = r.dir
        os.makedirs(out, exist_ok=True)
        s = [(0, 'on:logo1'), (4, 'shot=%s' % os.path.join(out, 'logo.bmp')),
             (0, 'on:intro'), (30, 'shot=%s' % os.path.join(out, 'intro.bmp'))] if kind == 'base' else \
            [(0, 'on:xlogo1'), (6, 'shot=%s' % os.path.join(out, 'logo.bmp')),
             (0, 'on:xintro'), (30, 'shot=%s' % os.path.join(out, 'intro.bmp'))]
        # on:NAME waits for the file (it takes no time): kept in order, unsorted
        keys = os.path.join(out, 'run_keys.txt')
        with open(keys, 'w', newline='\n') as f:
            f.write('\n'.join(w if w.startswith('on:') else '%g:%s' % (t, w) for t, w in s) + '\n')
        cmd = [ctx.host(kind), '--run', '--multi', '--headless', '--files', '--exe', ctx.exe(kind), '--game', r.game,
               '--watchdog', '110', '--films', films, '--keys', '@' + keys]
        rc, text = run(ctx, r, cmd, 200, 'run.log')
        expect_exit(r, rc)
        events(r, text)
        played = re.findall(r'\[movie\] (\S+): (\d+) frames shown, (\d+) dropped', text)
        for name, shown, dropped in played:
            r.log('%s: %s frames shown, %s dropped' % (name, shown, dropped))
            r.metrics[name] = int(shown)
            if int(shown) < 100:
                r.fail('%s: only %s frames shown' % (name, shown))
            if int(dropped) > max(10, int(shown) // 20):
                r.fail('%s: %s frames dropped' % (name, dropped))
        if not played:
            r.fail('no film played (%s)' % '; '.join(l for l in text.splitlines() if '[movie]' in l)[:300])
        for n, cap in (('logo', 'the logo film'), ('intro', 'the intro film')):
            p = png_of(os.path.join(out, n + '.bmp'))
            r.image(p, cap)
            if p and blank(p, 0.97):
                r.fail('%s: the shot is blank' % cap)
    fn.__doc__ = '--films: the logo and the intro play through FFmpeg, frames shown and dropped (%s)' % GAMES[kind]['title']
    return fn


for _k in GAMES:
    CHECKS.append(Check('films/' + _k, 'functional', films_fn(_k), _k, 1.9))


NEWPLAYER_NAME = 'enter'
WIN_CHEAT = screens.WIN_CHEAT
SKIRMISH_AI = re.compile(r'open data\\load\\[^ ]+\.per -> ok', re.I)   # the computer players' scripts
GAME_WON = re.compile(r'open sound\\stream\\won\d\.mp3 -> ok', re.I)  # the victory's music


def enter_fn(kind):
    # Enter in both of the game's text fields, as on Windows: New Player's name (Enter
    # accepts the dialog, like OK) and the chat line (Enter sends it: the victory cheat).
    # The folder's profile is moved aside, so Single Player opens New Player.
    def fn(ctx, r):
        lay = LAYOUT[kind]
        out = r.dir
        os.makedirs(out, exist_ok=True)
        aside = os.path.join(out, 'profiles')
        os.makedirs(aside, exist_ok=True)
        for f in os.listdir(r.game):
            if f.lower().startswith('player.nf'):
                shutil.move(os.path.join(r.game, f), os.path.join(aside, f))
        try:
            s = Script()
            s.move(20, MAIN_SINGLE)
            s.click(21, MAIN_SINGLE)
            s.shot(25, os.path.join(out, 'newplayer.bmp'))
            for k, ch in enumerate(NEWPLAYER_NAME):
                s.at(26 + 0.5 * k, ch)
            t = 26 + 0.5 * len(NEWPLAYER_NAME) + 1
            s.at(t, 'enter')
            s.shot(t + 4, os.path.join(out, 'single_player.bmp'))
            s.move(t + 6, lay.sp_standard)
            s.click(t + 7, lay.sp_standard)
            s.move(t + 17, SETUP_START)
            s.click(t + 18, SETUP_START)
            t = s.on()
            s.shot(t, os.path.join(out, 'map.bmp'))
            s.at(t + 1, 'enter')
            for k, ch in enumerate(WIN_CHEAT):
                s.at(t + 2 + 0.3 * k, ch)
            t += 3 + 0.3 * len(WIN_CHEAT)
            s.at(t, 'enter')
            s.shot(t + 12, os.path.join(out, 'won.bmp'))
            s.stop(t + 13)
            rc, text = run_host(ctx, r, kind, s.steps, s.budget())
        finally:
            for f in os.listdir(r.game):
                if f.lower().startswith('player.nf'):
                    os.remove(os.path.join(r.game, f))
            for f in os.listdir(aside):
                shutil.move(os.path.join(aside, f), os.path.join(r.game, f))
        expect_exit(r, rc)
        events(r, text)
        for n, cap in (('newplayer', 'New Player, the name typed'), ('single_player', 'after Enter: Single Player'),
                       ('map', 'the skirmish'), ('won', 'after the chat\'s Enter: the victory')):
            r.image(png_of(os.path.join(out, n + '.bmp')), cap)
        if not SKIRMISH_AI.search(text):
            return r.fail('no skirmish started: Enter did not accept New Player (no profile, no Standard Game)')
        r.log('New Player: Enter accepted the name; the skirmish started')
        if not GAME_WON.search(text):
            return r.fail('no victory: the chat\'s Enter did not send "%s"' % WIN_CHEAT)
        r.log('the chat: Enter sent "%s", the game was won' % WIN_CHEAT)
    fn.__doc__ = 'Enter accepts New Player\'s name and sends the chat line (the victory cheat) (%s)' % GAMES[kind]['title']
    return fn


for _k in GAMES:
    CHECKS.append(Check('enter/' + _k, 'functional', enter_fn(_k), _k, 2.0))


MUSIC_TRACK_S = 2.0      # tests/data/tone.ogg


def music_fn(kind):
    def fn(ctx, r):
        # A disc of 2-second tracks (tests/data/tone.ogg as Track02..Track50), so the game's
        # one long play, tracks 2-49, ends inside the check and its notification is seen.
        disc = os.path.join(r.dir, 'disc')
        os.makedirs(disc, exist_ok=True)
        tone = os.path.join(ROOT, 'tests', 'data', 'tone.ogg')
        for t in range(2, 51):
            shutil.copyfile(tone, os.path.join(disc, 'Track%02d.ogg' % t))
        steps, _ = skirmish_steps(kind, r.dir, stop=False)
        steps.append((112, 'stop'))
        rc, text = run_host(ctx, r, kind, steps, 220, extra=('--music', disc))
        expect_exit(r, rc)
        events(r, text)
        lines = [l.strip() for l in text.splitlines() if l.startswith('[cdaudio]')]
        r.metrics['cdaudio_lines'] = len(lines)
        if not any(l.startswith('[cdaudio] disc: tracks 1-50') for l in lines):
            return r.fail('the disc was not read as tracks 1-50: %s' % (lines[:2],))
        if '[cdaudio] status item 3 -> 0x32' not in lines:
            r.fail('the game did not get 50 tracks from MCI_STATUS')
        if not any(l.startswith('[cdaudio] output: ') for l in lines):
            r.fail('no output was opened')
        if not any(l.startswith('[cdaudio] music volume ') for l in lines):
            r.fail('the game never set the CD line\'s volume')
        plays = [(i, float(m.group(1))) for i, l in enumerate(lines)
                 for m in [re.match(r'\[cdaudio\] play from track 2 0:00 to track 50 0:00, notify at ([\d.]+) s', l)] if m]
        if not plays:
            return r.fail('the game never played tracks 2-49: %s' % '; '.join(l for l in lines if ' play ' in l)[:300])
        i0, t0 = plays[0]
        r.log('in game: tracks 2-49 from %.1f s (the menus play none: the game\'s own MP3s)' % t0)
        if t0 < 40:
            r.fail('the play began at %.1f s, before Start Game' % t0)
        tracks = []
        for l in lines[i0 + 1:]:
            m = re.match(r'\[cdaudio\] track (\d+) \(audio\) at ([\d.]+) s', l)
            if m:
                tracks.append((int(m.group(1)), float(m.group(2))))
            if l.startswith('[cdaudio] played to'):
                break
        nums = [n for n, _ in tracks]
        if nums != list(range(2, 50)):
            r.fail('tracks played %s, not 2-49 in order' % nums[:60])
        gaps = [b - a for (_, a), (_, b) in zip(tracks[1:], tracks[2:])]
        if gaps:
            r.metrics['track_gap_min'], r.metrics['track_gap_max'] = round(min(gaps), 2), round(max(gaps), 2)
            r.log('tracks 3-49 each %.2f-%.2f s apart (each is %.1f s)' % (min(gaps), max(gaps), MUSIC_TRACK_S))
            if min(gaps) < MUSIC_TRACK_S - 0.3 or max(gaps) > MUSIC_TRACK_S + 0.5:
                r.fail('a track did not last %.1f s: %.2f-%.2f s between them' % (MUSIC_TRACK_S, min(gaps), max(gaps)))
        end = [(i, float(m.group(1))) for i, l in enumerate(lines)
               for m in [re.match(r'\[cdaudio\] played to track 50 0:00 at ([\d.]+) s', l)] if m and i > i0]
        if not end:
            return r.fail('the play never reached track 50')
        i1, t1 = end[0]
        r.metrics['play_seconds'] = round(t1 - t0, 1)
        r.log('played 48 tracks in %.1f s (%.1f s of audio)' % (t1 - t0, 48 * MUSIC_TRACK_S))
        if abs((t1 - t0) - 48 * MUSIC_TRACK_S) > 3:
            r.fail('48 tracks took %.1f s, not %.0f' % (t1 - t0, 48 * MUSIC_TRACK_S))
        if '[cdaudio] notify successful' not in lines[i1:i1 + 3]:
            r.fail('no MM_MCINOTIFY successful after the play\'s end')
        if not [p for p in plays if p[0] > i1]:
            r.fail('the game did not play tracks 2-49 again after the notification')
        else:
            r.log('then the notification, and the game played tracks 2-49 again')
    fn.__doc__ = 'the CD music: tracks 2-49 from Start Game, each on time, the end\'s notify, the game\'s repeat (%s)' % \
        GAMES[kind]['title']
    return fn


# Clone Campaigns: the farm's profile has its music at zero, so the game never opens the CD.
CHECKS.append(Check('music/base', 'functional', music_fn('base'), 'base', 3.6))


def mp4_streams(mp4):
    """ffprobe's streams of a file: {'video': {...}, 'audio': {...}} (the first of each)."""
    out = subprocess.run(['ffprobe', '-v', 'error', '-show_streams', '-of', 'json', mp4],
                         capture_output=True, text=True).stdout
    streams = {}
    for s in json.loads(out or '{}').get('streams', []):
        streams.setdefault(s.get('codec_type'), s)
    return streams


def audio_db_per_second(mp4, rate=8000):
    """The sound of a file as RMS dBFS per second (mono, decoded by ffmpeg); -99 for silence."""
    import array
    import math
    raw = subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-i', mp4, '-map', '0:a:0', '-ac', '1', '-ar', str(rate),
                          '-f', 's16le', '-'], capture_output=True).stdout
    a = array.array('h', raw[:len(raw) // 2 * 2])
    out = []
    for i in range(0, len(a), rate):
        w = a[i:i + rate]
        r = math.sqrt(sum(x * x for x in w) / max(1, len(w))) / 32768
        out.append(round(20 * math.log10(r), 1) if r > 0 else -99.0)
    return out


def record_fn(kind):
    def fn(ctx, r):
        if not WIN:
            return r.skip('--record has no sound on the win32hle host yet (docs/recording.md, "Not done")')
        if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
            return r.skip('no ffmpeg or ffprobe on PATH: --record needs them')
        lay = LAYOUT[kind]
        out = r.dir
        os.makedirs(out, exist_ok=True)
        x = '' if kind == 'base' else 'x'
        films = any(os.path.exists(os.path.join(r.game, f)) for f in ('xlogo1.avi', 'xintro.avi'))
        # the logo film played through, the intro skipped (Esc), then as skirmish_steps: Single
        # Player, Standard Game, Start; the command center clicked and its hotkey (unit sounds);
        # the win cheat, and the victory music over the score screen
        s = ['on:%slogo1' % x, 'on:%sintro' % x, '3:esc'] if films else []
        t = 12 if films else 18
        s += ['%g:shot=%s' % (t, os.path.join(out, 'menu.bmp')),
              '%g:move:%d:%d' % ((t + 2,) + MAIN_SINGLE), '%g:click:%d:%d' % ((t + 3,) + MAIN_SINGLE),
              '%g:move:%d:%d' % ((t + 17,) + lay.sp_standard), '%g:click:%d:%d' % ((t + 18,) + lay.sp_standard),
              '%g:move:%d:%d' % ((t + 37,) + SETUP_START), '%g:click:%d:%d' % ((t + 38,) + SETUP_START),
              'on:%s' % runner.LOAD_TRIGGER]
        t = runner.LOAD_SETTLE
        s += ['%g:shot=%s' % (t, os.path.join(out, 'map.bmp')),
              '%g:move:400:170' % (t + 2), '%g:click:400:170' % (t + 3), '%g:h' % (t + 6),
              '%g:click:400:170' % (t + 8), '%g:h' % (t + 10), '%g:enter' % (t + 12)]
        for k, ch in enumerate(WIN_CHEAT):
            s.append('%g:%s' % (t + 13 + 0.3 * k, ch))
        s += ['%g:enter' % (t + 16.7), '%g:shot=%s' % (t + 28, os.path.join(out, 'score.bmp')),
              '%g:stop' % (t + 29)]
        keys = os.path.join(out, 'run_keys.txt')
        with open(keys, 'w', newline='\n') as f:
            f.write('\n'.join(s) + '\n')
        mp4 = os.path.join(out, 'record.mp4')
        cmd = [ctx.host(kind), '--run', '--multi', '--headless', '--files', '--exe', ctx.exe(kind), '--game', r.game,
               '--watchdog', '200', '--record', mp4, '--keys', '@' + keys] + (['--films', r.game] if films else [])
        rc, text = run(ctx, r, cmd, 300, 'run.log')
        expect_exit(r, rc)
        events(r, text)
        if not os.path.exists(mp4):
            return r.fail('no %s' % os.path.basename(mp4))
        st = mp4_streams(mp4)
        v, a = st.get('video'), st.get('audio')
        if not a:
            return r.fail('the recording has no sound stream (%s)' % ', '.join(st) or 'no streams')
        vd, ad = float(v.get('duration', 0)) if v else 0, float(a.get('duration', 0))
        r.metrics.update(video_s=vd, audio_s=ad)
        r.log('video %.3f s, sound %.3f s (%s, %s Hz, %s channels)' % (vd, ad, a.get('codec_name'), a.get('sample_rate'), a.get('channels')))
        if abs(vd - ad) > 2 / 30:
            r.fail('the sound is %.3f s, the video %.3f s: more than two frames apart' % (ad, vd))
        m = re.search(r'\[recaudio\] ([0-9.]+) s of sound, (\d+) buffers \((\d+) plays\), (\d+) streams', text)
        if m:
            r.metrics.update(buffers=int(m.group(2)), plays=int(m.group(3)), streams=int(m.group(4)))
            r.log('recaudio: %s buffers, %s plays, %s streams' % m.group(2, 3, 4))
            if int(m.group(3)) < 5:
                r.fail('only %s DirectSound plays recorded: the clicks and units make more' % m.group(3))
        else:
            r.fail('no [recaudio] summary in the log')
        if '[recaudio] muxed into' not in text:
            r.fail('the sound was not muxed in')
        db = audio_db_per_second(mp4)
        loud = [d for d in db if d > -60]
        r.metrics['rms_db'] = max(db) if db else -99
        r.log('sound dBFS per 10 s (loudest second): ' + ' '.join('%d:%.0f' % (i * 10, max(db[i * 10:i * 10 + 10]))
                                                                   for i in range((len(db) + 9) // 10)))
        if len(loud) < len(db) // 4:
            r.fail('the sound is silent most of the time (%d of %d seconds above -60 dBFS)' % (len(loud), len(db)))
        if films:
            if not re.search(r'\[movie\] playing .*xlogo1\.avi', text):
                r.fail('the logo film did not play')
            elif max(db[:12] or [-99]) < -30:
                r.fail('the logo film is silent in the recording (loudest %.0f dBFS in its first 12 s)' % max(db[:12] or [-99]))
        won = re.search(r'stream\\won\d\.mp3 -> ok', text, re.I)
        if not won:
            r.fail('no victory music: the cheat did not end the game')
        elif max(db[-15:] or [-99]) < -30 or sorted(db[-15:])[len(db[-15:]) // 2] < -40:
            r.fail('the victory music is silent in the recording (its last 15 s: %s)' % db[-15:])
        for n, cap in (('map', 'the map'), ('score', 'the score screen')):
            p = png_of(os.path.join(out, n + '.bmp'))
            r.image(p, cap)
    fn.__doc__ = ('--record with its sound: the logo film, a skirmish (clicks, hotkeys), the win cheat\'s victory music; '
                  'a sound stream as long as the video, loud where they play (%s)' % GAMES[kind]['title'])
    return fn


for _k in GAMES:
    CHECKS.append(Check('record/' + _k, 'functional', record_fn(_k), _k, 3.2))


OPTIONS_MUSIC_UP, OPTIONS_MUSIC_DOWN = (451, 254), (451, 334)   # the main menu's Options: the sliders' arrows,
OPTIONS_SOUND_UP, OPTIONS_SOUND_DOWN = (529, 254), (529, 334)   # 10% a click


def stereo_windows(mp4, a, b):
    """The sound of a file over [a, b) seconds: (left rms, right rms, left's zero crossings a second)."""
    import array
    import math
    raw = subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-ss', str(a), '-t', str(b - a), '-i', mp4, '-map', '0:a:0',
                          '-ac', '2', '-ar', '44100', '-f', 's16le', '-'], capture_output=True).stdout
    s = array.array('h', raw[:len(raw) // 4 * 4])
    left, right = s[0::2], s[1::2]
    if not left:
        return 0.0, 0.0, 0.0
    rl = math.sqrt(sum(x * x for x in left) / len(left)) / 32768
    rr = math.sqrt(sum(x * x for x in right) / len(right)) / 32768
    zc = sum(1 for i in range(1, len(left)) if (left[i - 1] < 0) != (left[i] < 0))
    return rl, rr, zc / 2 / (len(left) / 44100)


def sliders_fn(kind):
    def fn(ctx, r):
        import math
        if not WIN:
            return r.skip('--record has no sound on the win32hle host yet (docs/recording.md, "Not done")')
        if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
            return r.skip('no ffmpeg or ffprobe on PATH: --record needs them')
        lay = LAYOUT[kind]
        disc = os.path.join(r.dir, 'disc')
        os.makedirs(disc, exist_ok=True)
        tone = os.path.join(ROOT, 'tests', 'data', 'tone.ogg')    # 441 Hz left, 882 right, at 1/16 of full scale
        for t in range(2, 51):
            shutil.copyfile(tone, os.path.join(disc, 'Track%02d.ogg' % t))
        # Options: the sound slider to the top (17-22 s: the menu's MP3 at full), to the
        # bottom (26.5-33 s: silence), the music slider to the bottom then the top; then a
        # skirmish, its music the fixture's tone while the sound slider stays at the bottom
        s = [(12, 'move:%d:%d' % screens.MAIN_OPTIONS), (12.5, 'click:%d:%d' % screens.MAIN_OPTIONS)]
        s += [(13 + 0.3 * k, 'click:%d:%d' % OPTIONS_SOUND_UP) for k in range(12)]
        s += [(22 + 0.3 * k, 'click:%d:%d' % OPTIONS_SOUND_DOWN) for k in range(12)]
        s += [(26 + 0.3 * k, 'click:%d:%d' % OPTIONS_MUSIC_DOWN) for k in range(12)]
        s += [(30 + 0.3 * k, 'click:%d:%d' % OPTIONS_MUSIC_UP) for k in range(12)]
        s += [(34.5, 'click:%d:%d' % screens.SCREEN_RADIO[800])]
        s += [(36, 'move:%d:%d' % MAIN_SINGLE), (37, 'click:%d:%d' % MAIN_SINGLE),
              (51, 'move:%d:%d' % lay.sp_standard), (52, 'click:%d:%d' % lay.sp_standard),
              (71, 'move:%d:%d' % SETUP_START), (72, 'click:%d:%d' % SETUP_START),
              (0, 'on:' + runner.LOAD_TRIGGER),
              (22, 'shot=%s' % os.path.join(r.dir, 'map.bmp')),
              (23, 'stop')]
        mp4 = os.path.join(r.dir, 'record.mp4')
        saved_vols = None
        hive_sub = None
        if WIN:
            import winreg
            hive_sub = '%s\\%s\\%s' % (runner.HIVES_KEY, runner.hive_name(r.game), runner.GAME_REG_KEYS[0])
            saved_vols = {}
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, hive_sub) as k:
                    for name, default in (('Sound Volume', 0), ('Music Volume', 5000)):
                        try:
                            saved_vols[name] = winreg.QueryValueEx(k, name)[0]
                        except OSError:
                            saved_vols[name] = default
            except OSError:
                saved_vols = {'Sound Volume': 0, 'Music Volume': 5000}
        try:
            rc, text = run_host(ctx, r, kind, s, 215, extra=('--music', disc, '--record', mp4))
        finally:
            if WIN and saved_vols is not None and hive_sub:
                try:
                    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, hive_sub, 0, winreg.KEY_SET_VALUE) as k:
                        for name, val in saved_vols.items():
                            winreg.SetValueEx(k, name, 0, winreg.REG_DWORD, int(val))
                except OSError:
                    pass
        expect_exit(r, rc)
        events(r, text)
        r.image(png_of(os.path.join(r.dir, 'map.bmp')), 'the skirmish')
        lines = [l.strip() for l in text.splitlines() if l.startswith('[cdaudio]')]
        for want in ('[cdaudio] effects volume 100% (0.0 dB)', '[cdaudio] effects volume 1% (-120.0 dB)',
                     '[cdaudio] music volume 1% (-120.0 dB)', '[cdaudio] music volume 100% (0.0 dB)'):
            if want not in lines:
                return r.fail('no "%s": the game did not set its line there' % want)
        r.log('the sliders: effects 100%, then 1% (-120 dB); music 1% (-120 dB), then 100% (0 dB)')
        if not os.path.exists(mp4):
            return r.fail('no %s' % os.path.basename(mp4))
        full, _, _ = stereo_windows(mp4, 17, 22)
        bottom, bottom_r, _ = stereo_windows(mp4, 26.5, 33)
        r.metrics.update(menu_full=round(full, 4), menu_bottom=round(max(bottom, bottom_r), 6))
        r.log('the menu\'s music (DirectSound): rms %.4f with the sound slider at the top, %.6f at its bottom' % (full, max(bottom, bottom_r)))
        if full < 0.005:
            r.fail('the menu\'s music is not heard with the sound slider at the top (rms %.4f)' % full)
        if max(bottom, bottom_r) > 0.0005:
            r.fail('the sound slider\'s bottom is not silent (rms %.6f)' % max(bottom, bottom_r))
        played = [float(m.group(1)) for m in re.finditer(r'\[cdaudio\] play from track 2 0:00 to track 50 0:00, notify at ([\d.]+) s', text)]
        if not played:
            return r.fail('the game never played the CD')
        # the log's clock starts at the first MCI_OPEN, a few seconds into the recording: the
        # window is well inside the play, which lasts 96 s
        st = mp4_streams(mp4)
        v = st.get('video') or st.get('audio') or {}
        vd = float(v.get('duration', 0))
        rl, rr, hz = stereo_windows(mp4, max(0.0, vd - 15), max(1.0, vd - 5))
        want = 1448 / 32768                                          # the fixture's left rms
        r.metrics.update(music_rms=round(rl, 4), music_hz=round(hz))
        r.log('in the skirmish, the sound slider at its bottom: left rms %.4f (the track %.4f), %.0f Hz, right %.4f' % (rl, want, hz, rr))
        if abs(20 * math.log10(max(rl, 1e-9) / want)) > 1.5:
            r.fail('the music is %.1f dB from the track\'s own level: the sound slider moved it' % (20 * math.log10(max(rl, 1e-9) / want)))
        if abs(hz - 441) > 15:
            r.fail('the left channel is at %.0f Hz, not the track\'s 441: something else is heard' % hz)
    fn.__doc__ = ('the sliders: the sound slider\'s bottom silences the menu\'s music, the music slider\'s top with the '
                  'sound slider at its bottom plays the CD at its own level (%s)' % GAMES[kind]['title'])
    return fn


CHECKS.append(Check('audio/base', 'functional', sliders_fn('base'), 'base', 3.0))


def civ_skirmish(kind, my_civ, civs, out, minutes, save_name):
    """Standard Game: me as my_civ, one computer per civ in civs, a Small map, Easiest; Start,
    Fast speed, then the idle player and a save 40% of the way in. Returns (steps, end)."""
    lay = LAYOUT[kind]
    s = Script()
    t = screens.to_setup(s, lay, 13, 800)
    t = screens.pick(s, t, screens.DD_OTHERS, len(civs) - 1)
    t = screens.pick(s, t, screens.DD_SIZE, 1)
    t = screens.pick(s, t, screens.DD_DIFFICULTY, 0)
    t = screens.set_civ(s, lay, t, screens.MY_CIV_ROW, my_civ)
    for p, c in enumerate(civs):
        t = screens.set_civ(s, lay, t, screens.computer_row(p), c)
    t += 2
    s.at(t, 'shot=%s' % os.path.join(out, 'setup.bmp'))
    s.click(t + 1, SETUP_START)
    start = s.on()
    end = start + minutes * 60
    s.at(start, 'shot=%s' % os.path.join(out, 'start.bmp'))
    t = screens.fast_speed(s, lay, start + 2)
    save_at = start + (end - start) * 0.4
    for _, ts in enumerate(range(int(t) + 3, int(save_at) - 3, 30)):
        s.at(ts, 'h')
        s.click(ts + 1, lay.command_grid[0])
    screens.save_game(s, lay, save_at, save_name)
    s.at(save_at + 21, 'shot=%s' % os.path.join(out, 'saved.bmp'))
    for ts in range(int(save_at) + 25, int(end) - 5, 30):
        s.at(ts, 'h')
        s.click(ts + 1, lay.command_grid[0])
    s.at(end - 2, 'shot=%s' % os.path.join(out, 'end.bmp'))
    s.stop(end + 1)
    return s.steps, s.budget()


def load_steps(kind, row, out, minutes):
    s = Script()
    t0 = screens.set_screen(s, 12, 800)
    s.at(t0 + 27, 'shot=%s' % os.path.join(out, 'load_list.bmp'))
    screens.saved_game(s, LAYOUT[kind], t0, row)
    start = s.on()
    s.at(start, 'shot=%s' % os.path.join(out, 'loaded.bmp'))
    end = start + minutes * 60
    for ts in range(start + 5, int(end) - 5, 20):
        s.at(ts, 'h')
    s.at(end - 2, 'shot=%s' % os.path.join(out, 'load_end.bmp'))
    s.stop(end + 1)
    return s.steps, s.budget()


def civs_fn(kind, my_civ, civs, load):
    def fn(ctx, r):
        out = r.dir
        os.makedirs(out, exist_ok=True)
        name = 'aatest%s' % ('cc' if kind == 'cc' else 'gb')
        saved = os.path.join(r.game, 'SaveGame')
        for f in os.listdir(saved) if os.path.isdir(saved) else []:
            if f.lower().startswith(name):               # our own save from an earlier run: a real copy
                os.remove(os.path.join(saved, f))
        steps, end = civ_skirmish(kind, my_civ, civs, out, ctx.a.civ_minutes, name)
        rc, text = run_host(ctx, r, kind, steps, end + 5)
        expect_exit(r, rc)
        events(r, text)
        r.metrics['civs'] = [my_civ] + civs
        for n, cap in (('setup', 'the setup: %s against %s' % (my_civ, ', '.join(civs))), ('start', 'the map'),
                       ('saved', 'after the save'), ('end', 'the end')):
            p = png_of(os.path.join(out, n + '.bmp'))
            r.image(p, cap)
            if not p:
                r.fail('no shot: %s' % cap)
        files = [f for f in os.listdir(saved) if f.lower().startswith(name)] if os.path.isdir(saved) else []
        if not files:
            return r.fail('no save %s in %s' % (name, saved))
        r.log('saved: %s' % ', '.join(files))
        if not load:
            return
        names = sorted(f.rsplit('.', 1)[0].lower() for f in os.listdir(saved) if f.lower().endswith(('.gax', '.gal', '.ga1', '.ga2')))
        row = names.index(name) if name in names else 0
        if row > 15:
            return r.fail('the save is row %d of the list: past what the list shows' % row)
        steps, end = load_steps(kind, row, out, 1.5)
        rc, text = run_host(ctx, r, kind, steps, end + 5, tag='load')
        expect_exit(r, rc, tag='load')
        events(r, text, 'load')
        if not re.search(r'open savegame\\%s\.\w+ -> ok' % name, text, re.I):
            r.fail('the save was not opened (%s)' % name)
        for n, cap in (('load_list', 'Saved Game: the list'), ('loaded', 'the save, loaded'), ('load_end', 'played on')):
            p = png_of(os.path.join(out, n + '.bmp'))
            r.image(p, cap)
            if not p or blank(p):
                r.fail('%s: no shot, or blank' % cap)
    fn.__doc__ = 'a short skirmish: %s against %s, saved%s (%s)' % (my_civ, ', '.join(civs), ' and loaded' if load else '',
                                                                    GAMES[kind]['title'])
    return fn


CIV_SETS = {
    'base': [('Galactic Empire', ['Gungans', 'Rebel Alliance'], True),
             ('Royal Naboo', ['Trade Federation', 'Wookiees'], False)],
    'cc': [('Republic', ['Confederacy', 'Galactic Empire'], True),
           ('Gungans', ['Rebel Alliance', 'Royal Naboo'], False),
           ('Trade Federation', ['Wookiees', 'Republic'], False)],
}
for _k, _sets in CIV_SETS.items():
    for _i, (_me, _them, _load) in enumerate(_sets):
        CHECKS.append(Check('civs/%s-%d' % (_k, _i + 1), 'functional', civs_fn(_k, _me, _them, _load), _k, 8.4 if _load else 5.0))


def fixed_setup(s, lay):
    """The frame-rate check's setup (perf_ab.py's too): one Easiest computer, a Tiny Savannah
    map. Returns when it is set."""
    t = screens.to_setup(s, lay, 13, 800)
    t = screens.pick(s, t, screens.DD_OTHERS, 0)          # one computer
    t = screens.pick(s, t, screens.DD_LOCATION, 13)       # Savannah
    t = screens.pick(s, t, screens.DD_SIZE, 0)            # Tiny
    return screens.pick(s, t, screens.DD_DIFFICULTY, 0)   # Easiest


def perf_fn(kind):
    def fn(ctx, r):
        """a fixed skirmish at --fps 60: CPU and presents a second against tests/perf_thresholds.json"""
        out = r.dir
        os.makedirs(out, exist_ok=True)
        s = Script()
        t = fixed_setup(s, LAYOUT[kind])
        s.click(t + 2, SETUP_START)
        start = s.on()
        end = start + ctx.a.perf_minutes * 60
        s.at(start, 'shot=%s' % os.path.join(out, 'start.bmp'))
        for ts in range(int(start) + 10, int(end) - 5, 30):  # the view moves now and then: frames change
            s.at(ts, 'h')
            s.at(ts + 15, 'move:%d:300' % (200 + (ts // 30 % 3) * 200))
        s.stop(end + 1)
        rc, text = run_host(ctx, r, kind, s.steps, s.budget(), extra=['--fps', '60', '--fps-log'])
        expect_exit(r, rc)
        events(r, text)
        r.image(png_of(os.path.join(out, 'start.bmp')), 'the fixed skirmish')
        f = fps_figures(text)
        if not f:
            return r.fail('no --fps-log seconds in game')
        r.metrics.update(f)
        th = json.load(open(os.path.join(ROOT, 'tests', 'perf_thresholds.json')))[kind]
        r.log('in game %d s: CPU %.1f%% of a core (median; 90th %.1f%%), presents %.1f/s, changed frames %.1f/s'
              % (f['seconds'], f['cpu_median'], f['cpu_p90'], f['presents_median'], f['changed_median']))
        if f['cpu_median'] > th['cpu_max']:
            r.fail('CPU %.1f%% of a core, the threshold is %.1f%%' % (f['cpu_median'], th['cpu_max']))
        if not th['presents_min'] <= f['presents_median'] <= th['presents_max']:
            r.fail('%.1f presents a second, outside %g..%g' % (f['presents_median'], th['presents_min'], th['presents_max']))
        # against the last accepted figures: worse by more than a quarter is reported, not failed
        def record(p):
            with open(p, 'w') as fo:
                json.dump(f, fo, indent=1)
        base = baseline(ctx, r, os.path.join('perf', kind + '.json'), record)
        if base:
            b = json.load(open(base))
            r.metrics['cpu_baseline'] = b['cpu_median']
            if f['cpu_median'] > b['cpu_median'] * 1.25 + 1:
                r.log('NOTE: CPU %.1f%% against %.1f%% in the baseline (more than a quarter up)' % (f['cpu_median'], b['cpu_median']))
    fn.__doc__ = 'a fixed skirmish at --fps 60: CPU %% and presents/s against thresholds (%s)' % GAMES[kind]['title']
    return fn


for _k in GAMES:
    CHECKS.append(Check('perf/' + _k, 'functional', perf_fn(_k), _k, 4.8))


def smooth_fn(kind):
    def fn(ctx, r):
        """--smooth: a worker walks to a rally point at --fps 120; drawn between steps"""
        import smooth_check
        out = r.dir
        os.makedirs(out, exist_ok=True)
        lay = LAYOUT[kind]
        s = Script()
        t = fixed_setup(s, lay)
        s.click(t + 2, SETUP_START)
        start = s.on()
        s.at(start, 'h')                                 # the command center, the view on it
        for k in range(3):
            s.click(start + 1 + k, lay.command_grid[0])  # a worker, three times
        s.at(start + 4, 'move:660:110')
        s.at(start + 4.5, 'rclick:660:110')             # its rally point
        s.at(start + 5, 'move:400:300')                 # off the screen's edges: the view stays
        # whoever stands at the rally point, selected, walks back and forth (its frame and bar too)
        for k, (x, y) in enumerate([(250, 330), (660, 110), (250, 330)]):
            t0 = start + 40 + 12 * k
            if k == 0:
                s.at(t0, 'move:560:40')
                s.at(t0 + 0.5, 'ldown:560:40')
                s.at(t0 + 1, 'move:770:190')
                s.at(t0 + 1.5, 'lup:770:190')
            s.at(t0 + 2, 'move:%d:%d' % (x, y))
            s.at(t0 + 2.5, 'rclick:%d:%d' % (x, y))
            s.at(t0 + 3, 'move:400:300')
        s.at(start + 70, 'shot=%s' % os.path.join(out, 'end.bmp'))
        s.stop(start + 72)
        log = os.path.join(out, 'draw.log')
        env = dict(os.environ, SWGB_SMOOTH_LOG=log)
        rc, text = run_host(ctx, r, kind, s.steps, s.budget(), extra=['--smooth', '--fps', '120'], env=env)
        expect_exit(r, rc)
        events(r, text)
        r.image(png_of(os.path.join(out, 'end.bmp')), "the walk's end")
        if '[smooth] first object drawn between steps' not in text:
            r.fail('no object was drawn between steps')
        res = smooth_check.analyse(log) if os.path.exists(log) else []
        if not res:
            return r.fail('no object moved (draw.log)')
        m = res[0]
        r.metrics.update({k: m[k] for k in ('steps', 'frames', 'plain_max', 'plain_still', 'smooth_max', 'smooth_p95', 'smooth_still')})
        r.log('the longest walk: %d steps, %d frames; plain: up to %.1f px a frame, still %.0f%% of frames; '
              '--smooth: up to %.1f px (95%%: %.1f), still %.0f%%' % (
                  m['steps'], m['frames'], m['plain_max'], 100 * m['plain_still'],
                  m['smooth_max'], m['smooth_p95'], 100 * m['smooth_still']))
        if m['steps'] < 10:
            r.fail('the longest walk is %d steps' % m['steps'])
        if m['smooth_p95'] > 3.0:
            r.fail('--smooth: 95%% of frames move up to %.1f px (want 3 or less)' % m['smooth_p95'])
        if m['smooth_still'] >= m['plain_still']:
            r.fail('--smooth: still in %.0f%% of frames, the plain draw %.0f%%' % (100 * m['smooth_still'], 100 * m['plain_still']))
        os.remove(log)   # tens of MB
    fn.__doc__ = '--smooth: a worker walks at --fps 120, drawn between the steps (%s)' % GAMES[kind]['title']
    return fn


for _k in GAMES:
    CHECKS.append(Check('smooth/' + _k, 'functional', smooth_fn(_k), _k, 3.5))


def faststart_fn(kind):
    def fn(ctx, r):
        norm_dir = os.path.join(r.dir, 'normal')
        fast_dir = os.path.join(r.dir, 'fast')
        os.makedirs(norm_dir, exist_ok=True)
        os.makedirs(fast_dir, exist_ok=True)
        steps_f, wd_f = skirmish_steps(kind, fast_dir)
        t0 = time.time()
        rc_f, text_f = run_host(ctx, r, kind, steps_f, wd_f, tag='fast', extra=('--fast-start',))
        dt_f = time.time() - t0
        steps_n, wd_n = skirmish_steps(kind, norm_dir)
        t0 = time.time()
        rc_n, text_n = run_host(ctx, r, kind, steps_n, wd_n, tag='normal')
        dt_n = time.time() - t0
        r.metrics.update(fast_s=round(dt_f, 2), normal_s=round(dt_n, 2), saved_s=round(dt_n - dt_f, 2))
        r.log('--fast-start %.2f s vs normal %.2f s (saved %.2f s)' % (dt_f, dt_n, dt_n - dt_f))
        for label, rc, text, out_d in (('fast', rc_f, text_f, fast_dir), ('normal', rc_n, text_n, norm_dir)):
            if rc != 4 or runner.events(text):
                return r.fail('%s: exit %s, events %d' % (label, rc, len(runner.events(text))))
            if '[keys] %s opened' % runner.LOAD_TRIGGER not in text:
                return r.fail('%s: %s did not open' % (label, runner.LOAD_TRIGGER))
            menu_bmp = os.path.join(out_d, 'menu.bmp')
            map_bmp = os.path.join(out_d, 'map.bmp')
            sel_bmp = os.path.join(out_d, 'selected.bmp')
            if not (os.path.exists(menu_bmp) and os.path.exists(map_bmp) and os.path.exists(sel_bmp)):
                return r.fail('%s: missing menu/map/selected shot' % label)
            if diff_frac(menu_bmp, map_bmp) <= 0.1:
                return r.fail('%s: map.bmp did not differ from menu.bmp' % label)
        if '[fast-start] launch audio sting skipped' not in text_f:
            return r.fail('--fast-start did not trigger launch sting skip')
        if '[fast-start]' in text_n:
            return r.fail('normal run unexpectedly triggered fast-start')
        if dt_n - dt_f < 3.0:
            return r.fail('--fast-start saved only %.2f s (expected >= 3.0 s)' % (dt_n - dt_f))
    fn.__doc__ = '--fast-start skips the launch audio sting in skirmish (%s)' % GAMES[kind]['title']
    return fn


for _k in GAMES:
    CHECKS.append(Check('faststart/' + _k, 'functional', faststart_fn(_k), _k, 4))


# ==== multiplayer: tools/mp_pair.py (docs/multiplayer.md) ========================================
# name, level, game, mp_pair.py arguments, minutes of game, offset from --port-base / SWGB_PORT_BASE
# (each takes 4 ports so checks running in parallel do not find each other's games), budget in min.
MP_FUNCTIONAL = [
    ('mp/base-3p', 'functional', 'base', ['--players', '3', '--activity', 'busy', '--chat', '--drop', 'c@1'], 2, 0, 9),
    ('mp/cc-restore', 'functional', 'cc', ['--players', '2', '--activity', 'busy', '--save', '0.75', '--restore'], 1.5, 4, 13),
]


def mp_fn(name, kind, extra, minutes, port_offset, budget):
    def fn(ctx, r):
        port = ctx.mp_port(port_offset)
        cmd = [sys.executable, os.path.join(HERE, 'mp_pair.py')] + (['--cc'] if kind == 'cc' else []) + extra + \
              ['--minutes', '%g' % minutes, '--run', ctx.host(kind), '--exe', ctx.exe(kind), '--game', r.game,
               '--out', r.dir, '--port-base', str(port), '--seed', str(ctx.a.seed)]
        rc, _ = run(ctx, r, cmd, budget * 60, 'mp_pair.log', cwd=ROOT)
        summ = os.path.join(r.dir, 'summary.json')
        if not os.path.exists(summ):
            return r.fail('mp_pair.py wrote no summary (exit %d)' % rc, timing=rc == -1)
        with open(summ) as fh:
            res = json.load(fh)
        for g in res if isinstance(res, list) else [res]:
            sr = g['sync_records']
            r.log('%s: %d players, exit %s, sync records %s (%d shared, %d differ), %d turns checked%s' % (
                g['phase'], g['players'], g['exit'], {k: v for k, v in sr.items() if k not in ('shared', 'differ')},
                sr['shared'], sr['differ'], g['turns_checked'],
                ', left: %s' % g['left'] if g.get('left') else ''))
            if g.get('chat'):
                r.log('chat: %d lines received, %d drawn of %d' % (sum(v['received'] for v in g['chat'].values()),
                                                                 sum(bool(v['drawn']) for v in g['chat'].values()), len(g['chat'])))
            for p in g['problems'][:8]:
                r.fail('%s: %s' % (g['phase'], p))
            r.metrics['%s_shared_records' % g['phase']] = sr['shared']
        for d in sorted(os.listdir(r.dir)):
            for f in ('start.png', 'end.png'):
                if os.path.exists(os.path.join(r.dir, d, f)) and d in ('a', 'b', 'r_a'):
                    r.image(os.path.join(r.dir, d, f), '%s: %s' % (d, f[:-4]))
        if rc and r.status == 'PASS':
            r.fail('mp_pair.py: exit %d' % rc, timing=rc == -1)
    fn.__doc__ = 'mp_pair.py %s, %g minutes (%s)' % (' '.join(extra), minutes, GAMES[kind]['title'])
    return fn


for _n, _lv, _k, _e, _m, _off, _b in MP_FUNCTIONAL:
    CHECKS.append(Check(_n, _lv, mp_fn(_n, _k, _e, _m, _off, _b), _k, _b))
