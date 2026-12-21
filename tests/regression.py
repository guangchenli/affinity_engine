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
import hashlib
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
BACKENDS = ('python', 'cpp')
# The proof-source runners (search/run_with_lean.py, search/run_word.py) refuse
# to write their output tree outside /tmp.  The harness therefore keeps every
# per-run directory under /tmp, but the *root* is selectable so an operator can
# point it at a disk-backed mount point that lives under /tmp (for example
# /tmp/ae-work on a large scratch volume) instead of the small tmpfs.  See
# docs/M5-plan.md section 5 ("16 GB tmpfs").
WORK_ROOT_ENV = 'AE_WORK_ROOT'
ARCHIVE_ROOT_ENV = 'AE_ARCHIVE_ROOT'
CPP_RUNNER_ENV = 'AE_CPP_RUNNER'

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
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def filesystem_info(path):
    """(mount_point, fstype) for the filesystem holding ``path``, or (None, None).

    Used to tell a real disk work root from the small ``/tmp`` tmpfs the plan
    warns about; it only inspects ``/proc/mounts`` and never mounts anything.
    """
    target = Path(path).resolve()
    best, best_len = (None, None), -1
    try:
        with open('/proc/mounts', encoding='utf-8') as handle:
            for line in handle:
                parts = line.split()
                if len(parts) < 3:
                    continue
                mount = parts[1].replace('\\040', ' ')
                if mount != '/' and str(target).startswith(mount.rstrip('/') + '/'):
                    candidate = mount
                elif str(target) == mount or mount == '/':
                    candidate = mount
                else:
                    continue
                if len(candidate) > best_len:
                    best, best_len = (candidate, parts[2]), len(candidate)
    except OSError:
        pass
    return best


def runner_cmd(backend, script, args):
    """Command prefix for a proof runner under the selected backend.

    ``python`` runs the reference implementation in ``search/``.  ``cpp`` selects
    the P1 C++ driver named by ``AE_CPP_RUNNER`` (default
    ``cpp/build/affinity-run``); the driver receives the reference script name as
    its first argument so both implementations share the harness argument
    grammar.  This is a forward-looking protocol hook -- P0 only freezes it and
    the Python backend is the one actually exercised.
    """
    if backend == 'python':
        return [sys.executable, str(SEARCH / script), *args]
    exe = os.environ.get(CPP_RUNNER_ENV) or str(REPO / 'cpp' / 'build' / 'affinity-run')
    if not Path(exe).is_file():
        raise SystemExit(f'[backend cpp] {CPP_RUNNER_ENV} is not set and {exe} does not exist; '
                         'build the P1 C++ driver or choose --backend python')
    return [exe, script, *args]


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
    if kind == 'bridge':
        bridge = result.get('bridge') or {}
        if not use_l3:
            return 'solver_only' if bridge.get('named') else 'none'
        if not bridge.get('named'):
            return 'none'
        return 'audited' if bridge.get('audited') else 'audit_failed'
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
    if result.get('kind') == 'bridge':
        bridge = result.get('bridge') or {}
        if not bridge.get('screened'):
            return 'search', 'the guard/edge route did not close'
        if not bridge.get('named'):
            return 'emit', 'the prefixed bridge modules failed the naming contract'
        if bridge.get('audited') is False:
            return 'lean', 'the independent Lean audit did not close'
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

def runner_versions():
    """First version line of each external runner/tool, for the frozen record."""
    def first_line(cmd):
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
        except (OSError, subprocess.SubprocessError):
            return None
        text = (proc.stdout or '') + (proc.stderr or '')
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        return lines[0] if lines else None
    versions = {'python': sys.version.split()[0]}
    lean = os.environ.get('LEAN') or shutil.which('lean')
    if lean:
        versions['lean'] = first_line([lean, '--version'])
    cadical = os.environ.get('CADICAL') or shutil.which('cadical')
    if cadical:
        versions['cadical'] = first_line([cadical, '--version'])
    return versions


