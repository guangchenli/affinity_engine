#!/usr/bin/env python3
"""End-to-end candidate-roster differential: C++ ``ae-discover`` vs Python.

Builds the frozen frontier evidence package for one representative case with the
*python* front end (``run_raw_frontier.py``), then runs both candidate
discoverers on the same inputs and compares the ``candidate-roster.json``.

The comparison is *semantic* (the plan does not require candidate bytes to be
identical): the exact cut set, the interval (cut, offset) set, the method /
evidence labels and the qualification must agree, every exact record must be
sample-exact (``errors == 0``), every interval record must be a bracket-only
entry whose fitted offset was reduced by one (``run_carry_discovery`` rule).
Alternate sample-exact term vectors are reported as warnings, never failures.
"""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent


def run(cmd, cwd, env, log):
    with open(log, 'w') as handle:
        return subprocess.run([str(x) for x in cmd], cwd=cwd, env=env,
                              stdout=handle, stderr=subprocess.STDOUT, check=False).returncode


def semantic(roster):
    exact = {(r['cut'], r.get('method'), r.get('evidence')) for r in roster['exact']}
    interval = {(r['cut'], r['offset']) for r in roster['interval']}
    return exact, interval


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--aig', default='examples/mac/mac-u-2x3-c4.aig')
    p.add_argument('--a-width', type=int, default=2)
    p.add_argument('--b-width', type=int, default=3)
    p.add_argument('--c-width', type=int, default=4)
    p.add_argument('--product-bit', type=int, default=5)
    p.add_argument('--model', default='simple')
    p.add_argument('--work', default='/tmp/m5-g-candidate-diff')
    p.add_argument('--solver', default=os.environ.get('AE_CADICAL', '/usr/bin/cadical'))
    p.add_argument('--ae-discover', default=str(REPO / 'build' / 'cpp' / 'ae-discover'))
    p.add_argument('--affine-extractor', default=str(REPO / 'build' / 'cpp' / 'affinity-extract'))
    a = p.parse_args()

    work = Path(a.work)
    work.mkdir(parents=True, exist_ok=True)
    frontier = work / 'frontier'
    py_out = work / 'roster-python'
    cpp_out = work / 'roster-cpp'
    env = dict(os.environ)
    env['PYTHONPATH'] = str(REPO / 'search')
    env.update(OMP_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1', MKL_NUM_THREADS='1',
               AFFINITY_ENGINE_CPUS='1')

    raw = REPO / a.aig
    if not frontier.is_dir():
        rc = run([sys.executable, str(REPO / 'search' / 'run_raw_frontier.py'), raw,
                  '--a-width', a.a_width, '--b-width', a.b_width, '--c-width', a.c_width,
                  '--product-bit', a.product_bit, '--model', a.model,
                  '--solver', a.solver, '--affine-extractor', a.affine_extractor,
                  '--out', frontier], cwd=REPO / 'search', env=env, log=work / 'frontier.log')
        if rc != 0:
            print('frontier build failed; see', work / 'frontier.log')
            return 2

    if not (py_out / 'candidate-roster.json').exists():
        rc = run([sys.executable, str(REPO / 'search' / 'run_carry_discovery.py'), raw, frontier,
                  '--out', py_out, '--jobs', 1], cwd=REPO / 'search', env=env, log=work / 'python.log')
        if rc not in (0, 1):
            print('python roster failed; see', work / 'python.log')
            return 2
    if not (cpp_out / 'candidate-roster.json').exists():
        rc = run([a.ae_discover, raw, frontier, '--out', cpp_out, '--jobs', 1],
                 cwd=REPO, env=env, log=work / 'cpp.log')
        if rc not in (0, 1):
            print('C++ roster failed; see', work / 'cpp.log')
            return 2

    py = json.loads((py_out / 'candidate-roster.json').read_text())
    cpp = json.loads((cpp_out / 'candidate-roster.json').read_text())

    ok = True

    def fail(msg):
        nonlocal ok
        ok = False
        print('MISMATCH:', msg)

    for key in ('input_sha256', 'raw_sha256', 'spec_sha256', 'spec_version'):
        if py.get(key) != cpp.get(key):
            fail(f'{key}: {py.get(key)} != {cpp.get(key)}')
    if py.get('qualification') != cpp.get('qualification'):
        fail('qualification differs')

    py_exact, py_int = semantic(py)
    cpp_exact, cpp_int = semantic(cpp)
    if py_exact != cpp_exact:
        fail(f'exact (cut, method, evidence) differ:\n  python={sorted(py_exact)}\n  cpp   ={sorted(cpp_exact)}')
    if py_int != cpp_int:
        fail(f'interval (cut, offset) differ:\n  python={sorted(py_int)}\n  cpp   ={sorted(cpp_int)}')

    for r in cpp['exact']:
        if r.get('errors') != 0:
            fail(f'exact cut {r["cut"]} has errors={r.get("errors")}')
    for r in cpp['interval']:
        if not r.get('bracket_only'):
            fail(f'interval cut {r["cut"]} is not bracket_only')

    py_jobs = set(py['status_by_job'])
    cpp_jobs = set(cpp['status_by_job'])
    if py_jobs != cpp_jobs:
        fail(f'status_by_job keys differ:\n  python={sorted(py_jobs)}\n  cpp   ={sorted(cpp_jobs)}')

    # Alternate sample-exact terms are allowed; report them, distinguishing a
    # serialisation ordering difference from a genuinely different solution.
    def canon(terms):
        return sorted((int(l), int(c)) for l, c in terms)

    py_terms = {r['cut']: r['terms'] for r in py['exact']}
    cpp_terms = {r['cut']: r['terms'] for r in cpp['exact']}
    for cut in sorted(set(py_terms) & set(cpp_terms)):
        if canon(py_terms[cut]) == canon(cpp_terms[cut]) and py_terms[cut] != cpp_terms[cut]:
            print(f'NOTE: exact cut {cut} term order differs (same terms)')
        elif canon(py_terms[cut]) != canon(cpp_terms[cut]):
            print(f'NOTE: exact cut {cut} accepted an alternate sample-exact solution '
                  f'(python {py_terms[cut]} vs cpp {cpp_terms[cut]})')
    py_interval = {r['cut']: r['terms'] for r in py['interval']}
    cpp_interval = {r['cut']: r['terms'] for r in cpp['interval']}
    for cut in sorted(set(py_interval) & set(cpp_interval)):
        if canon(py_interval[cut]) != canon(cpp_interval[cut]):
            print(f'NOTE: interval cut {cut} accepted an alternate bracket fit '
                  f'(python {py_interval[cut]} vs cpp {cpp_interval[cut]})')

    print('exact:', sorted(cpp_exact))
    print('interval:', sorted(cpp_int))
    print('status_by_job:', cpp['status_by_job'])
    print('RESULT:', 'PASS' if ok else 'FAIL')
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
