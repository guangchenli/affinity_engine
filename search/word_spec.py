#!/usr/bin/env python3
"""Multi-output word specification: an ordered PO -> result-bit map (M3 line C).

A ``WordSpec`` wraps a base ``InputSpec`` template (operands, result width and
semantics) together with an ordered ``po_map`` of ``(output_index, result_bit)``
entries.  Every entry derives one single-bit ``InputSpec`` by
``dataclasses.replace`` over the same operands, so the per-bit identities share
the operand digest while each carries its own ``result_bit``/``output_index``.

The canonical order of ``po_map`` is by ``result_bit``; PO order (the AIG output
index) is decoupled from the bit position.  A *full word* declaration requires
the result bits to be a bijection onto ``0..result_width-1`` (a missing bit, a
duplicate result bit or a duplicate output index is rejected).  A *partial* map
is legal but only supports a per-bit conjunction, never a whole-word equality.
"""
import hashlib
import json
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Tuple

from input_spec import InputSpec, _duplicate_key_hook, _reject_unknown

WORD_VERSION = 1
_WORD_FIELDS = {'word_version', 'base', 'po_map'}
_ENTRY_FIELDS = {'output_index', 'result_bit'}


@dataclass(frozen=True)
class POEntry:
    """One retained AIG output mapped to its result bit position."""

    output_index: int
    result_bit: int

    def obj(self):
        return {'output_index': self.output_index, 'result_bit': self.result_bit}

    @staticmethod
    def from_obj(obj):
        _reject_unknown(obj, _ENTRY_FIELDS, 'po_map entry')
        try:
            return POEntry(int(obj['output_index']), int(obj['result_bit']))
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f'malformed po_map entry: {exc}') from exc


@dataclass(frozen=True)
class WordSpec:
    """A base specification plus an ordered PO -> result-bit map."""

    base: InputSpec
    po_map: Tuple[POEntry, ...]
    word_version: int = WORD_VERSION

    def __post_init__(self):
        # Canonical order is by result bit; a PO order that disagrees with the
        # bit positions is normalised here (乱序 map 按 result_bit 排序后聚合).
        object.__setattr__(self, 'po_map',
                           tuple(sorted(self.po_map, key=lambda e: e.result_bit)))

    # -- derived views -----------------------------------------------------
    @property
    def base_spec(self):
        """The operand-only template (result_bit/output_index are per entry)."""
        return replace(self.base, result_bit=0, output_index=0)

    def result_bits(self):
        return [e.result_bit for e in self.po_map]

    def output_indices(self):
        return [e.output_index for e in self.po_map]

    def per_bit(self, result_bit):
        """The single-bit ``InputSpec`` for a result bit (shared operands)."""
        entry = next(e for e in self.po_map if e.result_bit == result_bit)
        return replace(self.base, result_bit=entry.result_bit, output_index=entry.output_index)

    def entries(self):
        """Ordered ``(entry, single-bit InputSpec)`` pairs."""
        return [(e, self.per_bit(e.result_bit)) for e in self.po_map]

    def is_full_word(self):
        self.validate()
        return self.result_bits() == list(range(self.base.result_width))

    def claim(self):
        """``word`` for a complete bijection, else a per-bit ``conjunction``."""
        return 'word' if self.is_full_word() else 'conjunction'

    # -- validation --------------------------------------------------------
    def validate(self, pi_count=None, require_full=False):
        self.base_spec.validate(pi_count=pi_count)
        if self.word_version != WORD_VERSION:
            raise ValueError(f'unsupported word_version {self.word_version}')
        if not self.po_map:
            raise ValueError('a word spec needs at least one PO entry')
        width = self.base.result_width
        for e in self.po_map:
            if e.output_index < 0:
                raise ValueError('output_index must be nonnegative')
            if not 0 <= e.result_bit < width:
                raise ValueError(f'result_bit {e.result_bit} is outside result width {width}')
        bits, outs = self.result_bits(), self.output_indices()
        if len(set(bits)) != len(bits):
            raise ValueError(f'duplicate result_bit in po_map: {sorted(bits)}')
        if len(set(outs)) != len(outs):
            raise ValueError(f'duplicate output_index in po_map: {sorted(outs)}')
        if require_full and set(bits) != set(range(width)):
            missing = sorted(set(range(width)) - set(bits))
            raise ValueError(f'full-word requires result bits 0..{width - 1}; missing {missing}')
        return self

    # -- identity ----------------------------------------------------------
    def operand_digest(self):
        """A digest of the shared operands, result width and semantics."""
        body = self.base_spec.obj()
        for key in ('result_bit', 'output_index'):
            body.pop(key, None)
        body.pop('spec_version', None)
        return hashlib.sha256(
            json.dumps(body, sort_keys=True, separators=(',', ':')).encode()).hexdigest()

    def obj(self):
        return {'word_version': self.word_version, 'base': self.base_spec.obj(),
                'po_map': [e.obj() for e in self.po_map]}

    def canonical_json(self):
        return json.dumps(self.obj(), sort_keys=True, separators=(',', ':'))

    def word_sha256(self):
        return hashlib.sha256(self.canonical_json().encode()).hexdigest()

    @staticmethod
    def from_obj(obj):
        try:
            base = InputSpec.from_obj(obj['base'])
            po_map = tuple(POEntry.from_obj(e) for e in obj['po_map'])
            version = int(obj.get('word_version', WORD_VERSION))
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f'malformed word spec: {exc}') from exc
        return WordSpec(replace(base, result_bit=0, output_index=0), po_map, version)

    @staticmethod
    def from_json(text):
        return WordSpec.from_obj(json.loads(text))


def load_word_spec(path, strict=True):
    """Load a canonical ``WordSpec`` JSON document.

    In strict mode unknown fields and duplicate JSON keys are rejected, and the
    ``po_map`` must already be in canonical (result_bit-sorted) order; an
    out-of-order document is rejected rather than silently reordered.
    """
    text = path.read_text() if hasattr(path, 'read_text') else Path(path).read_text()
    obj = json.loads(text, object_pairs_hook=_duplicate_key_hook)
    if strict:
        _reject_unknown(obj, _WORD_FIELDS, 'word spec')
        entries = obj.get('po_map')
        if not isinstance(entries, list):
            raise ValueError('word spec po_map must be a JSON array')
        bits = []
        for entry in entries:
            _reject_unknown(entry, _ENTRY_FIELDS, 'po_map entry')
            bits.append(int(entry['result_bit']))
        if bits != sorted(bits):
            raise ValueError('po_map must be ordered by result_bit (out-of-order map)')
    return WordSpec.from_obj(obj).validate()