def environment_info(backend='python', work_root=None, archive_root=None):
    """Reproducible machine/toolchain record written with a baseline snapshot.

    The budgets are the ones the coordinator froze for the Python baseline; the
    versions are captured so a later run can tell a semantics change from a
    toolchain change.  The selected backend and the (verified) filesystem of the
    work and archive roots are recorded so a tmpfs work root can be told apart
    from a disk mount.
    """
    import platform
    info = {'python': sys.version.split()[0],
            'platform': platform.platform(),
            'machine': platform.machine(),
            'os': platform.system(),
            'cpu_count': os.cpu_count(),
            'backend': backend,
            'cadical': os.environ.get('CADICAL') or shutil.which('cadical'),
            'lean': os.environ.get('LEAN') or shutil.which('lean'),
            'cpp_runner': os.environ.get(CPP_RUNNER_ENV),
            'pythonpath': os.environ.get('PYTHONPATH'),
            'pac_sat_lean_dir': os.environ.get('PAC_SAT_LEAN_DIR'),
            'affinity_engine_cpus': os.environ.get('AFFINITY_ENGINE_CPUS'),
            'runner_versions': runner_versions(),
            'threads': {k: os.environ.get(k) for k in
                        ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS')}}
    for label, root in (('work_root', work_root), ('archive_root', archive_root)):
        if root is not None:
            mount, fstype = filesystem_info(root)
            info[label] = {'path': str(root), 'mount': mount, 'fstype': fstype}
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


def run_search_case(case, base, backend, certified, jobs, solver_seconds, timeout, conflicts, cpus):
    out = base / safe_id(case['id'])
    args = [str(REPO / case['aig']),
            '--out', str(out), '--model', case['model'],
            '--jobs', str(jobs), '--solver-seconds', str(solver_seconds)]
    if case.get('input_spec'):
        args += ['--input-spec', str(REPO / case['input_spec'])]
    else:
        args += ['--a-width', str(case['a_width']), '--b-width', str(case['b_width']),
                 '--output-index', str(case['output_index']), '--product-bit', str(case['product_bit'])]
    if case.get('c_width') and not case.get('input_spec'):
        args += ['--c-width', str(case['c_width'])]
    if case.get('signed_a'):
        args.append('--signed-a')
    if case.get('signed_b'):
        args.append('--signed-b')
    if cpus:
        args += ['--cpus', str(cpus)]
    if conflicts is not None:
        args += ['--conflicts', str(conflicts)]
    if not certified:
        args.append('--no-cert')
    rc, timeout_hit, elapsed, tail = _exec(runner_cmd(backend, 'run_with_lean.py', args), timeout)
    (base / (safe_id(case['id']) + '.log')).write_text(tail)
    return {'id': case['id'], 'kind': 'search', 'rc': rc, 'timeout': timeout_hit,
            'seconds': elapsed, 'out': str(out),
            'status': _status(out) or _status(out / 'search'), 'tail': tail}

def run_assumed_case(case, base, backend, certified, jobs, solver_seconds, timeout, conflicts, cpus):
    """Line B: cofactor the assumed inputs and prove ``good -> PO = bit``."""
    out = base / safe_id(case['id'])
    args = [str(REPO / case['aig']),
            '--out', str(out), '--model', case['model'],
            '--jobs', str(jobs), '--solver-seconds', str(solver_seconds),
            '--a-width', str(case['a_width']), '--b-width', str(case['b_width']),
            '--output-index', str(case['output_index']), '--product-bit', str(case['product_bit'])]
    if case.get('c_width'):
        args += ['--c-width', str(case['c_width'])]
    if case.get('signed_a'):
        args.append('--signed-a')
    if case.get('signed_b'):
        args.append('--signed-b')
    if case.get('signed_c'):
        args.append('--signed-c')
    for assume in case.get('assume', []):
        args += ['--assume', assume]
    if cpus:
        args += ['--cpus', str(cpus)]
    if conflicts is not None:
        args += ['--conflicts', str(conflicts)]
    if not certified:
        args.append('--no-cert')
    rc, timeout_hit, elapsed, tail = _exec(runner_cmd(backend, 'run_with_lean.py', args), timeout)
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
            'seconds': elapsed, 'status': status, 'out': str(out),
            'outcome': 'pass' if ok else 'fail', 'tail': tail}

def run_word_case(case, base, backend, certified, jobs, solver_seconds, timeout, conflicts, cpus):
    """Line C: prove every result bit of a multi-output word and aggregate."""
    out = base / safe_id(case['id'])
    args = [str(REPO / case['aig']),
            str(REPO / case['word_spec']), '--out', str(out),
            '--model', case.get('model', 'auto'), '--jobs', str(jobs),
            '--solver-seconds', str(solver_seconds)]
    if cpus:
        args += ['--cpus', str(cpus)]
    if conflicts is not None:
        args += ['--conflicts', str(conflicts)]
    if not certified:
        args.append('--no-cert')
    else:
        args.append('--aggregate')
    rc, timeout_hit, elapsed, tail = _exec(runner_cmd(backend, 'run_word.py', args), timeout)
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
            'seconds': elapsed, 'status': payload, 'out': str(out), 'report': report,
            'outcome': 'pass' if ok else 'fail', 'tail': tail}

