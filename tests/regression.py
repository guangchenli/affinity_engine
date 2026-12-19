#!/usr/bin/env python3
"""End-to-end regression harness for AffinityEngine.

Layers:
  l1  unit tests under tests/test_*.py
  l2  end-to-end search folded through the no-cert screen
  l3  end-to-end certified search plus LRAT and an independent Lean audit

Suites:
  --fast  the short, currently-passing set (default)
  --full  the whole catalog, including the long-running corpus cases

Only cases whose catalog expectation is 'pass' run by default; pass
--expected fail or --expected all to exercise the rest explicitly. Every
case is compared against --expected and against the frozen baseline.
"""
import argparse
import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
SEARCH = REPO / 'search'
CATALOG = HERE / 'regression_cases.json'
BASELINE = HERE / 'baseline.json'
SUMMARY = HERE / 'baseline_summary.json'
LAYERS = ('l1', 'l2', 'l3')
SUITE_DEFAULTS = {'fast': {'solver_seconds': 8, 'timeout': 180},
                  'hard': {'solver_seconds': 16, 'timeout': 1800},
                  'full': {'solver_seconds': 16, 'timeout': 1200}}

def load_catalog():
    return json.loads(CATALOG.read_text())

def expand_corpora(catalog):
    overrides = catalog.get('corpus_overrides', {})
    corpus_defaults = catalog.get('corpora', {})
    cases = {}
    for csv_path in sorted((REPO / 'examples').glob('*/outputs.csv')):
        corpus = csv_path.parent.name
        over_base = corpus_defaults.get(corpus, {})
        with csv_path.open(encoding='utf-8-sig', newline='') as f:
            for row in csv.DictReader(f):
                cid = f"{row['case']}:po{row['po_index_0_based']}"
                per_id = overrides.get(cid, {})
                over = dict(over_base)
                over.update(per_id)
                cases[cid] = {
                    'id': cid,
                    'aig': str(Path('examples') / corpus / row['aig']),
                    'a_width': int(row['a_width']),
                    'b_width': int(row['b_width']),
                    'c_width': int(row.get('c_width') or 0),
                    'output_index': int(row['po_index_0_based']),
                    'product_bit': int(row['product_bit_0_based']),
                    'signed_a': row.get('signed_a', 'False').strip().lower() == 'true',
                    'signed_b': row.get('signed_b', 'False').strip().lower() == 'true',
                    'model': over.get('model', 'auto'),
                    'tiers': over.get('tiers', ['full']),
                    'l3': over.get('l3', False),
                    'expected': over.get('expected', 'pass'),
                    'tag': over.get('tag', corpus),
                }
    return cases

def all_cases():
    """Every catalog case across all tiers (the frozen measurement denominator)."""
    catalog = load_catalog()
    cases = {}
    for entry in catalog['irregular']:
        cases[entry['id']] = dict(entry)
    for cid, entry in expand_corpora(catalog).items():
        cases.setdefault(cid, entry)
    for cid in catalog.get('corpus_fast', []):
        if cid in cases:
            cases[cid]['tiers'] = sorted(set(cases[cid]['tiers']) | {'fast'})
    for cid in catalog.get('corpus_hard', []):
        if cid in cases:
            cases[cid]['tiers'] = sorted(set(cases[cid]['tiers']) | {'hard'})
    return cases


def denominator(mode='all'):
    """The full denominator: every case, its AIG/spec hashes and the exclusions."""
    catalog = load_catalog()
    cases = all_cases()
    entries = []
    for cid, case in sorted(cases.items()):
        aig = REPO / case['aig']
        record = {'id': cid, 'kind': case.get('kind', 'search'), 'tag': case.get('tag'),
                  'tiers': case['tiers'], 'l3': bool(case.get('l3')),
                  'expected': case['expected'] if not isinstance(case['expected'], dict)
                  else case['expected'].get(mode, case['expected']),
                  'aig': case['aig'],
                  'aig_sha256': sha256_file(aig) if aig.is_file() else None}
        for field in ('input_spec', 'word_spec'):
            if case.get(field):
                path = REPO / case[field]
                record[field] = case[field]
                record[field + '_sha256'] = sha256_file(path) if path.is_file() else None
        entries.append(record)
    return {'count': len(entries), 'cases': entries,
            'exclusions': catalog.get('exclusions', [])}


