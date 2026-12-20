#!/usr/bin/env python3
"""Unified, versioned input specification shared by every search stage (M0).

An operand is an explicit LSB-first list of bit sources, each either a primary
input or a constant; each operand has its own signedness. An InputSpec fixes
the operands A, B and an optional addend C, the result width, the result bit
and the AIG output (PO) index, plus the wraparound semantics. The logic-spec
hash (spec_sha256) is derived only from these fields, never from search or
model configuration.

This module centralizes operand interpretation, sample construction and the
reference bit source so signed, constant-bit, MAC and multi-output work can
proceed without touching one another.
"""
import hashlib
import json
import random
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple

SPEC_VERSION = 1
SEMANTICS_MOD = 'mod'
IDENTITY_FIELDS = ('raw_sha256', 'spec_sha256', 'spec_version')


def pi_literal(index):
    """AIG literal for primary input ``index`` (0-based), LSB-first AIGER layout."""
    return 2 * (index + 1)


@dataclass(frozen=True)
class BitSource:
    """One operand bit: a primary input, or a tied constant 0/1."""

    kind: str
    index: int = 0
    value: int = 0

    def __post_init__(self):
        if self.kind not in ('pi', 'const'):
            raise ValueError(f'unknown bit source kind {self.kind!r}')
        if self.kind == 'const':
            if self.value not in (0, 1):
                raise ValueError(f'const bit value must be 0 or 1, got {self.value!r}')
        elif self.index < 0:
            raise ValueError(f'primary input index must be nonnegative, got {self.index!r}')

    @staticmethod
    def pi(index):
        return BitSource('pi', index=int(index), value=0)

    @staticmethod
    def const(value):
        return BitSource('const', index=0, value=1 if value else 0)

    def literal(self):
        if self.kind == 'const':
            return self.value
        if self.kind == 'pi':
            return pi_literal(self.index)
        raise ValueError(f'unknown bit source kind {self.kind!r}')

    def obj(self):
        if self.kind == 'const':
            return {'kind': 'const', 'value': self.value}
        return {'kind': 'pi', 'index': self.index}

    @staticmethod
    def from_obj(obj):
        kind = obj.get('kind')
        if kind == 'const':
            return BitSource.const(obj['value'])
        if kind == 'pi':
            return BitSource.pi(obj['index'])
        raise ValueError(f'unknown bit source kind {kind!r}')


@dataclass(frozen=True)
class Operand:
    """An LSB-first operand: ``bits[k]`` is bit ``k`` (weight ``2**k``)."""

    width: int
    signed: bool
    bits: Tuple[BitSource, ...]

    def __post_init__(self):
        if self.width <= 0:
            raise ValueError('operand width must be positive')
        if len(self.bits) != self.width:
            raise ValueError('operand width does not match its bit list')

    @staticmethod
    def contiguous(width, signed, offset):
        if width <= 0:
            raise ValueError('operand width must be positive')
        return Operand(width, bool(signed),
                       tuple(BitSource.pi(offset + k) for k in range(width)))

    @staticmethod
    def tied(width, signed, value):
        if width <= 0:
            raise ValueError('operand width must be positive')
        return Operand(width, bool(signed),
                       tuple(BitSource.const((value >> k) & 1) for k in range(width)))

    def pu_literal(self, bit):
        if not 0 <= bit < self.width:
            raise ValueError(f'bit {bit} outside operand width {self.width}')
        return self.bits[bit].literal()

    def obj(self):
        return {'width': self.width, 'signed': self.signed,
                'bits': [bit.obj() for bit in self.bits]}

    @staticmethod
    def from_obj(obj):
        return Operand(int(obj['width']), bool(obj['signed']),
                       tuple(BitSource.from_obj(b) for b in obj['bits']))


