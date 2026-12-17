#!/usr/bin/env python3
"""External primary-input assumptions for the conditional (scenario B) theorem.

Scenario B keeps the operand bits as **free primary inputs** in the raw AIG and
only assumes, from outside, that some of them are fixed.  The proven statement is
therefore conditional: ``good(i) -> C(i) = bit_k(A(i) * B(i))``, where ``good``
is the conjunction of the assumptions.

The assumption is carried as a separate wrapper object and is deliberately kept
**out of the frozen** :class:`~input_spec.InputSpec`: adding it to the canonical
logic hash would change the meaning of every existing specification.  Instead an
:class:`AssumedSpec` bundles the base specification, the assumption picks and the
raw / cofactor hashes, and derives its own ``assumption_sha256``.

Contradictory or malformed assumptions are rejected at parse time (an
unsatisfiable ``good`` would otherwise make the conditional theorem vacuously
true), reusing the frozen fixed-bit validation.
"""
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from input_spec import (InputSpec, _coerce_fixed_items, _duplicate_key_hook,
                        _fixed_picks, _reject_unknown, _SPEC_FIELDS)

_ASSUMED_FIELDS = {'base', 'picks', 'raw_sha256', 'cofactor_sha256'}


def _widths(base):
    widths = {'a': base.a.width, 'b': base.b.width}
    if base.c is not None:
        widths['c'] = base.c.width
    return widths


def forced_pi_values(base, picks):
    """Map ``OP:BIT=VAL`` assumptions to physical primary-input values.

    ``picks`` is a sequence of ``OP:BIT=VAL`` strings or ``(operand, bit, value)``
    tuples.  Unknown operands, out-of-range bits, values other than 0/1 and
    duplicate/contradictory positions are rejected by the frozen fixed-bit
    validation; on top of that every assumed bit must be a **primary input** of
    some operand, so a bit the base specification already tied to a constant, or
    an assumption that names no operand bit, is rejected instead of silently
    proving something meaningless.

    Returns ``{pi_index: value}`` (0-based primary inputs).
    """
    validated = _fixed_picks(_coerce_fixed_items(picks), _widths(base))
    values = {}
    for (name, bit), value in validated.items():
        source = getattr(base, name).bits[bit]
        if source.kind != 'pi':
            raise ValueError(
                f'cannot assume {name}:{bit}: the bit is already fixed to a constant')
        if values.get(source.index, value) != value:
            raise ValueError(f'contradictory assumptions on primary input {source.index}')
        values[source.index] = value
    return values


def _normalize_picks(base, picks):
    items = _coerce_fixed_items(picks)
    forced_pi_values(base, items)
    return tuple(sorted((str(name), int(bit), int(value)) for name, bit, value in items))


@dataclass(frozen=True)
class AssumedSpec:
    """A scenario-B assumption: a base spec plus externally fixed primary inputs."""

    base: InputSpec
    picks: tuple
    raw_sha256: str
    cofactor_sha256: str

    def __post_init__(self):
        if not isinstance(self.base, InputSpec):
            raise ValueError('AssumedSpec base must be an InputSpec')
        object.__setattr__(self, 'picks', _normalize_picks(self.base, self.picks))
        if not self.picks:
            raise ValueError('an assumed spec needs at least one fixed primary input')

    def obj(self):
        return {'base': self.base.obj(),
                'picks': [[name, bit, value] for name, bit, value in self.picks],
                'raw_sha256': self.raw_sha256,
                'cofactor_sha256': self.cofactor_sha256}

    def canonical_json(self):
        return json.dumps(self.obj(), sort_keys=True, separators=(',', ':'))

    def assumption_sha256(self):
        return hashlib.sha256(self.canonical_json().encode()).hexdigest()

    @staticmethod
    def from_obj(obj):
        return AssumedSpec(InputSpec.from_obj(obj['base']),
                           tuple((str(name), int(bit), int(value))
                                 for name, bit, value in obj['picks']),
                           str(obj['raw_sha256']), str(obj['cofactor_sha256']))

    @staticmethod
    def from_json(text):
        return AssumedSpec.from_obj(json.loads(text))


def load_assumed_spec(path, strict=True):
    """Load a canonical ``AssumedSpec`` JSON document.

    In strict mode unknown fields and duplicate JSON keys are rejected so an
    unrelated document cannot be silently read as an assumption.
    """
    text = path.read_text() if hasattr(path, 'read_text') else Path(path).read_text()
    obj = json.loads(text, object_pairs_hook=_duplicate_key_hook)
    if not isinstance(obj, dict):
        raise ValueError('assumed spec must be a JSON object')
    if strict:
        _reject_unknown(obj, _ASSUMED_FIELDS, 'assumed spec')
        base = obj.get('base')
        if isinstance(base, dict):
            _reject_unknown(base, _SPEC_FIELDS, 'assumed spec base')
        for pick in obj.get('picks') or []:
            if not isinstance(pick, list) or len(pick) != 3:
                raise ValueError(f'malformed assumption pick {pick!r}')
    try:
        return AssumedSpec.from_obj(obj)
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f'malformed assumed spec: {exc}') from exc
