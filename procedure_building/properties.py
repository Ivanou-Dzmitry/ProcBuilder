import bpy


def get_style_items(self, context):
    from . import library

    props = context.scene.pb_props
    if not props.library_path:
        return [('NONE', 'No library set', '')]
    styles = library.scan_library(bpy.path.abspath(props.library_path))
    if not styles:
        return [('NONE', 'No PB_ collections found', '')]
    return [(name, name, '') for name in sorted(styles.keys())]


def get_swap_style_items(self, context):
    from . import generator, library

    props = context.scene.pb_props
    obj = context.active_object
    if not obj or 'pb_band' not in obj or not props.library_path:
        return [('NONE', '-', '')]
    band = generator.lookup_band_for_object(obj)
    styles = library.scan_library(bpy.path.abspath(props.library_path))
    items = [(name, name, '') for name, bands in sorted(styles.items()) if bands.get(band)]
    return items or [('NONE', 'No modules for this band', '')]


def get_balcony_style_items(self, context):
    from . import library

    props = context.scene.pb_props
    if not props.library_path:
        return [('NONE', '-', '')]
    styles = library.scan_library(bpy.path.abspath(props.library_path))
    items = [(name, name, '') for name, bands in sorted(styles.items()) if bands.get('balcony')]
    return items or [('NONE', 'No balcony modules', '')]


def get_preset_items(self, context):
    from . import presets

    return presets.list_presets(context)