@dataclass(frozen=True)
class InputSpec:
    """The complete proof specification (logic only, no search configuration)."""

    a: Operand
    b: Operand
    c: Optional[Operand]
    result_width: int
    result_bit: int
    output_index: int
    semantics: str = SEMANTICS_MOD
    spec_version: int = SPEC_VERSION

    def operands(self):
        return (self.a, self.b) if self.c is None else (self.a, self.b, self.c)

    def any_signed(self):
        """True when any operand (A, B or the addend C) is signed.

        The addend C carries its own ``signed`` flag and no CLI operand-edge
        flag, so signedness detection must consider it explicitly; a C-only
        signed specification must never be treated as an unsigned one.
        """
        return any(operand.signed for operand in self.operands())

    def pi_indices(self):
        return sorted({bit.index for operand in self.operands()
                       for bit in operand.bits if bit.kind == 'pi'})

    def validate(self, pi_count=None):
        if self.spec_version != SPEC_VERSION:
            raise ValueError(f'unsupported spec_version {self.spec_version}')
        if self.semantics != SEMANTICS_MOD:
            raise ValueError(f'unsupported semantics {self.semantics!r}')
        for operand in self.operands():
            if operand.width != len(operand.bits):
                raise ValueError('operand width does not match its bit list')
        if self.result_width <= 0:
            raise ValueError('result_width must be positive')
        if not 0 <= self.output_index:
            raise ValueError('output_index must be nonnegative')
        if not 0 <= self.result_bit < self.result_width:
            raise ValueError('result_bit is outside result_width')
        if pi_count is not None:
            used = self.pi_indices()
            if used and used[-1] >= pi_count:
                raise ValueError(f'primary input {used[-1]} exceeds pi_count {pi_count}')
        return self

    def obj(self):
        body = {'spec_version': self.spec_version, 'semantics': self.semantics,
                'result_width': self.result_width, 'result_bit': self.result_bit,
                'output_index': self.output_index,
                'a': self.a.obj(), 'b': self.b.obj()}
        if self.c is not None:
            body['c'] = self.c.obj()
        return body

    def canonical_json(self):
        return json.dumps(self.obj(), sort_keys=True, separators=(',', ':'))

    def spec_sha256(self):
        return hashlib.sha256(self.canonical_json().encode()).hexdigest()

    @staticmethod
    def from_obj(obj):
        # The canonical no-addend form *omits* ``c``; an explicit ``"c": null``
        # is a distinct (noncanonical) JSON document whose bytes differ from the
        # canonical one.  Normalising it away would make the reconstructed object
        # hash like the recorded ``spec_sha256`` while the record's raw bytes
        # name a different document, so refuse it outright (reaudit9 §3).
        if 'c' in obj and obj['c'] is None:
            raise ValueError('explicit null addend is noncanonical; omit the c field')
        return InputSpec(Operand.from_obj(obj['a']), Operand.from_obj(obj['b']),
                         Operand.from_obj(obj['c']) if obj.get('c') is not None else None,
                         int(obj['result_width']), int(obj['result_bit']),
                         int(obj['output_index']), obj.get('semantics', SEMANTICS_MOD),
                         int(obj.get('spec_version', SPEC_VERSION)))

    @staticmethod
    def from_json(text):
        return InputSpec.from_obj(json.loads(text))


def legacy_unsigned(a_width, b_width, product_bit, output_index):
    """Adapter: the old two-operand unsigned CLI as a canonical spec."""
    a = Operand.contiguous(a_width, False, 0)
    b = Operand.contiguous(b_width, False, a_width)
    return InputSpec(a, b, None, a_width + b_width, product_bit, output_index)


def mac_unsigned(a_width, b_width, c_width, result_bit, output_index):
    """Unsigned ``R = A*B + C`` with the contiguous ``A | B | C`` LSB-first layout.

    ``result_width`` is the no-overflow width ``max(a+b, c) + 1``.
    """
    if c_width <= 0:
        raise ValueError('addend width must be positive')
    a = Operand.contiguous(a_width, False, 0)
    b = Operand.contiguous(b_width, False, a_width)
    c = Operand.contiguous(c_width, False, a_width + b_width)
    return InputSpec(a, b, c, max(a_width + b_width, c_width) + 1, result_bit, output_index)


