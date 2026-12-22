import math

import blf
import bpy
import gpu
from gpu_extras.batch import batch_for_shader
from bpy_extras.view3d_utils import location_3d_to_region_2d
from mathutils import Matrix, Vector

from . import footprint
from . import generator as pb_generator

AXIS_NAMES = {'X': "Length", 'Y': "Width", 'Z': "Floors"}
AXIS_PROPS = {'X': 'size_x', 'Y': 'size_y', 'Z': 'floors'}
AXIS_COLORS = {'X': (0.66, 0.46, 0.90), 'Y': (0.55, 0.74, 0.32), 'Z': (0.36, 0.58, 0.92)}

BUTTON_RADIUS = 26.0
PAIR_GAP = 64.0  # px between the "+" and "-" of one axis
WING_RADIUS = 20.0
WING_GAP = 46.0  # wing pairs lie side by side, unlike the stacked Length/Width/Floors pairs
WING_COLORS = {'DEPTH': (0.93, 0.62, 0.22), 'WIDTH': (0.18, 0.72, 0.70)}
ARROW_RADIUS = 30.0


def _mirror_slots(axis, count):
    """Renumber the cells along one axis (k -> count-1-k) on the existing building."""
    building = bpy.data.collections.get(pb_generator.BUILDING_COLLECTION_NAME)
    if building is None:
        return
    sides = ('S', 'N') if axis == 'X' else ('E', 'W')
    grid_key = 'pb_grid_i' if axis == 'X' else 'pb_grid_j'
    for obj in building.objects:
        role = obj.get('pb_role')
        if role in ('wall', 'balcony') and obj.get('pb_side') in sides and 'pb_local_pos' in obj:
            pos = obj['pb_local_pos']  # keep the wall's setback, mirror its position
            obj['pb_local_pos'] = pos + count - 1 - 2 * footprint.along_of(pos)
        elif role == 'roof' and grid_key in obj:
            obj[grid_key] = count - 1 - obj[grid_key]


def _building_objects(role):
    building = bpy.data.collections.get(pb_generator.BUILDING_COLLECTION_NAME)
    if building is None:
        return []
    return [o for o in building.objects if o.get('pb_role') == role and 'pb_local_pos' in o]


def _follow_walls(old_walls, new_walls, repeat):
    """Swaps and balconies of a wall that moves in or out (a wing growing deeper) follow it:
    same side, same position along it, another distance. With `repeat`, a block that instead
    joins a wall that stays put (a wing getting wider) is treated as new, so it matches its
    new neighbours rather than bringing the module of the wall it left. Returns the
    (side, local_pos) slots to fill from the neighbours."""
    old = {(side, pos) for _i, _j, side, pos in old_walls}
    new = {(side, pos) for _i, _j, side, pos in new_walls}
    standing = {(side, footprint.out_of(pos)) for side, pos in old & new}
    moves = {}
    for side, pos in old - new:
        targets = [p for s, p in new - old
                   if s == side and footprint.along_of(p) == footprint.along_of(pos)]
        if len(targets) == 1 and not (repeat and (side, footprint.out_of(targets[0])) in standing):
            moves[(side, pos)] = targets[0]
    for obj in _building_objects('wall') + _building_objects('balcony'):
        target = moves.get((obj.get('pb_side'), obj['pb_local_pos']))
        if target is not None:
            obj['pb_local_pos'] = target
    return new - old - {(side, pos) for (side, _old), pos in moves.items()}