BRIDGE_LEAKS = ('mp.namespace', 'mp.module_name', 'PFX', 'namespace {', 'AffinityEngine.{')
BRIDGE_REQUIRED = ('GuardBridge_*.lean', 'Select_*.lean', 'Bound_*.lean', 'CheckedEdge_*.lean')


def bridge_search(case, out, backend, jobs, solver_seconds, timeout, conflicts):
    """Stage 1: close the guard/edge route with an external-only (no-cert) search."""
    cadical, extractor = _tools()
    search_out = out / 'search'
    args = [str(REPO / case['aig']),
            '--a-width', str(case['a_width']), '--b-width', str(case['b_width']),
            '--output-index', str(case['output_index']), '--product-bit', str(case['product_bit']),
            '--solver', str(cadical), '--affine-extractor', str(extractor),
            '--model', case.get('model', 'auto'), '--jobs', str(jobs),
            '--seconds', str(case.get('search_seconds', solver_seconds)),
            '--recovery-rounds', str(case.get('recovery_rounds', 4)),
            '--refine-attempts', str(case.get('refine_attempts', 1)), '--external-only',
            '--out', str(search_out)]
    if conflicts is not None:
        args += ['--conflicts', str(conflicts)]
    rc, timeout_hit, elapsed, tail = _exec(runner_cmd(backend, 'run_search.py', args), timeout)
    status = _status(search_out)
    screened = rc == 0 and (status or {}).get('external_terminal') == 'screened'
    return {'rc': rc, 'timeout': timeout_hit, 'seconds': elapsed, 'tail': tail,
            'search_out': search_out, 'status': status, 'screened': screened}


def bridge_prefix_check(case, out, backend, search_out, timeout):
    """Stage 2: emit the prefixed modules and check the guard/edge naming contract."""
    cadical, _ = _tools()
    prefix = case.get('module_prefix', 'Bit0')
    root = out / 'root'
    args = [str(REPO / case['aig']), str(search_out), str(root),
            '--solver', str(cadical), '--module-prefix', prefix]
    rc, timeout_hit, elapsed, tail = _exec(runner_cmd(backend, 'prepare_lean.py', args), timeout)
    named = rc == 0 and all(list((root / prefix).glob(p)) for p in BRIDGE_REQUIRED)
    if named:
        for path in (root / prefix).glob('*.lean'):
            text = path.read_text()
            if any(tok in text for tok in BRIDGE_LEAKS) or f'AffinityEngine.{prefix}.' not in text:
                named = False
                break
    return {'rc': rc, 'timeout': timeout_hit, 'seconds': elapsed, 'tail': tail,
            'root': root, 'prefix': prefix, 'named': named}