def sha256_file(path):
    import hashlib
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def build_cases(mode):
    catalog = load_catalog()
    cases = {}
    for entry in catalog['irregular']:
        cases[entry['id']] = dict(entry)
    for cid, entry in expand_corpora(catalog).items():
        if cid not in cases:
            cases[cid] = entry
    for cid in catalog.get('corpus_fast', []):
        if cid in cases:
            cases[cid]['tiers'] = sorted(set(cases[cid]['tiers']) | {'fast'})
    for cid in catalog.get('corpus_hard', []):
        if cid in cases:
            cases[cid]['tiers'] = sorted(set(cases[cid]['tiers']) | {'hard'})
    # M4 necessary-combination partitions: registered here, but a case is only
    # materialised once the three implementation lines have landed its corpus
    # (the AIG, and any word spec, must exist). Until then it is excluded, not
    # silently dropped, and its expected value stays 'fail'.
    for entry in catalog.get('m4_partitions', []):
        if entry['id'] in cases:
            continue
        aig = REPO / entry.get('aig', '')
        if not entry.get('aig') or not aig.is_file():
            continue
        word_spec = entry.get('word_spec')
        if word_spec and not (REPO / word_spec).is_file():
            continue
        input_spec = entry.get('input_spec')
        if input_spec and not (REPO / input_spec).is_file():
            continue
        cases[entry['id']] = dict(entry)
    return [c for c in cases.values() if mode in c['tiers']]

def expected_for(case, mode):
    expected = case['expected']
    if isinstance(expected, dict):
        return expected.get(mode, 'pass')
    return expected

def select(cases, expected, mode):
    if expected == 'all':
        return cases
    return [c for c in cases if expected_for(c, mode) == expected]

def run_units():
    env = os.environ.copy()
    env['PYTHONPATH'] = str(SEARCH) + os.pathsep + env.get('PYTHONPATH', '')
    cmd = [sys.executable, '-m', 'unittest', 'discover', '-s', str(HERE), '-p', 'test_*.py', '-v']
    proc = subprocess.run(cmd, cwd=str(REPO), env=env, capture_output=True, text=True)
    tail = proc.stdout + proc.stderr
    return proc.returncode == 0, tail

def lean_ready():
    lean = os.environ.get('LEAN', 'lean')
    if shutil.which(lean) is None:
        return False, 'the Lean executable is not on PATH'
    if not (REPO / 'lean-foundation' / 'OriginalAIG.olean').is_file():
        return False, 'the Lean foundation is not built; run scripts/build_foundation.sh'
    core = Path(os.environ.get('PAC_SAT_LEAN_DIR', REPO / 'toolchain')) / '.lake' / 'build' / 'lib' / 'lean'
    if not (core / 'PacSat.olean').is_file():
        return False, f'the bundled toolchain is not built at {core}'
    return True, ''

def safe_id(case_id):
    return ''.join(c if c.isalnum() or c in '-_' else '_' for c in case_id)

def _text(value):
    if value is None:
        return ''
    if isinstance(value, bytes):
        return value.decode(errors='replace')
    return value

def _tools():
    cadical = os.environ.get('CADICAL') or shutil.which('cadical')
    extractor = REPO / 'affine-extract'
    if not extractor.exists() and (REPO / 'scripts' / 'build_affine.sh').exists():
        subprocess.run([str(REPO / 'scripts' / 'build_affine.sh')], cwd=str(REPO), check=True)
    return cadical, extractor

def _exec(cmd, timeout):
    start = time.monotonic()
    timeout_hit = False
    try:
        proc = subprocess.run(cmd, cwd=str(REPO), capture_output=True, text=True, timeout=timeout)
        rc, tail = proc.returncode, proc.stdout + proc.stderr
    except subprocess.TimeoutExpired as exc:
        timeout_hit, rc = True, None
        tail = _text(exc.stdout) + _text(exc.stderr)
    return rc, timeout_hit, round(time.monotonic() - start, 1), tail

def _status(out):
    status_path = out / 'status.json'
    if not status_path.is_file():
        return None
    try:
        return json.loads(status_path.read_text())
    except json.JSONDecodeError:
        return None

def _search_seconds(status):
    steps = (status or {}).get('steps') or {}
    values = [v for v in steps.values() if isinstance(v, (int, float))]
    return round(sum(values), 3) if values else None

def _lean_seconds(status):
    path = (status or {}).get('lean_audit')
    if not path or not Path(path).is_file():
        return None
    try:
        index = json.loads(Path(path).read_text())
    except json.JSONDecodeError:
        return None
    artifacts = index.get('proof_artifacts')
    if not isinstance(artifacts, dict):
        return None
    values = [v.get('seconds', 0) for v in artifacts.values() if isinstance(v, dict)]
    return round(sum(values), 3) if values else None

def classify(result):
    """Closure class for a run: closed / terminal / budget / search (compat)."""
    return classify_full(None, result, result.get('mode') == 'l3')['closure']


SEARCH_OUTCOMES = ('screened', 'unclosed', 'timeout', 'unsupported', 'tool_error', 'not_run')
PROOF_OUTCOMES = ('audited', 'audit_failed', 'solver_only', 'none', 'timeout', 'tool_error')


def _tail(result):
    return result.get('tail') or ''