def _repeat_into(fresh):
    """New wall slots copy the nearest block of the same wall (module and balcony), so a
    growing wing does not sprout default modules."""
    walls = {(o['pb_floor'], o['pb_side'], o['pb_local_pos']): o for o in _building_objects('wall')}
    balconies = {
        (o['pb_floor'], o['pb_side'], o['pb_local_pos']): o for o in _building_objects('balcony')
    }
    for (floor, side, pos), wall in walls.items():
        if (side, pos) not in fresh:
            continue
        donors = [
            (abs(p - pos), p) for f, s, p in walls
            if f == floor and s == side and (s, p) not in fresh
            and footprint.out_of(p) == footprint.out_of(pos)
        ] or [
            (abs(footprint.out_of(p) - footprint.out_of(pos)), p) for f, s, p in walls
            if f == floor and s == side and (s, p) not in fresh
        ]
        if not donors:
            continue
        key = (floor, side, min(donors)[1])
        wall.instance_collection = walls[key].instance_collection
        balcony = balconies.get(key)
        if balcony is not None:
            copy = balcony.copy()
            copy.location = wall.location
            copy.rotation_euler = wall.rotation_euler
            copy['pb_local_pos'] = pos
            wall.users_collection[0].objects.link(copy)
    pb_generator.refresh_building_stats()


def _rebuild_following(props, old_walls):
    """Generate after a shape change, carrying edits over to moved and new walls."""
    fresh = _follow_walls(old_walls, footprint.walls(props), props.repeat_last_column)
    result = bpy.ops.pb.generate_building()
    if 'FINISHED' in result and props.repeat_last_column:
        _repeat_into(fresh)
    return result


class PB_OT_set_shape(bpy.types.Operator):
    bl_idname = "pb.set_shape"
    bl_label = "Set Building Shape"
    bl_options = {'REGISTER', 'UNDO'}

    shape: bpy.props.StringProperty(options={'SKIP_SAVE'})
    side: bpy.props.StringProperty(options={'SKIP_SAVE'})
    end: bpy.props.StringProperty(options={'SKIP_SAVE'})

    @classmethod
    def description(cls, context, properties):
        """One tooltip per button."""
        if properties.side:
            name = {'N': "north (+Y)", 'E': "east (+X)", 'S': "south (-Y)", 'W': "west (-X)"}[properties.side]
            return f"Wings stick out of the {name} side. It must be {footprint.MIN_SIDE}+ modules long"
        if properties.end:
            along_x = context.scene.pb_props.wing_side in ('N', 'S')
            start, stop = ("west", "east") if along_x else ("south", "north")
            return f"Put the wing at the {start if properties.end == 'START' else stop} end of the side"
        return {
            'RECT': "Plain rectangle, Length x Width",
            'L': "L plan: one wing at the end of a side (2 x 2 to start with)",
            'T': "T plan: one wing in the middle of a side (2 x 2 to start with)",
            'U': "U plan: two wings at both ends of a side (2 x 2 to start with)",
        }.get(properties.shape, "Change the plan of the building")

    def execute(self, context):
        props = context.scene.pb_props
        if self.shape and self.shape != props.shape:
            props.shape = self.shape
            props.wing_width = props.wing_depth = 2  # every new shape starts with 2 x 2 wings
        if self.side:
            props.wing_side = self.side
        if self.end:
            props.wing_end = self.end
        if props.shape != 'RECT' and not footprint.fits(props):
            for side in ('S', 'E'):  # the other direction may be long enough
                if footprint.fits(props, side):
                    props.wing_side = side
                    break
            else:
                props.shape = 'RECT'
                self.report({'ERROR'}, f"Needs a side of at least {footprint.MIN_SIDE} modules")
                return {'CANCELLED'}
        return bpy.ops.pb.generate_building()