class PB_SceneProperties(bpy.types.PropertyGroup):
    library_path: bpy.props.StringProperty(
        name="Library",
        description="Blend file containing PB_<band>_<Style> module collections",
        subtype='FILE_PATH',
    )
    style: bpy.props.EnumProperty(name="Style", items=get_style_items)
    size_x: bpy.props.IntProperty(
        name="Length", description="Length in modules", default=3, min=1)
    size_y: bpy.props.IntProperty(
        name="Width", description="Width in modules", default=3, min=1)
    floors: bpy.props.IntProperty(
        name="Floors", description="Height in floors (modules)", default=1, min=1)
    extend_x: bpy.props.EnumProperty(
        name="Extend X",
        description="Which way the building grows along X (Length) when Length changes",
        items=[
            ('POS', "X+", "Grows toward +X; the -X edge stays fixed"),
            ('NEG', "X-", "Grows toward -X; the +X edge stays fixed"),
            ('CENTER', "Center", "Grows equally toward +X and -X"),
        ],
        default='CENTER',
    )
    extend_y: bpy.props.EnumProperty(
        name="Extend Y",
        description="Which way the building grows along Y (Width) when Width changes",
        items=[
            ('POS', "Y+", "Grows toward +Y; the -Y edge stays fixed"),
            ('NEG', "Y-", "Grows toward -Y; the +Y edge stays fixed"),
            ('CENTER', "Center", "Grows equally toward +Y and -Y"),
        ],
        default='CENTER',
    )
    module_size: bpy.props.FloatProperty(
        name="Module Size (m)",
        description="Grid spacing along X/Y for one module",
        default=3.0,
        min=0.01,
        subtype='DISTANCE',
    )
    module_height: bpy.props.FloatProperty(
        name="Module Height (m)",
        description="Grid spacing along Z for one floor",
        default=3.0,
        min=0.01,
        subtype='DISTANCE',
    )
    use_corner_modules: bpy.props.BoolProperty(
        name="Use Corner Modules",
        description="Off by default. When on, use a dedicated PB_bottomcorner_/"
                    "PB_middlecorner_<Style> module at each corner if the style has one, "
                    "instead of two straight modules overlapping there. When off, corners "
                    "always use the overlap behavior even if corner modules exist in the "
                    "library. When on but the style has none, falls back to the overlap "
                    "behavior too, with a warning",
        default=False,
    )
    show_size_controls: bpy.props.BoolProperty(
        name="Viewport: Dimensions",
        description="Show clickable + / - buttons around the building in the 3D viewport "
                    "(Length, Width, Floors)",
        default=True,
    )
    show_module_controls: bpy.props.BoolProperty(
        name="Viewport: Modules",
        description="Show previous/next arrows and the module name beside the selected block "
                    "in the 3D viewport; they swap its module",
        default=True,
    )
    shape: bpy.props.EnumProperty(
        name="Shape",
        description="Plan of the building. All corners are 90 degrees",
        items=[
            ('RECT', "Rectangle", "Plain box"),
            ('L', "L", "Rectangle with one corner cut out"),
            ('T', "T", "Rectangle with two corners cut out on one side"),
            ('U', "U", "Rectangle with a notch in the middle of one side"),
        ],
        default='RECT',
    )
    cut_corner: bpy.props.EnumProperty(
        name="Corner",
        description="Which corner the L shape cuts out (N is +Y, E is +X)",
        items=[('NE', "North-East", ""), ('NW', "North-West", ""),
               ('SE', "South-East", ""), ('SW', "South-West", "")],
        default='NE',
    )
    cut_side: bpy.props.EnumProperty(
        name="Side",
        description="Which side the T or U cut-outs are on (N is +Y, E is +X)",
        items=[('N', "North", ""), ('E', "East", ""), ('S', "South", ""), ('W', "West", "")],
        default='S',
    )
    cut_x: bpy.props.IntProperty(
        name="Cut X", description="Size of the cut-out along Length, in modules (for T: each corner)",
        default=1, min=1)
    cut_y: bpy.props.IntProperty(
        name="Cut Y", description="Size of the cut-out along Width, in modules (for T: each corner)",
        default=1, min=1)
    repeat_last_row: bpy.props.BoolProperty(
        name="Repeat Last Row",
        description="When Floors grows, the new floors copy the last middle floor "
                    "(its modules, including swaps and balconies) instead of the default modules",
        default=True,
    )
    repeat_last_column: bpy.props.BoolProperty(
        name="Repeat Last Column",
        description="When Length or Width grows, the new columns copy the last column "
                    "(its modules, including swaps and balconies) instead of the default modules",
        default=True,
    )
    include_roof: bpy.props.BoolProperty(
        name="Add Roof",
        description="Cap the building with a flat grid of PB_roof_<Style> tiles",
        default=False,
    )
    roof_grain: bpy.props.EnumProperty(
        name="Roof Grain",
        description="Which grid axis the roof tiles are oriented along",
        items=[
            ('X', "Along Length (X)", ""),
            ('Y', "Along Width (Y)", ""),
        ],
    )
    include_underground: bpy.props.BoolProperty(
        name="Add Underground Row",
        description="Add one extra wall ring below floor 0, from PB_underground_<Style>, "
                    "for burying the base into uneven ground",
        default=False,
    )
    underground_height: bpy.props.FloatProperty(
        name="Underground Height (m)",
        description="Depth of the underground row below floor 0 (independent of Module "
                    "Height) - the module is stretched/squashed on Z to match",
        default=0.5,
        min=0.05,
        soft_min=0.5,
        soft_max=1.0,
        subtype='DISTANCE',
    )
    swap_style: bpy.props.EnumProperty(name="Replace with", items=get_swap_style_items)
    balcony_style: bpy.props.EnumProperty(name="Balcony", items=get_balcony_style_items)
    export_name: bpy.props.StringProperty(
        name="Name",
        description="Filename (without extension) for the exported FBX",
        default="building_export",
    )
    preset_dir: bpy.props.StringProperty(
        name="Folder",
        description="Where presets are saved and loaded from. Leave empty to use "
                    "ProcBuilder/presets inside Blender's own config folder",
        subtype='DIR_PATH',
        default="",
    )
    preset_file: bpy.props.EnumProperty(
        name="Preset",
        description="Saved preset to load",
        items=get_preset_items,
    )
    export_dir: bpy.props.StringProperty(
        name="Folder",
        description="Where Export FBX writes files. Leave empty to use the .blend file's "
                    "own folder (or your home folder if the file isn't saved yet)",
        subtype='DIR_PATH',
        default="",
    )
    module_role: bpy.props.EnumProperty(
        name="Role",
        items=[
            ('bottom', "Bottom", ""),
            ('middle', "Middle", ""),
            ('top', "Top", ""),
            ('balcony', "Balcony", ""),
            ('roof', "Roof", ""),
            ('underground', "Underground", ""),
            ('bottomcorner', "Bottom Corner", "Dedicated L-shaped corner piece for the "
                                               "bottom band - optional, used at all 4 "
                                               "corners instead of overlapping two straight "
                                               "modules there"),
            ('middlecorner', "Middle Corner", "Dedicated L-shaped corner piece for the "
                                               "middle band - same as Bottom Corner"),
        ],
    )
    module_variant: bpy.props.EnumProperty(
        name="Variant",
        description="Optional variant tag appended to the style, so alternative swappable "
                    "modules for the same Role+Style get a readable collection name instead "
                    "of Blender's meaningless .001/.002 suffix",
        items=[
            ('None', "Plain", ""),
            ('Win', "Window", ""),
            ('Door', "Door", ""),
            ('Corner', "Corner", "Just a naming tag - NOT the dedicated corner module. "
                                  "For an actual corner piece, use Role 'Bottom Corner'/"
                                  "'Middle Corner' instead and leave this on Plain"),
        ],
    )
    module_style: bpy.props.StringProperty(
        name="Style",
        description="Style name shared by this module's bottom/middle/top/balcony set",
    )
    element_type: bpy.props.EnumProperty(
        name="Part",
        description="What this object represents inside its module - used to build a "
                    "readable object name with Set Element Name",
        items=[
            ('wall', "Wall", ""),
            ('door', "Door", ""),
            ('window', "Window", ""),
            ('balcony', "Balcony", ""),
            ('flatwall', "FlatWall", ""),
            ('frame', "Frame", ""),
            ('sill', "Sill", ""),
            ('trim', "Trim", ""),
        ],
    )


classes = (PB_SceneProperties,)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.pb_props = bpy.props.PointerProperty(type=PB_SceneProperties)


def unregister():
    del bpy.types.Scene.pb_props
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
