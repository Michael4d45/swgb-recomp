"""L0 unit checks: CMake/CTest unit binaries plus Python tools unittest suite."""
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

from .common import CHECKS, PATHS, ROOT, WIN, Check, check, run

UNITS = {
    'scaler': 'the scaler: bit-exact against the reference scaler, every size and filter, after a band and a whole frame change',
    'present': 'the letterbox layout, the mouse through it, present pacing at 60-600 Hz, and D3D11 --vsync swap-interval selection',
    'coverage': 'the unresolved-call stop: exit 5 and the seed line; SWGB_ICALL_CONTINUE; eh32 sees it first',
    'resolve': 'the indirect-call cache: lookups kept, funclets and __local_unwind2 bypassed',
    'inflate': 'the deflate decoder: any chunking, two streams, a restart, corrupt data',
    'pacing': '--fps pacing: passes a second, the 16/17 ms gate, the refresh default, no catch-up, the menus',
    'pacing_cc': "--fps pacing at Clone Campaigns' addresses",
    'smooth': '--smooth: drawn between steps, never ahead, stops, teleports, other callers, nothing written',
    'smooth_cc': "--smooth at Clone Campaigns' addresses",
    'films': 'the films: AVI headers, --films names, the film palette, dithering, the A/V clock, drawing into 8 bits',
    'keys': 'the --keys parser: every step kind, @FILE, drags, modifiers, live steps; window places, on:NAME waits',
    'reg_isolate': '--multi HKCU isolation: missing keys seeded, existing private values preserved, real HKCU untouched',
    'profile': "--profile's shared core: return addresses, the stack scan, counting samples, the file, its options",
    'cdaudio': 'the CD music: Ogg decode and seek, disc tracks/positions, play/notify/stop, CD & wave-out mixer lines, cubic taper, effects isolation',
    'recaudio': "--record's sound and sound-slider proxy over a fake DirectSound on a simulated clock: one-shot, volume/pan, rewrite, stream tap, drift, effects gain, WAV length",
    'softdd': 'softdd: 1:1/clipped/scroll/colorkey blits, COM surface/z-buffer/palette/clipper lifetimes, exit 6 diagnostics',
    'faststart': '--fast-start hooks setup action and sets the launch-sting skip flag on Start Game clicks at base addresses',
    'faststart_cc': "--fast-start at Clone Campaigns' addresses",
    'dplay_wire': 'DirectPlay 4 wire framing, stream fragmentation/reassembly, UDP discovery packets, [sync] tracking/compare, and SWGB_PORT_BASE',
}

POSIX_UNITS = {
    'keys', 'films', 'profile', 'inflate', 'coverage', 'cdaudio',
    'faststart', 'faststart_cc', 'dplay_wire',
}

NOTABLE_LINE_PREFIXES = (
    'FAIL', '  pacing', '  --fps', '  refresh', '  hitch', '  plain', '  --smooth', '  stopping',
)


def msvc_env(ctx):
    """The environment of an x86 MSVC prompt (vcvarsall amd64_x86), found with vswhere."""
    with ctx.lock:
        if getattr(ctx, '_msvc', None):
            return ctx._msvc
        env = dict(os.environ)
        if os.environ.get('VSCMD_ARG_TGT_ARCH') != 'x86' or not shutil.which('cl'):
            vswhere = os.path.join(os.environ['ProgramFiles(x86)'], 'Microsoft Visual Studio', 'Installer', 'vswhere.exe')
            vs = subprocess.run([vswhere, '-latest', '-products', '*', '-property', 'installationPath'],
                                capture_output=True, text=True).stdout.strip()
            if not vs:
                raise RuntimeError('Visual Studio not found (vswhere)')
            bat = os.path.join(vs, 'VC', 'Auxiliary', 'Build', 'vcvarsall.bat')
            out = subprocess.run('"%s" amd64_x86 >nul && set' % bat, shell=True, capture_output=True, text=True).stdout
            env = dict(l.split('=', 1) for l in out.splitlines() if '=' in l)
        ctx._msvc = env
        return env


def find_pcrecomp(a):
    rt = os.path.join('runtime', 'native32', 'native32.h') if WIN else os.path.join('runtime', 'win32hle', 'win32hle.h')
    for p in [a.pcrecomp, os.environ.get('PCRECOMP'), os.path.join(os.path.dirname(ROOT), 'pcrecomp'),
              PATHS.star and os.path.join(PATHS.star, 'pcrecomp')]:
        if p and os.path.exists(os.path.join(p, rt)):
            return os.path.abspath(p)
    return None


def _norm_path(p):
    return os.path.normcase(os.path.realpath(os.path.abspath(p)))


def _read_cmake_cache(cache_path):
    vals = {}
    if not os.path.isfile(cache_path):
        return vals
    with open(cache_path, encoding='utf-8', errors='replace') as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith(('#', '//')):
                continue
            m = re.match(r'^([^:=]+):([^=]+)=(.*)$', line)
            if m:
                vals[m.group(1)] = m.group(3)
    return vals


