"""Recover the checked carry route used by the terminal receipt."""
import json
from dataclasses import dataclass
from pathlib import Path


def load(path):
    return json.loads(path.read_text())


def key(state):
    return state['cut'], state['width'], state['offset'], tuple(map(tuple, state['terms']))


ZERO = (0, 0, 0, ())


@dataclass(frozen=True)
class Step:
    source: dict
    dest: dict
    folder: Path
    bridge: bool = False


def read_route(evidence):
    terminal = next(
        item for item in load(evidence / 'terminal/result.json')['attempts']
        if item['status'] == 'rup_checked'
    )
    parents = {}
    for edge in load(evidence / 'edges/index.json')['attempts']:
        if edge['status'] == 'screened':
            parents.setdefault(key(edge['target']), Step(
                edge['base'], edge['target'], evidence / 'edges' / edge['path']))
    for edge in load(evidence / 'tail/index.json')['refinements_and_tail_edges']:
        if edge['status'] != 'screened':
            continue
        if 'dest' in edge:
            step = Step(edge['source'], edge['dest'], evidence / 'tail' / Path(edge['path']).name)
        else:
            step = Step(edge['src'], edge['dst'], evidence / 'endpoint' / edge['path'], bridge=True)
        parents[key(step.dest)] = step

    current = key(terminal['candidate'])
    steps = []
    while current != ZERO:
        step = parents.get(current)
        if step is None or step.source['cut'] >= step.dest['cut']:
            raise ValueError(f'missing checked path to carry state {current}')
        steps.append(step)
        current = key(step.source)
    return terminal, list(reversed(steps))
