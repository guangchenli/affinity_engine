#!/usr/bin/env python3
"""Build the M5 P0 catalog reconciliation table.

M4 signed off at ``09d917d``.  Two later commits ``6ee699e`` and ``4529a95``
changed ``tests/regression_cases.json``; M5 P0 must record, per case id, the old
value, the new value, the reason and the evidence.  This script recomputes the
table from git instead of transcribing it, so the artifact can be regenerated:

    python3 scripts/build_reconciliation.py [--base 09d917d] [--head 4529a95] \\
        [--out tests/catalog_reconciliation.json]

The effective ``expected`` of a corpus case is its override if present, else the
per-corpus default (``expand_corpora`` semantics); cases whose expectation is not
mentioned above default to ``pass``.
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent

# Curated reason/evidence per change group.  The set of changed ids is computed
# from git; only the explanation is authored here.
GROUPS = {
    'word_u_model_pin': {
        'change': 'model',
        'reason': ('W17 uniform-model constraint: the whole-word aggregate refuses '
                   'cross-model aggregation, so every word-u case is pinned to a single '
                   'search model (auto -> simple). Only the configuration changes; the '
                   'expected outcome stays pass.'),
        'evidence': 'commit 6ee699e; M5-plan section 3 P0 item 2'},
    'fail_to_pass': {
        'change': 'expected',
        'reason': ('Closure improved after the M4 arithmetic/layout fixes; the maintainer '
                   'G6/G8 rerun closed these cases, so the catalog expectation is raised '
                   'from fail to pass (to be re-measured under the frozen protocol).'),
        'evidence': 'commit 4529a95; M5-plan section 1 (G6/G8 rerun) and section 3 P0 item 2'},
    'pass_to_fail': {
        'change': 'expected',
        'reason': ('The full-tier search no longer closes within the frozen 1200 s budget; '
                   'expected is lowered from pass to fail with a TODO. The maintainer '
                   'decision keeps the registered fail (budget-wart, not a code regression).'),
        'evidence': 'commit 4529a95; M5-plan section 8 (2026-12-21 maintainer decision)'},
}

# Which ids belong to which group, resolved from the diff at build time; this
# only names the sub-reasons for reporting.
SIGNED_REASON = ('Improved signed BP/SP and genmul closure: exact-terminal carry '
                 'search now closes these previously-failing high bits.')
MUX_REASON = ('The stale exclusions note ("radix4_mux/radix8_mux *-high expected fail in '
              'M3") must not filter the real catalog; the actual closed case flips to pass.')
WORD_U_MODEL_IDS = {
    'word-u-2x2-c3-full', 'word-u-2x2-c3-order', 'word-u-2x2-c3-partial',
    'word-u-2x2-c4-full', 'word-u-2x2-c4-order', 'word-u-2x2-c4-partial',
    'word-u-2x2-c5-full', 'word-u-2x2-c5-order', 'word-u-2x2-c5-partial',
    'word-u-2x3-full', 'word-u-2x3-order', 'word-u-2x3-partial'}


def git_show(sha, path):
    proc = subprocess.run(['git', 'show', f'{sha}:{path}'], cwd=str(REPO),
                          capture_output=True, text=True)
    if proc.returncode != 0:
        raise SystemExit(f'git show {sha}:{path} failed: {proc.stderr}')
    return json.loads(proc.stdout)


def effective(catalog):
    """{id: {'expected','model','source'}} using regression.expand_corpora semantics.

    Corpus defaults (``corpora``), per-case overrides (``corpus_overrides``) and
    the irregular list are applied exactly as the harness does, so a case with no
    override is reported with its real per-corpus expectation rather than a
    missing value.
    """
    sys.path.insert(0, str(REPO / 'tests'))
    import regression  # noqa: E402
    out = {}
    for entry in catalog.get('irregular', []):
        out[entry['id']] = {'expected': entry.get('expected', 'pass'),
                            'model': entry.get('model'), 'source': 'irregular'}
    for cid, entry in regression.expand_corpora(catalog).items():
        if cid not in out:
            out[cid] = {'expected': entry['expected'], 'model': entry['model'],
                        'source': 'corpus'}
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--base', default='09d917d')
    p.add_argument('--head', default='4529a95')
    p.add_argument('--catalog', default='tests/regression_cases.json')
    p.add_argument('--out', type=Path, default=REPO / 'tests' / 'catalog_reconciliation.json')
    a = p.parse_args()
    old_cat = git_show(a.base, a.catalog)
    new_cat = git_show(a.head, a.catalog)
    old, new = effective(old_cat), effective(new_cat)
    entries = []
    for cid in sorted(set(old) | set(new)):
        o, n = old.get(cid, {}), new.get(cid, {})
        changes = {}
        for field in ('expected', 'model'):
            ov, nv = o.get(field), n.get(field)
            if ov != nv:
                changes[field] = {'old': ov, 'new': nv}
        if not changes:
            continue
        if cid in WORD_U_MODEL_IDS or (changes.get('model') and cid.startswith('word-u')):
            group = 'word_u_model_pin'
        elif changes.get('expected', {}).get('new') == 'fail':
            group = 'pass_to_fail'
        else:
            group = 'fail_to_pass'
        reason = GROUPS[group]['reason']
        if group == 'fail_to_pass' and cid.startswith('signed-'):
            reason = SIGNED_REASON
        if cid.startswith('radix8_mux'):
            reason = MUX_REASON
        entries.append({'id': cid, 'group': group, 'changes': changes,
                        'reason': reason, 'evidence': GROUPS[group]['evidence']})
    counts = {}
    for e in entries:
        counts[e['group']] = counts.get(e['group'], 0) + 1
    doc = {
        'version': 1,
        'generated_by': 'scripts/build_reconciliation.py',
        'base_sha': a.base, 'head_sha': a.head, 'catalog': a.catalog,
        'source_commits': [
            {'sha': '6ee699e', 'summary': 'pin word-u whole-word cases to model=simple'},
            {'sha': '4529a95', 'summary': '17 cases fail->pass; radix4-area-high:po0 -> fail'}],
        'counts': counts,
        'total': len(entries),
        'note': ('The maintainer G6/G8 rerun reported 27 drifted IDs. This table covers '
                 'every effective catalog change introduced by the two commits: the 12 '
                 'word-u model pins (9 W17-triggered + 3 additional word-u-2x3 pins), the '
                 '17 fail->pass cases (radix8_mux plus 16 signed) and the single '
                 'radix4-area-high:po0 pass->fail. The 27 reported drifts are the 9 '
                 'W17-triggered word-u pins plus the 17 fail->pass plus radix4.'),
        'entries': entries,
    }
    a.out.write_text(json.dumps(doc, indent=2, sort_keys=True) + '\n')
    print(f'[reconciliation] wrote {a.out} ({doc["total"]} entries: '
          + ', '.join(f'{k}={v}' for k, v in sorted(counts.items())) + ')')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