def is_cmake_unit_build(build_dir, root=ROOT, pcrecomp=None):
    """True when build_dir is a CMake build configured from this checkout with tests enabled."""
    if not build_dir:
        return False
    cache_path = os.path.join(build_dir, 'CMakeCache.txt')
    if not (os.path.isfile(cache_path)
            and os.path.isfile(os.path.join(build_dir, 'CTestTestfile.cmake'))
            and os.path.isfile(os.path.join(build_dir, 'tests', 'CTestTestfile.cmake'))):
        return False
    cache = _read_cmake_cache(cache_path)
    home = cache.get('CMAKE_HOME_DIRECTORY')
    if not home or _norm_path(home) != _norm_path(root):
        return False
    if pcrecomp:
        cached_pc = cache.get('PCRECOMP')
        if not cached_pc:
            return False
        if not os.path.isabs(cached_pc):
            cached_pc = os.path.join(root, cached_pc)
        if _norm_path(cached_pc) != _norm_path(pcrecomp):
            return False
    return True


def parse_junit(xml_path):
    """Parse CTest --output-junit XML into {test_name: {'passed', 'status', 'seconds', 'output', 'failure'}}."""
    tree = ET.parse(xml_path)
    root = tree.getroot()
    out = {}
    for tc in root.iter('testcase'):
        name = tc.attrib.get('name', '')
        status = tc.attrib.get('status', '')
        sec = float(tc.attrib.get('time', 0) or 0)
        sysout = tc.findtext('system-out') or ''
        fail_el = tc.find('failure')
        err_el = tc.find('error')
        skip_el = tc.find('skipped')
        fail_msg = ''
        if fail_el is not None:
            fail_msg = fail_el.attrib.get('message', '') or (fail_el.text or '')
        elif err_el is not None:
            fail_msg = err_el.attrib.get('message', '') or (err_el.text or '')
        passed = status in ('run', 'passed', '') and fail_el is None and err_el is None and skip_el is None
        out[name] = {
            'passed': passed,
            'status': status or ('fail' if not passed else 'run'),
            'seconds': sec,
            'output': sysout,
            'failure': fail_msg,
        }
    return out


def _unit_env(ctx):
    if WIN:
        return msvc_env(ctx)
    return dict(os.environ)


def _which(exe, env):
    return shutil.which(exe, path=env.get('PATH') or env.get('Path'))


def _ctest_log_run(ctx, r, cmd, log_name, env):
    return run(ctx, r, cmd, 600, log_name, cwd=ROOT, env=env)