class PB_OT_resize_wing(pb_generator.NeedsCurrentBuilding, bpy.types.Operator):
    bl_idname = "pb.resize_wing"
    bl_label = "Resize Wing"
    bl_options = {'REGISTER', 'UNDO'}

    dimension: bpy.props.EnumProperty(
        items=[('WIDTH', "Width", ""), ('DEPTH', "Depth", "")], default='DEPTH',
    )
    delta: bpy.props.IntProperty(default=1)

    @classmethod
    def description(cls, context, properties):
        sign = "+" if properties.delta > 0 else "-"
        return f"Wing {properties.dimension.lower()} {sign}1 module, then rebuild"

    def execute(self, context):
        props = context.scene.pb_props
        if not footprint.is_shaped(props):
            return {'CANCELLED'}
        if self.dimension == 'DEPTH':
            attr, value = 'wing_depth', props.wing_depth + self.delta
            limit = None
        else:
            attr, value = 'wing_width', footprint.wing_width(props) + self.delta
            limit = footprint.max_width(props)
        if value < 1 or (limit is not None and value > limit):
            self.report({'INFO'}, "Make this side of the house longer first")
            return {'CANCELLED'}
        old_walls = footprint.walls(props)
        setattr(props, attr, value)
        return _rebuild_following(props, old_walls)


class PB_OT_resize(pb_generator.NeedsCurrentBuilding, bpy.types.Operator):
    bl_idname = "pb.resize"
    bl_label = "Resize Building"
    bl_options = {'REGISTER', 'UNDO'}

    axis: bpy.props.EnumProperty(
        items=[('X', "Length", ""), ('Y', "Width", ""), ('Z', "Floors", "")],
        default='X',
    )
    delta: bpy.props.IntProperty(default=1)
    side: bpy.props.EnumProperty(
        items=[('NONE', "None", ""), ('NEG', "Min end", ""), ('POS', "Max end", "")],
        default='NONE',
    )

    @classmethod
    def description(cls, context, properties):
        sign = "+" if properties.delta > 0 else "-"
        where = {'NEG': " on this side", 'POS': " on this side"}.get(properties.side, "")
        return f"{AXIS_NAMES[properties.axis]} {sign}1 module{where}, then rebuild"

    def execute(self, context):
        props = context.scene.pb_props
        attr = AXIS_PROPS[self.axis]
        value = max(1, getattr(props, attr) + self.delta)
        if value == getattr(props, attr):
            return {'CANCELLED'}

        wing_axis = 'X' if props.wing_side in ('N', 'S') else 'Y'
        if footprint.is_shaped(props) and self.axis == wing_axis and value < footprint.MIN_SIDE:
            self.report({'INFO'}, f"A side with wings needs {footprint.MIN_SIDE}+ modules")
            return {'CANCELLED'}

        shift = None
        if self.axis in ('X', 'Y') and self.side != 'NONE':
            # Grow/shrink the clicked end: the opposite end stays where it is in the world.
            ext_attr = 'extend_x' if self.axis == 'X' else 'extend_y'
            edge = pb_generator._axis_far if self.side == 'NEG' else pb_generator._axis_near
            old_fixed = edge(getattr(props, ext_attr), getattr(props, attr) * props.module_size)
            new_ext = 'NEG' if self.side == 'NEG' else 'POS'
            if (getattr(props, ext_attr) == 'NEG') != (new_ext == 'NEG'):
                # NEG counts cells from the other end: renumber the slots so every block
                # (swaps, balconies, roof tiles) stays on the same spot instead of mirroring.
                _mirror_slots(self.axis, getattr(props, attr))
            setattr(props, ext_attr, new_ext)
            new_fixed = edge(getattr(props, ext_attr), value * props.module_size)
            shift = (0 if self.axis == 'X' else 1, old_fixed - new_fixed)

        old_walls = footprint.walls(props)  # after any mirroring above
        setattr(props, attr, value)
        if footprint.is_shaped(props):
            fresh = _follow_walls(old_walls, footprint.walls(props), props.repeat_last_column)
            result = bpy.ops.pb.generate_building()
            # Length/Width/Floors have their own repeat in the generator; only the walls
            # next to a moving wing are left for this one.
            if 'FINISHED' in result and self.axis != 'Z' and props.repeat_last_column:
                _repeat_into(fresh)
        else:
            result = bpy.ops.pb.generate_building()
        if shift is not None and 'FINISHED' in result:
            root = bpy.data.objects.get(pb_generator.BUILDING_ROOT_NAME)
            if root is not None:
                root.location[shift[0]] += shift[1]
        return result


