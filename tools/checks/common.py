"""Shared check registry, context, game-folder pools, process runner, and image/log helpers."""
import concurrent.futures
import datetime
import fnmatch
import hashlib
import os
import queue
import re
import shutil
import statistics
import subprocess
import sys
import threading
import time
import traceback

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from swgb import runner, screens  # noqa: E402
from swgb.runner import EVENTS, EXIT, WIN, Script, ensure_game, kill_tree, png_of  # noqa: E402
from swgb.screens import MAIN_SINGLE, SETUP_START  # noqa: E402

PATHS = runner.paths()          # every default path (SWGB_STAR, tools/local.json, else this checkout)
LEVELS = ['unit', 'smoke', 'functional', 'soak', 'real']
ALIASES = {'l0': 'unit', 'l1': 'smoke', 'l2': 'functional', 'l3': 'soak', 'l4': 'real',
           'nightly': 'soak', 'merge': 'functional', 'gate': 'functional'}

DEFAULT_TEST_PORT_BASE = 2340
MP_PORT_SPAN = 4
MP_MAX_OFFSET = 44              # twelve MP checks * 4 ports = 2340..2387 by default


def resolve_port_base(cli_port=None, env=os.environ, default=DEFAULT_TEST_PORT_BASE, max_offset=MP_MAX_OFFSET):
    """Resolve base port: explicit CLI --port-base > SWGB_PORT_BASE > default."""
    max_base = 65535 - max_offset - (MP_PORT_SPAN - 1)
    if cli_port is not None:
        port = int(cli_port)
        src = '--port-base'
    else:
        raw = env.get('SWGB_PORT_BASE')
        if raw is None or not str(raw).strip():
            return default
        try:
            port = int(str(raw).strip())
        except ValueError as exc:
            raise ValueError('SWGB_PORT_BASE must be an integer 1..%d, not %r' % (max_base, raw)) from exc
        src = 'SWGB_PORT_BASE'
    if not 1 <= port <= max_base:
        raise ValueError('%s must be in 1..%d (got %d)' % (src, max_base, port))
    return port


# ---- the two games ---------------------------------------------------------------------------
# Their screens are tools/swgb/screens.py's (LAYOUT: at 800x600).
GAMES = {
    'base': {'title': 'Galactic Battlegrounds', 'host': runner.host_name('base'), 'exe': runner.GUEST_EXES['base'],
             'entry': 0x00632881, 'genie': 'genie', 'gen': 'gen', 'stats': 'lift_stats.json'},
    'cc': {'title': 'Clone Campaigns', 'host': runner.host_name('cc'), 'exe': runner.GUEST_EXES['cc'],
           'entry': 0x00636601, 'genie': 'genie_x1', 'gen': 'gen_cc', 'stats': 'lift_stats_cc.json'},
}
LAYOUT = {k: screens.layout(k) for k in GAMES}


# ---- results ---------------------------------------------------------------------------------
class Result:
    def __init__(self, check, root, attempt=0):
        self.check = check
        self.name = check.name
        # each try in a folder of its own: <check> first, then <check>-retry1, -retry2 (--retry),
        # so a retry never overwrites the first try's logs and shots, nor passes on its leftovers
        self.attempt = attempt
        self.dir = os.path.join(root, re.sub(r'[^A-Za-z0-9_.-]+', '_', check.name) + ('-retry%d' % attempt if attempt else ''))
        self.status = 'PASS'
        self.lines = []
        self.metrics = {}
        self.images = []                     # (path relative to the results folder, caption)
        self.own_lines, self.own_images = self.lines, self.images   # this try's alone (merge_tries)
        self.own_status = None               # this try's status, once merge_tries has replaced status
        self.hard = False                    # a failure that is not timing alone (fail)
        self.tries = []                      # the earlier tries of this check, first first
        self.seconds = 0
        self.game = None                     # the game folder, while it holds one
        self.root = root

    def log(self, msg):
        self.lines.append(msg)

    def fail(self, msg, timing=False):
        """timing: the check ran out of time and nothing crashed (a process killed past its time
        limit, the watchdog). Only a try whose failures are all timing may be retried into FLAKY
        (merge_tries): a busy machine is noise, a wrong picture or a fault is not."""
        self.status = 'FAIL' if self.status != 'ERROR' else self.status
        self.hard = self.hard or not timing
        self.lines.append('FAIL: ' + msg)

    def new(self, msg):
        """No baseline to compare with (baseline()): not a pass. A gate level fails on it (report)."""
        if self.status == 'PASS':
            self.status = 'NEW'
        self.lines.append('NEW: ' + msg)

    def skip(self, msg):
        self.status = 'SKIP'
        self.lines.append('SKIP: ' + msg)

    def image(self, path, caption):
        if path and os.path.exists(path):
            self.images.append((os.path.relpath(path, self.root).replace('\\', '/'), caption))

    def as_dict(self):
        return {'name': self.name, 'level': self.check.level, 'game': self.check.game, 'status': self.status,
                'seconds': round(self.seconds, 1), 'lines': self.lines, 'metrics': self.metrics,
                'images': [{'path': p, 'caption': c} for p, c in self.images], 'dir': os.path.relpath(self.dir, self.root),
                'tries': [{'try': t.attempt + 1, 'status': t.own_status or t.status, 'hard': t.hard,
                           'dir': os.path.relpath(t.dir, self.root)} for t in self.tries + [self]]}


