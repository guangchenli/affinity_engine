"""Geometry shared by partial product discovery and proof generation."""
from input_spec import operand_roles

MODELS = ('radix8', 'radix4', 'radix2', 'simple')
STRIDE = {'radix8': 3, 'radix4': 2, 'radix2': 1, 'simple': 1}


def row_count(model, width):
    stride = STRIDE[model]
    return width if model == 'simple' else (width + stride) // stride


def row_width(model, width):
    return width if model == 'simple' else width + STRIDE[model]


def cross_term_row(spec):
    """Whether the positive cross row ``q = s_a ∧ s_b`` must be materialized.

    The full signed identity carries the cross term ``2^(na+nb) s_a s_b``. It is
    a multiple of ``2^W`` -- and therefore invisible modulo the observed width --
    exactly when the result width does not exceed ``na+nb``. A wider result (a
    signed MAC, or any explicit ``result_width > na+nb``) keeps it alive and
    demands the row. The value comes from the *logical* operands, so it never
    depends on which operand plays the Booth recoder/data role.
    """
    return (spec.a.signed and spec.b.signed
            and spec.result_width > spec.a.width + spec.b.width)


def row_kinds(model, spec, swap_operands=False):
    """The per-row kind labels, aligned one-to-one with ``row_geometry``.

    ``data`` rows are the unsigned AND (``simple``) or Booth partial-product
    rows; ``corr_recoder`` and ``corr_data`` are the decision A-1 sign
    correction rows (the Booth recoder sign is already carried by the extended
    controls, so Booth only ever has ``corr_data``); ``cross`` is the positive
    single-bit cross row. This is the single authority the emitters use instead
    of the brittle "the data correction is the last row" test.
    """
    recoder, data = operand_roles(spec, swap_operands)
    kinds = []
    if model == 'simple':
        kinds += ['data'] * recoder.width
    else:
        kinds += ['data'] * row_count(model, recoder.width)
    if model == 'simple' and recoder.signed:
        kinds.append('corr_recoder')
    if data.signed:
        kinds.append('corr_data')
    if cross_term_row(spec):
        kinds.append('cross')
    return kinds


def row_geometry(model, spec, swap_operands=False):
    """Per-row ``(shift, width)`` for the partial product rows.

    The row shifts are the single authority for the "row shift" assumption that
    previously appeared as ``STRIDE[model]*j`` in the reference, the frontier
    builder, the peeler and the emitters. Unsigned layouts reproduce exactly
    ``[(STRIDE[model]*j, row_width(model, data_width)) ...]`` so every existing
    artifact stays byte-identical.

    For the signed ``simple`` model the unsigned AND rows are kept untouched
    (decision A-1: data words stay zero-extended) and up to two sign-correction
    rows are appended:

    * the recoder operand's sign flips the data word at ``shift = recoder_width``
      (the ``-s_a 2^na B_u`` term), and
    * the data operand's sign flips the recoder word at ``shift = data_width``
      (the ``-s_b 2^nb A_u`` term).

    Each correction row carries a magnitude word whose width is the *other*
    operand's width, so the per-row width is not the global ``row_width``.

    When both operands are signed and the result is wider than ``na+nb`` one
    further positive single-bit cross row ``q = a.MSB ∧ b.MSB`` is appended at
    ``shift = na+nb`` (width 1); it supplies the surviving ``2^(na+nb) s_a s_b``
    term. New rows are always appended after the legacy rows, so old row numbers
    never shift.
    """
    recoder, data = operand_roles(spec, swap_operands)
    nr, nd = recoder.width, data.width
    geometry = []
    data_index = 0
    for kind in row_kinds(model, spec, swap_operands):
        if kind == 'data':
            if model == 'simple':
                geometry.append((data_index, nd))
            else:
                geometry.append((STRIDE[model] * data_index, row_width(model, nd)))
            data_index += 1
        elif kind == 'corr_recoder':
            geometry.append((nr, nd))
        elif kind == 'corr_data':
            geometry.append((nd, nr))
        elif kind == 'cross':
            geometry.append((nr + nd, 1))
        else:  # pragma: no cover - guarded by row_kinds
            raise ValueError(f'unknown row kind {kind!r}')
    return geometry


def row_layout(model, spec, swap_operands=False):
    """The ordered row shifts (the frozen ``row_layout(model,spec,swap)`` helper)."""
    return [shift for shift, _ in row_geometry(model, spec, swap_operands)]
