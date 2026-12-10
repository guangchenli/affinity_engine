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
from dataclasses import dataclass
from typing import Optional, Tuple

SPEC_VERSION = 1
SEMANTICS_MOD = 'mod'


def pi_literal(index):
    """AIG literal for primary input ``index`` (0-based), LSB-first AIGER layout."""
    return 2 * (index + 1)


@dataclass(frozen=True)
class BitSource:
    """One operand bit: a primary input, or a tied constant 0/1."""

    kind: str
    index: int = 0
    value: int = 0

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
        if obj['kind'] == 'const':
            return BitSource.const(obj['value'])
        return BitSource.pi(obj['index'])


@dataclass(frozen=True)
class Operand:
    """An LSB-first operand: ``bits[k]`` is bit ``k`` (weight ``2**k``)."""

    width: int
    signed: bool
    bits: Tuple[BitSource, ...]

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
        return InputSpec(Operand.from_obj(obj['a']), Operand.from_obj(obj['b']),
                         Operand.from_obj(obj['c']) if 'c' in obj else None,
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
    vectors = [0] * pi_count
    for s, vals in enumerate(values):
        for operand, value in zip(spec.operands(), vals):
            word = value % (1 << operand.width)
            for k, bit in enumerate(operand.bits):
                if bit.kind == 'pi':
                    vectors[bit.index] |= ((word >> k) & 1) << s
    return vectors


def expected_result_bits(spec, count, seed):
    return [result_bit_value(spec, a) for a in sample_assignments(spec, count, seed)]


def proof_identity(raw_sha256, spec):
    """The proof identity: raw AIG bytes plus the logic specification."""
    return {'raw_sha256': raw_sha256,
            'spec_sha256': spec.spec_sha256(),
            'spec_version': spec.spec_version}


def identity_matches(record, raw_sha256, spec):
    return (record.get('raw_sha256') == raw_sha256
            and record.get('spec_sha256') == spec.spec_sha256()
            and record.get('spec_version') == spec.spec_version)

