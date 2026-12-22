"""The building's plan as a set of grid cells: a rectangle with an L, T or U cut-out.

Cells here are PHYSICAL: (u, v) counted from the min-X / min-Y corner. Walls go on every
cell edge that has no neighbor, so any 90-degree shape works without corner modules.
"""

# A wall slot's local_pos is its position along the side plus INSET_STEP * how many cells the
# wall is set back from the outer edge it faces. Outer walls have inset 0, so their keys are
# the same as in a plain rectangle (presets and manual edits stay valid).
INSET_STEP = 1000


def along_of(local_pos):
    return local_pos % INSET_STEP


def inset_of(local_pos):
    return local_pos // INSET_STEP


def _cutouts(shape, size_x, size_y, cut_x, cut_y, cut_corner, cut_side):
    """The removed rectangles as (u0, v0, width, depth). Sizes are clamped so the building
    always stays in one piece; empty when the building is too small for the shape."""
    if shape == 'L':
        w, d = min(cut_x, size_x - 1), min(cut_y, size_y - 1)
        if w < 1 or d < 1:
            return []
        u0 = size_x - w if 'E' in cut_corner else 0
        v0 = size_y - d if 'N' in cut_corner else 0
        return [(u0, v0, w, d)]

    if shape not in ('T', 'U'):
        return []

    # Work as if the cuts are on a N/S side; E/W swaps the two axes.
    swap = cut_side in ('E', 'W')
    n_along, n_deep = (size_y, size_x) if swap else (size_x, size_y)
    w, d = (cut_y, cut_x) if swap else (cut_x, cut_y)
    d = min(d, n_deep - 1)
    w = min(w, n_along - 2 if shape == 'U' else (n_along - 1) // 2)
    if w < 1 or d < 1:
        return []
    deep_start = n_deep - d if cut_side in ('N', 'E') else 0
    starts = [(n_along - w) // 2] if shape == 'U' else [0, n_along - w]
    if swap:
        return [(deep_start, a, d, w) for a in starts]
    return [(a, deep_start, w, d) for a in starts]


def is_shaped(shape, size_x, size_y, cut_x, cut_y, cut_corner, cut_side):
    return bool(_cutouts(shape, size_x, size_y, cut_x, cut_y, cut_corner, cut_side))


def cutouts(props):
    return _cutouts(
        props.shape, props.size_x, props.size_y, props.cut_x, props.cut_y,
        props.cut_corner, props.cut_side,
    )


def cut_size(props, axis):
    """The cut-out size along 'X' or 'Y' actually in effect (after clamping), or 0."""
    rects = cutouts(props)
    return rects[0][2 if axis == 'X' else 3] if rects else 0


def inner_edges(props):
    """The walls that border a cut-out, one entry per edge: (axis, side, inset, u, v).
    axis is the cut size that moves this wall, side/inset identify its wall slots, and
    (u, v) is the middle of the edge in cell units."""
    result = []
    for u0, v0, w, d in cutouts(props):
        if u0 > 0:
            result.append(('X', 'E', props.size_x - u0, u0, v0 + d / 2.0))
        if u0 + w < props.size_x:
            result.append(('X', 'W', u0 + w, u0 + w, v0 + d / 2.0))
        if v0 > 0:
            result.append(('Y', 'N', props.size_y - v0, u0 + w / 2.0, v0))
        if v0 + d < props.size_y:
            result.append(('Y', 'S', v0 + d, u0 + w / 2.0, v0 + d))
    return result


def cells(props):
    """Set of (u, v) cells the building occupies."""
    result = {(u, v) for u in range(props.size_x) for v in range(props.size_y)}
    for u0, v0, w, d in cutouts(props):
        result -= {(u, v) for u in range(u0, u0 + w) for v in range(v0, v0 + d)}
    return result


def logical(u, size, extend):
    """Cell index as the generator counts it: from the max edge when growing toward minus."""
    return size - 1 - u if extend == 'NEG' else u


def walls(props):
    """Every exterior wall as (i, j, side, local_pos), i/j being logical cell indices.
    Ordered S, E, N, W."""
    footprint = cells(props)
    neighbor = {'S': (0, -1), 'E': (1, 0), 'N': (0, 1), 'W': (-1, 0)}
    result = []
    for side, (du, dv) in neighbor.items():
        run = []
        for u, v in footprint:
            if (u + du, v + dv) in footprint:
                continue
            i = logical(u, props.size_x, props.extend_x)
            j = logical(v, props.size_y, props.extend_y)
            inset = {'S': v, 'N': props.size_y - 1 - v, 'W': u, 'E': props.size_x - 1 - u}[side]
            along = i if side in ('S', 'N') else j
            run.append((i, j, side, along + INSET_STEP * inset))
        # N and W run backwards so the list walks around the building
        run.sort(key=lambda w: w[3], reverse=side in ('N', 'W'))
        result.extend(run)
    return result
