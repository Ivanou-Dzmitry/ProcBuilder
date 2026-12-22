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
CUT_RADIUS = 20.0
CUT_GAP = 46.0
CUT_COLOR = (0.93, 0.62, 0.22)
MAX_CUT_EDGES = 6  # U has 2 X walls + 1 Y wall, T has 2 cut-outs with 2 walls each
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


def _follow_walls(old_walls, new_walls):
    """Swaps and balconies of a wall that moves in or out (a wing growing, a centred notch
    shifting) follow it: same side, same position along it, another setback."""
    building = bpy.data.collections.get(pb_generator.BUILDING_COLLECTION_NAME)
    if building is None:
        return
    old = {(side, pos) for _i, _j, side, pos in old_walls}
    new = {(side, pos) for _i, _j, side, pos in new_walls}
    moves = {}
    for side, pos in old - new:
        targets = [p for s, p in new - old
                   if s == side and footprint.along_of(p) == footprint.along_of(pos)]
        if len(targets) == 1:
            moves[(side, pos)] = targets[0]
    for obj in building.objects:
        if obj.get('pb_role') in ('wall', 'balcony') and 'pb_local_pos' in obj:
            target = moves.get((obj.get('pb_side'), obj['pb_local_pos']))
            if target is not None:
                obj['pb_local_pos'] = target


class PB_OT_resize_cut(bpy.types.Operator):
    bl_idname = "pb.resize_cut"
    bl_label = "Grow or Shrink Wing"
    bl_options = {'REGISTER', 'UNDO'}

    axis: bpy.props.EnumProperty(items=[('X', "Length", ""), ('Y', "Width", "")], default='X')
    delta: bpy.props.IntProperty(default=1)  # of the building, so the cut changes by -delta

    @classmethod
    def description(cls, context, properties):
        verb = "Add a module to" if properties.delta > 0 else "Remove a module from"
        return f"{verb} this part ({AXIS_NAMES[properties.axis]}), then rebuild"

    def execute(self, context):
        props = context.scene.pb_props
        attr = 'cut_x' if self.axis == 'X' else 'cut_y'
        current = footprint.cut_size(props, self.axis)
        if not current:
            return {'CANCELLED'}
        old_walls = footprint.walls(props)
        stored = getattr(props, attr)
        setattr(props, attr, max(1, current - self.delta))
        if footprint.cut_size(props, self.axis) == current:
            setattr(props, attr, stored)
            self.report({'INFO'}, "This part cannot get any bigger or smaller here")
            return {'CANCELLED'}
        _follow_walls(old_walls, footprint.walls(props))
        return bpy.ops.pb.generate_building()


class PB_OT_resize(bpy.types.Operator):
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
        _follow_walls(old_walls, footprint.walls(props))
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


class PB_OT_cycle_module(bpy.types.Operator):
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


def _place(gizmo, xy, radius, context=None):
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
        self.cut_buttons = [
            {
                (axis, delta): self._button(
                    symbol, CUT_COLOR, CUT_RADIUS, "pb.resize_cut", axis=axis, delta=delta,
                )
                for axis in ('X', 'Y') for delta, symbol in ((1, 'PLUS'), (-1, 'MINUS'))
            }
            for _ in range(MAX_CUT_EDGES)
        ]
        self.arrow_prev = self._button(
            'LEFT', (0.9, 0.9, 0.9), ARROW_RADIUS, "pb.cycle_module", direction=-1,
        )
        self.arrow_next = self._button(
            'RIGHT', (0.9, 0.9, 0.9), ARROW_RADIUS, "pb.cycle_module", direction=1,
        )

    def _place_cut_buttons(self, context, props, bounds):
        """A +/- pair on every wall that borders a cut-out of an L, T or U building."""
        for buttons in self.cut_buttons:
            for gz in buttons.values():
                gz.hide = True
        root = bpy.data.objects.get(pb_generator.BUILDING_ROOT_NAME)
        if bounds is None or root is None or not props.show_size_controls:
            return
        ms = props.module_size
        x0 = pb_generator._axis_near(props.extend_x, props.size_x * ms)
        y0 = pb_generator._axis_near(props.extend_y, props.size_y * ms)
        zmid = bounds[4] + (bounds[5] - bounds[4]) * 0.35
        for buttons, (axis, _side, _inset, u, v) in zip(self.cut_buttons, footprint.inner_edges(props)):
            point = root.matrix_world @ Vector((x0 + u * ms, y0 + v * ms, 0.0))
            point.z = zmid
            xy = _project(context, point)
            for delta in (1, -1):
                shifted = None if xy is None else (xy[0], xy[1] + delta * CUT_GAP / 2.0)
                _place(buttons[(axis, delta)], shifted, CUT_RADIUS, context)

    def draw_prepare(self, context):
        props = context.scene.pb_props
        bounds = _building_bounds(props)
        ms = props.module_size

        if bounds is None or not props.show_size_controls:
            for gz in self.size_buttons.values():
                gz.hide = True
        else:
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
            for key, point in anchors.items():
                xy = _project(context, point)
                for delta in (1, -1):
                    shifted = None if xy is None else (xy[0], xy[1] + delta * PAIR_GAP / 2.0)
                    _place(self.size_buttons[key + (delta,)], shifted, BUTTON_RADIUS, context)

        self._place_cut_buttons(context, props, bounds)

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
        _place(self.arrow_prev, (center.x - reach, center.y), ARROW_RADIUS, context)
        _place(self.arrow_next, (center.x + reach, center.y), ARROW_RADIUS, context)
        self.arrow_prev.label = ""
        self.arrow_next.label = _module_label(context, obj)
        self.arrow_next.label_x = center.x
        self.arrow_next.label_y = center.y + ARROW_RADIUS * 2.0


classes = (PB_OT_resize, PB_OT_resize_cut, PB_OT_cycle_module, PB_GT_circle_button, PB_GGT_controls)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
