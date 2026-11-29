"""L3 soak checks (multiplayer soak + soak.py) and L4 real-screen check."""
import json
import os
import re
import sys

from swgb import screens

from .common import CHECKS, GAMES, HERE, ROOT, Check, check, run
from .functional import mp_fn

MP_SOAK = [
    ('soak/mp-base-4p', 'soak', 'base', ['--players', '4', '--activity', 'busy', '--chat'], 20, 8, 30),
    ('soak/mp-base-quit', 'soak', 'base', ['--players', '3', '--activity', 'busy', '--quit', 'b@5'], 12, 12, 22),
    ('soak/mp-base-host-drop', 'soak', 'base', ['--players', '3', '--activity', 'busy', '--drop', 'a@4'], 8, 16, 18),
    ('soak/mp-base-restore', 'soak', 'base', ['--players', '3', '--activity', 'busy', '--save', '8', '--restore'], 15, 20, 45),
    ('soak/mp-cc-4p', 'soak', 'cc', ['--players', '4', '--activity', 'busy', '--chat', '--drop', 'd@10'], 20, 24, 30),
    ('soak/mp-cc-restore', 'soak', 'cc', ['--players', '3', '--activity', 'busy', '--save', '8', '--restore'], 15, 28, 45),
    ('soak/mp-base-ai-chat', 'soak', 'base', ['--players', '2', '--ai', '2', '--setup-chat', '--activity', 'busy'], 10, 32, 20),
    ('soak/mp-base-victory', 'soak', 'base', ['--players', '2', '--victory', '--activity', 'busy'], 6, 36, 15),
    ('soak/mp-base-setup-drop', 'soak', 'base', ['--players', '3', '--setup-drop', 'a', '--activity', 'busy'], 4, 40, 18),
    ('soak/mp-base-setup-join-drop', 'soak', 'base', ['--players', '3', '--setup-drop', 'b', '--activity', 'busy'], 8, 44, 18),
]

for _n, _lv, _k, _e, _m, _off, _b in MP_SOAK:
    CHECKS.append(Check(_n, _lv, mp_fn(_n, _k, _e, _m, _off, _b), _k, _b))


# ==== L3: soak ===================================================================================
# name, game, soak.py arguments, minutes of game per run (before --soak-scale); for `missions`,
# per mission played. The missions before --first are passed through (started and won at once).
SOAKS = [
    ('skirmish', 'base', ['--mode', 'skirmish'], 30),
    ('monkey', 'base', ['--mode', 'monkey'], 30),
    ('campaign', 'base', ['--mode', 'campaign'], 25),
    ('defeat', 'base', ['--mode', 'defeat'], 20),
    ('allied', 'base', ['--mode', 'allied', '--allies', '6'], 15),
    ('victory-load', 'base', ['--mode', 'victory', '--after', '10'], 15),
    ('chain', 'base', ['--mode', 'chain', '--first', '1', '--last', '3'], 15),
    ('fight', 'base', ['--mode', 'fight', '--allies', '4'], 25),
    ('missions-oom9', 'base', ['--mode', 'missions', '--campaign', 'OOM-9', '--first', '6'], 8),
    ('missions-boss-nass', 'base', ['--mode', 'missions', '--campaign', 'Boss Nass', '--first', '2'], 6),
    ('missions-chewbacca', 'base', ['--mode', 'missions', '--campaign', 'Chewbacca', '--first', '2'], 6),
    ('missions-darth-vader', 'base', ['--mode', 'missions', '--campaign', 'Darth Vader', '--first', '2'], 6),
    ('missions-princess-leia', 'base', ['--mode', 'missions', '--campaign', 'Princess Leia', '--first', '2'], 6),
    ('missions-training', 'base', ['--mode', 'missions', '--campaign', 'Attichitcuk', '--first', '2', '--unlocked'], 6),
    ('ingame-load', 'base', ['--mode', 'ingame-load'], 20),
    ('monkey-1024', 'base', ['--mode', 'monkey', '--screen', '1024'], 25),
    ('monkey-1280', 'base', ['--mode', 'monkey', '--screen', '1280'], 25),
    ('skirmish', 'cc', ['--mode', 'skirmish', '--civs', 'Confederacy,Republic', '--my-civ', 'Republic'], 30),
    ('monkey', 'cc', ['--mode', 'monkey'], 30),
    ('campaign-confederacy', 'cc', ['--mode', 'campaign', '--campaign', 'Confederacy'], 25),
    # Galactic Republic opens once Confederacy is won: missions passes through Confederacy first.
    ('campaign-republic', 'cc', ['--mode', 'missions', '--campaign', 'Galactic Republic', '--first', '1', '--last', '1'], 25),
    ('skirmish-b', 'cc', ['--mode', 'skirmish', '--civs', 'Gungans,Wookiees,Trade Federation', '--my-civ', 'Confederacy'], 30),
    ('missions-confederacy', 'cc', ['--mode', 'missions', '--campaign', 'Confederacy', '--first', '2'], 6),
    ('missions-republic', 'cc', ['--mode', 'missions', '--campaign', 'Galactic Republic', '--first', '2'], 6),
    ('ingame-load', 'cc', ['--mode', 'ingame-load'], 20),
    ('monkey-1024', 'cc', ['--mode', 'monkey', '--screen', '1024'], 25),
    ('monkey-1280', 'cc', ['--mode', 'monkey', '--screen', '1280'], 25),
]
# soak.py's other endgame modes (defeat .. fight, chain) script the base game's screens and
# campaign: it refuses them with --cc.