def search_outcome(result):
    """Search-layer outcome: screened / unclosed / timeout / unsupported / tool_error."""
    if result.get('timeout'):
        return 'timeout'
    kind = result.get('kind', 'search')
    status = result.get('status') or {}
    if kind == 'word':
        report = result.get('report') or {}
        return 'screened' if report.get('complete') else 'unclosed'
    if kind == 'assumed':
        if result.get('outcome') == 'pass' or status.get('external_terminal') == 'screened':
            return 'screened'
        if status.get('external_terminal') == 'conditional_frontend_only':
            return 'screened' if status.get('cofactor_terminal') == 'screened' else 'unclosed'
        return 'unclosed'
    if kind == 'bridge':
        return 'screened' if result.get('outcome') == 'pass' else 'unclosed'
    external = status.get('external_terminal')
    if external == 'screened':
        return 'screened'
    if external == 'error':
        return 'tool_error'
    if external in ('unclosed', 'no_certified_exact_terminal_carry', 'no_exact_carry_in_terminal_window'):
        return 'unclosed'
    if not status and result.get('rc') not in (None, 0):
        low = _tail(result).lower()
        if any(token in low for token in ('unsupported', 'does not support', 'expected', 'cannot be combined')):
            return 'unsupported'
        return 'tool_error'
    return 'unclosed'


def proof_outcome(result, use_l3):
    """Proof-layer outcome, kept separate from the search screen."""
    if result.get('timeout'):
        return 'timeout'
    kind = result.get('kind', 'search')
    status = result.get('status') or {}
    if kind == 'word':
        report = result.get('report') or {}
        aggregate = report.get('aggregate') or {}
        if not report.get('complete'):
            return 'none'
        if not use_l3:
            return 'solver_only'
        return 'audited' if aggregate.get('status') == 'audited' else 'audit_failed'
    if not use_l3:
        return 'solver_only' if search_outcome(result) == 'screened' else 'none'
    lean = status.get('lean_end_to_end')
    if lean == 'audited':
        return 'audited'
    if lean == 'failed':
        return 'audit_failed'
    return 'none'


def failure_info(result, search, proof):
    """(stage, reason) for a run that did not reach an independent audit."""
    status = result.get('status') or {}
    if search == 'screened' and proof in ('audited', 'solver_only'):
        return None, None
    if search == 'unsupported':
        return 'spec', 'rejected at the specification layer'
    if result.get('timeout') or search == 'timeout':
        return 'search', 'wall-clock timeout'
    if status.get('terminal_reason'):
        return 'terminal', str(status['terminal_reason'])
    attempts = status.get('attempts') or []
    if any('counterexample' in str(a.get('status', '')) for a in attempts if isinstance(a, dict)):
        return 'terminal', 'counterexample'
    if result.get('kind') == 'word':
        report = result.get('report') or {}
        aggregate = report.get('aggregate') or {}
        if aggregate.get('status') in ('failed', 'emit_failed'):
            return 'aggregate', str(aggregate.get('status'))
    if proof == 'audit_failed':
        return 'lean', 'the independent Lean audit did not close'
    if search == 'unclosed':
        return 'search', 'no closed search within budget'
    if search == 'tool_error':
        return 'certify', 'tool error during the run'
    return None, None


def classify_full(case, result, use_l3):
    """All closure dimensions: compat ``closure`` plus the independent outcomes."""
    search = search_outcome(result)
    proof = proof_outcome(result, use_l3)
    stage, reason = failure_info(result, search, proof)
    if search == 'screened':
        closure = 'closed'
    elif search == 'timeout':
        closure = 'budget'
    elif search == 'unclosed':
        closure = 'terminal' if stage == 'terminal' else 'search'
    else:
        closure = 'search'
    return {'closure': closure, 'search_outcome': search, 'proof_outcome': proof,
            'failure_stage': stage, 'failure_reason': reason}

