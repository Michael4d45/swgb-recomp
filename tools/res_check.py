"""Scripted skirmishes at the game's resolutions, headless.

  py -3 tools/res_check.py 800|1024|1280 [--out DIR] [--game DIR] [--no-options]
  py -3 tools/res_check.py ingame [--res WxH] [--cc] [--out DIR] [--game DIR]
  py -3 tools/res_check.py popups [--size 800|1024|1280|wide] [--res WxH] [--cc] [--out DIR] [--game DIR]
  py -3 tools/res_check.py load --res WxH [--cc] [--out DIR] [--game DIR]

800, 1024, 1280 (800x600, 1024x768, 1280x1024): the run picks the Screen Size on
the main menu's Options, starts a Standard Game and takes shots:

  a_start     the map after loading
  b_selected  the command center clicked
  c_left .. f_bottom   the cursor held on each edge of the map view (scrolls)
  g_minimap   a click on the minimap
  h_menu      the game menu (the HUD's Menu button)
  i_score     after Quit Current Game and Yes: the score screen (800x600)
  j_menus     its Main Menu button: back on the main menu (800x600)

It reads the log for the SetDisplayMode calls and prints them: the mode must
be SIZE in the skirmish and 800x600 on the menus.

ingame: a skirmish at 800x600, then the game menu's Options switches the
Screen Size in the game: to 1024x768, to the third size (1280x1024, or WxH
with --res), back to 800x600. After each switch the HUD's Menu button opens
the game menu, which must be centred on the new screen (it once stopped
answering after a switch to 1024x768); then Quit Current Game, the score
screen and Main Menu, as above. Shots: a_start, NN_<size>, NN_<size>_menu,
i_score, j_menus.

popups: a skirmish at --size (wide: the third size, WxH with --res), then
every window it opens over the map, each shot before and after: the game menu,
Objectives, Chat, Diplomacy (dialogs: centred on the screen), the tech tree
(scrolled and closed), Save Game with a name typed and OK, Load (Yes, then the
Saved Game screen and Cancel), About, and Options -> Hotkeys (group switched,
Back to Options, Escape). At WxH the Save and Load screens are the largest of
the game's sizes that fits, centred, black around them (widescreen.c, "full
screens shown in a game"); the tech tree switches to the largest native size
that fits and Hotkeys switches to 800x600 so the presenter scales them to fill
the window, restoring WxH when closed.

load: a skirmish at WxH (the third size), saved, then the game menu's Load
(Yes, the save, OK); Options to 1024x768 and back to WxH, Load again; then
Restart. Each new game is made while the mode is already WxH, so the game
never asks to lay its screen out again (widescreen.c, lay_out_skipped): its
interface band must match the first game's (shots b_loaded, d_loaded,
e_restarted against a_map), its game menu centred, and the log must have no
screen that covered only part of WxH.

Each check prints PASS or FAIL lines; the exit code is 1 on any FAIL. Shots
land in DIR as PNG. The game runs with --headless --multi, so it has its own
registry options (see host.c): a Screen Size it sets stays for this --game
folder only.
"""
import argparse
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from swgb import runner, screens  # noqa: E402
from swgb.screens import fit  # noqa: E402

SAFE = (400, 300)   # inside every screen size, away from its edges (edge scrolling)


class Shots(runner.Script):
    """A --keys script whose shots are named, in the run's folder."""

    def __init__(self, out):
        super().__init__()
        self.out = out

    def snap(self, t, name):
        self.shot(t, os.path.join(self.out, name + '.bmp'))


def run_game(a, sc, watchdog, extra=()):
    log = os.path.join(a.out, 'run.log')
    keys = sc.write(os.path.join(a.out, 'keys.txt'))
    with open(log, 'w') as f:
        rc = subprocess.run(runner.host_cmd(a.run, a.exe, a.game, watchdog, keys, *extra),
                            stdout=f, stderr=subprocess.STDOUT).returncode
    text = open(log, errors='replace').read()
    runner.to_png(a.out)
    return rc, text


# ---- reading the shots ------------------------------------------------------------------------
def grey(a, name):
    p = os.path.join(a.out, name + '.png')
    if not os.path.exists(p):
        return None
    import numpy as np
    from PIL import Image
    return np.asarray(Image.open(p).convert('L'), dtype=np.int16)