def _lean_paths():
    """The --lean-path list run_with_lean.py derives from the bundled toolchain."""
    lake = Path(os.environ['PAC_SAT_LEAN_DIR']) if os.environ.get('PAC_SAT_LEAN_DIR') else REPO / 'toolchain'
    core = lake / '.lake' / 'build' / 'lib' / 'lean'
    packages = sorted(Path(x) for x in
                      (lake / '.lake' / 'packages').glob('*/.lake/build/lib/lean'))
    return [REPO / 'lean-foundation', core, *packages]


def bridge_lean_audit(case, root, prefix, replay, backend, jobs, cpus, lean_seconds, timeout):
    """Stage 3: compile, import and independently audit the prefixed bridge modules.

    The naming check in :func:`bridge_prefix_check` only reads the emitted text.
    This stage drives ``lean_build_graph.py`` over the prefixed ``build-manifest``
    so the guard/edge route is actually kernel-checked under the ``Bit0`` prefix,
    matching how the single-bit and word paths are audited.
    """
    prefixed = root.joinpath(*prefix.split('.')) if prefix else root
    manifest_path = prefixed / 'build-manifest.json'
    if not manifest_path.is_file():
        return {'audited': False, 'seconds': 0.0, 'timeout': False,
                'tail': f'no build-manifest.json under {prefixed}', 'audit': None}
    manifest = json.loads(manifest_path.read_text())
    lean = os.environ.get('LEAN') or shutil.which('lean')
    if lean is None:
        return {'audited': False, 'seconds': 0.0, 'timeout': False,
                'tail': 'the Lean executable is not on PATH', 'audit': None}
    replay.mkdir(parents=True, exist_ok=True)
    args = [str(manifest['entry']), '--roots', *[str(r) for r in manifest['roots']],
            '--lean', str(Path(lean).absolute()),
            '--oleans', str(replay / 'oleans'), '--logs', str(replay / 'lean-audit'),
            '--audit', str(manifest['audit_theorem']),
            '--jobs', str(jobs), '--cpus', str(cpus or 0), '--seconds', str(lean_seconds)]
    for path in _lean_paths():
        args += ['--lean-path', str(path)]
    rc, timeout_hit, elapsed, tail = _exec(runner_cmd(backend, 'lean_build_graph.py', args), timeout)
    audit = replay / 'lean-audit' / 'index.json'
    audited = False
    if rc in (0, 2) and audit.is_file():
        try:
            audited = bool(json.loads(audit.read_text()).get('independently_audited'))
        except json.JSONDecodeError:
            audited = False
    return {'audited': audited, 'seconds': elapsed, 'timeout': timeout_hit, 'tail': tail,
            'audit': str(audit) if audit.is_file() else None}


def run_bridge_case(case, base, backend, certified, jobs, solver_seconds, timeout, conflicts, cpus,
                    lean_seconds=225):
    """Line C bridge: search, prefix naming check, and (certified) a real Lean audit.

    The three stages are separate so the no-cert layer records exactly the search
    plus the naming contract, while the certified layer additionally compiles,
    imports and audits the prefixed modules.
    """
    out = base / safe_id(case['id'])
    out.mkdir(parents=True, exist_ok=True)
    search = bridge_search(case, out, backend, jobs, solver_seconds, timeout, conflicts)
    elapsed, timeout_hit, log = search['seconds'], search['timeout'], search['tail']
    named, audited, prefix_info = False, None, None
    if search['screened']:
        prefix_info = bridge_prefix_check(case, out, backend, search['search_out'], timeout)
        elapsed += prefix_info['seconds']
        timeout_hit = timeout_hit or prefix_info['timeout']
        log += prefix_info['tail']
        named = prefix_info['named']
    if certified and named:
        audited_info = bridge_lean_audit(case, prefix_info['root'], prefix_info['prefix'],
                                          out / 'replay', backend, jobs, cpus, lean_seconds, timeout)
        elapsed += audited_info['seconds']
        timeout_hit = timeout_hit or audited_info['timeout']
        log += audited_info['tail']
        audited = audited_info['audited']
    (base / (safe_id(case['id']) + '.log')).write_text(log)
    if certified:
        ok = search['screened'] and named and bool(audited)
    else:
        ok = search['screened'] and named
    return {'id': case['id'], 'kind': 'bridge', 'rc': search['rc'], 'timeout': timeout_hit,
            'seconds': elapsed, 'status': search['status'], 'out': str(out),
            'outcome': 'pass' if ok else 'fail', 'tail': log,
            'bridge': {'screened': search['screened'], 'named': named, 'audited': audited}}

