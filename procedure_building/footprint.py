"""The building's plan as a set of grid cells: the main rectangle plus L, T or U wings.

Cells are PHYSICAL: (u, v) counted from the min-X / min-Y corner of the main rectangle
(Length x Width); wings stick out of one of its sides. Walls go on every cell edge that has
no neighbor, so no corner modules are needed.
"""

MIN_SIDE = 3  # a wing only fits on a side at least this long

# A wall slot's local_pos is its position along the side plus OUT_STEP * how many cells the
# wall stands beyond (positive) or behind (negative) the main rectangle's edge it faces.
# Walls on that edge have 0, so their keys are the same as in a plain rectangle.
OUT_STEP = 1000


def along_of(local_pos):
    return (local_pos + OUT_STEP // 2) % OUT_STEP - OUT_STEP // 2


def out_of(local_pos):
    return (local_pos + OUT_STEP // 2) // OUT_STEP


def side_length(props, side):
    return props.size_x if side in ('N', 'S') else props.size_y


def fits(props, side=None):
    return side_length(props, side or props.wing_side) >= MIN_SIDE


def max_width(props):
    n = side_length(props, props.wing_side)
    return {'L': n - 1, 'T': n - 2, 'U': (n - 1) // 2}.get(props.shape, 0)


def wing_width(props):
    """The wing width actually in effect (the field is clamped to what the side allows)."""
    return min(props.wing_width, max_width(props))


def is_shaped(props):
    return props.shape != 'RECT' and fits(props)


def wings(props):
    """The wings as (u0, v0, size_u, size_v) rectangles outside the main rectangle."""
    if not is_shaped(props):
        return []
    n = side_length(props, props.wing_side)
    w, d = wing_width(props), props.wing_depth
    if props.shape == 'L':
        starts = [0 if props.wing_end == 'START' else n - w]
    elif props.shape == 'T':
        starts = [(n - w) // 2]
    else:
        starts = [0, n - w]
    if props.wing_side == 'N':
        return [(a, props.size_y, w, d) for a in starts]
    if props.wing_side == 'S':
        return [(a, -d, w, d) for a in starts]
    if props.wing_side == 'E':
        return [(props.size_x, a, d, w) for a in starts]
    return [(-d, a, d, w) for a in starts]


def cells(props):
    """Set of (u, v) cells the building occupies."""
    result = {(u, v) for u in range(props.size_x) for v in range(props.size_y)}
    for u0, v0, w, d in wings(props):
        result |= {(u, v) for u in range(u0, u0 + w) for v in range(v0, v0 + d)}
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
            out = {'S': -v, 'N': v - props.size_y + 1, 'W': -u, 'E': u - props.size_x + 1}[side]
            along = i if side in ('S', 'N') else j
            run.append((i, j, side, along + OUT_STEP * out))
        # N and W run backwards so the list walks around the building
        run.sort(key=lambda w: (along_of(w[3]), out_of(w[3])), reverse=side in ('N', 'W'))
        result.extend(run)
    return result