def _style_of(obj):
    """The style part of the module an object currently shows (PB_<band>_<style>)."""
    coll = obj.instance_collection
    if coll is None:
        return None
    parts = coll.name.split('_', 2)
    return parts[2] if len(parts) == 3 else None


class PB_OT_cycle_module(pb_generator.NeedsCurrentBuilding, bpy.types.Operator):
    bl_idname = "pb.cycle_module"
    bl_label = "Previous / Next Module"
    bl_options = {'REGISTER', 'UNDO'}

    direction: bpy.props.IntProperty(default=1)

    @classmethod
    def description(cls, context, properties):
        which = "Next" if properties.direction > 0 else "Previous"
        return f"{which} module from the Replace with list: swaps the selected blocks"

    def execute(self, context):
        from . import properties as pb_properties

        obj = context.active_object
        if obj is None or 'pb_band' not in obj:
            return {'CANCELLED'}
        props = context.scene.pb_props
        names = [i[0] for i in pb_properties.get_swap_style_items(None, context) if i[0] != 'NONE']
        if len(names) < 2:
            self.report({'INFO'}, "No other module of this kind in the library")
            return {'CANCELLED'}
        current = _style_of(obj)
        index = names.index(current) if current in names else (-1 if self.direction > 0 else 0)
        props.swap_style = names[(index + self.direction) % len(names)]
        return bpy.ops.pb.swap_module(also_matching=False)


def _module_label(context, obj):
    """'StyleB  (2/3)': which module the selected block shows and its place in the list."""
    from . import properties as pb_properties

    current = _style_of(obj)
    if current is None:
        return ""
    try:
        names = [i[0] for i in pb_properties.get_swap_style_items(None, context) if i[0] != 'NONE']
    except Exception:
        names = []
    if current in names and len(names) > 1:
        return f"{current}  ({names.index(current) + 1}/{len(names)})"
    return current


def _building_bounds(props):
    building = bpy.data.collections.get(pb_generator.BUILDING_COLLECTION_NAME)
    if building is None:
        return None
    points = [
        o.matrix_world.translation for o in building.objects
        if o.get('pb_role') == 'wall' and o.get('pb_floor', 0) >= 0
    ]
    if not points:
        return None
    xs = [p.x for p in points]
    ys = [p.y for p in points]
    zs = [p.z for p in points]
    return min(xs), max(xs), min(ys), max(ys), min(zs), max(zs) + props.module_height


def _project(context, point):
    if context.region is None or context.region_data is None:
        return None
    return location_3d_to_region_2d(context.region, context.region_data, point)


def _place(gizmo, xy, radius):
    """Put a button at a screen position; the radius is in pixels."""
    if xy is None:
        gizmo.hide = True
        return
    gizmo.hide = False
    gizmo.px = float(xy[0])
    gizmo.py = float(xy[1])
    gizmo.radius = float(radius)


def _circle(cx, cy, r, segments=28):
    return [(cx + math.cos(a) * r, cy + math.sin(a) * r)
            for a in (i * 2.0 * math.pi / segments for i in range(segments))]