def try_status(t):
    s = t.own_status or t.status
    return s + ' (timing)' if s == 'FAIL' and not t.hard else s


def merge_tries(old, new):
    """new is a retry of old: its report lines and shots become every try's, each try headed
    by its status and its folder (old's folder is untouched, so both sets of logs stay).
    A retry that passes makes the check FLAKY only when every earlier try failed on time alone
    (Result.fail's timing). After a wrong picture, a fault or an unresolved call the check
    stays FAIL however the retry went: the retry only shows whether it happens every time."""
    old.own_status = old.own_status or old.status
    new.own_status = new.status
    new.tries = old.tries + [old]
    lines, images = [], []
    for t in new.tries + [new]:
        lines.append('try %d: %s, in %s/' % (t.attempt + 1, try_status(t), os.path.basename(t.dir)))
        lines += ['  ' + l for l in t.own_lines]
        images += [(p, 'try %d: %s' % (t.attempt + 1, c)) for p, c in t.own_images]
    hard = [str(t.attempt + 1) for t in new.tries if t.hard]
    if new.status == 'PASS' and hard:
        new.status = 'FAIL'
        lines.insert(0, 'FAIL: try %d passed, but try %s failed for more than time (not FLAKY: docs/testing.md)'
                     % (new.attempt + 1, ', '.join(hard)))
    elif new.status == 'PASS':
        new.status = 'FLAKY'
    new.lines, new.images = lines, images
    return new


def retry_failed(ctx, results, times, run_fn):
    """--retry: a game check (not a soak) that failed is run again, up to `times` times or until
    a try passes, by run_fn(check, attempt) -> Result. FLAKY or FAIL then as merge_tries says; FLAKY
    does not fail the run, and the report lists it first. Each retry replaces its check's result
    in `results`, keeping the earlier tries' lines and shots."""
    for k in range(1, times + 1):
        again = [r for r in results if (r.own_status or r.status) == 'FAIL' and r.check.game and r.check.level != 'soak']
        if not again or ctx.cancelled:
            break
        print('retry %d: %d failed check(s): %s' % (k, len(again), ', '.join(r.name for r in again)))
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, ctx.a.jobs)) as ex:
            retried = list(ex.map(lambda r: run_fn(r.check, k), again))
        for old, new in zip(again, retried):
            results[results.index(old)] = merge_tries(old, new)
    return results


class Check:
    def __init__(self, name, level, fn, game=None, minutes=1.0, needs=(), doc=''):
        self.name, self.level, self.fn, self.game, self.minutes, self.needs = name, level, fn, game, minutes, needs
        self.doc = doc or (fn.__doc__ or '').strip().split('\n')[0]


CHECKS = []


def check(name, level, game=None, minutes=1.0, needs=()):
    def deco(fn):
        CHECKS.append(Check(name, level, fn, game, minutes, needs))
        return fn
    return deco