def _heaviest_run(indices, weights, max_gap=16):
    """Return (start, end) of the contiguous run in sorted INDICES (bridging gaps
    <= max_gap) whose WEIGHTS sum is largest."""
    best = None
    best_w = -1
    start = int(indices[0])
    prev = start
    for x in indices[1:]:
        xi = int(x)
        if xi - prev > max_gap:
            w = int(weights[start:prev + 1].sum())
            if w > best_w:
                best_w, best = w, (start, prev)
            start = xi
        prev = xi
    w = int(weights[start:prev + 1].sum())
    if w > best_w:
        best = (start, prev)
    return best


def popup_box(before, after, frac=0.35):
    """The box of what a window put over the screen: the heaviest contiguous run of
    columns, then rows within them, where many pixels changed (distant walking herds
    or button highlights stay outside the dialog's run). None when nearly nothing changed."""
    import numpy as np
    if before is None or after is None or before.shape != after.shape:
        return None
    m = np.abs(after - before) > 40
    cols = m.sum(0)
    if cols.max() < 40:
        return None
    xs = np.nonzero(cols >= cols.max() * frac)[0]
    x0, x1 = _heaviest_run(xs, cols)
    rows = m[:, x0:x1 + 1].sum(1)
    ys = np.nonzero(rows >= rows.max() * frac)[0]
    y0, y1 = _heaviest_run(ys, rows)
    return x0, y0, x1, y1


class Report:
    def __init__(self, quiet=False):
        self.fails, self.quiet = 0, quiet

    def ok(self, cond, what):
        if not self.quiet:
            print('%s: %s' % ('PASS' if cond else 'FAIL', what))
        self.fails += not cond
        return cond


def check_centred(rep, before, after, what):
    """A dialog centred on the screen: its box's middle within 4% of the screen's."""
    if after is None:
        return rep.ok(False, '%s: no shot' % what)
    h, w = after.shape
    b = popup_box(before, after)
    if not b:
        return rep.ok(False, '%s: nothing opened' % what)
    cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    return rep.ok(abs(cx - w / 2) <= 0.04 * w and abs(cy - h / 2) <= 0.06 * h,
                  '%s centred on %dx%d: box %d,%d..%d,%d, middle %d,%d' % (what, w, h, b[0], b[1], b[2], b[3], cx, cy))


def check_full_screen(rep, img, what):
    """A screen of its own: the largest of the game's sizes within the screen, centred,
    black around it."""
    if img is None:
        return rep.ok(False, '%s: no shot' % what)
    h, w = img.shape
    fw, fh = fit(w, h)
    x0, y0 = (w - fw) // 2, (h - fh) // 2
    inner = img[y0 + 8:y0 + fh - 8, x0 + 8:x0 + fw - 8].mean()
    around = []   # the margins there are (none at the game's own sizes)
    if x0 > 4:
        around += [img[:, :x0 - 2], img[:, x0 + fw + 2:]]
    if y0 > 4:
        around += [img[:y0 - 2, :], img[y0 + fh + 2:, :]]
    around = [r.mean() for r in around if r.size]
    edge = max(around) if around else 0.0
    return rep.ok(inner > 15 and edge < 6, '%s: %dx%d at %d,%d of %dx%d (inside grey %.0f, around %.0f)'
                  % (what, fw, fh, x0, y0, w, h, inner, edge))


def check_game(rep, img, size, what):
    """A game frame of SIZE: the shot's size, a HUD at the bottom."""
    if img is None:
        return rep.ok(False, '%s: no shot' % what)
    h, w = img.shape
    return rep.ok((w, h) == size and img[h - 120:, :].mean() > 15,
                  '%s: %dx%d (want %dx%d), HUD grey %.0f' % (what, w, h, size[0], size[1], img[h - 120:, :].mean()))