class PB_GT_circle_button(bpy.types.Gizmo):
    """Round pixel-sized button: the same size and click area in any view."""
    bl_idname = "PB_GT_circle_button"

    def setup(self):
        self.px = 0.0
        self.py = 0.0
        self.radius = 14.0
        self.symbol = 'PLUS'
        self.label = ""
        self.label_x = 0.0
        self.label_y = 0.0

    def test_select(self, context, location):
        dx = location[0] - self.px
        dy = location[1] - self.py
        return 0 if dx * dx + dy * dy <= (self.radius + 6.0) ** 2 else -1

    def draw(self, context):
        cx, cy, r = self.px, self.py, self.radius
        hot = self.is_highlight
        rgb = tuple(self.color)
        shader = gpu.shader.from_builtin('UNIFORM_COLOR')
        gpu.state.blend_set('ALPHA')

        def fill(points, color, kind='TRI_FAN'):
            batch = batch_for_shader(shader, kind, {"pos": points})
            shader.bind()
            shader.uniform_float("color", color)
            batch.draw(shader)

        scale = 1.12 if hot else 1.0
        fill([(cx, cy)] + _circle(cx, cy, r * scale) + [(cx + r * scale, cy)],
             rgb + (0.95 if hot else 0.38,))
        gpu.state.line_width_set(1.5)
        outline = _circle(cx, cy, r * scale)
        fill(outline + [outline[0]], (0.0, 0.0, 0.0, 0.5 if hot else 0.18), 'LINE_STRIP')
        white = (1.0, 1.0, 1.0, 1.0 if hot else 0.6)
        k = r * 0.5
        gpu.state.line_width_set(2.5)
        if self.symbol == 'PLUS':
            fill([(cx - k, cy), (cx + k, cy)], white, 'LINES')
            fill([(cx, cy - k), (cx, cy + k)], white, 'LINES')
        elif self.symbol == 'MINUS':
            fill([(cx - k, cy), (cx + k, cy)], white, 'LINES')
        else:
            d = 1.0 if self.symbol == 'RIGHT' else -1.0
            fill([(cx + d * k, cy), (cx - d * k * 0.7, cy + k), (cx - d * k * 0.7, cy - k)],
                 white, 'TRIS')
        gpu.state.line_width_set(1.0)
        gpu.state.blend_set('NONE')
        if self.label:
            font = 0
            blf.size(font, 18.0)
            width, height = blf.dimensions(font, self.label)
            pad = 7.0
            x, y = self.label_x - width / 2.0, self.label_y - height / 2.0
            gpu.state.blend_set('ALPHA')
            fill([(x - pad, y - pad), (x + width + pad, y - pad), (x + width + pad, y + height + pad),
                  (x - pad, y + height + pad)], (0.08, 0.08, 0.08, 0.78))
            gpu.state.blend_set('NONE')
            blf.color(font, 1.0, 1.0, 1.0, 1.0)
            blf.position(font, x, y, 0.0)
            blf.draw(font, self.label)