# ---- the run's context: paths, game folders, the processes started -----------------------------
class Ctx:
    def __init__(self, a):
        self.a = a
        self.results = a.results
        self.baselines = a.baselines
        self.procs = set()
        self.lock = threading.Lock()
        self.unit_lock = threading.Lock()
        self._unit_state = None
        self.selected_c_units = None
        self.pools = {}
        self.cancelled = False

    def host(self, kind):
        return os.path.join(self.a.build_cc if kind == 'cc' and self.a.build_cc else self.a.build, GAMES[kind]['host'])

    def exe(self, kind):
        return self.a.exe if kind == 'base' else self.a.exe_cc

    def has(self, kind):
        return os.path.exists(self.host(kind)) and os.path.exists(self.exe(kind)) and os.path.isdir(self.a.game_template)

    def mp_port(self, offset):
        base = getattr(self.a, 'port_base', None)
        if base is None:
            base = DEFAULT_TEST_PORT_BASE
        return base + offset

    # Game folders: GAMES\testing-<kind>-<k>, made once, kept between runs (their profiles and
    # saves are real copies; everything else is a hard link to the shared install).
    def pool(self, kind):
        with self.lock:
            if kind not in self.pools:
                q = queue.Queue()
                for k in range(self.a.jobs):
                    q.put(os.path.join(self.a.games, '%s-%s-%d' % (self.a.prefix, kind, k)))
                self.pools[kind] = q
            return self.pools[kind]

    def acquire(self, kind):
        folder = self.pool(kind).get()
        ensure_game(self.a.game_template, folder, self.a.cc_profiles if kind == 'cc' else None)
        return folder

    def release(self, kind, folder):
        self.pool(kind).put(folder)

    def popen(self, cmd, **kw):
        p = runner.popen(cmd, **kw)
        with self.lock:
            self.procs.add(p)
        return p

    def done(self, p):
        with self.lock:
            self.procs.discard(p)

    def stop_all(self):
        """Ctrl-C: end every process tree this tool started, by PID. Nothing else."""
        self.cancelled = True
        with self.lock:
            procs = list(self.procs)
        for p in procs:
            kill_tree(p)


def run(ctx, r, cmd, timeout, log_name, cwd=None, env=None):
    """A process of this tool's (the host or another tool), its output in r.dir/log_name.
    Returns (exit code, the output). Past the timeout its tree is ended (-1)."""
    os.makedirs(r.dir, exist_ok=True)
    log = os.path.join(r.dir, log_name)
    t0 = time.time()
    with open(log, 'w', encoding='utf-8', errors='replace') as f:
        f.write('# ' + (subprocess.list2cmdline(cmd) if WIN else ' '.join(map(str, cmd))) + '\n')
        f.flush()
        p = ctx.popen(cmd, stdout=f, stderr=subprocess.STDOUT, cwd=cwd or r.dir, env=env)
        try:
            rc = p.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            kill_tree(p)
            p.wait()
            rc = -1
        finally:
            ctx.done(p)
    r.metrics.setdefault('process_seconds', 0)
    r.metrics['process_seconds'] += round(time.time() - t0)
    with open(log, encoding='utf-8', errors='replace') as f:
        return rc, f.read()


def run_host(ctx, r, kind, steps, watchdog, tag='run', extra=(), env=None):
    """The host, headless and --multi, in the check's game folder, with a --keys script
    (a list of (seconds, step)). Returns (exit code, log text)."""
    os.makedirs(r.dir, exist_ok=True)
    keys = os.path.join(r.dir, tag + '_keys.txt')
    with open(keys, 'w', newline='\n') as f:
        f.write(runner.format_steps(steps) + '\n')
    cmd = runner.host_cmd(ctx.host(kind), ctx.exe(kind), r.game, watchdog, keys, '--files', *extra)
    rc, text = run(ctx, r, cmd, watchdog + 90, tag + '.log', env=env)
    r.log('%s: exit %d (%s), %s' % (tag, rc, EXIT.get(rc, '?'), os.path.join(os.path.basename(r.dir), tag + '.log')))
    return rc, text


def events(r, text, tag='run'):
    """Every unresolved call, fault, stub: each fails the check."""
    ev = [l.strip() for l in text.splitlines() if EVENTS.search(l)]
    for e in ev[:10]:
        r.fail('%s: %s' % (tag, e))
    r.metrics[tag + '_events'] = len(ev)
    return ev


def expect_exit(r, rc, want=(4,), tag='run'):
    if rc not in want:
        # killed past its time (-1) or ended by the watchdog: out of time, which a busy machine
        # explains; a fault, a stub or an unresolved call does not (and events() fails it too)
        r.fail('%s: exit %d (%s), wanted %s' % (tag, rc, EXIT.get(rc, '?'), ' or '.join('%d (%s)' % (w, EXIT[w]) for w in want)),
               timing=rc in (-1, 4))


