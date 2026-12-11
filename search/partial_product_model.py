"""Geometry shared by partial product discovery and proof generation."""

MODELS = ('radix8', 'radix4', 'radix2', 'simple')
STRIDE = {'radix8': 3, 'radix4': 2, 'radix2': 1, 'simple': 1}


def row_count(model, width):
    stride = STRIDE[model]
    return width if model == 'simple' else (width + stride) // stride


def row_width(model, width):
    return width if model == 'simple' else width + STRIDE[model]