def case_meta(case, result, solver_seconds, conflicts, recovery_rounds, cpus=None, jobs=None):
    """Deterministic budget metadata recorded alongside each baseline entry.

    Values are read back from the child artifact wherever the child records its
    own budget (the word report's ``budget`` block, or a status that carries the
    field).  The single-bit entry point does not record its cpu/thread
    confinement in ``status.json`` and the word report's ``budget`` block omits
    ``jobs`` (search/run_word.py), so the ``cpus``/``jobs`` value falls back to
    the harness's request for those cases.  ``budget_source`` names the strongest
    origin actually used (``report``, ``status``, or ``report+requested`` /
    ``status+requested`` when a field fell back, or plain ``requested`` when
    nothing was read back) and ``budget_requested_fields`` lists exactly the
    cpu/thread fields kept from the request -- a requested value is never
    presented as a child read-back.
    """
    status = result.get('status') or {}
    bit, model = case.get('product_bit'), case.get('model')
    cert_mode, search_seconds, lean_seconds = None, None, None
    source = 'requested'
    # Fields whose value was taken from the harness's request rather than read
    # back from a child artifact.  The single-bit entry point records neither
    # cpus nor jobs in ``status.json``, and the word report's ``budget`` block
    # omits ``jobs`` (search/run_word.py), so those fall back to the requested
    # value and must be *labelled* as such rather than as a child read-back.
    requested_fields = []
    if result.get('kind') == 'word':
        report = result.get('report') or {}
        if report:
            budget = report.get('budget') or {}
            bit = report.get('result_width', bit)
            model = budget.get('model', model)
            cert_mode = budget.get('cert_mode', cert_mode)
            search_seconds = _sum_seconds(report.get('bits'), 'search_seconds')
            lean_seconds = _sum_seconds(report.get('bits'), 'lean_seconds')
            conflicts = budget.get('conflicts', conflicts)
            solver_seconds = budget.get('solver_seconds', solver_seconds)
            recovery_rounds = budget.get('recovery_rounds', recovery_rounds)
            for field in ('cpus', 'jobs'):
                if field in budget:
                    if field == 'cpus':
                        cpus = budget['cpus']
                    else:
                        jobs = budget['jobs']
                else:
                    requested_fields.append(field)
            source = 'report+requested' if requested_fields else 'report'
        else:
            # No word report was read back at all: neither cpu/thread field came
            # from a child artifact, so the budget is plainly the harness request.
            requested_fields = ['cpus', 'jobs']
            source = 'requested'
    else:
        if status:
            model = status.get('model', model)
            cert_mode = status.get('cert_mode', cert_mode)
            search_seconds = _search_seconds(status)
            lean_seconds = _lean_seconds(status)
            for field in ('cpus', 'jobs'):
                if field in status:
                    if field == 'cpus':
                        cpus = status['cpus']
                    else:
                        jobs = status['jobs']
                else:
                    requested_fields.append(field)
            source = 'status' if not requested_fields else 'status+requested'
        else:
            # No status was read back at all: the budget is plainly the request.
            requested_fields = ['cpus', 'jobs']
            source = 'requested'
    return {'bit': bit, 'model': model, 'cert_mode': cert_mode, 'conflicts': conflicts,
            'solver_seconds': solver_seconds, 'recovery_rounds': recovery_rounds,
            'jobs': jobs, 'cpus': cpus, 'budget_source': source,
            'budget_requested_fields': requested_fields,
            'search_seconds': search_seconds, 'lean_seconds': lean_seconds}

def _sum_seconds(bits, field):
    values = [b.get(field) for b in (bits or []) if isinstance(b.get(field), (int, float))]
    return round(sum(values), 3) if values else None