def check_tech_tree(rep, img, scrolled, size, what):
    """The tech tree at SIZE (fit(w, h) under --res): full upper and lower halves (the
    bottom-left legend box and 4th Tech Level band are drawn, not dropped to black),
    and scrolling changes the tree body."""
    import numpy as np
    if img is None:
        return rep.ok(False, '%s: no shot' % what)
    h, w = img.shape
    top = float(img[:h // 2, :].mean())
    bot = float(img[h // 2:, :].mean())
    leg = img[h * 3 // 4:h - 24, 16:w // 3]
    band4 = img[h * 3 // 4:h - 32, w // 3:w - 16]
    leg_mean = float(leg.mean()) if leg.size else 0.0
    leg_nz = float((leg > 10).mean()) if leg.size else 0.0
    band4_nz = float((band4 > 10).mean()) if band4.size else 0.0
    ok_draw = rep.ok(
        (w, h) == size and top > 15 and bot > 15 and leg_mean > 25 and leg_nz > 0.70 and band4_nz > 0.25,
        '%s: %dx%d (want %dx%d), grey top %.0f bot %.0f, legend %.0f (%.0f%% lit), 4th band %.0f%% lit'
        % (what, w, h, size[0], size[1], top, bot, leg_mean, leg_nz * 100, band4_nz * 100))
    if scrolled is None or scrolled.shape != img.shape:
        return rep.ok(False, '%s scrolled: no matching shot' % what) and ok_draw
    diff = float(np.abs(scrolled[h // 8:h - 48, :] - img[h // 8:h - 48, :]).mean())
    ok_scroll = rep.ok(diff > 5.0, '%s scrolled: tree body changed by %.1f grey levels' % (what, diff))
    return ok_draw and ok_scroll


def check_hotkeys(rep, img, group, size, origin, what):
    """The Hotkeys screen at SIZE (800x600 under --res, or the native size with the 800x600
    panel at ORIGIN): its panel is drawn across all 800x600 and clicking a hotkey group
    updates the command list."""
    import numpy as np
    if img is None:
        return rep.ok(False, '%s: no shot' % what)
    h, w = img.shape
    ox, oy = origin
    panel = img[oy + 40:oy + 560, ox + 40:ox + 760]
    lower = img[oy + 300:oy + 560, ox + 40:ox + 760]
    p_mean = float(panel.mean()) if panel.size else 0.0
    l_mean = float(lower.mean()) if lower.size else 0.0
    ok_draw = rep.ok(
        (w, h) == size and p_mean > 15 and l_mean > 15,
        '%s: %dx%d (want %dx%d), panel grey %.0f, lower %.0f' % (what, w, h, size[0], size[1], p_mean, l_mean))
    if group is None or group.shape != img.shape:
        return rep.ok(False, '%s group switch: no matching shot' % what) and ok_draw
    lst = slice(oy + 80, oy + 420), slice(ox + 320, ox + 740)
    diff = float(np.abs(group[lst] - img[lst]).mean())
    ok_group = rep.ok(diff > 4.0, '%s group switch: command list changed by %.1f grey levels' % (what, diff))
    return ok_draw and ok_group


def quit_to_menus(sc, lay, t):
    """The HUD's Menu button (h_menu), Quit Current Game, Yes: the score screen (i_score); its
    Main Menu (j_menus). Returns when the menus are up."""
    yes = screens.quit_game(sc, lay, t + 1)
    sc.snap(t + 4, 'h_menu')
    sc.snap(yes + 8, 'i_score')
    sc.click(yes + 10, screens.SCORE_MENU)
    sc.snap(yes + 18, 'j_menus')
    return yes + 20


# ---- the game's own sizes (main menu Options) -------------------------------------------------
def run_size(a):
    size = int(a.what)
    lay = screens.layout(a.kind, size)
    w, h = lay.w, lay.h
    sc = Shots(a.out)
    if a.no_options:
        screens.to_skirmish(sc, lay, 20)
    else:
        screens.to_skirmish(sc, lay, 13, size)
    t = sc.on()
    sc.snap(t, 'a_start')
    t += 2
    sc.click(t + 1, lay.command_center)
    sc.snap(t + 4, 'b_selected')
    t += 6
    for name, edge in (('c_left', (0, h // 2)), ('d_right', (w - 1, h // 2)),
                       ('e_top', (w // 2, 0)), ('f_bottom', (w // 2, h - 1))):
        sc.move(t, edge)
        sc.snap(t + 9, name)
        t += 10
    sc.move(t, (w // 2, h // 2))
    mx, my, reach = lay.minimap
    sc.click(t + 2, (mx - reach // 2, my))
    sc.snap(t + 5, 'g_minimap')
    t = quit_to_menus(sc, lay, t + 7)
    sc.stop(t + 1)
    rc, text = run_game(a, sc, max(a.watchdog, sc.budget()))
    modes = runner.modes(text)
    print("SetDisplayMode calls:", ", ".join("%dx%d" % m for m in modes) or "none")
    for m in re.findall(r"\[shot\] .*", text):
        print(m)
    print("menus restored to 800x600 after Quit:", "yes" if modes and modes[-1] == (800, 600) and len(modes) > 2 else "no")
    ok = (w, h) in modes
    print("PASS" if ok else "FAIL", "%dx%d reached" % (w, h))
    return 0 if ok else 1


# ---- switching in the game -----------------------------------------------------------------------
def run_ingame(a):
    wide = a.res
    third = wide or (1280, 1024)
    order = [(1024, (1024, 768)), (1280, third), (800, (800, 600))]
    sc = Shots(a.out)
    lay = screens.layout(a.kind, 800)
    screens.to_skirmish(sc, lay, 13, 800)
    t = sc.on()
    sc.snap(t, 'a_start')
    shots = []
    for k, (radio, size) in enumerate(order, 1):
        sc.click(t + 2, lay.hud['menu'])
        sc.click(t + 5, lay.game_menu['options'])
        sc.click(t + 8, lay.options_radio[radio])
        sc.click(t + 9.5, lay.options_ok)
        sc.move(t + 10, SAFE)   # off the old OK: on a smaller screen it would be past an edge
        sc.move(t + 12, SAFE)
        name = '%02d_%dx%d' % (k, size[0], size[1])
        t += 16
        sc.snap(t, name)
        lay = screens.layout(a.kind, size)
        sc.move(t + 1, lay.hud['menu'])
        sc.snap(t + 2.5, name + '_before')
        sc.click(t + 3, lay.hud['menu'])
        sc.snap(t + 6, name + '_menu')
        sc.at(t + 7, 'esc')
        shots.append((name, size))
        t += 9
    t = quit_to_menus(sc, lay, t)
    sc.stop(t + 1)
    extra = ['--res', '%dx%d' % wide] if wide else []
    rc, text = run_game(a, sc, sc.budget(), extra)
    rep = Report()
    modes = runner.modes(text)
    print('SetDisplayMode calls:', ', '.join('%dx%d' % m for m in modes) or 'none')
    want = [(800, 600)] + [s for _, s in order]   # already 800x600: Quit sets no mode
    seen = [m for k, m in enumerate(modes) if k == 0 or m != modes[k - 1]]
    rep.ok(seen == want, 'the modes are %s' % ' '.join('%dx%d' % m for m in want))
    for name, size in shots:
        check_game(rep, grey(a, name), size, name)
        check_centred(rep, grey(a, name + '_before'), grey(a, name + '_menu'), name + ': the game menu (the HUD\'s Menu button)')
    sm = grey(a, 'i_score')
    rep.ok(sm is not None and sm.shape == (600, 800), 'the score screen at 800x600')
    rep.ok(grey(a, 'j_menus') is not None, 'Main Menu: the menus')
    rep.ok(rc == 4 and not runner.events(text), 'no fault, no unresolved call: exit %d (4: the watchdog)' % rc)
    return 1 if rep.fails else 0


# ---- windows over the map ------------------------------------------------------------------------
def run_popups(a):
    if a.size == 'wide':
        if not a.res:
            sys.exit('--size wide needs --res WxH')
        lay = screens.layout(a.kind, a.res)
        radio = 1280
    else:
        lay = screens.layout(a.kind, int(a.size))
        radio = int(a.size)
    w, h = lay.w, lay.h
    fw, fh = fit(w, h)
    sc = Shots(a.out)
    screens.to_skirmish(sc, lay, 13, radio)
    t = sc.on()
    sc.snap(t, 'a_map')
    dialogs = [name for name in screens.HUD_BUTTONS if name != 'techtree']
    for name in dialogs:
        sc.move(t + 1, lay.hud[name])
        sc.snap(t + 2.5, 'b_%s_before' % name)
        sc.click(t + 3, lay.hud[name])
        sc.snap(t + 6, 'b_%s' % name)
        sc.at(t + 7, 'esc')
        t += 9
    # Tech Tree: native fit(w, h) under --res; park cursor inside so it stays on the
    # left legend, then edge-scroll right and close back to (w, h).
    sc.click(t + 2, lay.hud['techtree'])
    sc.move(t + 2.3, (fw // 2, fh // 2))
    sc.snap(t + 5.5, 'b_techtree')
    sc.move(t + 6, (fw - 2, fh // 2))
    sc.move(t + 8, (fw // 2, fh // 2))
    sc.snap(t + 9, 'b_techtree_scrolled')
    sc.at(t + 10, 'esc')
    sc.move(t + 11, SAFE)
    sc.snap(t + 14, 'b_techtree_back')
    t += 16
    # Save Game: a name, OK, back in the game
    sc.click(t + 1, lay.hud['menu'])
    sc.click(t + 3, lay.game_menu['save'])
    sc.snap(t + 7, 'c_save')
    sc.click(t + 8, lay.save_name)
    for k, c in enumerate('rescheck'):
        sc.at(t + 9 + k * 0.3, c)
    sc.snap(t + 12, 'c_save_typed')
    sc.click(t + 13, lay.save_ok)
    sc.move(t + 14, SAFE)
    sc.snap(t + 20, 'c_saved')
    t += 22
    # Load: Yes, the Saved Game screen, Cancel
    sc.click(t + 1, lay.hud['menu'])
    sc.click(t + 3, lay.game_menu['load'])
    sc.click(t + 5, lay.yes)
    sc.snap(t + 10, 'd_load')
    sc.click(t + 11, lay.load_cancel)
    sc.move(t + 12, SAFE)
    sc.snap(t + 17, 'd_back')
    t += 19
    # About
    sc.click(t + 1, lay.hud['menu'])
    sc.snap(t + 3.5, 'e_about_before')
    sc.click(t + 4, lay.game_menu['about'])
    sc.snap(t + 7, 'e_about')
    sc.at(t + 8, 'esc')
    t += 10
    # Hotkeys (Game Menu -> Options -> Hotkeys): 800x600 under --res, else centred 800x600.
    hox, hoy = (0, 0) if a.size == 'wide' else ((w - 800) // 2, (h - 600) // 2)
    sc.snap(t + 0.5, 'f_before')
    sc.click(t + 1.5, lay.hud['menu'])
    sc.click(t + 3.5, lay.game_menu['options'])
    sc.click(t + 6.5, lay.options_hotkeys)
    sc.move(t + 7, (hox + 400, hoy + 300))
    sc.snap(t + 10, 'f_hotkeys')
    sc.click(t + 11.5, (hox + 180, hoy + 122))   # 2nd Hotkey Group ("Game Commands")
    sc.snap(t + 14, 'f_hotkeys_group')
    sc.click(t + 15.5, (hox + 223, hoy + 559))   # Back to Options
    sc.move(t + 16.5, SAFE)
    sc.snap(t + 19.5, 'f_options_back')
    sc.at(t + 20.5, 'esc')
    sc.snap(t + 23.5, 'f_back')
    t += 25
    sc.stop(t + 1)
    extra = ['--res', '%dx%d' % a.res] if a.res else []
    saves = os.path.join(a.game, 'SaveGame')
    for f in os.listdir(saves) if os.path.isdir(saves) else []:
        if f.lower().startswith('rescheck'):
            os.remove(os.path.join(saves, f))
    rc, text = run_game(a, sc, sc.budget(), extra)
    rep = Report()
    modes = runner.modes(text)
    print('SetDisplayMode calls:', ', '.join('%dx%d' % m for m in modes) or 'none')
    rep.ok((w, h) in modes, 'the skirmish at %dx%d' % (w, h))
    check_game(rep, grey(a, 'a_map'), (w, h), 'the map')
    for name in dialogs:
        check_centred(rep, grey(a, 'b_%s_before' % name), grey(a, 'b_%s' % name), name)
    check_tech_tree(rep, grey(a, 'b_techtree'), grey(a, 'b_techtree_scrolled'), (fw, fh), 'tech tree')
    check_game(rep, grey(a, 'b_techtree_back'), (w, h), 'tech tree closed: back in the game')
    check_full_screen(rep, grey(a, 'c_save'), 'Save Game')
    check_game(rep, grey(a, 'c_saved'), (w, h), 'saved: back in the game')
    rep.ok(os.path.isdir(saves) and any(f.lower().startswith('rescheck') for f in os.listdir(saves)),
           'the save rescheck is in SaveGame')
    check_full_screen(rep, grey(a, 'd_load'), 'Load: the Saved Game screen')
    check_game(rep, grey(a, 'd_back'), (w, h), 'Cancel: back in the game')
    check_centred(rep, grey(a, 'e_about_before'), grey(a, 'e_about'), 'about')
    hk_size = (800, 600) if a.size == 'wide' else (w, h)
    check_hotkeys(rep, grey(a, 'f_hotkeys'), grey(a, 'f_hotkeys_group'), hk_size, (hox, hoy), 'Hotkeys')
    check_centred(rep, grey(a, 'f_before'), grey(a, 'f_options_back'), 'Hotkeys: Back to Options')
    check_game(rep, grey(a, 'f_back'), (w, h), 'Hotkeys: back in the game')
    rep.ok(rc == 4 and not runner.events(text), 'no fault, no unresolved call: exit %d (4: the watchdog)' % rc)
    return 1 if rep.fails else 0


def run_load(a):
    lay = screens.layout(a.kind, a.res)
    w, h = lay.w, lay.h
    name = 'resload'
    saves = os.path.join(a.game, 'SaveGame')
    for f in os.listdir(saves) if os.path.isdir(saves) else []:
        if f.lower().startswith(name):
            os.remove(os.path.join(saves, f))
    row = screens.saved_row(lay, a.game, name)
    lx, l0, ls, load_ok = lay.load_list
    sc = Shots(a.out)
    screens.to_skirmish(sc, lay, 13, 1280)
    t = sc.on()
    sc.snap(t, 'a_map')
    # Save Game: a name, OK
    sc.click(t + 1, lay.hud['menu'])
    sc.click(t + 3, lay.game_menu['save'])
    sc.click(t + 8, lay.save_name)
    for k, c in enumerate(name):
        sc.at(t + 9 + k * 0.3, c)
    sc.click(t + 13, lay.save_ok)
    sc.move(t + 14, SAFE)
    t += 20

    def new_game(t, tag, button):
        """The game menu's BUTTON ('load' or 'restart') and Yes (quit this game); for Load, the
        save and OK. Shots of the new game and of its game menu."""
        sc.click(t + 1, lay.hud['menu'])
        sc.click(t + 3, lay.game_menu[button])
        sc.click(t + 5, lay.yes)
        if button == 'load':
            sc.snap(t + 12, tag + '_list')
            sc.click(t + 13, (int(round(lx)), int(round(l0 + ls * row))))
            sc.click(t + 15, load_ok)
        t = sc.on()
        sc.move(t, SAFE)
        sc.snap(t + 2, tag)
        sc.move(t + 3, lay.hud['menu'])
        sc.snap(t + 4.8, tag + '_before')   # just before: the game runs, its units move
        sc.click(t + 5, lay.hud['menu'])
        sc.snap(t + 8, tag + '_menu')
        sc.at(t + 9, 'esc')
        return t + 11

    t = new_game(t, 'b_loaded', 'load')
    # Options: Screen Size 1024x768, then the third size again
    for size, cw_ch in ((1024, (w, h)), (1280, (1024, 768))):
        c_lay = screens.layout(a.kind, cw_ch)
        sc.click(t + 2, c_lay.hud['menu'])
        sc.click(t + 5, c_lay.game_menu['options'])
        sc.click(t + 8, c_lay.options_radio[size])
        sc.click(t + 9.5, c_lay.options_ok)
        sc.move(t + 10, SAFE)
        t += 16
    sc.snap(t, 'c_switched')
    t = new_game(t + 2, 'd_loaded', 'load')
    t = new_game(t, 'e_restarted', 'restart')
    sc.stop(t + 1)
    rc, text = run_game(a, sc, sc.budget(), ['--res', '%dx%d' % a.res])
    rep = Report()
    modes = runner.modes(text)
    print('SetDisplayMode calls:', ', '.join('%dx%d' % m for m in modes) or 'none')
    rep.ok(os.path.isdir(saves) and any(f.lower().startswith(name) for f in os.listdir(saves)),
           'the save %s is in SaveGame (row %d)' % (name, row))
    ref = grey(a, 'a_map')
    check_game(rep, ref, (w, h), 'the map')
    check_game(rep, grey(a, 'c_switched'), (w, h), 'Screen Size 1024x768 and back')
    for tag, what in (('b_loaded', 'loaded'), ('d_loaded', 'loaded after the Screen Size switches'),
                      ('e_restarted', 'Restart')):
        img = grey(a, tag)
        check_game(rep, img, (w, h), what)
        check_layout(rep, ref, img, what)
        check_centred(rep, grey(a, tag + '_before'), grey(a, tag + '_menu'), what + ': the game menu')
    # widescreen.c clears what a screen not laid out for WxH leaves, and says so
    uncovered = re.findall(r'\[res\] game screen \w+ covers .*', text)
    rep.ok(not uncovered, 'every game screen laid out for %dx%d%s' % (w, h, ''.join('; ' + u for u in uncovered)))
    rep.ok(rc == 4 and not runner.events(text), 'no fault, no unresolved call: exit %d (4: the watchdog)' % rc)
    return 1 if rep.fails else 0


def check_layout(rep, ref, img, what):
    """A new game laid out as the first: the interface band (the rows under the map, the same
    civilization's art) pixel for pixel as in the first game's shot, but for its counters and
    minimap."""
    if ref is None or img is None or ref.shape != img.shape:
        return rep.ok(False, '%s: no shot to compare' % what)
    h, w = img.shape
    bh = screens.HUD[screens.hud_base(w, h)]['rows']
    rows = slice(h - bh * 3 // 4, h)
    same = float((abs(img[rows] - ref[rows]) <= 24).mean())
    return rep.ok(same >= 0.8, '%s: the interface band %.1f%% as in the first game' % (what, same * 100))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=['800', '1024', '1280', 'ingame', 'popups', 'load'])
    ap.add_argument("--out", default="res_shots")
    ap.add_argument("--game", help="the game folder (default: GAMES/res-check-base or -cc, made on first use)")
    ap.add_argument("--exe", help="the game's exe (default: work/ of the main checkout)")
    ap.add_argument("--run", help="the host (default: the build of tools/swgb/runner.paths())")
    ap.add_argument("--no-options", action="store_true",
                    help="keep the Screen Size already stored (checks that it persists)")
    ap.add_argument("--res", help="WxH: the third Screen Size (the host's --res)")
    ap.add_argument("--size", default=None, help="popups: 800, 1024, 1280 or wide (default: wide with --res, else 1024)")
    ap.add_argument("--cc", action="store_true", help="Clone Campaigns: its host, exe and Standard Game button")
    ap.add_argument("--watchdog", type=int, default=240)
    a = ap.parse_args()
    a.kind = 'cc' if a.cc else 'base'
    P = runner.paths()
    a.run = a.run or P.host(a.kind)
    a.exe = a.exe or P.exe(a.kind)
    a.game = a.game or P.game('res-check', a.kind)
    if a.res:
        a.res = tuple(int(v) for v in a.res.lower().split('x'))
        a.res = (a.res[0] & ~3, a.res[1])   # the host aligns the width to 4
    if a.size is None:
        a.size = 'wide' if a.res else '1024'
    os.makedirs(a.out, exist_ok=True)
    a.out = os.path.abspath(a.out)
    if a.what == 'ingame':
        return run_ingame(a)
    if a.what == 'popups':
        return run_popups(a)
    if a.what == 'load':
        if not a.res:
            sys.exit('load needs --res WxH')
        return run_load(a)
    return run_size(a)


if __name__ == "__main__":
    sys.exit(main())