def signed_mult(a_width, b_width, signed_a, signed_b, result_bit, output_index):
    """Two's-complement ``A*B`` with the contiguous ``A | B`` LSB-first layout.

    ``signed_a``/``signed_b`` select the operand interpretation; the data words
    stay the plain two's-complement bit lists and the signed arithmetic is
    reconstructed by the reference (decision A-1), never by the sampling layer.
    """
    if a_width <= 0 or b_width <= 0:
        raise ValueError('operand widths must be positive')
    a = Operand.contiguous(a_width, signed_a, 0)
    b = Operand.contiguous(b_width, signed_b, a_width)
    return InputSpec(a, b, None, a_width + b_width, result_bit, output_index)


def mac_signed(a_width, b_width, c_width, signed_a, signed_b, result_bit, output_index,
               signed_c=False):
    """``R = A*B + C`` with signed operands (adapter; the CLI rejects this case).

    ``result_width`` is the no-overflow width ``max(a+b, c) + 1``. A signed
    addend wider than ``a+b`` keeps the cross term ``2^(a+b) s_a s_b`` alive, so
    the signed MAC is deliberately not implemented by the search; this adapter
    only exists so the rejection path can build the specification it refuses.
    """
    if a_width <= 0 or b_width <= 0 or c_width <= 0:
        raise ValueError('operand widths must be positive')
    a = Operand.contiguous(a_width, signed_a, 0)
    b = Operand.contiguous(b_width, signed_b, a_width)
    c = Operand.contiguous(c_width, signed_c, a_width + b_width)
    return InputSpec(a, b, c, max(a_width + b_width, c_width) + 1, result_bit, output_index)


def operand_literals(operand):
    """The AIG literals of an operand's bits, LSB-first (PI literal or 0/1)."""
    return [operand.pu_literal(k) for k in range(operand.width)]


def signed_addend_terms(spec, width):
    """Linear ``(column, literal)`` tokens for the addend's contribution.

    Unsigned ``C`` contributes its plain bit tokens (weight ``2^k``). Signed
    ``C`` contributes ``S_c = U_c - 2^nc s_c``: the bit tokens of ``U_c`` plus,
    once ``width`` reaches past the sign bit, the negative sign weight
    ``-2^nc s_c`` materialized modulo ``2^width`` as the complemented sign
    literal (a positive-weight token of ``s_c ^ 1``) together with the matching
    constant offset ``2^width - 2^nc``. Below ``nc`` the negative term is a
    multiple of ``2^width`` and disappears, while the sign bit's own positive
    weight stays an ordinary column term.

    Every token satisfies ``0 <= col < width`` with a nonnegative count, so the
    list feeds ``normalize_weighted_frontier`` and the signed-row sign-extension
    machinery unchanged. This is the single source shared by the search frontier
    builder and the Lean ``start`` token list.
    """
    if spec.c is None:
        return []
    c = spec.c
    terms = [(k, c.pu_literal(k)) for k in range(min(c.width, width)) if c.pu_literal(k)]
    if c.signed and width > c.width:
        sign_lit = c.pu_literal(c.width - 1)
        margin = (1 << width) - (1 << c.width)
        terms.append((c.width, sign_lit ^ 1))
        terms.extend((col, 1) for col in range(width) if (margin >> col) & 1)
    return terms


def operand_is_contiguous(operand):
    """True when the operand's bits are consecutive primary inputs."""
    if any(bit.kind != 'pi' for bit in operand.bits):
        return False
    indices = [bit.index for bit in operand.bits]
    return indices == list(range(indices[0], indices[0] + operand.width))


def lean_operand_word(operand):
    """Lean term for an operand's unsigned word.

    Contiguous primary inputs keep the ``inputNat`` slice; any constant or
    sparse layout uses the generated ``wordOf`` over the operand's literals.
    """
    if operand_is_contiguous(operand):
        return lean_input_word(operand.bits[0].index, operand.width)
    return 'wordOf i [' + ', '.join(str(l) for l in operand_literals(operand)) + ']'


def lean_signed_operand_word(operand):
    """Lean term for an operand's *data* word under signed semantics.

    Per decision A-1 the data words stay zero-extended, so the signed reference
    reuses the unsigned word term: contiguous primary inputs keep the
    ``inputNat`` slice and any constant or sparse layout uses ``wordOf``. The
    operand sign enters the arithmetic through the correction rows, not here.
    """
    return lean_operand_word(operand)


