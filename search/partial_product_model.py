"""Geometry shared by partial product discovery and proof generation."""
from input_spec import operand_roles

MODELS = ('radix8', 'radix4', 'radix2', 'simple')
STRIDE = {'radix8': 3, 'radix4': 2, 'radix2': 1, 'simple': 1}


def row_count(model, width):
    stride = STRIDE[model]
    return width if model == 'simple' else (width + stride) // stride


def row_width(model, width):
    return width if model == 'simple' else width + STRIDE[model]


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
    """
    recoder, data = operand_roles(spec, swap_operands)
    nr, nd = recoder.width, data.width
    if model == 'simple':
        geometry = [(j, nd) for j in range(nr)]
        if recoder.signed:
            geometry.append((nr, nd))
        if data.signed:
            geometry.append((nd, nr))
        return geometry
    stride = STRIDE[model]
    wide = row_width(model, nd)
    geometry = [(stride * j, wide) for j in range(row_count(model, nr))]
    if data.signed:
        # The data operand's sign still needs a correction row (``-s_b 2^nb A_u``)
        # at shift ``nd`` whose magnitude is the *recoder* word; the recoder sign
        # itself is already carried by the MSB-extended Booth controls.
        geometry.append((nd, nr))
    return geometry


def row_layout(model, spec, swap_operands=False):
    """The ordered row shifts (the frozen ``row_layout(model,spec,swap)`` helper)."""
    return [shift for shift, _ in row_geometry(model, spec, swap_operands)]
