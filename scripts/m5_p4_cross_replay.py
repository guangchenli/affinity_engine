#!/usr/bin/env python3
"""M5 P4.8 cross-replay: Python/C++ generation over the ported branches.

For each requested case this runs the frozen Python reference pipeline
(``run_with_lean.py``: search + Python proof generation + independent Lean
audit), regenerates the *ported* proof-source modules with the C++ ``ae-emit``
driver, checks the C++ modules match the reference byte for byte (modulo the
output directory) and independently compiles the C++-generated sub-chain.

The four named cases of the plan are enumerated so the report records, for every
``search x generation`` combination, whether it ran and where it diverged.  The
C++ generation backend covers the 4.1/4.2 branches (screen_rup,
emit_screened_lrat, emit_frontier_bound, emit_weighted_chain,
emit_terminal_bound, emit_edge_composition), the 4.3 edge bounds
(emit_edge_bound / emit_direct_chain), the 4.4 guard selectors / bridge
(emit_guard_selectors / emit_guard_bridge), the 4.5 rows (emit_row_aliases /
emit_booth_math / emit_math_join), the 4.6 cofactor transfer / conditional
top (emit_cofactor_transfer) and whole-word aggregate (emit_word_aggregate) and
the 4.7 proof-source drivers (prepare_lean / prepare_lean_assumed, exercised by
``tests/schema/test_cpp_emit.py``; ``run_with_lean`` / ``run_word`` are exercised
by ``tests/schema/test_cpp_run.py``).  Every enumerated case is now ported.

Usage:
    PAC_SAT_LEAN_DIR=... LEAN=/usr/bin/lean \
        python3 scripts/m5_p4_cross_replay.py --all --out /tmp/opencode/p4-xreplay
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / 'search'))

from emit_screened_lrat import leaf_name  # noqa: E402

CASES = {
    'irr-simple-1x1-b0': dict(
        aig='examples/unsigned_irregular_shape/simple-1x1.aig',
        args=['--a-width', '1', '--b-width', '1', '--product-bit', '0',
              '--output-index', '0', '--model', 'simple', '--solver-seconds', '4'],
        ported=True),
    'fixed-simple-4x3-a0-b5': dict(
        aig='examples/fixed_bits/and-4x3-a0fixed.aig',
        args=['--input-spec', 'examples/fixed_bits/spec-a0fixed.json', '--model', 'simple',
              '--solver-seconds', '8'],
        ported=True),
    'bridge-radix8-area-high-b63': dict(
        aig='examples/unsigned_mult_partial_out/radix8-area-high.aig',
        args=['--a-width', '32', '--b-width', '32', '--product-bit', '63',
              '--output-index', '0', '--model', 'auto', '--module-prefix', 'Bit0'],
        module_prefix='Bit0', ported=True),
    'm4-signed-assumed-2x2-c2': dict(
        aig='examples/signed_mac/signed-mac-2x2-c2.aig',
        args=['--a-width', '2', '--b-width', '2', '--c-width', '2', '--product-bit', '4',
              '--output-index', '0', '--model', 'simple', '--signed-a', '--signed-b',
              '--signed-c', '--assume', 'a:0=0', '--solver-seconds', '24'],
        ported=True),
    'word-u-2x2-c3-order': dict(
        aig='examples/word/word-u-2x2-c3-order.aig',
        spec='examples/word/word-u-2x2-c3-order.spec.json',
        kind='word', ported=True),
}


def ae_emit():
    p = os.environ.get('AE_EMIT')
    if p and Path(p).exists():
        return Path(p)
    cand = REPO / 'build' / 'cpp' / 'ae-emit'
    return cand if cand.exists() else None


def lean_ok():
    base = Path(os.environ.get('PAC_SAT_LEAN_DIR', REPO / 'toolchain'))
    return (base / '.lake' / 'build' / 'lib' / 'lean' / 'PacSat.olean').exists()


def lean_path_entries():
    base = Path(os.environ.get('PAC_SAT_LEAN_DIR', REPO / 'toolchain'))
    entries = [REPO / 'lean-foundation', base / '.lake' / 'build' / 'lib' / 'lean']
    entries += sorted(p for p in (base / '.lake' / 'packages').glob('*/.lake/build/lib/lean'))
    return [str(e) for e in entries]


def lean_path():
    return ':'.join(lean_path_entries())


def run_reference(case, work):
    run_dir = work / 'reference'
    # A completed reference may be pre-seeded (for example the audited bridge run
    # produced for the AE_BRIDGE_RUN gate); reuse it rather than spending the
    # single-core budget re-running the identical pipeline.
    if (run_dir / 'lean-audit' / 'index.json').is_file() and (run_dir / 'proof-source').exists():
        return run_dir.resolve(), True, 'reused completed reference'
    env = {**os.environ, 'AFFINITY_ENGINE_CPUS': '1'}
    if case.get('kind') == 'word':
        proc = subprocess.run([sys.executable, str(REPO / 'search' / 'run_word.py'),
                               str(REPO / case['aig']), str(REPO / case['spec']),
                               '--out', str(run_dir), '--model', 'simple',
                               '--jobs', '1', '--cpus', '1', '--solver-seconds', '8',
                               '--aggregate'], env=env, capture_output=True, text=True, timeout=3600)
    else:
        proc = subprocess.run([sys.executable, str(REPO / 'search' / 'run_with_lean.py'),
                               str(REPO / case['aig']), *case['args'], '--out', str(run_dir),
                               '--jobs', '1', '--cpus', '1'], env=env, capture_output=True, text=True,
                              timeout=1800)
    return run_dir, proc.returncode == 0, proc.stderr[-400:]


def _moddir(out, prefix):
    return out / Path(*prefix.split('.')) if prefix else out


def cpp_generate(case, run_dir, work):
    """Regenerate the ported modules with ae-emit; return (out_dir, modules, audit)."""
    ae = ae_emit()
    prefix = case.get('module_prefix', '')
    out = work / 'cpp-source'
    out.mkdir()
    evidence = run_dir / 'search'
    reference = run_dir / 'proof-source'
    base = (reference / prefix) if prefix else reference
    md = _moddir(out, prefix)
    md.mkdir(parents=True, exist_ok=True)
    pre = ['--module-prefix', prefix] if prefix else []
    leaf = next(p.stem for p in sorted(base.glob('Run_*.lean')) if 'candidate' in p.name)
    subprocess.run([str(ae), 'screened-lrat', str(evidence / 'terminal' / 'candidate-0'), str(out),
                    str(base / 'original-source.hex'), *pre], check=True, capture_output=True)
    subprocess.run([str(ae), 'frontier-bound', str(REPO / case['aig']), str(evidence / 'frontier'),
                    str(md / 'FreshRawInput.lean'), *pre], check=True, capture_output=True)
    # 4.3: the per-edge typed bounds and the composed CheckedEdge modules.
    subprocess.run([str(ae), 'direct-chain', str(base / 'direct-paths.json'),
                    str(evidence / 'frontier' / 'weighted-frontiers.json'), str(out),
                    str(evidence / 'frontier' / 'affine.jsonl'),
                    str(evidence / 'frontier' / 'affine-four.jsonl'), *pre],
                   check=True, capture_output=True)
    # 4.4: the guard selectors and the composed bridge, when the case has an
    # endpoint refinement.
    guard = []
    idx = evidence / 'endpoint' / 'index.json'
    if idx.exists():
        for ep in json.loads(idx.read_text())['attempts']:
            if ep['status'] != 'screened':
                continue
            refinement = evidence / 'endpoint' / ep['path']
            subprocess.run([str(ae), 'guard-selectors', str(refinement),
                            str(out), str(evidence / 'frontier' / 'affine.jsonl'),
                            str(evidence / 'frontier' / 'affine-four.jsonl'), *pre],
                           check=True, capture_output=True)
            # The endpoint refinement bounds (prepare_lean.py generate step).
            for rec in sorted(refinement.rglob('receipt.json')):
                x = json.loads(rec.read_text())
                if x.get('status') == 'rup_checked' and 'comparison' in x:
                    nm = leaf_name(rec.parent)
                    mod = 'Bound_' + nm[len('Run_'):]
                    subprocess.run([str(ae), 'edge-bound', str(rec.parent), nm,
                                    str(md / (mod + '.lean')),
                                    str(evidence / 'frontier' / 'affine.jsonl'),
                                    str(evidence / 'frontier' / 'affine-four.jsonl'), *pre],
                                   check=True, capture_output=True)
            name = 'GuardBridge_' + ep['path'].replace('-', '_')
            subprocess.run([str(ae), 'guard-bridge', str(evidence), str(md / (name + '.lean')),
                            '--endpoint-path', ep['path'], '--frontier-module', 'FreshRawInput', *pre],
                           check=True, capture_output=True)
    subprocess.run([str(ae), 'terminal-bound', str(evidence / 'terminal' / 'candidate-0'),
                    str(evidence / 'frontier' / 'weighted-frontiers.json'), leaf,
                    str(md / 'RawTerminal.lean'), *pre], check=True, capture_output=True)
    subprocess.run([str(ae), 'weighted-chain', str(evidence), str(md / 'WeightedChain.lean'), *pre],
                   check=True, capture_output=True)
    # Every checked receipt still needs its screened-LRAT leaf (the ``Run_*``
    # modules the typed bounds import), exactly as prepare_lean.py enumerates them.
    for root in (evidence / 'edges', evidence / 'endpoint'):
        if not root.exists():
            continue
        for rec_path in sorted(root.rglob('receipt.json')):
            if json.loads(rec_path.read_text()).get('status') != 'rup_checked':
                continue
            subprocess.run([str(ae), 'screened-lrat', str(rec_path.parent), str(out),
                            str(base / 'original-source.hex'), *pre],
                           check=True, capture_output=True)
    # 4.5: the row/word generators (row aliases, Booth rows, the InputSpec join).
    extra_modules = []
    extra_mismatches = []
    summary = json.loads((evidence / 'frontier' / 'summary.json').read_text())
    model = summary.get('model', 'radix8')
    ms = summary.get('math_sign_rows', [])
    pdirs = list(Path(*prefix.split('.')).parts) if prefix else []
    # ``emit_row_aliases`` (like the Python reference) applies the module prefix
    # itself, so it takes the unprefixed rows root; ``emit_booth_math`` and
    # ``emit_math_join`` write into the already-prefixed directory.
    rows_root = out / 'rows'
    rows_ref = reference / 'rows' / Path(*pdirs) if pdirs else reference / 'rows'
    # The rows root is always unprefixed; ``row-aliases`` applies the prefix
    # itself (``emit_row_aliases.py`` writes under ``mp.prefixed_dir(out, P)``),
    # while ``booth-math`` / ``math-join`` write directly into the already
    # prefixed directory.  prepare_lean.py passes ``out/'rows'`` to the former
    # and ``mp.prefixed_dir(out/'rows', P)`` to the latter; mirror that exactly.
    rows_root = out / 'rows'
    rows_out = rows_root / Path(*pdirs) if pdirs else rows_root
    rows_root.mkdir(parents=True, exist_ok=True)
    rows_out.mkdir(parents=True, exist_ok=True)
    rows_manifest = base / 'arithmetic-rows.json'
    aug = evidence / 'frontier' / 'augmented.aig'
    specfile = rows_ref / 'input-spec.json'
    cad = shutil.which('cadical') or 'cadical'
    subprocess.run([str(ae), 'row-aliases', str(rows_manifest), str(aug), str(rows_root), cad,
                    '--base-module', 'FreshRawInput', '--base-field', 'F', *pre],
                   check=True, capture_output=True)
    bm = [str(ae), 'booth-math', str(aug), str(rows_manifest), str(rows_out),
          '--input-spec', str(specfile), '--model', model,
          '--base-module', 'FreshRawInput', '--base-field', 'F', *pre]
    if ms:
        bm += ['--math-sign-rows', *map(str, ms)]
    subprocess.run(bm, check=True, capture_output=True)
    per = json.loads(specfile.read_text())
    subprocess.run([str(ae), 'math-join', str(rows_out / 'InputSpec.lean'),
                    '--input-spec', str(specfile), '--fresh-input-module', 'FreshRawInput',
                    '--product-bit', str(per['result_bit']), '--model', model, *pre],
                   check=True, capture_output=True)
    rows_modules = ['FreshWord.lean', 'InputSpec.lean']
    rows_modules += sorted(p.name for p in rows_ref.glob('FreshRow*.lean'))
    rows_modules += sorted(p.name for p in rows_ref.glob('FreshAlias*.lean'))
    for name in rows_modules:
        cpp = (rows_out / name).read_text().replace(str(rows_out), str(rows_ref))
        if cpp != (rows_ref / name).read_text():
            extra_mismatches.append('rows/' + name)
        extra_modules.append('rows/' + name)
    # 4.6: the scenario-B transfer + conditional top, when this run used --assume.
    if (reference / 'transfer').exists():
        subprocess.run([str(ae), 'screened-lrat', str(reference / 'transfer'), str(out),
                        str(reference / 'assumed-original.hex'), *pre],
                       check=True, capture_output=True)
        transfer_leaf = leaf_name(reference / 'transfer')
        extra_modules.append(transfer_leaf + '.lean')
        subprocess.run([str(ae), 'cofactor-transfer', str(md),
                        '--transfer-dir', str(reference / 'transfer'),
                        '--namespace', 'AffinityEngine.Assumed', *pre],
                       check=True, capture_output=True)
        subprocess.run([str(ae), 'cofactor-top', str(md),
                        '--base-spec', str(run_dir / 'input-spec.json'),
                        '--cofactor-spec', str(run_dir / 'cofactor' / 'input-spec.json'),
                        '--transfer-dir', str(reference / 'transfer'),
                        '--namespace', 'AffinityEngine.End2EndAssuming',
                        '--transfer-ns', 'AffinityEngine.Assumed', '--model', model, *pre],
                       check=True, capture_output=True)
        for name in ('CofactorTransfer.lean', 'End2EndAssuming.lean'):
            if (md / name).read_text() != (base / name).read_text():
                extra_mismatches.append(name)
            extra_modules.append(name)
    edge_modules = sorted(p.name for p in md.glob('CheckedBound_*.lean'))
    edge_modules += sorted(p.name for p in md.glob('CheckedEdge_*.lean'))
    edge_modules += sorted(p.name for p in md.glob('Bound_*.lean'))
    edge_modules += sorted(p.name for p in md.glob('Select_*.lean'))
    edge_modules += sorted(p.name for p in md.glob('GuardBridge_*.lean'))
    modules = [leaf + '.lean', 'FreshRawInput.lean', *edge_modules, 'RawTerminal.lean',
               'WeightedChain.lean', *extra_modules]
    mismatches = list(extra_mismatches)
    for name in modules:
        if name.startswith('rows/'):
            continue
        cpp = (md / name).read_text()
        for a, b in ((str(out), str(reference)),
                     (str(md / 'fresh-source.hex'), str(base / 'fresh-source.hex')),
                     (str(md / 'fresh-augmented.hex'), str(base / 'fresh-augmented.hex'))):
            cpp = cpp.replace(a, b)
        if cpp != (base / name).read_text():
            mismatches.append(name)
    audit = None
    if lean_ok():
        lean = os.environ.get('LEAN') or shutil.which('lean')
        oleans = run_dir / 'oleans'
        env = {**os.environ, 'LEAN_PATH': str(out) +
               (f':{out / "rows"}' if (out / 'rows').exists() else '') +
               (f':{oleans}' if oleans.exists() else '') +
               ('' if not lean_path() else ':' + lean_path())}
        compiled = []
        for support in ('BoothMathSign', 'PartialProductModels', 'SignedArithmetic'):
            if not (out / (support + '.lean')).exists() and (REPO / 'search' / (support + '.lean')).exists():
                shutil.copyfile(REPO / 'search' / (support + '.lean'), out / (support + '.lean'))

        def compile_one(name, path=None):
            src = path or (md / (name + '.lean'))
            # Lean resolves a module prefix under one search root. Emit Bit0.*
            # together even when their sources are split between two roots.
            row = src.parent == rows_out
            root = rows_root if row else out
            obj = (md / (name + '.olean')) if row else src.with_suffix('.olean')
            r = subprocess.run([lean, '-R', str(root), '-o', str(obj),
                                str(src)], env=env, capture_output=True, text=True, timeout=600)
            if r.returncode:
                raise RuntimeError(f'Lean failed for {src}: {(r.stdout + r.stderr)[-1600:]}')
            compiled.append(name)

        # Dependencies before dependents; the top chain last.
        order = sorted(p.stem for p in md.glob('Run_*.lean'))
        order += ['FreshRawInput']
        order += [m for m in ('BoothMathSign', 'PartialProductModels', 'SignedArithmetic')
                  if (out / (m + '.lean')).exists()]
        order += [m[:-5] for m in edge_modules if 'CheckedBound_' in m]
        order += [m[:-5] for m in edge_modules if 'CheckedEdge_' in m]
        order += [m[:-5] for m in edge_modules if m.startswith('Bound_')]
        order += [m[:-5] for m in edge_modules if m.startswith('Select_') and
                  (m.endswith('_lower.lean') or m.endswith('_upper.lean'))]
        order += [m[:-5] for m in edge_modules if m.startswith('Select_') and not
                  (m.endswith('_lower.lean') or m.endswith('_upper.lean'))]
        order += [m[:-5] for m in edge_modules if m.startswith('GuardBridge_')]
        order += ['RawTerminal', 'WeightedChain']
        for module in order:
            path = md / (module + '.lean')
            compile_one(module, path if path.exists() else out / path.name)
        # The ported rows subtree, then the cofactor transfer/top.
        rows_order = ['FreshWord']
        rows_order += sorted(p.stem for p in rows_out.glob('FreshAlias*.lean'))
        rows_order += sorted(p.stem for p in rows_out.glob('FreshRow*.lean'))
        rows_order += ['InputSpec']
        for module in rows_order:
            compile_one(module, rows_out / (module + '.lean'))
        for module in ('CofactorTransfer', 'End2EndAssuming'):
            if (md / (module + '.lean')).exists():
                compile_one(module)
        audit = dict(compiled_modules=compiled)
    return out, modules, mismatches, audit


def cpp_word_aggregate(case, run_dir, work):
    """Regenerate the whole-word aggregate with ae-emit and compare to reference."""
    ae = ae_emit()
    out = work / 'cpp-aggregate'
    out.mkdir()
    cmd = [str(ae), 'word-aggregate', str(REPO / case['aig']), str(REPO / case['spec']),
           '--runs', str(run_dir), '--out', str(out),
           '--lean-build-graph', str(REPO / 'search' / 'lean_build_graph.py'),
           '--python', sys.executable, '--cpus', '1']
    if lean_ok():
        lean = os.environ.get('LEAN') or shutil.which('lean')
        cmd += ['--lean', str(lean)]
        for entry in lean_path_entries():
            cmd += ['--lean-path', entry]
    proc = subprocess.run(cmd, env={**os.environ, 'AFFINITY_ENGINE_CPUS': '1'},
                          capture_output=True, text=True, timeout=3600)
    if proc.returncode != 0:
        raise RuntimeError(f'ae-emit word-aggregate failed: {proc.stderr[-400:]}')
    ref = run_dir / 'aggregate'
    rels = ['Word/End2End.lean', 'ReqSpec/Bit0/ReqInputSpec.lean']
    mismatches = []
    for rel in rels:
        if not (ref / rel).exists():
            mismatches.append(rel)
            continue
        cpp = (out / rel).read_text().replace(str(out), str(ref))
        if cpp != (ref / rel).read_text():
            mismatches.append(rel)
    src = (out / 'ReqSource.lean').read_text().replace(str(out / 'ReqSource.hex'),
                                                       str(ref / 'ReqSource.hex'))
    if src != (ref / 'ReqSource.lean').read_text():
        mismatches.append('ReqSource.lean')
    modules = list(rels) + ['ReqSource.lean']
    return out, modules, mismatches, {'aggregate_manifest': str(out / 'word-aggregate-manifest.json')}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--case', action='append', default=[])
    p.add_argument('--all', action='store_true')
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    names = list(CASES) if a.all or not a.case else a.case
    if ae_emit() is None:
        p.error('build ae-emit first (cmake --build build -j1)')
    a.out.mkdir(parents=True, exist_ok=True)
    report = []
    for name in names:
        case = CASES[name]
        entry = {'case': name, 'ported': case['ported'],
                 'blocked_by': case.get('blocked_by')}
        if not case['ported']:
            report.append(entry)
            print(f'{name}: DEFERRED ({case["blocked_by"]})')
            continue
        work = a.out / name
        # Keep a pre-seeded reference (see run_reference); only clear a work dir
        # that was not explicitly prepared.
        if work.exists() and not (work / 'reference').is_dir():
            shutil.rmtree(work)
        work.mkdir(parents=True, exist_ok=True)
        run_dir, ok, err = run_reference(case, work)
        entry['python_search_and_generation'] = bool(ok)
        if ok and case.get('kind') == 'word':
            report_doc = json.loads((run_dir / 'word-report.json').read_text())
            entry['python_audited'] = report_doc.get('aggregate', {}).get('status') == 'audited'
            _, modules, mismatches, cpp_audit = cpp_word_aggregate(case, run_dir, work)
            entry['cpp_modules'] = modules
            entry['cpp_first_divergence'] = mismatches[0] if mismatches else None
            entry['cpp_chain_matches_reference'] = not mismatches
            entry['cpp_chain_audited'] = bool(cpp_audit)
        elif ok:
            audit = json.loads((run_dir / 'lean-audit' / 'index.json').read_text())
            entry['python_audited'] = bool(audit.get('independently_audited'))
            _, modules, mismatches, cpp_audit = cpp_generate(case, run_dir, work)
            entry['cpp_modules'] = modules
            entry['cpp_first_divergence'] = mismatches[0] if mismatches else None
            entry['cpp_chain_matches_reference'] = not mismatches
            entry['cpp_chain_compiled_modules'] = (cpp_audit or {}).get('compiled_modules', [])
            # The success flag must cover the whole generated tree, not just the
            # top chain: a compile failure now aborts cpp_generate, and every
            # module this case generated must appear in the compiled manifest.
            compiled = set(entry['cpp_chain_compiled_modules'])
            expected = {(n[len('rows/'):] if n.startswith('rows/') else n)[:-len('.lean')]
                        for n in modules}
            entry['cpp_chain_audited'] = bool(cpp_audit) and expected <= compiled and \
                'WeightedChain' in compiled
        else:
            entry['error'] = err
        report.append(entry)
        print(json.dumps(entry))
    (a.out / 'cross-replay-report.json').write_text(json.dumps(report, indent=2) + '\n')
    print(f'report: {a.out / "cross-replay-report.json"}')


if __name__ == '__main__':
    main()
