"""Extend a stalled carry search using fresh interval candidates."""
import os

from carry_edges import MAX_EDGE_WINDOW
from check_terminal import MAX_TERMINAL_WIDTH
from receipt_route import key
from run_raw_frontier import load, save


def merge_receipts(edges, tail, endpoint):
    """Keep the direct edges and refinements that justify each reachable state."""
    edge_path = edges / 'index.json'
    tail_path = tail / 'index.json'
    direct = load(edge_path)
    joined = load(tail_path)
    states = {key(s): s for s in direct['verified_up_to_screen_only']}
    for state in joined['verified_up_to_screen_only']:
        states.setdefault(key(state), state)
    bridges = joined['refinements_and_tail_edges']
    recorded = {r['path'] for r in bridges if 'src' in r}
    endpoint_index = endpoint / 'index.json'
    if endpoint_index.exists():
        for receipt in load(endpoint_index)['attempts']:
            if receipt['status'] != 'screened' or receipt['path'] in recorded:
                continue
            state = receipt['dst']
            states.setdefault(key(state), dict(state, path=str(endpoint / receipt['path'])))
            bridges.append(receipt)
    checked = list(states.values())
    direct['verified_up_to_screen_only'] = checked
    joined['verified_up_to_screen_only'] = checked
    save(edge_path, direct)
    save(tail_path, joined)
    return checked


def probe_cuts(states, target, probed):
    high = max(s['cut'] for s in states)
    stop = min(high + MAX_EDGE_WINDOW, target)
    known = {s['cut'] for s in states} | probed
    # Sample every other column first. A second pass can try the intervening
    # columns without solving a MILP for all cuts in the product again.
    nearby = [*range(high + 2, stop + 1, 2), *range(high + 1, stop + 1, 2)]
    return [cut for cut in nearby if cut not in known][:MAX_EDGE_WINDOW // 2]


def recover(a, out, raw, front, cand, edges, tail, endpoint, solver, check, run, terminal):
    roster = load(cand / 'candidate-roster.json')
    expanded = cand / 'recovery-roster.json'
    save(expanded, roster)
    environment = {**os.environ, 'OPENBLAS_NUM_THREADS': '1', 'OMP_NUM_THREADS': '1',
                   'MKL_NUM_THREADS': '1'}
    states = merge_receipts(edges, tail, endpoint)
    probed = set()

    def extend(label):
        run(label, 'carry_edges.py', raw, front, expanded, '--out', edges, '--extend',
            '--solver', solver, '--extra-affine', front / 'affine-four.jsonl',
            '--seconds', a.seconds, '--jobs', a.jobs, timeout=1800)
        return merge_receipts(edges, tail, endpoint)

    def refine(label):
        if a.refine_attempts:
            run(label, 'carry_refine.py', raw, front, expanded, edges / 'index.json',
                '--out', endpoint, '--solver', solver, '--checker', check,
                '--extend', '--stop-after-success', '--prefer-short-chain',
                '--seconds', max(60, a.seconds), '--attempts', a.refine_attempts, timeout=1800)
        return merge_receipts(edges, tail, endpoint)

    def exact_in_window(checked):
        return {key(s) for s in checked if s['width'] == 0
                and 0 <= a.product_bit - s['cut'] < MAX_TERMINAL_WIDTH}

    terminal_inputs = exact_in_window(states)
    for round_no in range(1, a.recovery_rounds + 1):
        label = f'recovery-{round_no}'
        before = {key(s) for s in states}
        states = extend(label + '-edges')
        states = refine(label + '-refine')
        if {key(s) for s in states} != before:
            states = extend(label + '-propagate')
        if {key(s) for s in states} == before:
            cuts = probe_cuts(states, a.product_bit, probed)
            if not cuts:
                break
            probed.update(cuts)
            result = cand / f'{label}-brackets.json'
            print(f'{label}: searching for carry intervals at cuts {", ".join(map(str,cuts))}',
                  flush=True)
            run(label + '-brackets', 'p63_find_bracket.py', cand / 'candidate-input',
                '--cuts', *cuts, '--pool', 380, '--time', 8, '--out', result,
                timeout=300, env=environment)
            for record in load(result)['records']:
                fit = record['fit']
                if fit and fit['training_bad'] == fit['stress_bad'] == 0:
                    candidate = dict(cut=fit['cut'], offset=fit['offset']-1,
                                     terms=fit['terms'], bracket_only=True)
                    if candidate not in roster['interval']:
                        roster['interval'].append(candidate)
            save(expanded, roster)
            states = extend(label + '-screen')
            states = refine(label + '-bridge')
            states = extend(label + '-onward')
        print(f'{label}: highest certified cut {max(s["cut"] for s in states)} '
              f'(exact {max(s["cut"] for s in states if s["width"] == 0)})', flush=True)
        new_inputs = exact_in_window(states)
        if new_inputs - terminal_inputs:
            terminal_inputs |= new_inputs
            if terminal(label + '-terminal'):
                return