def run_case(case, base, backend, certified, jobs, solver_seconds, timeout, conflicts=None, cpus=0):
    kind = case.get('kind', 'search')
    if kind == 'word':
        return run_word_case(case, base, backend, certified, jobs, solver_seconds, timeout, conflicts, cpus)
    if kind == 'assumed':
        return run_assumed_case(case, base, backend, certified, jobs, solver_seconds, timeout, conflicts, cpus)
    if kind == 'bridge':
        return run_bridge_case(case, base, backend, certified, jobs, solver_seconds, timeout, conflicts, cpus)
    return run_search_case(case, base, backend, certified, jobs, solver_seconds, timeout, conflicts, cpus)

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


def case_evidence(case, result, use_l3):
    """Required evidence files for a case and the ones that are missing/invalid.

    The strict summary treats a case whose expectation is ``pass`` but whose
    primary artifact (or, at l3, independently audited index) is absent as a
    failure rather than a silent non-result.
    """
    out = Path(result['out']) if result.get('out') else None
    if out is None:
        return [], ['no output directory recorded']
    kind = case.get('kind', 'search')
    status = result.get('status') or {}
    bridge = result.get('bridge') or {}
    required = []
    index = None
    if kind == 'word':
        required.append(out / 'word-report.json')
        index = out / 'aggregate-logs' / 'index.json'
    elif kind == 'bridge':
        required.append(out / 'search' / 'status.json')
        if bridge.get('audit'):
            index = Path(bridge['audit'])
    else:
        primary = out / 'status.json'
        if not primary.is_file() and (out / 'search' / 'status.json').is_file():
            primary = out / 'search' / 'status.json'
        required.append(primary)
        if status.get('lean_audit'):
            index = Path(status['lean_audit'])
    missing = [str(p) for p in required if not p.is_file()]
    if use_l3:
        if index is None or not Path(index).is_file():
            missing.append('audit-index')
        else:
            try:
                if not json.loads(Path(index).read_text()).get('independently_audited'):
                    missing.append('audit-index not independently audited')
            except (json.JSONDecodeError, OSError):
                missing.append('audit-index unreadable')
    return [str(p) for p in required], missing