# ---- screenshots -------------------------------------------------------------------------------
def blank(png, frac=0.9):
    """True when nearly the whole picture is one colour (a black screen)."""
    import numpy as np
    from PIL import Image
    a = np.asarray(Image.open(png).convert('L'))
    _, counts = np.unique(a, return_counts=True)
    return counts.max() / a.size >= frac


def diff_frac(a, b, thresh=24):
    """Share of pixels between images A and B differing by more than thresh grey levels."""
    import numpy as np
    from PIL import Image
    with Image.open(a) as ia, Image.open(b) as ib:
        pa = np.asarray(ia.convert('L'), dtype=np.int16)
        pb = np.asarray(ib.convert('L'), dtype=np.int16)
    return float((np.abs(pa - pb) > thresh).mean())


def baseline(ctx, r, rel, record):
    """BASELINES/<rel>, the reference this run's figures are compared with. None when there is
    none, or under --update-baselines: then record(path) writes this run's, into the baselines
    under --update-baselines, else only into the check's folder (new-baselines/<rel>), so that
    a run never makes its own output the reference. Either way r is NEW: not compared."""
    path = os.path.join(ctx.baselines, rel)
    if os.path.exists(path) and not ctx.a.update_baselines:
        return path
    dst = path if ctx.a.update_baselines else os.path.join(r.dir, 'new-baselines', rel)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    record(dst)
    r.new('%s: %s %s' % (rel.replace('\\', '/'), 'recorded as the baseline:' if ctx.a.update_baselines else
                         'no baseline, not compared; this run\'s is', dst))
    return None