_OPERAND_NAMES = ('a', 'b', 'c')
_FIXED_RE = re.compile(r'^(a|b|c):(\d+)=([01])$')
_SPEC_FIELDS = {'spec_version', 'semantics', 'result_width', 'result_bit',
                'output_index', 'a', 'b', 'c'}
_OPERAND_FIELDS = {'width', 'signed', 'bits'}
_BIT_FIELDS = {'kind', 'index', 'value'}


def parse_fixed_assignment(text):
    """Parse one ``OP:BIT=VAL`` fixed-bit assignment (for example ``a:0=0``)."""
    match = _FIXED_RE.match(str(text).strip())
    if not match:
        raise ValueError(
            f'malformed fixed assignment {text!r}; '
            'expected OP:BIT=VAL with OP in a/b/c and VAL in 0/1')
    return match.group(1), int(match.group(2)), int(match.group(3))


def _coerce_fixed_items(fixed):
    items = []
    for item in fixed:
        if isinstance(item, str):
            items.append(parse_fixed_assignment(item))
            continue
        try:
            name, bit, value = item
        except (TypeError, ValueError) as exc:
            raise ValueError(f'malformed fixed assignment {item!r}') from exc
        items.append((str(name), int(bit), int(value)))
    return items


def _fixed_picks(items, widths):
    picks = {}
    for name, bit, value in items:
        if name not in _OPERAND_NAMES:
            raise ValueError(f'unknown operand {name!r}; expected one of a/b/c')
        if value not in (0, 1):
            raise ValueError(f'fixed value for {name}:{bit} must be 0 or 1, got {value!r}')
        if name not in widths:
            raise ValueError(f'cannot fix {name}:{bit}: operand {name} is absent from the specification')
        if not 0 <= bit < widths[name]:
            raise ValueError(f'{name}:{bit} is outside the {name} operand width {widths[name]}')
        if (name, bit) in picks:
            raise ValueError(f'duplicate fixed assignment for {name}:{bit}')
        picks[name, bit] = value
    return picks


def _replace_fixed(spec, picks):
    def rebuild(name, operand):
        bits = tuple(BitSource.const(picks[name, k]) if (name, k) in picks else operand.bits[k]
                     for k in range(operand.width))
        return Operand(operand.width, operand.signed, bits)
    return InputSpec(rebuild('a', spec.a), rebuild('b', spec.b),
                     rebuild('c', spec.c) if spec.c is not None else None,
                     spec.result_width, spec.result_bit, spec.output_index,
                     spec.semantics, spec.spec_version)


def apply_fixed_bits(spec, assignments):
    """Return ``spec`` with the listed operand bits tied to constants.

    ``assignments`` is a sequence of ``OP:BIT=VAL`` strings or
    ``(operand, bit, value)`` tuples. Unknown operands, out-of-range bits,
    values other than 0/1, an absent addend, and duplicate or contradictory
    positions are all rejected.
    """
    widths = {'a': spec.a.width, 'b': spec.b.width}
    if spec.c is not None:
        widths['c'] = spec.c.width
    return _replace_fixed(spec, _fixed_picks(_coerce_fixed_items(assignments), widths))