def soak_missions(extra):
    """missions, chain: (played, passed through), from the campaign's table in screens.py."""
    if '--mode' not in extra or extra[extra.index('--mode') + 1] not in ('missions', 'chain'):
        return None
    camp = extra[extra.index('--campaign') + 1] if '--campaign' in extra else 'OOM-9'
    boxes = {**screens.BASE_MISSIONS, **screens.CC_MISSIONS}[camp]
    first = int(extra[extra.index('--first') + 1]) if '--first' in extra else 1
    last = int(extra[extra.index('--last') + 1]) if '--last' in extra else len(boxes)
    if '--unlocked' in extra:
        return last - first + 1, 0
    # Galactic Republic opens once Confederacy is won: soak.py passes through all of it first.
    before = len(screens.CC_MISSIONS['Confederacy']) if camp == 'Galactic Republic' else 0
    return last - first + 1, first - 1 + before


def soak_budget(name, extra, m):
    """Minutes a soak.py run may take: its game time and the menus, briefings and loads."""
    ms = soak_missions(extra)
    if ms:
        return ms[0] * (m + 6.5) + ms[1] * 4 + 3     # a game per mission: its menus too
    if name == 'victory-load':
        return m + 10 + 10
    return m + 10


def soak_fn(name, kind, extra, minutes):
    def fn(ctx, r):
        # whatever --soak-scale says: a defeat comes about 11 minutes in; a fight's first wave
        # sets off at about 4 and wins 1-8 minutes later (a 12-minute trial ran out at 0 enemy pixels)
        m = max({'defeat': 15, 'fight': 20}.get(name, 3), minutes * ctx.a.soak_scale)
        cmd = [sys.executable, os.path.join(HERE, 'soak.py')] + (['--cc'] if kind == 'cc' else []) + extra + \
              ['--minutes', '%g' % m, '--run', ctx.host(kind), '--exe', ctx.exe(kind), '--game', r.game,
               '--out', r.dir, '--seed', str(ctx.a.seed)]
        budget = soak_budget(name, extra, m)
        rc, out = run(ctx, r, cmd, budget * 60 + 600, 'soak.log', cwd=ROOT)
        if re.search(r'refused with --cc|--cc: --mode', out):
            return r.skip(out.strip().splitlines()[-1])
        summ = os.path.join(r.dir, 'summary.json')
        runs = json.load(open(summ)) if os.path.exists(summ) else []
        for m_ in runs:
            r.log('%s: %s, %ds, %d event(s), endings %s' % (m_['name'], m_['outcome'], m_['seconds'], len(m_['events']),
                                                         m_.get('endings')))
            for e in m_['events'][:6]:
                r.fail(e['line'])
            r.metrics.setdefault('game_seconds', 0)
            r.metrics['game_seconds'] += m_['seconds']
            for f in sorted(os.listdir(os.path.join(r.dir, m_['name']))) if os.path.isdir(os.path.join(r.dir, m_['name'])) else []:
                if f.endswith('.png') and (f.startswith(('shot_start', 'shot_end', 'score', 'game_over')) or f == 'fight-score.png'):
                    r.image(os.path.join(r.dir, m_['name'], f), '%s: %s' % (m_['name'], f[:-4]))
        if not runs:
            r.fail('soak.py wrote no summary (exit %d)' % rc)
        elif rc:
            r.fail('soak.py: exit %d (a run with a problem)' % rc)
        if name == 'victory-load' and runs and not any(k == 'victory' for _, k in runs[0].get('endings', [])):
            r.fail('no victory music: the cheat did not end the game')
        if name == 'fight' and runs and not any(k == 'victory' for _, k in runs[0].get('endings', [])):
            r.fail('no victory by combat in %g minutes' % m)
        ms = soak_missions(extra)
        if ms and runs:
            # One game per mission (soak.py). A won mission opens its end briefing; a lost one
            # (the game's own defeat while the monkey played) is a game outcome, not a fault,
            # and the missions after it stay shut in a fresh profile.
            won = sorted({w for m_ in runs for w in m_.get('missions_won', [])})
            r.metrics['missions_won'] = len(won)
            r.log('missions won: %s' % ', '.join(won))
            lost = False
            for m_ in runs:
                if m_.get('result') == 'lost':
                    lost = True
                    r.log('%s: lost (the game declared a defeat)' % m_['name'])
                elif m_.get('result') != 'won':
                    if lost:
                        r.log('%s: not open after the defeat' % m_['name'])
                    else:
                        r.fail('%s: neither won nor lost' % m_['name'])
        if name == 'ingame-load' and runs and not runs[0].get('save_reads'):
            r.fail('the in-game Load did not read the save back')
        if name == 'defeat' and runs and not any(k == 'defeat' for _, k in runs[0].get('endings', [])):
            r.fail('no defeat')
    fn.__doc__ = 'soak.py %s for %d minutes (%s)' % (' '.join(extra), minutes, GAMES[kind]['title'])
    return fn


for _n, _k, _e, _m in SOAKS:
    CHECKS.append(Check('soak/%s-%s' % (_k, _n), 'soak', soak_fn(_n, _k, _e, _m), _k,
                        soak_budget(_n, _e, _m) + (2 if _n == 'victory-load' else 0)))


# ==== L4: the real screen ========================================================================
@check('real/present', 'real', game='base', minutes=6, needs=('win',))
def real_present(ctx, r):
    """present_check_real.ps1: the real window, mouse and screen (takes them over for ~5 minutes)"""
    if not ctx.a.real_screen:
        return r.skip('needs the user at the screen: run with --real-screen when they say so')
    cmd = ['powershell', '-ExecutionPolicy', 'Bypass', '-File', os.path.join(HERE, 'present_check_real.ps1'), '-Yes',
           '-Exe', ctx.host('base'), '-Game', r.game, '-Lift', ctx.exe('base'), '-Out', r.dir]
    rc, out = run(ctx, r, cmd, 20 * 60, 'present_check_real.log', cwd=ROOT)
    for l in out.splitlines():
        if re.match(r'\s*(PASS|FAIL)', l):
            r.log(l.strip())
    if rc:
        r.fail('present_check_real.ps1: exit %d' % rc)