def compare(ctx, r, png, key, tol=0.02, region=None, thresh=24):
    """The picture against its baseline (BASELINES\\<key>.png): the share of pixels that differ
    by more than thresh grey levels must be at most tol. region: (x0, y0, x1, y1), only there.
    None when not compared (no shot, other size, no baseline: baseline())."""
    import numpy as np
    from PIL import Image
    if not png:
        r.fail('%s: no shot' % key)
        return None
    base = baseline(ctx, r, key + '.png', lambda p: shutil.copyfile(png, p))
    if not base:
        return None
    a = Image.open(png).convert('L')
    b = Image.open(base).convert('L')
    if a.size != b.size:
        r.fail('%s: %dx%d, the baseline is %dx%d' % (key, a.size[0], a.size[1], b.size[0], b.size[1]))
        return None
    x = np.asarray(a, dtype=np.int16)
    y = np.asarray(b, dtype=np.int16)
    if region:
        x0, y0, x1, y1 = region
        x, y = x[y0:y1, x0:x1], y[y0:y1, x0:x1]
    d = np.abs(x - y) > thresh
    frac = float(d.mean())
    r.metrics['diff_' + key.replace('/', '_')] = round(frac, 4)
    if frac > tol:
        diff = png[:-4] + '_diff.png'
        img = np.zeros(d.shape + (3,), dtype=np.uint8)
        img[..., 0] = d * 255
        img[..., 1] = (x // 3).clip(0, 255)
        Image.fromarray(img).save(diff)
        r.image(diff, '%s: what differs from the baseline (red)' % key)
        r.fail('%s: %.1f%% of the picture differs from the baseline (at most %.1f%%)' % (key, frac * 100, tol * 100))
    else:
        r.log('%s: %.2f%% differs from the baseline (at most %.1f%%)' % (key, frac * 100, tol * 100))
    return frac


# ---- the --fps-log figures ---------------------------------------------------------------------
FPS = re.compile(r'\[fps\]\s+([0-9.]+)s mode (\d+) cpu\s+([0-9.]+)% presents ([0-9.]+)/s changed ([0-9.]+)/s')


def fps_figures(text, settle=20):
    """--fps-log's seconds in game (mode 4), from settle seconds after the first: the
    median CPU (% of one core) and presents a second."""
    rows = [(float(t), int(m), float(c), float(p), float(ch)) for t, m, c, p, ch in FPS.findall(text)]
    game = [x for x in rows if x[1] == 4]
    if not game:
        return None
    t0 = game[0][0] + settle
    game = [x for x in game if x[0] >= t0] or game
    return {'seconds': len(game), 'cpu_median': round(statistics.median(x[2] for x in game), 1),
            'cpu_p90': round(sorted(x[2] for x in game)[int(len(game) * 0.9) - 1 if len(game) > 1 else 0], 1),
            'presents_median': round(statistics.median(x[3] for x in game), 1),
            'changed_median': round(statistics.median(x[4] for x in game), 1)}


def read_text(path):
    with open(path, encoding='utf-8', errors='replace') as f:
        return f.read()


# ---- selection, execution, locking, metadata ---------------------------------------------------
def select(a):
    top = LEVELS.index(a.level)
    chosen = []
    for c in CHECKS:
        lv = LEVELS.index(c.level)
        if a.just and lv != top:
            continue
        if lv > top or (c.level == 'real' and a.level != 'real'):
            continue
        if a.level == 'real' and c.level != 'real' and not a.with_lower:
            continue
        if c.game == 'cc' or 'cc' in c.needs:
            if a.cc is False:
                continue
        if a.only and not any(fnmatch.fnmatch(c.name, p) or p in c.name for p in a.only):
            continue
        chosen.append(c)
    return chosen


def run_check(ctx, c, attempt=0):
    r = Result(c, ctx.results, attempt)
    os.makedirs(r.dir, exist_ok=True)
    t0 = time.time()
    kind = c.game
    try:
        if ctx.cancelled:
            r.skip('cancelled')
        elif 'win' in c.needs and not WIN:
            r.skip('the Windows host\'s presenter (GDI/Direct3D, the real screen): win32hle has its own (screen.c)')
        elif kind and not ctx.has(kind) and kind == 'cc' and ctx.a.cc is True:
            r.fail('--cc, and no Clone Campaigns host or game data: %s, %s' % (ctx.host(kind), ctx.exe(kind)))
        elif kind and not ctx.has(kind):
            r.skip('no %s host or game data: %s, %s' % (GAMES[kind]['title'], ctx.host(kind), ctx.exe(kind)))
        elif 'cc' in c.needs and not ctx.has('cc') and ctx.a.cc is not True:
            r.skip('no Clone Campaigns build here')
        else:
            if kind:
                r.game = ctx.acquire(kind)
                r.log('game folder: %s' % r.game)
            try:
                c.fn(ctx, r)
            finally:
                if kind:
                    ctx.release(kind, r.game)
    except Exception:                                    # noqa: BLE001 -- a broken check is reported, not fatal
        r.status = 'ERROR'
        r.lines.append(traceback.format_exc())
    r.seconds = time.time() - t0
    return r


def take_lock(a):
    """One run at a time in a set of game folders: two games in one folder share its saves,
    profile and registry hive (two runs at once made present_check fail every edge)."""
    os.makedirs(a.games, exist_ok=True)
    lock = os.path.join(a.games, '%s.lock' % a.prefix)
    try:
        with open(lock) as fh:
            pid = int(fh.read().split()[0])
        if WIN:
            alive = subprocess.run(['tasklist', '/FI', 'PID eq %d' % pid, '/NH'], capture_output=True, text=True).stdout
        else:
            try:
                with open('/proc/%d/cmdline' % pid, 'rb') as pf:
                    alive = '%d ' % pid + pf.read().replace(b'\0', b' ').decode(errors='replace')
            except OSError:
                alive = ''
        if pid != os.getpid() and str(pid) in alive and 'python' in alive.lower():
            print('another test.py run (PID %d) is using %s: wait for it, or pass --prefix NAME'
                  % (pid, os.path.join(a.games, a.prefix + '-*')))
            return False
    except (OSError, ValueError, IndexError):
        pass        # no lock, or an empty or torn one (its run died writing it): no live run to wait for
    with open(lock, 'w') as f:
        f.write('%d %s\n' % (os.getpid(), datetime.datetime.now().isoformat(timespec='seconds')))
    import atexit
    atexit.register(lambda: os.path.exists(lock) and open(lock).read().startswith('%d ' % os.getpid()) and os.remove(lock))
    return True


def git(*args):
    try:
        return subprocess.run(['git', '-C', ROOT] + list(args), capture_output=True, text=True).stdout.strip()
    except OSError:
        return ''


def sha256(path):
    if not os.path.exists(path):
        return None
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()[:16]
