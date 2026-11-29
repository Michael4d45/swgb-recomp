"""JSON, Markdown, and HTML reporting for tools/test.py."""
import html
import json
import os

from .common import LEVELS


def attention(ctx, results, meta):
    """What a reader must see before the table: NEW (not compared) and FLAKY (failed on time,
    then passed). [(heading, [(check, why)])], the empty ones left out."""
    new = [(r.name, [l[5:] for l in r.lines if l.startswith('NEW: ')]) for r in results if r.status == 'NEW']
    flaky = [(r.name, [l[6:] for t in r.tries for l in t.own_lines if l.startswith('FAIL: ')]) for r in results
             if r.status == 'FLAKY']
    return [(h, rows) for h, rows in (
        ('NEW: no baseline, so not compared%s' % (
            ': this gate run fails on them. Look at their shots, then record them with --update-baselines --only CHECK'
            if meta['new_fails'] else (' (recorded by --update-baselines)' if ctx.a.update_baselines else '')), new),
        ('FLAKY: failed on time alone (a timeout, the watchdog), then passed: the run passes, but look', flaky)) if rows]


def report(ctx, results, meta):
    out = ctx.results
    counts = {s: sum(1 for r in results if r.status == s) for s in ('PASS', 'NEW', 'FLAKY', 'FAIL', 'ERROR', 'SKIP')}
    meta['counts'] = counts
    # functional and up (the merge gate): a missing baseline is not a pass
    meta['new_fails'] = bool(counts['NEW']) and LEVELS.index(meta['level']) >= LEVELS.index('functional') \
        and not ctx.a.update_baselines
    meta['ok'] = not counts['FAIL'] and not counts['ERROR'] and not meta['new_fails']
    with open(os.path.join(out, 'summary.json'), 'w') as fh:
        json.dump(dict(meta, checks=[r.as_dict() for r in results]), fh, indent=1)
    top = attention(ctx, results, meta)
    tally = '%d passed, %d new (no baseline), %d flaky (failed on time, then passed), %d failed, %d errors, %d skipped' % (
        counts['PASS'], counts['NEW'], counts['FLAKY'], counts['FAIL'], counts['ERROR'], counts['SKIP'])
    # Markdown
    md = ['# Test run: %s (%s)' % (meta['level'], 'PASS' if meta['ok'] else 'FAIL'), '',
          '%s, %s, %.1f min, %d jobs. Build `%s`. Commit `%s`%s.' % (
              meta['started'], meta['host'], meta['seconds'] / 60, meta['jobs'], meta['build'], meta['commit'],
              ' (with local changes)' if meta['dirty'] else ''), '',
          '**%s.**' % tally, '']
    for head, rows in top:
        md += ['## %s' % head, ''] + ['- **%s**: %s' % (n, '; '.join(why)) for n, why in rows] + ['']
    md += ['| Check | Level | Result | Time | What |', '|---|---|---|---|---|']
    for r in results:
        md.append('| %s | %s | **%s** | %.0f s | %s |' % (r.name, r.check.level, r.status, r.seconds, r.check.doc.replace('|', '/')))
    for r in results:
        md += ['', '## %s: %s' % (r.name, r.status), '']
        md += ['    ' + l for ll in r.lines for l in ll.splitlines()]
        if r.metrics:
            md += ['', '`' + json.dumps(r.metrics) + '`']
        for p, cap in r.images:
            md += ['', '![%s](%s)' % (cap, p)]
    with open(os.path.join(out, 'report.md'), 'w', encoding='utf-8') as fh:
        fh.write('\n'.join(md) + '\n')
    # HTML: the same, with the shots in a grid
    e = html.escape
    rows = ''.join('<tr class="%s"><td><a href="#%s">%s</a></td><td>%s</td><td><b>%s</b></td><td>%.0f s</td><td>%s</td></tr>'
                   % (r.status.lower(), e(r.name), e(r.name), r.check.level, r.status, r.seconds, e(r.check.doc)) for r in results)
    secs = ''
    for r in results:
        imgs = ''.join('<figure><a href="%s"><img src="%s" loading="lazy"></a><figcaption>%s</figcaption></figure>'
                       % (e(p), e(p), e(c)) for p, c in r.images)
        secs += ('<section id="%s" class="%s"><h2>%s <span>%s</span></h2><pre>%s</pre>%s<div class="shots">%s</div></section>'
                 % (e(r.name), r.status.lower(), e(r.name), r.status, e('\n'.join(r.lines)),
                    '<p class="m">%s</p>' % e(json.dumps(r.metrics)) if r.metrics else '', imgs))
    page = '''<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Test run %(level)s</title><style>
:root{--bg:#fff;--fg:#1b1b1b;--mut:#666;--line:#ddd;--pass:#1a7f37;--fail:#cf222e;--skip:#9a6700}
@media (prefers-color-scheme:dark){:root{--bg:#111;--fg:#e8e8e8;--mut:#999;--line:#333;--pass:#3fb950;--fail:#f85149;--skip:#d29922}}
body{background:var(--bg);color:var(--fg);font:14px/1.45 system-ui,sans-serif;margin:0 auto;max-width:1200px;padding:16px}
table{border-collapse:collapse;width:100%%}td,th{border-bottom:1px solid var(--line);padding:4px 8px;text-align:left;vertical-align:top}
tr.pass b,section.pass h2 span{color:var(--pass)}tr.fail b,tr.error b,section.fail h2 span,section.error h2 span{color:var(--fail)}
tr.skip b,section.skip h2 span,tr.flaky b,section.flaky h2 span,tr.new b,section.new h2 span{color:var(--skip)}pre{white-space:pre-wrap;color:var(--mut);font-size:12px}
.shots{display:flex;flex-wrap:wrap;gap:8px}figure{margin:0;width:280px}img{width:100%%;border:1px solid var(--line)}
figcaption{font-size:12px;color:var(--mut)}.m{font-family:monospace;font-size:12px;color:var(--mut)}a{color:inherit}
.top{border-left:4px solid var(--skip);padding:2px 12px;margin:12px 0}.top h2{font-size:16px;margin:8px 0}
</style></head><body><h1>%(title)s</h1><p>%(sub)s</p>%(top)s<table><tr><th>Check</th><th>Level</th><th>Result</th><th>Time</th><th>What</th></tr>%(rows)s</table>%(secs)s</body></html>'''
    with open(os.path.join(out, 'report.html'), 'w', encoding='utf-8') as fh:
        fh.write(page % {
            'level': e(meta['level']), 'title': 'Test run: %s &mdash; %s' % (e(meta['level']), 'PASS' if meta['ok'] else 'FAIL'),
            'sub': e('%s, %.1f min. %s. Build %s, commit %s.' % (meta['started'], meta['seconds'] / 60, tally, meta['build'], meta['commit'])),
            'top': ''.join('<div class="top"><h2>%s</h2><ul>%s</ul></div>' % (e(h), ''.join(
                '<li><a href="#%s"><b>%s</b></a>: %s</li>' % (e(n), e(n), e('; '.join(why))) for n, why in rows)) for h, rows in top),
            'rows': rows, 'secs': secs})
    return meta['ok']