def fixed_unsigned(a_width, b_width, fixed, c_width=None,
                   result_bit=None, output_index=0, layout='keep'):
    """Unsigned ``A*B (+ C)`` with some operand bits tied to constants.

    ``fixed`` is a sequence of ``OP:BIT=VAL`` strings or ``(operand, bit, value)``
    tuples. ``layout`` is ``keep`` (PI numbering unchanged, tied positions remain
    unused inputs, ``n == a_width+b_width+c_width``) or ``compact`` (tied inputs
    removed and the remaining free inputs numbered LSB-first over A|B|C). Logical
    widths, result width and result bit are preserved.
    """
    if a_width <= 0 or b_width <= 0:
        raise ValueError('operand widths must be positive')
    if c_width is not None and c_width <= 0:
        raise ValueError('addend width must be positive')
    if layout not in ('keep', 'compact'):
        raise ValueError(f'unknown layout {layout!r}')
    widths = {'a': a_width, 'b': b_width}
    if c_width is not None:
        widths['c'] = c_width
    picks = _fixed_picks(_coerce_fixed_items(fixed), widths)
    result_width = (max(a_width + b_width, c_width) + 1) if c_width else a_width + b_width
    bit = result_width - 1 if result_bit is None else int(result_bit)
    if not 0 <= bit < result_width:
        raise ValueError(f'result bit {bit} is outside result width {result_width}')
    if output_index < 0:
        raise ValueError('output_index must be nonnegative')
    operands = {}
    if layout == 'keep':
        starts = {'a': 0, 'b': a_width, 'c': a_width + b_width}
        for name, width in widths.items():
            operands[name] = Operand.contiguous(width, False, starts[name])
        spec = InputSpec(operands['a'], operands['b'], operands.get('c'),
                         result_width, bit, int(output_index))
        return _replace_fixed(spec, picks)
    counter = 0
    for name, width in widths.items():
        bits = []
        for k in range(width):
            if (name, k) in picks:
                bits.append(BitSource.const(picks[name, k]))
            else:
                bits.append(BitSource.pi(counter))
                counter += 1
        operands[name] = Operand(width, False, tuple(bits))
    return InputSpec(operands['a'], operands['b'], operands.get('c'),
                     result_width, bit, int(output_index))


def fixed_signed(a_width, b_width, fixed, signed_a, signed_b, c_width=None,
                 signed_c=False, result_bit=None, output_index=0, layout='keep'):
    """Signed ``A*B (+ C)`` with some operand bits tied to constants.

    The signed counterpart of ``fixed_unsigned``: operand signedness is kept
    (including ``C``), the result width is the no-overflow width and the layout
    rules (``keep``/``compact``) are identical. The result of a tied operand bit
    is a constant bit source, never a shortened operand.
    """
    if a_width <= 0 or b_width <= 0:
        raise ValueError('operand widths must be positive')
    if c_width is not None and c_width <= 0:
        raise ValueError('addend width must be positive')
    if layout not in ('keep', 'compact'):
        raise ValueError(f'unknown layout {layout!r}')
    widths = {'a': a_width, 'b': b_width}
    if c_width is not None:
        widths['c'] = c_width
    picks = _fixed_picks(_coerce_fixed_items(fixed), widths)
    result_width = (max(a_width + b_width, c_width) + 1) if c_width else a_width + b_width
    bit = result_width - 1 if result_bit is None else int(result_bit)
    if not 0 <= bit < result_width:
        raise ValueError(f'result bit {bit} is outside result width {result_width}')
    if output_index < 0:
        raise ValueError('output_index must be nonnegative')
    signs = {'a': bool(signed_a), 'b': bool(signed_b), 'c': bool(signed_c)}
    operands = {}
    if layout == 'keep':
        starts = {'a': 0, 'b': a_width, 'c': a_width + b_width}
        for name, width in widths.items():
            operands[name] = Operand.contiguous(width, signs[name], starts[name])
        spec = InputSpec(operands['a'], operands['b'], operands.get('c'),
                         result_width, bit, int(output_index))
        return _replace_fixed(spec, picks)
    counter = 0
    for name, width in widths.items():
        bits = []
        for k in range(width):
            if (name, k) in picks:
                bits.append(BitSource.const(picks[name, k]))
            else:
                bits.append(BitSource.pi(counter))
                counter += 1
        operands[name] = Operand(width, signs[name], tuple(bits))
    return InputSpec(operands['a'], operands['b'], operands.get('c'),
                     result_width, bit, int(output_index))


def _reject_unknown(obj, allowed, what):
    if not isinstance(obj, dict):
        raise ValueError(f'{what} must be a JSON object')
    unknown = sorted(set(obj) - allowed)
    if unknown:
        raise ValueError(f'unknown {what} field(s): {unknown}')


def _duplicate_key_hook(pairs):
    seen = {}
    for key, value in pairs:
        if key in seen:
            raise ValueError(f'duplicate JSON key {key!r}')
        seen[key] = value
    return seen