def environment_info():
    """Reproducible machine/toolchain record written with a baseline snapshot.

    The budgets are the ones the coordinator froze for the Python baseline; the
    versions are captured so a later run can tell a semantics change from a
    toolchain change.
    """
    import platform
    info = {'python': sys.version.split()[0],
            'platform': platform.platform(),
            'machine': platform.machine(),
            'os': platform.system(),
            'cpu_count': os.cpu_count(),
            'cadical': os.environ.get('CADICAL') or shutil.which('cadical'),
            'lean': os.environ.get('LEAN') or shutil.which('lean'),
            'pythonpath': os.environ.get('PYTHONPATH'),
            'pac_sat_lean_dir': os.environ.get('PAC_SAT_LEAN_DIR'),
            'affinity_engine_cpus': os.environ.get('AFFINITY_ENGINE_CPUS'),
            'threads': {k: os.environ.get(k) for k in
                        ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS')}}
    try:
        proc = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=str(REPO),
                              capture_output=True, text=True)
        info['source_sha'] = proc.stdout.strip() or None
    except Exception:
        info['source_sha'] = None
    try:
        info['ram_kib'] = os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES') // 1024
    except (ValueError, OSError, AttributeError):
        info['ram_kib'] = None
    return info


def summarise(baseline):
    classes = ('closed', 'terminal', 'budget', 'search')
    by = {c: [] for c in classes}
    for cid, rec in sorted(baseline.items()):
        if cid == '__unit__':
            continue
        closure = rec.get('closure') or ('closed' if rec.get('l2') == 'pass' else 'search')
        by.setdefault(closure, []).append(cid)
    return by

def _dim_counts(baseline, dim):
    counts = {}
    for cid, rec in baseline.items() if isinstance(baseline, dict) else []:
        if cid == '__unit__':
            continue
        counts[rec.get(dim) or 'unknown'] = counts.get(rec.get(dim) or 'unknown', 0) + 1
    return counts


def print_summary():
    if not BASELINE.is_file():
        print('[baseline-summary] no baseline.json', flush=True)
        return 1
    doc = json.loads(BASELINE.read_text())
    baseline = doc.get('cases', {})
    by = summarise(baseline)
    total = sum(len(v) for v in by.values())
    print(f'[baseline-summary] {total} classified case(s); generated {doc.get("generated")}', flush=True)
    for closure in ('closed', 'terminal', 'budget', 'search'):
        cases = by.get(closure, [])
        print(f'  closure {closure:9s} {len(cases):3d}: ' + ', '.join(cases), flush=True)
    for dim in ('search_outcome', 'proof_outcome', 'failure_stage'):
        counts = _dim_counts(baseline, dim)
        print(f'  {dim:13s} ' + ' '.join(f'{k}={v}' for k, v in sorted(counts.items())), flush=True)
    env = doc.get('environment') or {}
    if env:
        print(f'  env source_sha={env.get("source_sha")} python={env.get("python")} '
              f'cadical={env.get("cadical")}', flush=True)
    return 0


def run_search_case(case, base, certified, jobs, solver_seconds, timeout, conflicts, cpus):
    out = base / safe_id(case['id'])
    cmd = [sys.executable, str(SEARCH / 'run_with_lean.py'), str(REPO / case['aig']),
           '--out', str(out), '--model', case['model'],
           '--jobs', str(jobs), '--solver-seconds', str(solver_seconds)]
    if case.get('input_spec'):
        cmd += ['--input-spec', str(REPO / case['input_spec'])]
    else:
        cmd += ['--a-width', str(case['a_width']), '--b-width', str(case['b_width']),
                '--output-index', str(case['output_index']), '--product-bit', str(case['product_bit'])]
    if case.get('c_width') and not case.get('input_spec'):
        cmd += ['--c-width', str(case['c_width'])]
    if case.get('signed_a'):
        cmd.append('--signed-a')
    if case.get('signed_b'):
        cmd.append('--signed-b')
    if cpus:
        cmd += ['--cpus', str(cpus)]
    if conflicts is not None:
        cmd += ['--conflicts', str(conflicts)]
    if not certified:
        cmd.append('--no-cert')
    rc, timeout_hit, elapsed, tail = _exec(cmd, timeout)
    (base / (safe_id(case['id']) + '.log')).write_text(tail)
    return {'id': case['id'], 'kind': 'search', 'rc': rc, 'timeout': timeout_hit,
            'seconds': elapsed, 'status': _status(out) or _status(out / 'search'), 'tail': tail}

def run_assumed_case(case, base, certified, jobs, solver_seconds, timeout, conflicts, cpus):
    """Line B: cofactor the assumed inputs and prove ``good -> PO = bit``."""
    out = base / safe_id(case['id'])
    cmd = [sys.executable, str(SEARCH / 'run_with_lean.py'), str(REPO / case['aig']),
           '--out', str(out), '--model', case['model'],
           '--jobs', str(jobs), '--solver-seconds', str(solver_seconds),
           '--a-width', str(case['a_width']), '--b-width', str(case['b_width']),
           '--output-index', str(case['output_index']), '--product-bit', str(case['product_bit'])]
    if case.get('c_width'):
        cmd += ['--c-width', str(case['c_width'])]
    if case.get('signed_a'):
        cmd.append('--signed-a')
    if case.get('signed_b'):
        cmd.append('--signed-b')
    if case.get('signed_c'):
        cmd.append('--signed-c')
    for assume in case.get('assume', []):
        cmd += ['--assume', assume]
    if cpus:
        cmd += ['--cpus', str(cpus)]
    if conflicts is not None:
        cmd += ['--conflicts', str(conflicts)]
    if not certified:
        cmd.append('--no-cert')
    rc, timeout_hit, elapsed, tail = _exec(cmd, timeout)
    (base / (safe_id(case['id']) + '.log')).write_text(tail)
    status = _status(out)
    if certified:
        ok = rc == 0 and (status or {}).get('lean_end_to_end') == 'audited' \
            and (status or {}).get('scenario') == 'B'
    else:
        # The no-cert scenario-B front end closes the cofactor search and reports
        # external_terminal=conditional_frontend_only with cofactor_terminal=screened;
        # the one transfer query is skipped in this mode.
        ok = rc == 0 and ((status or {}).get('external_terminal') == 'screened'
                          or (status or {}).get('cofactor_terminal') == 'screened')
    return {'id': case['id'], 'kind': 'assumed', 'rc': rc, 'timeout': timeout_hit,
            'seconds': elapsed, 'status': status, 'outcome': 'pass' if ok else 'fail', 'tail': tail}

def run_word_case(case, base, certified, jobs, solver_seconds, timeout, conflicts, cpus):
    """Line C: prove every result bit of a multi-output word and aggregate."""
    out = base / safe_id(case['id'])
    cmd = [sys.executable, str(SEARCH / 'run_word.py'), str(REPO / case['aig']),
           str(REPO / case['word_spec']), '--out', str(out),
           '--model', case.get('model', 'auto'), '--jobs', str(jobs),
           '--solver-seconds', str(solver_seconds)]
    if cpus:
        cmd += ['--cpus', str(cpus)]
    if conflicts is not None:
        cmd += ['--conflicts', str(conflicts)]
    if not certified:
        cmd.append('--no-cert')
    else:
        cmd.append('--aggregate')
    rc, timeout_hit, elapsed, tail = _exec(cmd, timeout)
    (base / (safe_id(case['id']) + '.log')).write_text(tail)
    report = None
    report_path = out / 'word-report.json'
    if report_path.is_file():
        try:
            report = json.loads(report_path.read_text())
        except json.JSONDecodeError:
            report = None
    if report is None:
        ok = False
    elif certified:
        ok = bool(report.get('complete')) and (report.get('aggregate') or {}).get('status') == 'audited'
    else:
        ok = bool(report.get('complete'))
    payload = {'word_report': report}
    return {'id': case['id'], 'kind': 'word', 'rc': rc, 'timeout': timeout_hit,
            'seconds': elapsed, 'status': payload, 'report': report,
            'outcome': 'pass' if ok else 'fail', 'tail': tail}

def run_bridge_case(case, base, certified, jobs, solver_seconds, timeout, conflicts, cpus):
    """Line C bridge: close a guard/edge route and audit the prefixed modules."""
    cadical, extractor = _tools()
    out = base / safe_id(case['id'])
    search_out, root = out / 'search', out / 'root'
    cmd = [sys.executable, str(SEARCH / 'run_search.py'), str(REPO / case['aig']),
           '--a-width', str(case['a_width']), '--b-width', str(case['b_width']),
           '--output-index', str(case['output_index']), '--product-bit', str(case['product_bit']),
           '--solver', str(cadical), '--affine-extractor', str(extractor),
           '--model', case.get('model', 'auto'), '--jobs', str(jobs),
           '--seconds', str(case.get('search_seconds', solver_seconds)), '--recovery-rounds', str(case.get('recovery_rounds', 4)),
           '--refine-attempts', str(case.get('refine_attempts', 1)), '--external-only',
           '--out', str(search_out)]
    if conflicts is not None:
        cmd += ['--conflicts', str(conflicts)]
    rc, timeout_hit, elapsed, tail = _exec(cmd, timeout)
    log = tail
    status = _status(search_out)
    screened = rc == 0 and (status or {}).get('external_terminal') == 'screened'
    named = False
    if screened:
        prefix = case.get('module_prefix', 'Bit0')
        prep = [sys.executable, str(SEARCH / 'prepare_lean.py'), str(REPO / case['aig']),
                str(search_out), str(root), '--solver', str(cadical), '--module-prefix', prefix]
        rc2, to2, sec2, tail2 = _exec(prep, timeout)
        elapsed += sec2
        timeout_hit = timeout_hit or to2
        log += tail2
        leaks = ('mp.namespace', 'mp.module_name', 'PFX', 'namespace {', 'AffinityEngine.{')
        required = ('GuardBridge_*.lean', 'Select_*.lean', 'Bound_*.lean', 'CheckedEdge_*.lean')
        named = rc2 == 0 and all(list((root / prefix).glob(p)) for p in required)
        if named:
            for path in (root / prefix).glob('*.lean'):
                text = path.read_text()
                if any(tok in text for tok in leaks) or f'AffinityEngine.{prefix}.' not in text:
                    named = False
                    break
    (base / (safe_id(case['id']) + '.log')).write_text(log)
    ok = screened and named
    return {'id': case['id'], 'kind': 'bridge', 'rc': rc, 'timeout': timeout_hit,
            'seconds': elapsed, 'status': status, 'outcome': 'pass' if ok else 'fail', 'tail': log}

def run_case(case, base, certified, jobs, solver_seconds, timeout, conflicts=None, cpus=0):
    kind = case.get('kind', 'search')
    if kind == 'word':
        return run_word_case(case, base, certified, jobs, solver_seconds, timeout, conflicts, cpus)
    if kind == 'assumed':
        return run_assumed_case(case, base, certified, jobs, solver_seconds, timeout, conflicts, cpus)
    if kind == 'bridge':
        return run_bridge_case(case, base, certified, jobs, solver_seconds, timeout, conflicts, cpus)
    return run_search_case(case, base, certified, jobs, solver_seconds, timeout, conflicts, cpus)

def l2_outcome(result):
    if result['timeout']:
        return 'timeout'
    if 'outcome' in result:
        return result['outcome']
    return 'pass' if (result['status'] or {}).get('external_terminal') == 'screened' else 'fail'

def l3_outcome(result):
    if result['timeout']:
        return 'timeout'
    if 'outcome' in result:
        return result['outcome']
    return 'pass' if (result['status'] or {}).get('lean_end_to_end') == 'audited' else 'fail'

def fmt(observed, expected):
    if observed is None:
        return '-'
    if observed == 'pass' and expected == 'pass':
        return f'ok'
    if observed != 'pass' and expected == 'fail':
        return f'ok({observed})'
    return f'!!{observed}'

def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    suite = p.add_mutually_exclusive_group()
    suite.add_argument('--fast', dest='mode', action='store_const', const='fast', help='short currently-passing set (default)')
    suite.add_argument('--full', dest='mode', action='store_const', const='full', help='whole catalog including long cases')
    suite.add_argument('--hard', dest='mode', action='store_const', const='hard', help='representative long-running cases (larger timeout)')
    p.set_defaults(mode='fast')
    p.add_argument('--expected', choices=('pass', 'fail', 'all'), default='pass',
                   help='which catalog expectation set to run (default: pass)')
    p.add_argument('--layers', default=','.join(LAYERS),
                   help='comma-separated subset of l1,l2,l3 (default: all)')
    p.add_argument('--jobs', type=int, default=4, help='search worker threads per case (default: 4)')
    p.add_argument('--cpus', type=int, default=0,
                   help='confine each case (search and Lean) to at most this many CPUs (0 = AFFINITY_ENGINE_CPUS or unlimited)')
    p.add_argument('--solver-seconds', type=int, help='override the per-suite SAT budget')
    p.add_argument('--conflicts', type=int, default=None,
                   help='cap CaDiCaL conflicts per query instead of a time budget (0 = time); '
                        'default: the search default (5000000), pass 0 for the time budget')
    p.add_argument('--timeout', type=int, help='override the per-case wall-clock timeout in seconds')
    p.add_argument('--update-baseline', action='store_true', help='record observed outcomes into baseline.json')
    p.add_argument('--denominator', type=Path, metavar='PATH',
                   help='write the full catalog denominator (cases + AIG/spec hashes + exclusions) as JSON and exit')
    p.add_argument('--baseline-out', type=Path, default=None,
                   help='write the candidate baseline document here instead of tests/baseline.json '
                        '(a measurement must not overwrite the frozen baseline)')
    p.add_argument('--fresh-baseline', action='store_true',
                   help='start the candidate from the run only (do not merge the historical baseline.json)')
    p.add_argument('--l3-all', action='store_true', help='run the Lean flow for every selected case, not just l3-opted ones')
    p.add_argument('--case', action='append', default=[], help='restrict to these case ids (repeatable)')
    p.add_argument('--list', action='store_true', help='list the selected cases and exit')
    p.add_argument('--summary', action='store_true', help='print the closure classification summary from baseline.json and exit')
    p.add_argument('--keep', action='store_true', help='keep the per-run /tmp output tree')
    a = p.parse_args()
    if a.summary:
        return print_summary()
    if a.denominator is not None:
        doc = denominator(a.mode)
        a.denominator.write_text(json.dumps(doc, indent=2, sort_keys=True) + '\n')
        print(f'[denominator] wrote {a.denominator} ({doc["count"]} cases, '
              f'{len(doc["exclusions"])} exclusion(s))')
        return 0
    layers = tuple(x.strip() for x in a.layers.split(',') if x.strip())
    bad = [x for x in layers if x not in LAYERS]
    if bad:
        p.error(f'unknown layer(s): {bad}; choose from {",".join(LAYERS)}')
    if a.jobs <= 0:
        p.error('--jobs must be positive')
    defaults = SUITE_DEFAULTS[a.mode]
    solver_seconds = a.solver_seconds or defaults['solver_seconds']
    timeout = a.timeout or defaults['timeout']
    cases = build_cases(a.mode)
    chosen = select(cases, a.expected, a.mode)
    if a.case:
        wanted = set(a.case)
        chosen = [c for c in chosen if c['id'] in wanted]
        if not chosen:
            p.error(f'no selected case matches {sorted(wanted)}')
    if a.list:
        for c in sorted(chosen, key=lambda c: c['id']):
            print(f"{c['id']:34s} {expected_for(c, a.mode):4s} l3={str(c['l3']):5s} {c['tag']}")
        print(f'selected {len(chosen)} of {len(cases)} catalog cases for suite {a.mode}')
        return 0
    print(f'[suite] {a.mode}  [expected] {a.expected}  [layers] {",".join(layers)}  '
          f'[jobs] {a.jobs}  [solver-seconds] {solver_seconds}  [cases] {len(chosen)}', flush=True)
    failures = 0
    records = {}
    if 'l1' in layers:
        ok, tail = run_units()
        print(f'[l1] unit tests {"PASS" if ok else "FAIL"}', flush=True)
        if not ok:
            print(tail[-6000:])
            failures += 1
        records['__unit__'] = {'expected': 'pass', 'l1': 'pass' if ok else 'fail'}
    need_l3 = 'l3' in layers and (a.l3_all or any(c['l3'] for c in chosen))
    lean_ok, lean_reason = (True, '')
    if need_l3:
        lean_ok, lean_reason = lean_ready()
        if not lean_ok:
            print(f'[l3] unavailable: {lean_reason}', flush=True)
    base = Path(tempfile.mkdtemp(prefix=f'ae-regression-{a.mode}-', dir='/tmp'))
    print(f'[out] {base}', flush=True)
    try:
        for case in sorted(chosen, key=lambda c: c['id']):
            use_l3 = 'l3' in layers and (a.l3_all or case['l3']) and lean_ok
            if not ('l2' in layers or use_l3):
                continue
            result = run_case(case, base, certified=use_l3, jobs=a.jobs,
                              solver_seconds=solver_seconds, timeout=timeout, conflicts=a.conflicts,
                              cpus=a.cpus)
            l2 = l2_outcome(result)
            l3 = l3_outcome(result) if use_l3 else None
            expected = expected_for(case, a.mode)
            rec = {'expected': expected, 'l2': l2, 'l3': l3,
                   'seconds': result['seconds'], 'tag': case['tag'],
                   'mode': 'l3' if use_l3 else 'l2',
                   **classify_full(case, result, use_l3),
                   'meta': case_meta(case, result, solver_seconds,
                                     a.conflicts if a.conflicts is not None else 5000000,
                                     case.get('recovery_rounds', 4),
                                     cpus=a.cpus or None, jobs=a.jobs)}
            records[case['id']] = rec
            bad = expected == 'pass' and (l2 != 'pass' or (use_l3 and l3 != 'pass'))
            if expected == 'fail' and (l2 == 'pass' or (use_l3 and l3 == 'pass')):
                bad = True
            if bad:
                failures += 1
            print(f"  {case['id']:34s} {expected:4s} l2={fmt(l2, expected):11s} "
                  f"l3={fmt(l3, expected):11s} {result['seconds']:>6.1f}s {case['tag']}", flush=True)
    finally:
        if not a.keep:
            shutil.rmtree(base, ignore_errors=True)
        else:
            print(f'[keep] {base}')
    baseline = {}
    if BASELINE.is_file() and not a.fresh_baseline:
        try:
            baseline = json.loads(BASELINE.read_text()).get('cases', {})
        except json.JSONDecodeError:
            baseline = {}
    regressions, unexpected = [], []
    for cid, rec in records.items():
        prev = baseline.get(cid)
        if cid == '__unit__':
            continue
        if rec['expected'] == 'pass':
            if (rec.get('l2') and rec['l2'] != 'pass') or (rec.get('l3') and rec['l3'] != 'pass'):
                regressions.append(cid)
        if rec['expected'] == 'fail' and (rec.get('l2') == 'pass' or rec.get('l3') == 'pass'):
            unexpected.append(cid)
        if prev and prev.get('l2') == 'pass' and rec.get('l2') not in (None, 'pass'):
            if cid not in regressions:
                regressions.append(cid)
    if regressions:
        print(f'[regressions] {len(regressions)}: ' + ', '.join(regressions))
    if unexpected:
        print(f'[unexpected-closure] {len(unexpected)}: ' + ', '.join(unexpected))
    passed = sum(1 for cid, r in records.items() if cid != '__unit__' and r['expected'] == 'pass'
                 and r.get('l2') == 'pass' and (r.get('l3') in (None, 'pass')))
    print(f'[summary] {passed} passing-expected case(s) ok, {failures} failure(s)')
    if a.update_baseline:
        baseline.update({cid: rec for cid, rec in records.items()})
        doc = {'version': 1, 'generated': datetime.now().isoformat(timespec='seconds'),
               'last_suite': a.mode, 'last_expected': a.expected, 'solver_seconds': solver_seconds,
               'timeout': timeout, 'conflicts': a.conflicts, 'cpus': a.cpus, 'jobs': a.jobs,
               'environment': environment_info(), 'cases': baseline}
        target = a.baseline_out or BASELINE
        target.write_text(json.dumps(doc, indent=2, sort_keys=True) + '\n')
        print(f'[baseline] wrote {target}'
              + (' (candidate; frozen baseline untouched)' if a.baseline_out else ''))
        by = summarise(baseline)
        summary = {'version': 1, 'generated': doc['generated'],
                   'counts': {closure: len(cases) for closure, cases in by.items()},
                   'search_outcome': _dim_counts(baseline, 'search_outcome'),
                   'proof_outcome': _dim_counts(baseline, 'proof_outcome'),
                   'failure_stage': _dim_counts(baseline, 'failure_stage'),
                   'environment': doc['environment'],
                   'cases': {cid: {'closure': rec.get('closure'),
                                   'search_outcome': rec.get('search_outcome'),
                                   'proof_outcome': rec.get('proof_outcome'),
                                   'failure_stage': rec.get('failure_stage'),
                                   'failure_reason': rec.get('failure_reason'),
                                   'tag': rec.get('tag'),
                                   'meta': rec.get('meta')}
                             for cid, rec in sorted(baseline.items()) if cid != '__unit__'}}
        summary_path = (a.baseline_out.with_name('baseline_summary.json') if a.baseline_out
                        else SUMMARY)
        summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True) + '\n')
        print(f'[baseline-summary] wrote {summary_path} '
              + ' '.join(f'{c}={len(v)}' for c, v in by.items()))
    return 1 if failures else 0

if __name__ == '__main__':
    raise SystemExit(main())