class PB_GGT_controls(bpy.types.GizmoGroup):
    bl_idname = "PB_GGT_controls"
    bl_label = "ProcBuilder viewport controls"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'WINDOW'
    bl_options = {'PERSISTENT'}

    @classmethod
    def poll(cls, context):
        props = getattr(context.scene, "pb_props", None)
        return (
            props is not None and (props.show_size_controls or props.show_module_controls)
            and bpy.data.collections.get(pb_generator.BUILDING_COLLECTION_NAME) is not None
            and not pb_generator.is_stale(props)  # no editing until it is regenerated
        )

    def _button(self, icon, color, radius, operator, **op_props):
        gz = self.gizmos.new("PB_GT_circle_button")
        gz.symbol = icon
        gz.color = color
        gz.use_tooltip = True
        target = gz.target_set_operator(operator)
        for key, value in op_props.items():
            setattr(target, key, value)
        return gz

    def setup(self, context):
        self.size_buttons = {}
        for axis, side in (('X', 'NEG'), ('X', 'POS'), ('Y', 'NEG'), ('Y', 'POS'), ('Z', 'NONE')):
            for delta, symbol in ((1, 'PLUS'), (-1, 'MINUS')):
                self.size_buttons[(axis, side, delta)] = self._button(
                    symbol, AXIS_COLORS[axis], BUTTON_RADIUS, "pb.resize",
                    axis=axis, delta=delta, side=side,
                )
        # two depth pairs (U has two wing tips) and one width pair
        self.wing_buttons = [
            {
                delta: self._button(
                    symbol, WING_COLORS[dimension], WING_RADIUS, "pb.resize_wing",
                    dimension=dimension, delta=delta,
                )
                for delta, symbol in ((1, 'PLUS'), (-1, 'MINUS'))
            }
            for dimension in ('DEPTH', 'DEPTH', 'WIDTH')
        ]
        self.arrow_prev = self._button(
            'LEFT', (0.9, 0.9, 0.9), ARROW_RADIUS, "pb.cycle_module", direction=-1,
        )
        self.arrow_next = self._button(
            'RIGHT', (0.9, 0.9, 0.9), ARROW_RADIUS, "pb.cycle_module", direction=1,
        )

    def _wing_anchors(self, props, bounds):
        """World points for the wing buttons: (slot, point). Slots 0/1 are depth at the wing
        tips, slot 2 is width beside the first wing."""
        root = bpy.data.objects.get(pb_generator.BUILDING_ROOT_NAME)
        rects = footprint.wings(props)
        if root is None or not rects:
            return []
        ms = props.module_size
        x0 = pb_generator._axis_near(props.extend_x, props.size_x * ms)
        y0 = pb_generator._axis_near(props.extend_y, props.size_y * ms)
        zmid = bounds[4] + (bounds[5] - bounds[4]) * 0.35
        side = props.wing_side

        def world(u, v):
            point = root.matrix_world @ Vector((x0 + u * ms, y0 + v * ms, 0.0))
            point.z = zmid
            return point

        anchors = []
        for slot, (u0, v0, w, d) in enumerate(rects):
            tip = {'N': (u0 + w / 2, v0 + d + 0.8), 'S': (u0 + w / 2, v0 - 0.8),
                   'E': (u0 + w + 0.8, v0 + d / 2), 'W': (u0 - 0.8, v0 + d / 2)}[side]
            anchors.append((slot, world(*tip)))
        u0, v0, w, d = rects[0]
        # beside the first wing, on its side facing the rest of the house
        toward_start = props.shape == 'L' and props.wing_end == 'END'
        if side in ('N', 'S'):
            beside = (u0 - 0.8 if toward_start else u0 + w + 0.8, v0 + d / 2)
        else:
            beside = (u0 + w / 2, v0 - 0.8 if toward_start else v0 + d + 0.8)
        anchors.append((2, world(*beside)))
        return anchors

    def _place_size_buttons(self, context, props, bounds):
        """Length/Width/Floors pairs plus the wing pairs, pushed apart where they overlap."""
        ms = props.module_size
        xmin, xmax, ymin, ymax, zmin, ztop = bounds
        cx, cy = (xmin + xmax) / 2.0, (ymin + ymax) / 2.0
        zmid = zmin + (ztop - zmin) * 0.35
        anchors = {
            ('X', 'NEG'): Vector((xmin - ms * 0.8, cy, zmid)),
            ('X', 'POS'): Vector((xmax + ms * 0.8, cy, zmid)),
            ('Y', 'NEG'): Vector((cx, ymin - ms * 0.8, zmid)),
            ('Y', 'POS'): Vector((cx, ymax + ms * 0.8, zmid)),
            ('Z', 'NONE'): Vector((cx, cy, ztop + props.module_height * 0.8)),
        }
        if footprint.is_shaped(props):
            # the wing side's own button would sit on the wings; grow from the other side
            del anchors[{'N': ('Y', 'POS'), 'S': ('Y', 'NEG'),
                         'E': ('X', 'POS'), 'W': ('X', 'NEG')}[props.wing_side]]

        # [x, y, half width, half height, {delta: (gizmo, dx, dy)}, radius]
        pairs = []
        for key, point in anchors.items():
            xy = _project(context, point)
            if xy is not None:
                parts = {d: (self.size_buttons[key + (d,)], 0.0, d * PAIR_GAP / 2.0) for d in (1, -1)}
                pairs.append([xy[0], xy[1], BUTTON_RADIUS, PAIR_GAP / 2.0 + BUTTON_RADIUS,
                              parts, BUTTON_RADIUS])
        for slot, point in self._wing_anchors(props, bounds):
            xy = _project(context, point)
            if xy is not None:
                buttons = self.wing_buttons[slot]
                parts = {d: (buttons[d], d * WING_GAP / 2.0, 0.0) for d in (1, -1)}
                pairs.append([xy[0], xy[1], WING_GAP / 2.0 + WING_RADIUS, WING_RADIUS + 12.0,
                              parts, WING_RADIUS])
                name = "width" if slot == 2 else "depth"
                buttons[1].label = f"wing {name}"
                buttons[1].label_x = xy[0]
                buttons[1].label_y = xy[1] - WING_RADIUS - 14.0

        start = [(p[0], p[1]) for p in pairs]
        for _ in range(30):
            moved = False
            for n, a in enumerate(pairs):
                for b in pairs[n + 1:]:
                    over_x = a[2] + b[2] + 6.0 - abs(a[0] - b[0])
                    over_y = a[3] + b[3] + 6.0 - abs(a[1] - b[1])
                    if over_x <= 0.5 or over_y <= 0.5:
                        continue
                    moved = True
                    axis, over = (0, over_x) if over_x < over_y else (1, over_y)
                    push = over / 2.0 if a[axis] >= b[axis] else -over / 2.0
                    a[axis] += push
                    b[axis] -= push
            if not moved:
                break

        width = footprint.wing_width(props)
        for (x0, y0), pair in zip(start, pairs):
            x, y, parts, radius = pair[0], pair[1], pair[4], pair[5]
            for delta, (gz, dx, dy) in parts.items():
                _place(gz, (x + dx, y + dy), radius)
                if gz.label:
                    gz.label_x += x - x0
                    gz.label_y += y - y0
        if footprint.is_shaped(props):
            # hide what cannot be done instead of offering a dead button
            self.wing_buttons[2][1].hide = width >= footprint.max_width(props)
            self.wing_buttons[2][-1].hide = width <= 1
            for buttons in self.wing_buttons[:2]:
                buttons[-1].hide = buttons[-1].hide or props.wing_depth <= 1

    def draw_prepare(self, context):
        props = context.scene.pb_props
        bounds = _building_bounds(props)
        ms = props.module_size

        for gizmos in [self.size_buttons] + self.wing_buttons:
            for gz in gizmos.values():
                gz.hide = True
                gz.label = ""
        if bounds is not None and props.show_size_controls:
            self._place_size_buttons(context, props, bounds)

        obj = context.active_object
        show_arrows = (
            props.show_module_controls and obj is not None and obj.get('pb_band') is not None and obj.select_get()
            and obj.instance_collection is not None
        )
        if not show_arrows:
            self.arrow_prev.hide = True
            self.arrow_next.hide = True
            return
        mw = obj.matrix_world
        mid_z = props.module_height / 2.0
        left = _project(context, mw @ Vector((-ms / 2.0, 0.0, mid_z)))
        right = _project(context, mw @ Vector((ms / 2.0, 0.0, mid_z)))
        if left is None or right is None:
            self.arrow_prev.hide = True
            self.arrow_next.hide = True
            return
        center = (left + right) / 2.0
        half = abs(right.x - left.x) / 2.0
        reach = max(half + ARROW_RADIUS + 8.0, 40.0)
        _place(self.arrow_prev, (center.x - reach, center.y), ARROW_RADIUS)
        _place(self.arrow_next, (center.x + reach, center.y), ARROW_RADIUS)
        self.arrow_prev.label = ""
        self.arrow_next.label = _module_label(context, obj)
        self.arrow_next.label_x = center.x
        self.arrow_next.label_y = center.y + ARROW_RADIUS * 2.0


classes = (PB_OT_resize, PB_OT_set_shape, PB_OT_resize_wing, PB_OT_cycle_module, PB_GT_circle_button, PB_GGT_controls)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