def load_input_spec(path, strict=True):
    """Load a canonical ``InputSpec`` JSON document (``InputSpec.obj()``).

    A path or an object exposing ``read_text`` is accepted. In strict mode unknown
    fields and duplicate JSON keys are rejected, so an external
    ``good``/``constraints``/fixed-assumption object cannot be silently accepted
    as an unconditional specification.
    """
    text = path.read_text() if hasattr(path, 'read_text') else Path(path).read_text()
    obj = json.loads(text, object_pairs_hook=_duplicate_key_hook)
    if strict:
        _reject_unknown(obj, _SPEC_FIELDS, 'input spec')
        for name in ('a', 'b', 'c'):
            operand = obj.get(name)
            if operand is None:
                continue
            _reject_unknown(operand, _OPERAND_FIELDS, f'operand {name}')
            for bit in operand.get('bits', []) or []:
                _reject_unknown(bit, _BIT_FIELDS, f'operand {name} bit')
    try:
        spec = InputSpec.from_obj(obj)
    except (KeyError, TypeError) as exc:
        raise ValueError(f'malformed input spec: {exc}') from exc
    return spec.validate()


def operand_roles(spec, swap_operands=False):
    """The (recoder, data) operands for the Booth layout, honoring a swap."""
    return (spec.b, spec.a) if swap_operands else (spec.a, spec.b)


def lean_input_word(offset, width):
    """Lean reference to the unsigned word over contiguous inputs ``offset..offset+width``."""
    return f'inputNat i {offset} {width}'


def signed_value(unsigned, width):
    """Two's-complement value of a ``width``-bit word."""
    top = 1 << (width - 1)
    return (unsigned ^ top) - top


def operand_value(operand, assignment):
    """Operand value under a ``{pi_index: bit}`` assignment, honoring signedness."""
    unsigned = 0
    for k, bit in enumerate(operand.bits):
        value = bit.value if bit.kind == 'const' else assignment[bit.index]
        unsigned |= (value & 1) << k
    return signed_value(unsigned, operand.width) if operand.signed else unsigned


def result_value(spec, assignment):
    """Wrapped result ``(A*B + C) mod 2**result_width`` under an assignment."""
    values = [operand_value(operand, assignment) for operand in spec.operands()]
    total = values[0] * values[1]
    if spec.c is not None:
        total += values[2]
    return total % (1 << spec.result_width)


def result_bit_value(spec, assignment):
    return (result_value(spec, assignment) >> spec.result_bit) & 1


def sample_assignments(spec, count, seed, pi_count=None):
    """``count`` random ``{pi_index: bit}`` assignments over the spec's inputs.

    ``pi_count`` samples every circuit input ``0..pi_count-1`` (needed to drive
    the AIG simulator); otherwise only the primary inputs named by the spec.
    """
    rng = random.Random(seed)
    pis = list(range(pi_count)) if pi_count is not None else spec.pi_indices()
    return [{i: rng.getrandbits(1) for i in pis} for _ in range(count)]


def sample_operands(spec, count, seed, pi_count=None):
    """``count`` tuples of operand values, consistent with fixed and constant bits."""
    return [tuple(operand_value(operand, a) for operand in spec.operands())
            for a in sample_assignments(spec, count, seed, pi_count)]


def pack_operand_inputs(spec, values, pi_count):
    """Packed per-input bit-vectors for the AIG simulator from operand values."""
    operands = spec.operands()
    vectors = [0] * pi_count
    assigned = [0] * pi_count
    for s, vals in enumerate(values):
        if len(vals) != len(operands):
            raise ValueError(f'expected {len(operands)} operand values, got {len(vals)}')
        marker = 1 << s
        for operand, value in zip(operands, vals):
            word = value % (1 << operand.width)
            for k, bit in enumerate(operand.bits):
                if bit.kind != 'pi':
                    continue
                if bit.index >= pi_count:
                    raise ValueError(f'primary input {bit.index} exceeds pi_count {pi_count}')
                b = (word >> k) & 1
                if assigned[bit.index] & marker and ((vectors[bit.index] >> s) & 1) != b:
                    raise ValueError(f'conflicting values for primary input {bit.index}')
                assigned[bit.index] |= marker
                vectors[bit.index] |= b << s
    return vectors


