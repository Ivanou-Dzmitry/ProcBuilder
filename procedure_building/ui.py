import bpy

from . import footprint

from . import export as pb_export
from . import generator as pb_generator
from . import presets as pb_presets

ADDON_VERSION = "0.23.2"


class PB_PT_main(bpy.types.Panel):
    bl_label = f"ProcBuilder v{ADDON_VERSION}"
    bl_idname = "PB_PT_main"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "ProcBuilder"

    def _draw_shape(self, col, props):
        def labelled(text):
            split = col.split(factor=0.3, align=True)
            split.label(text=text)
            return split.row(align=True)

        row = labelled("Type:")
        for shape, label in (('RECT', "Rect"), ('L', "L"), ('T', "T"), ('U', "U")):
            sub = row.row(align=True)
            sub.enabled = shape == 'RECT' or footprint.fits(props, 'N') or footprint.fits(props, 'E')
            sub.operator("pb.set_shape", text=label, depress=props.shape == shape).shape = shape
        if not (footprint.fits(props, 'N') or footprint.fits(props, 'E')):
            col.label(text=f"L / T / U need a side of {footprint.MIN_SIDE}+ modules", icon='INFO')
        if props.shape == 'RECT':
            return
        row = labelled("Orientation:")
        for side in 'NESW':
            sub = row.row(align=True)
            sub.enabled = footprint.fits(props, side)
            sub.operator("pb.set_shape", text=side, depress=props.wing_side == side).side = side
        if props.shape == 'L':
            names = ("West", "East") if props.wing_side in 'NS' else ("South", "North")
            row = labelled("Wing at end:")
            for end, label in zip(('START', 'END'), names):
                row.operator("pb.set_shape", text=label, depress=props.wing_end == end).end = end
        row = col.row(align=True)
        row.prop(props, "wing_width")
        row.prop(props, "wing_depth")
        if not footprint.fits(props):
            col.label(text="This side is too short for wings", icon='ERROR')

    def draw(self, context):
        layout = self.layout
        props = context.scene.pb_props

        header, box = layout.panel("PB_PT_generate", default_closed=False)
        header.label(text="Generate", icon='HOME')
        if box:
            box.prop(props, "library_path")
            box.prop(props, "style")
            box.label(text="Modules count", icon='MESH_CUBE')
            row = box.row(align=True)
            row.prop(props, "size_x")
            row.prop(props, "size_y")
            row.prop(props, "floors")
            split = box.split(factor=0.5)
            split.label(text="Grow X / Y", icon='INFO')
            row = split.row(align=True)
            row.prop(props, "extend_x", text="")
            row.prop(props, "extend_y", text="")
            self._draw_shape(box.column(align=True), props)
            row = box.row(align=True)
            row.prop(props, "module_size")
            row.prop(props, "module_height")
            row = box.row(align=True)
            row.prop(props, "include_underground", toggle=True)
            if props.include_underground:
                row.prop(props, "underground_height", text="")
            row = box.row(align=True)
            row.prop(props, "include_roof", toggle=True)
            if props.include_roof:
                row.prop(props, "roof_grain", text="")
            row = box.row()
            row.enabled = props.shape == 'RECT'
            row.prop(props, "use_corner_modules", toggle=True)
            row = box.row(align=True)
            row.prop(props, "repeat_last_row", toggle=True)
            row.prop(props, "repeat_last_column", toggle=True)
            box.prop(props, "show_size_controls", toggle=True, icon='RESTRICT_VIEW_OFF')

            estimate = pb_generator.estimate_stats(props)
            if estimate is not None:
                count, tris, _verts = estimate
                box.label(text=f"Estimate: {count} modules, ~{tris:,} tris")

            exists = bpy.data.collections.get("Building") is not None
            if exists and pb_generator.is_stale(props):
                warning = box.column(align=True)
                warning.alert = True
                warning.label(text="Library or style changed.", icon='ERROR')
                warning.label(text="Press Regenerate to rebuild.", icon='BLANK1')
            big = box.row()
            big.scale_y = 2.0
            big.operator(
                "pb.generate_building",
                text="Regenerate" if exists else "Generate",
                icon='FILE_REFRESH' if exists else 'HOME',
            )

            root = bpy.data.objects.get("Building")
            if root is not None and 'pb_last_tris' in root:
                box.label(text=f"Last build: ~{root['pb_last_tris']:,} tris")

        obj = context.active_object
        if obj is not None and obj.get('pb_role'):
            header, box = layout.panel("PB_PT_edit_block", default_closed=False)
            header.label(text="Edit Block", icon='MODIFIER')
            if box:
                info = [obj.get('pb_band'), obj.get('pb_role')]
                if 'pb_floor' in obj:
                    info.insert(0, f"Floor {obj.get('pb_floor')}")
                if 'pb_side' in obj:
                    info.append(f"Side {obj.get('pb_side')}")
                box.label(text="  \u00b7  ".join(str(x) for x in info))

                box.prop(props, "swap_style")
                row = box.row(align=True)
                op = row.operator("pb.swap_module", text="Swap Selected", icon='FILE_REFRESH')
                op.also_matching = False
                op = row.operator(
                    "pb.swap_module", text="Swap All Matching", icon='FILE_REFRESH',
                )
                op.also_matching = True

                if obj.get('pb_role') == 'wall':
                    box.operator("pb.fill_side", text="Fill Selected Side", icon='SNAP_FACE')

                box.prop(props, "show_module_controls", toggle=True, icon='RESTRICT_VIEW_OFF')

            if obj.get('pb_role') == 'wall':
                header, box = layout.panel("PB_PT_balcony", default_closed=True)
                header.label(text="Balcony", icon='MOD_BUILD')
                if box:
                    box.prop(props, "balcony_style", text="Style")
                    box.operator("pb.add_balcony", text="Add Balcony to Selected", icon='ADD')

        header, box = layout.panel("PB_PT_export", default_closed=True)
        header.label(text="Export", icon='EXPORT')
        if box:
            box.prop(props, "export_name")
            box.prop(props, "export_dir")
            box.label(text=f"Saves to: {pb_export.resolve_export_dir(props)}")
            box.operator("pb.export_fbx", text="Export FBX", icon='EXPORT')
            box.operator("pb.open_export_folder", text="Open Export Folder", icon='FILE_FOLDER')

        header, box = layout.panel("PB_PT_prepare_module", default_closed=True)
        header.label(text="Prepare Module (for library)", icon='OUTLINER_COLLECTION')
        if box:
            row = box.row(align=True)
            row.prop(props, "module_role")
            is_corner_role = props.module_role in ('bottomcorner', 'middlecorner')
            sub = row.row(align=True)
            sub.enabled = not is_corner_role
            sub.prop(props, "module_variant", text="")
            box.prop(props, "module_style")
            box.operator("pb.set_module_name", text="Set Module Name", icon='CHECKMARK')

            box.separator()
            box.label(text="Name an object inside the module")
            box.prop(props, "element_type")
            box.operator("pb.set_element_name", text="Set Element Name", icon='SORTALPHA')
            box.operator(
                "pb.rename_collection_elements", text="Rename All In Collection", icon='GROUP',
            )

        header, box = layout.panel("PB_PT_presets", default_closed=True)
        header.label(text="Presets", icon='PRESET')
        if box:
            box.prop(props, "preset_dir")
            box.label(text=f"Saves as: {pb_presets.next_preset_filename(props)}")
            box.operator("pb.save_preset", text="Save Preset", icon='FILE_TICK')
            row = box.row(align=True)
            row.prop(props, "preset_file", text="")
            row.operator("pb.load_preset", text="Load Preset", icon='IMPORT')
            box.operator("pb.open_preset_folder", text="Open Preset Folder", icon='FILE_FOLDER')


classes = (PB_PT_main,)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
