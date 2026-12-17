#!/usr/bin/env python3
"""Cofactor a raw AIG by tying primary inputs to constants (scenario B front end).

The returned graph is the original gate list **verbatim**, followed by a rebuilt
copy of the cone whose value changed, with every use of a tied primary input
replaced by its constant.  Keeping the original prefix means ``prefixCheck``
between the original and the cofactor holds, so the existing prefix-equivalence
lemma (``OriginalAIG.prefixDenote``) carries results proven on the cofactor back
to the original graph.

The primary-input count never changes: a tied input keeps its index and simply
becomes unused, so a keep-layout specification stays valid and the ``n``-based
invariants of every downstream stage are preserved.

``pi_values`` maps a 0-based primary-input index to 0/1.  Bits (the operand bits
the assumption refers to) are resolved to these indices by
:func:`assumed_spec.forced_pi_values`.
"""
from aigio import Builder, read


def build_cofactor(n, gates, outputs, pi_values):
    """Return ``(cof_gates, cof_outputs)`` with the original prefix preserved.

    ``n``, ``gates`` and ``outputs`` describe the raw graph (as returned by
    :func:`aigio.read`); ``pi_values`` ties primary inputs to constants.  The
    original gates are copied unchanged and the rebuilt cone is appended, so
    ``cof_gates[:len(gates)] == list(gates)``.
    """
    builder = Builder(n)
    builder.gates = list(gates)
    builder.canon = {gate: 2 * (n + i + 1) for i, gate in enumerate(gates)}

    def resolve(lit, built):
        head = lit // 2
        if head == 0:
            return lit
        if head <= n:
            value = pi_values.get(head - 1)
            return lit if value is None else (value ^ (lit & 1))
        return built[head] ^ (lit & 1)

    built = {}
    for index, (x, y) in enumerate(gates, start=n + 1):
        built[index] = builder.land(resolve(x, built), resolve(y, built))
    cof_outputs = [resolve(out, built) for out in outputs]
    return builder.gates, cof_outputs


def cofactor_aig_bytes(n, gates, outputs, pi_values):
    """Encode the cofactored graph (same primary-input count and outputs)."""
    cof_gates, cof_outputs = build_cofactor(n, gates, outputs, pi_values)
    builder = Builder(n)
    builder.gates = cof_gates
    return builder.encode(cof_outputs)


def cofactor_file(path, pi_values):
    """Return the cofactored AIG bytes for the graph stored at ``path``."""
    n, gates, outputs = read(path)
    return cofactor_aig_bytes(n, gates, outputs, pi_values)