def sample_batch(spec, count, seed, pi_count):
    """Sampled assignments with the specification's fixed bits held constant.

    Returns ``(assignments, operand_values, packed_vectors)`` all derived from one
    shared assignment list. ``assignments`` covers every physical input
    ``0..pi_count-1`` (including inputs the specification never references);
    ``operand_values`` interprets each operand (fixed bits and signedness);
    ``packed_vectors[i]`` is the LSB-first bit-vector of physical input ``i`` over
    the ``count`` samples, the form the AIG simulator consumes.
    """
    if pi_count is None:
        raise ValueError('sample_batch needs the AIG primary-input count')
    if count <= 0:
        raise ValueError('sample count must be positive')
    spec.validate(pi_count=pi_count)
    assignments = sample_assignments(spec, count, seed, pi_count=pi_count)
    values = [tuple(operand_value(op, a) for op in spec.operands()) for a in assignments]
    vectors = [0] * pi_count
    for sample, assignment in enumerate(assignments):
        for index in range(pi_count):
            vectors[index] |= (assignment[index] & 1) << sample
    return assignments, values, vectors


def expected_result_bits(spec, count, seed):
    return [result_bit_value(spec, a) for a in sample_assignments(spec, count, seed)]


def proof_identity(raw_sha256, spec):
    """The proof identity: raw AIG bytes plus the logic specification."""
    return {'raw_sha256': raw_sha256,
            'spec_sha256': spec.spec_sha256(),
            'spec_version': spec.spec_version}


def spec_identity(record):
    """The identity triple carried by ``record``.

    Returns None only for a legacy record that carries no specification identity
    at all; a partially specified record yields missing fields as None, so an
    incomplete artifact never compares equal to a complete identity.
    """
    if 'spec_sha256' not in record and 'spec_version' not in record:
        return None
    return {field: record.get(field) for field in IDENTITY_FIELDS}


def _record_raw_sha256(record):
    for field in IDENTITY_FIELDS[0], 'original_sha256', 'sha256':
        if field in record:
            return record[field]
    return None


def _is_json_int(value):
    """A JSON integer, and *not* a bool (``True`` would satisfy ``isinstance``)."""
    return type(value) is int


def _bit_source_obj_types_ok(obj):
    if not isinstance(obj, dict):
        return False
    kind = obj.get('kind')
    if kind == 'pi':
        return _is_json_int(obj.get('index')) and set(obj) <= {'kind', 'index'}
    if kind == 'const':
        value = obj.get('value')
        return (_is_json_int(value) and value in (0, 1)
                and set(obj) <= {'kind', 'value'})
    return False


def _operand_obj_types_ok(obj):
    if not isinstance(obj, dict) or set(obj) - {'width', 'signed', 'bits'}:
        return False
    if not _is_json_int(obj.get('width')):
        return False
    if type(obj.get('signed')) is not bool:
        return False
    bits = obj.get('bits')
    if not isinstance(bits, list) or not bits:
        return False
    return all(_bit_source_obj_types_ok(bit) for bit in bits)


def _embedded_spec_types_ok(obj):
    """Exact JSON types for an *embedded* specification, checked before coercion.

    ``InputSpec.from_obj`` coerces (``int(True) == 1``, ``int(1.9) == 1`` and
    ``bool('false') is True``), so re-hashing a reconstructed object would accept
    a payload whose canonical bytes differ from the recorded ``spec_sha256``
    (``spec_version=true``, ``spec_version=1.9`` or ``a.signed="false"``).  The
    identity check therefore validates the raw field types first and only then
    reconstructs and hashes; a coerced value must never stand in for the exact
    type the schema pins.
    """
    if not isinstance(obj, dict):
        return False
    if set(obj) - {'spec_version', 'semantics', 'result_width', 'result_bit',
                   'output_index', 'a', 'b', 'c'}:
        return False
    if not _is_json_int(obj.get('spec_version')):
        return False
    if not isinstance(obj.get('semantics'), str):
        return False
    for field in ('result_width', 'result_bit', 'output_index'):
        if not _is_json_int(obj.get(field)):
            return False
    if not _operand_obj_types_ok(obj.get('a')):
        return False
    if not _operand_obj_types_ok(obj.get('b')):
        return False
    if 'c' in obj:
        # A no-addend specification is canonical only when the ``c`` key is
        # absent; an explicit ``null`` is a noncanonical document the coercing
        # constructor would otherwise normalise away (reaudit9 §3).
        if obj['c'] is None:
            return False
        if not _operand_obj_types_ok(obj['c']):
            return False
    return True


