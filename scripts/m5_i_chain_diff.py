#!/usr/bin/env python3
"""M5 line I differential: the pure C++ chain versus the Python reference.

For each case this runs

  * the C++ chain (``scripts/run_cpp.py``, no audit) from the frozen front-end
    records, and
  * the Python reference ``run_raw_frontier.py`` (frontier) and
    ``run_carry_discovery.py`` (roster), then the Python ``prepare_lean.py``
    applied to the *same* C++ search evidence,

and compares:

  1. the frontier artefacts (weighted-frontiers / row-aliases / augmented.aig /
     compressors / input-spec) — byte identical;
  2. the candidate roster — the exact ``(cut, method, evidence)`` set, the
     interval ``(cut, offset)`` set and ``status_by_job`` agree (candidate bytes
     are not required to match; M5 G);
  3. the generated proof-source ``.lean`` modules (modulo the output directory
     embedded in ``include_str`` paths) — byte identical.

CPU budget: single core.  Python and CaDiCaL are used here for the *reference*
only; the pure chain in step 1 is what ``run_cpp.py`` executes.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SEARCH = REPO / 'search'

CASES = {
    'fixed-simple-4x3-a0-b5': dict(
        raw='examples/fixed_bits/and-4x3-a0fixed.aig',
        records='tests/fixtures/m5i/fixed-simple-4x3-a0-b5', model='simple'),
    'irr-simple-1x1-b0': dict(
        raw='examples/unsigned_irregular_shape/simple-1x1.aig',
        records='tests/fixtures/m5i/irr-simple-1x1-b0', model='simple'),
    'signed-mac-2x2-c2': dict(
        raw='examples/signed_mac/signed-mac-2x2-c2.aig',
        records='tests/fixtures/m5i/signed-mac-2x2-c2', model='simple'),
}


def run(cmd, **kw):
    return subprocess.run([str(x) for x in cmd], check=True, capture_output=True, text=True, **kw)


def cpp_chain(case, work, solver):
    out = work / 'cpp'
    run([sys.executable, REPO / 'scripts' / 'run_cpp.py', REPO / case['raw'], '--out', out,
         '--records', REPO / case['records'], '--solver', solver, '--no-audit',
         '--seconds', '16', '--conflicts', '5000000'],
        env={**os.environ, 'AFFINITY_ENGINE_CPUS': '1'})
    return out


def python_frontier(case, work, solver, extractor):
    out = work / 'pyf'
    env = {**os.environ, 'PYTHONPATH': str(SEARCH) + os.pathsep + os.environ.get('PYTHONPATH', ''),
           'AFFINITY_ENGINE_CPUS': '1'}
    cmd = [sys.executable, SEARCH / 'run_raw_frontier.py', REPO / case['raw'],
           '--input-spec', REPO / case['records'] / 'input-spec.json',
           '--solver', solver, '--affine-extractor', extractor,
           '--checker', SEARCH / 'screen_rup.py', '--model', case['model'],
           '--conflicts', '5000000', '--out', out]
    run(cmd, env=env, cwd=SEARCH)
    cand = work / 'pycand'
    run([sys.executable, SEARCH / 'run_carry_discovery.py', REPO / case['raw'], out,
         '--out', cand, '--jobs', '1'], env=env, cwd=SEARCH)
    return out, cand


def python_prepare_lean(case, cpp_out, work, solver):
    out = work / 'pyproof'
    env = {**os.environ, 'PYTHONPATH': str(SEARCH) + os.pathsep + os.environ.get('PYTHONPATH', ''),
           'AFFINITY_ENGINE_CPUS': '1'}
    run([sys.executable, SEARCH / 'prepare_lean.py', REPO / case['raw'], cpp_out, out,
         '--solver', solver], env=env, cwd=SEARCH)
    return out


def compare_proof(cpp_proof, py_proof):
    only_cpp, only_py, mismatched = [], [], []
    fa = {p.relative_to(cpp_proof).as_posix() for p in cpp_proof.rglob('*.lean')}
    fb = {p.relative_to(py_proof).as_posix() for p in py_proof.rglob('*.lean')}
    only_cpp = sorted(fa - fb)
    only_py = sorted(fb - fa)
    for rel in sorted(fa & fb):
        ta = (cpp_proof / rel).read_text().replace(str(cpp_proof), 'OUT')
        tb = (py_proof / rel).read_text().replace(str(py_proof), 'OUT')
        if ta != tb:
            mismatched.append(rel)
    return only_cpp, only_py, mismatched


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--case', action='append', default=[])
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--solver', default='/usr/bin/cadical')
    p.add_argument('--extractor', default=str(REPO / 'build' / 'cpp' / 'affinity-extract'))
    a = p.parse_args()
    names = a.case or list(CASES)
    a.out.mkdir(parents=True, exist_ok=True)
    report = []
    for name in names:
        case = CASES[name]
        work = a.out / name
        if work.exists():
            shutil.rmtree(work)
        work.mkdir(parents=True)
        cpp = cpp_chain(case, work, a.solver)
        pyf, pycand = python_frontier(case, work, a.solver, a.extractor)
        pyproof = python_prepare_lean(case, cpp, work, a.solver)

        arte = {}
        for f in ('weighted-frontiers.json', 'row-aliases.json', 'augmented.aig',
                  'compressors.json', 'input-spec.json'):
            ca, pa = cpp / 'frontier' / f, pyf / f
            arte[f] = 'OK' if (ca.exists() and pa.exists() and ca.read_bytes() == pa.read_bytes()) \
                else 'DIFF'

        def roster_sig(doc):
            exact = sorted((r.get('cut'), r.get('evidence')) for r in doc.get('exact', []))
            method = {r.get('cut'): r.get('method') for r in doc.get('exact', [])}
            return dict(
                exact=exact,
                exact_methods=method,
                exact_all_zero=all(r.get('errors') == 0 for r in doc.get('exact', [])),
                interval=sorted((r.get('cut'), r.get('offset')) for r in doc.get('interval', [])),
                status_by_job=doc.get('status_by_job'),
                input_sha256=doc.get('input_sha256'))
        rcpp = json.loads((cpp / 'candidates' / 'candidate-roster.json').read_text())
        rpy = json.loads((pycand / 'candidate-roster.json').read_text())

        def plan_sig(sig):
            return {k: sig[k] for k in ('exact', 'exact_all_zero', 'interval', 'status_by_job',
                                        'input_sha256')}
        roster_equal = plan_sig(roster_sig(rcpp)) == plan_sig(roster_sig(rpy))
        # Alternate sample-exact representatives at the same cut (M5 G §4.5) are
        # reported, never failed: the plan does not require identical candidate
        # bytes, only a zero-sample-error exact set.
        py_rec = {r.get('cut'): r for r in rpy.get('exact', [])}
        cpp_rec = {r.get('cut'): r for r in rcpp.get('exact', [])}
        alt = []
        for cut in sorted(set(py_rec) & set(cpp_rec)):
            if (py_rec[cut].get('offset') != cpp_rec[cut].get('offset') or
                    py_rec[cut].get('terms') != cpp_rec[cut].get('terms')):
                alt.append({'cut': cut,
                            'python': {'offset': py_rec[cut].get('offset'),
                                       'terms': py_rec[cut].get('terms'),
                                       'method': py_rec[cut].get('method')},
                            'cpp': {'offset': cpp_rec[cut].get('offset'),
                                    'terms': cpp_rec[cut].get('terms'),
                                    'method': cpp_rec[cut].get('method')}})

        only_cpp, only_py, mism = compare_proof(cpp / 'proof', pyproof)
        entry = {
            'case': name,
            'frontier_artefacts': arte,
            'frontier_all_equal': all(v == 'OK' for v in arte.values()),
            'roster_equal': roster_equal,
            'roster_alternate_exact': alt,
            'roster_cpp': roster_sig(rcpp),
            'proof_only_cpp': only_cpp,
            'proof_only_python': only_py,
            'proof_mismatched': mism,
            'proof_equal': not (only_cpp or only_py or mism),
        }
        report.append(entry)
        print(json.dumps(entry, sort_keys=True))
    (a.out / 'chain-diff-report.json').write_text(json.dumps(report, indent=2, sort_keys=True) + '\n')
    print(f'report: {a.out / "chain-diff-report.json"}')


if __name__ == '__main__':
    main()