def archive_case(case, base, result, archive_root, layer):
    """Copy a case's evidence tree to ``archive_root``, verify it, then free the tmpfs.

    The plan asks for per-case archive-and-cleanup so the small 16 GB tmpfs never
    holds more than the case in flight: after the run the whole output tree and
    the run log are copied to a persistent directory, every copied file is
    re-hashed, and only then is the temporary tree removed.
    """
    cid = safe_id(case['id'])
    out = Path(result['out'])
    dest = archive_root / layer / cid
    dest.mkdir(parents=True, exist_ok=True)
    files = []
    if out.is_dir():
        for path in sorted(out.rglob('*')):
            if path.is_file():
                rel = path.relative_to(out)
                target = dest / 'out' / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, target)
                files.append({'path': str(Path('out') / rel), 'bytes': target.stat().st_size,
                              'sha256': sha256_file(target)})
    log = base / (cid + '.log')
    if log.is_file():
        shutil.copy2(log, dest / 'run.log')
        files.append({'path': 'run.log', 'bytes': (dest / 'run.log').stat().st_size,
                      'sha256': sha256_file(dest / 'run.log')})
    corrupt = [f['path'] for f in files if sha256_file(dest / f['path']) != f['sha256']]
    if corrupt:
        raise RuntimeError(f'archive verification failed for {case["id"]}: {corrupt}')
    manifest = {'id': case['id'], 'kind': case.get('kind', 'search'), 'layer': layer,
                'files': files, 'file_count': len(files),
                'bytes': sum(f['bytes'] for f in files)}
    (dest / 'archive-manifest.json').write_text(json.dumps(manifest, indent=2, sort_keys=True) + '\n')
    shutil.rmtree(out, ignore_errors=True)
    log.unlink(missing_ok=True)
    return str(dest)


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
    p.add_argument('--backend', choices=BACKENDS, default='python',
                   help='proof runner backend (default: python; cpp selects the P1 C++ driver)')
    p.add_argument('--work-root', type=Path, metavar='PATH',
                   help=f'per-run root; must live under /tmp because the proof runners refuse to '
                        f'write outside it (default: ${WORK_ROOT_ENV} or /tmp). Point it at a '
                        f'disk-backed mount such as /tmp/ae-work to avoid the small tmpfs.')
    p.add_argument('--archive-root', type=Path, metavar='PATH',
                   help=f'archive and verify each case evidence tree here, then free the work tree '
                        f'(default: ${ARCHIVE_ROOT_ENV} or none)')
    p.add_argument('--strict', action='store_true',
                   help='count a passing-expected case whose required evidence (status/report and, '
                        'at l3, the independently audited index) is missing as a failure')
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
    work_root = Path(a.work_root or os.environ.get(WORK_ROOT_ENV) or '/tmp').resolve()
    if not work_root.is_relative_to('/tmp'):
        p.error('--work-root must live under /tmp: the proof runners (run_with_lean.py, '
                'run_word.py) refuse to write their output tree elsewhere. Use a disk-backed '
                f'mount point under /tmp such as /tmp/ae-work, got {work_root}')
    work_root.mkdir(parents=True, exist_ok=True)
    archive_root = a.archive_root or (Path(os.environ[ARCHIVE_ROOT_ENV])
                                      if os.environ.get(ARCHIVE_ROOT_ENV) else None)
    if archive_root is not None:
        archive_root = Path(archive_root).resolve()
        archive_root.mkdir(parents=True, exist_ok=True)
    if a.backend == 'cpp':
        cpp = os.environ.get(CPP_RUNNER_ENV) or str(REPO / 'cpp' / 'build' / 'affinity-run')
        if not Path(cpp).is_file():
            p.error(f'--backend cpp needs {CPP_RUNNER_ENV} or {cpp}; '
                    'build the P1 C++ driver or use --backend python')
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
    work_mount, work_fstype = filesystem_info(work_root)
    print(f'[suite] {a.mode}  [expected] {a.expected}  [layers] {",".join(layers)}  '
          f'[backend] {a.backend}  [jobs] {a.jobs}  [solver-seconds] {solver_seconds}  '
          f'[cases] {len(chosen)}', flush=True)
    print(f'[work-root] {work_root} (mount {work_mount}, {work_fstype})'
          + (f'  [archive-root] {archive_root}' if archive_root else ''), flush=True)
    if work_fstype == 'tmpfs':
        print('[work-root] warning: the work root is on tmpfs; use a disk-backed --work-root '
              'under /tmp for the long runs (docs/M5-plan.md section 5)', flush=True)
    failures = 0
    records = {}
    missing_evidence = {}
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
    base = Path(tempfile.mkdtemp(prefix=f'ae-regression-{a.backend}-{a.mode}-', dir=str(work_root)))
    print(f'[out] {base}', flush=True)
    try:
        for case in sorted(chosen, key=lambda c: c['id']):
            use_l3 = 'l3' in layers and (a.l3_all or case['l3']) and lean_ok
            if not ('l2' in layers or use_l3):
                continue
            layer = 'l3' if use_l3 else 'l2'
            case_base = base / layer
            case_base.mkdir(parents=True, exist_ok=True)
            result = run_case(case, case_base, a.backend, certified=use_l3, jobs=a.jobs,
                              solver_seconds=solver_seconds, timeout=timeout, conflicts=a.conflicts,
                              cpus=a.cpus)
            l2 = l2_outcome(result)
            l3 = l3_outcome(result) if use_l3 else None
            expected = expected_for(case, a.mode)
            _, missing = case_evidence(case, result, use_l3)
            rec = {'expected': expected, 'l2': l2, 'l3': l3,
                   'seconds': result['seconds'], 'tag': case['tag'], 'backend': a.backend,
                   'mode': layer, 'evidence_missing': missing,
                   **classify_full(case, result, use_l3),
                   'meta': case_meta(case, result, solver_seconds,
                                     a.conflicts if a.conflicts is not None else 5000000,
                                     case.get('recovery_rounds', 4),
                                     cpus=a.cpus or None, jobs=a.jobs)}
            records[case['id']] = rec
            bad = expected == 'pass' and (l2 != 'pass' or (use_l3 and l3 != 'pass'))
            if expected == 'fail' and (l2 == 'pass' or (use_l3 and l3 == 'pass')):
                bad = True
            if a.strict and expected == 'pass' and missing:
                bad = True
                missing_evidence[case['id']] = missing
            if bad:
                failures += 1
            print(f"  {case['id']:34s} {expected:4s} l2={fmt(l2, expected):11s} "
                  f"l3={fmt(l3, expected):11s} {result['seconds']:>6.1f}s {case['tag']}", flush=True)
            if archive_root is not None:
                try:
                    rec['archive'] = archive_case(case, case_base, result, archive_root, layer)
                except RuntimeError as exc:
                    print(f'  [archive-error] {case["id"]}: {exc}', flush=True)
                    failures += 1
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
    if missing_evidence:
        print(f'[missing-evidence] {len(missing_evidence)} strict failure(s):')
        for cid, miss in sorted(missing_evidence.items()):
            print(f'    {cid}: ' + '; '.join(miss))
    passed = sum(1 for cid, r in records.items() if cid != '__unit__' and r['expected'] == 'pass'
                 and r.get('l2') == 'pass' and (r.get('l3') in (None, 'pass')))
    print(f'[summary] {passed} passing-expected case(s) ok, {failures} failure(s)'
          + (f', {len(missing_evidence)} missing-evidence' if missing_evidence else ''))
    if a.update_baseline:
        baseline.update({cid: rec for cid, rec in records.items()})
        doc = {'version': 1, 'generated': datetime.now().isoformat(timespec='seconds'),
               'last_suite': a.mode, 'last_expected': a.expected, 'solver_seconds': solver_seconds,
               'timeout': timeout, 'conflicts': a.conflicts, 'cpus': a.cpus, 'jobs': a.jobs,
               'backend': a.backend, 'strict': a.strict,
               'work_root': str(work_root),
               'archive_root': str(archive_root) if archive_root else None,
               'environment': environment_info(a.backend, work_root, archive_root),
               'cases': baseline}
        target = a.baseline_out or BASELINE
        target.write_text(json.dumps(doc, indent=2, sort_keys=True) + '\n')
        print(f'[baseline] wrote {target}'
              + (' (candidate; frozen baseline untouched)' if a.baseline_out else ''))
        by = summarise(baseline)
        summary = {'version': 1, 'generated': doc['generated'],
                   'counts': {closure: len(cases_) for closure, cases_ in by.items()},
                   'search_outcome': _dim_counts(baseline, 'search_outcome'),
                   'proof_outcome': _dim_counts(baseline, 'proof_outcome'),
                   'failure_stage': _dim_counts(baseline, 'failure_stage'),
                   'missing_evidence': missing_evidence,
                   'environment': doc['environment'],
                   'cases': {cid: {'closure': rec.get('closure'),
                                   'search_outcome': rec.get('search_outcome'),
                                   'proof_outcome': rec.get('proof_outcome'),
                                   'failure_stage': rec.get('failure_stage'),
                                   'failure_reason': rec.get('failure_reason'),
                                   'tag': rec.get('tag'),
                                   'backend': rec.get('backend'),
                                   'evidence_missing': rec.get('evidence_missing'),
                                   'archive': rec.get('archive'),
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