def _identity_types_ok(carried, require_raw=False):
    """Exact JSON types for a carried proof-identity triple.

    An identity field must have the schema's type, not merely a value that Python
    ``==`` finds equal: ``spec_version`` must be an ``int`` and *not* a ``bool``
    (``True == 1`` would otherwise let ``spec_version=true`` stand in for the
    integer version), and the sha256 fields must be strings.  ``require_raw``
    additionally forbids a missing ``raw_sha256``; :func:`identity_matches`
    leaves it ``False`` because a non-status record may satisfy the raw AIG
    through the generic ``sha256`` fallback, while the status gate requires the
    proof ``raw_sha256`` itself.
    """
    if type(carried.get('spec_version')) is not int:
        return False
    for field in ('raw_sha256', 'spec_sha256'):
        value = carried.get(field)
        if value is None and not require_raw:
            continue
        if type(value) is not str:
            return False
    return True


def identity_matches(record, raw_sha256, spec):
    """True when ``record`` agrees with the raw AIG and the requested specification.

    A record carrying the identity triple must match it exactly.  When the record
    *embeds* a specification, that embedded specification is re-hashed and must
    agree with both the recorded ``spec_sha256`` and the requested specification;
    comparing the recorded hash alone would let a record embed a contradictory
    spec (e.g. a different ``b.signed``) while still naming the original hash.

    The legacy fallback is reserved for a genuinely legacy record: one that
    carries no specification identity *and* no embedded specification.  A record
    that embeds a ``spec`` but drops the ``spec_sha256``/``spec_version`` fields is
    an incomplete modern record, not a legacy one, and deleting those fields must
    not select the fallback.
    """
    if _record_raw_sha256(record) != raw_sha256:
        return False
    carried = spec_identity(record)
    if carried is None:
        return 'spec' not in record
    if not _identity_types_ok(carried):
        return False
    if 'spec' in record:
        # Validate the raw embedded field types *before* the coercing
        # constructor: a coerced payload (``spec_version=true`` etc.) would hash
        # to the recorded bytes while naming a different document.
        if not _embedded_spec_types_ok(record['spec']):
            return False
        try:
            embedded = InputSpec.from_obj(record['spec'])
        except (KeyError, TypeError, ValueError):
            return False
        if embedded.spec_sha256() != carried['spec_sha256']:
            return False
        if embedded.canonical_json() != spec.canonical_json():
            return False
    return (carried['spec_sha256'] == spec.spec_sha256()
            and carried['spec_version'] == spec.spec_version)


def status_identity_matches(record, raw_sha256, spec):
    """Strict identity check for a *modern* search ``status`` record.

    A ``status`` document is one of the file types whose contract requires the
    complete proof-identity triple
    (``raw_sha256``/``spec_sha256``/``spec_version``; see
    ``schemas/contract-v1.json``); the legacy profiles that tolerate a partial
    identity apply only to carry indexes and receipts.  Unlike
    :func:`identity_matches` -- which an index or receipt may legitimately use --
    this refuses both downgrades a caller could otherwise fall back into:

    * deleting any specification field must not select the legacy branch
      (``identity_matches`` returns True for a record with no ``spec`` and no
      spec identity, which is right for a legacy receipt and wrong for a
      status), and
    * deleting ``raw_sha256`` must not fall back to the generic ``sha256`` field
      (a status must carry the proof ``raw_sha256`` itself).

    The record must therefore carry the whole triple *and* agree with the raw
    AIG bytes and the requested specification under the ordinary
    :func:`identity_matches` rules.
    """
    if any(field not in record or record[field] is None for field in IDENTITY_FIELDS):
        return False
    if not _identity_types_ok({field: record.get(field) for field in IDENTITY_FIELDS},
                              require_raw=True):
        return False
    return identity_matches(record, raw_sha256, spec)