def ensure_ctest_run(ctx, fallback_name):
    """Configure (when needed), build, and run all selected C unit tests via CMake + CTest once."""
    with ctx.unit_lock:
        if ctx._unit_state is not None:
            return ctx._unit_state

        needed = list(ctx.selected_c_units or ([fallback_name] if (WIN or fallback_name in POSIX_UNITS) else []))
        if not needed:
            ctx._unit_state = {'setup_error': None, 'build_failed': {}, 'tests': {}}
            return ctx._unit_state

        state_dir = os.path.join(ctx.results, '_ctest')
        os.makedirs(state_dir, exist_ok=True)
        # Pseudo-Result to record CMake configure/build/ctest logs under _ctest/
        setup_res = type('SetupR', (), {'dir': state_dir, 'metrics': {}})()

        env = _unit_env(ctx)
        cmake_bin = _which('cmake', env) or 'cmake'
        ctest_bin = _which('ctest', env) or 'ctest'

        build_dir = ctx.a.build if is_cmake_unit_build(ctx.a.build, ROOT, ctx.a.pcrecomp) else ''
        if not build_dir:
            pc = find_pcrecomp(ctx.a)
            if not pc:
                msg = 'no pcrecomp checkout (--pcrecomp, PCRECOMP, %s): its headers are needed' % (
                    '..\\pcrecomp' if WIN else '../pcrecomp')
                ctx._unit_state = {'setup_error': msg, 'build_failed': {}, 'tests': {}}
                return ctx._unit_state
            build_dir = os.path.join(ctx.results, '_unit-build')
            cfg_cmd = [cmake_bin, '-S', ROOT, '-B', build_dir]
            if _which('ninja', env):
                cfg_cmd += ['-G', 'Ninja']
            cfg_cmd += [
                '-DCMAKE_BUILD_TYPE=RelWithDebInfo',
                '-DSWGB_BUILD_HOSTS=OFF',
                '-DSWGB_BUILD_TESTS=ON',
                '-DPCRECOMP=' + pc,
                '-DPython3_EXECUTABLE=' + sys.executable,
            ]
            if not WIN and sys.platform != 'darwin':
                cfg_cmd.append('-DCMAKE_TOOLCHAIN_FILE=' + os.path.join(ROOT, 'cmake', 'linux-i386.cmake'))
            if not WIN and env.get('CC'):
                cfg_cmd.append('-DCMAKE_C_COMPILER=' + env['CC'])
            rc, out = _ctest_log_run(ctx, setup_res, cfg_cmd, 'cmake_configure.log', env)
            if rc:
                tail = [l.strip() for l in out.splitlines() if 'error' in l.lower() or 'fatal' in l.lower()][:6]
                msg = 'cmake configure failed (%s): %s' % (os.path.join('_ctest', 'cmake_configure.log'), '; '.join(tail))
                ctx._unit_state = {'setup_error': msg, 'build_failed': {}, 'tests': {}}
                return ctx._unit_state

        cache = _read_cmake_cache(os.path.join(build_dir, 'CMakeCache.txt'))
        multi_cfg = bool(cache.get('CMAKE_CONFIGURATION_TYPES'))
        targets = ['unit_' + n for n in needed]

        bld_cmd = [cmake_bin, '--build', build_dir]
        if multi_cfg:
            bld_cmd += ['--config', 'RelWithDebInfo']
        bld_cmd += ['--target'] + targets + ['--parallel', str(max(1, ctx.a.jobs))]
        rc, out = _ctest_log_run(ctx, setup_res, bld_cmd, 'cmake_build.log', env)

        build_failed = {}
        runnable = list(needed)
        if rc:
            # Build each target individually so one failing target does not block the rest.
            runnable = []
            for n in needed:
                one_cmd = [cmake_bin, '--build', build_dir]
                if multi_cfg:
                    one_cmd += ['--config', 'RelWithDebInfo']
                one_cmd += ['--target', 'unit_' + n]
                one_res = type('OneR', (), {'dir': os.path.join(ctx.results, 'unit_' + n), 'metrics': {}})()
                rc_one, out_one = _ctest_log_run(ctx, one_res, one_cmd, 'build.log', env)
                if rc_one:
                    build_failed[n] = [l.strip() for l in out_one.splitlines()
                                       if ' error ' in l or 'error:' in l or 'fatal' in l.lower()][:8]
                else:
                    runnable.append(n)

        tests = {}
        ctest_rc = 0
        if runnable:
            junit_path = os.path.join(state_dir, 'ctest.xml')
            regex = '^unit/(' + '|'.join(re.escape(n) for n in runnable) + ')$'
            ct_cmd = [ctest_bin, '--test-dir', build_dir]
            if multi_cfg:
                ct_cmd += ['-C', 'RelWithDebInfo']
            ct_cmd += ['-j', str(max(1, ctx.a.jobs)), '--output-on-failure', '--no-tests=error',
                       '--test-output-size-passed', '262144', '--test-output-size-failed', '262144',
                       '-R', regex, '--output-junit', junit_path, '-V']
            ctest_rc, _ = _ctest_log_run(ctx, setup_res, ct_cmd, 'ctest.log', env)
            if os.path.isfile(junit_path):
                tests = parse_junit(junit_path)

        ctx._unit_state = {
            'setup_error': None,
            'build_dir': build_dir,
            'build_failed': build_failed,
            'tests': tests,
            'ctest_rc': ctest_rc,
        }
        return ctx._unit_state


def unit_check(name):
    what = UNITS[name]

    def fn(ctx, r):
        if not WIN and name not in POSIX_UNITS:
            return r.skip("the Windows host's own (native32, GDI, Direct3D): not in the win32hle host")
        st = ensure_ctest_run(ctx, name)
        if st.get('setup_error'):
            return r.fail(st['setup_error'])
        if name in st['build_failed']:
            for l in st['build_failed'][name]:
                r.log(l)
            return r.fail('the build failed (%s)' % os.path.join(os.path.basename(r.dir), 'build.log'))
        t = st['tests'].get('unit/' + name)
        if not t:
            return r.fail('unit/%s missing from ctest output (ctest exit %s)' % (name, st.get('ctest_rc')))
        os.makedirs(r.dir, exist_ok=True)
        with open(os.path.join(r.dir, 'run.log'), 'w', encoding='utf-8', errors='replace') as fh:
            fh.write(t['output'])
        for l in t['output'].splitlines():
            if l.startswith(NOTABLE_LINE_PREFIXES) or 'FAILED' in l:
                r.log(l.rstrip())
        if not t['passed'] or not re.search(r'^OK\s*$', t['output'], re.M):
            r.fail('%s: ctest %s' % (name, t['failure'] or t['status']))
        else:
            r.log('OK: ' + what)

    fn.__doc__ = what
    return fn


for _n in UNITS:
    CHECKS.append(Check('unit/' + _n, 'unit', unit_check(_n), None, 0.2))


@check('unit/tools', 'unit', minutes=0.1)
def unit_tools(ctx, r):
    """the tools' own tests (tests/unit/test_tools.py): soak.py's scripts and log reading, lift_check, this runner's image and --fps-log readers"""
    rc, out = run(ctx, r, [sys.executable, '-m', 'unittest', '-v', 'tests.unit.test_tools'], 120, 'run.log', cwd=ROOT)
    for l in out.splitlines():
        if l.startswith(('FAIL:', 'ERROR:', 'Ran ')):
            r.log(l)
    if rc:
        r.fail('unittest: exit %d' % rc)
