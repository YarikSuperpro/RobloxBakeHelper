bl_info = {'name': 'Roblox Bake Helper', 'author': 'Yarik_superpro', 'version': (1, 0, 0), 'blender': (5, 0, 0), 'location': '3D View > Sidebar > Roblox Bake (while Shader Editor is open)', 'category': 'Material'}

import bpy
import json
from pathlib import Path
from bpy.props import BoolProperty, EnumProperty, IntProperty, PointerProperty

KEY = 'bakeinfo'
TAG = '_roblox_bake_helper'
CHANNELS = [('COLOR', 'Color', ''), ('ROUGHNESS', 'Roughness', ''), ('METAL', 'Metal', ''), ('NORMAL', 'Normal', ''), ('EMISSION', 'Emission', '')]

def create_image(context, channel):
    settings = context.scene.rbh_settings
    name = settings.bake_name.strip()
    if not name:
        raise RuntimeError('Enter a Bake Name first, for example Pistol.')
    image = bpy.data.images.new(
        name + '_' + dict((k, label) for k, label, _ in CHANNELS)[channel],
        width=int(settings.resolution), height=int(settings.resolution),
        alpha=True, float_buffer=channel == 'EMISSION')
    image.colorspace_settings.name = 'Non-Color' if channel in {'METAL', 'ROUGHNESS', 'NORMAL'} else 'sRGB'
    settings.image = image
    return image

def output_folder(context):
    settings = context.scene.rbh_settings
    if not settings.auto_save:
        return None
    if not settings.output_directory.strip():
        raise RuntimeError('Choose an Auto Save folder first.')
    if settings.output_directory.startswith('//') and not bpy.data.is_saved:
        raise RuntimeError('Save the blend first or use an absolute Auto Save folder.')
    folder = Path(bpy.path.abspath(settings.output_directory)).expanduser()
    folder.mkdir(parents=True, exist_ok=True)
    if not folder.is_dir():
        raise RuntimeError('Auto Save path is not a folder.')
    return folder

def save_image(context, image):
    folder = output_folder(context)
    if folder is None:
        return None
    name = bpy.path.clean_name(image.name)
    path = folder / (name + '.png')
    number = 1
    while path.exists():
        path = folder / (name + '_' + str(number).zfill(3) + '.png')
        number += 1
    old_path, old_format = image.filepath_raw, image.file_format
    packed = bytes(image.packed_file.data) if image.packed_file else None
    try:
        image.filepath_raw = str(path)
        image.file_format = 'PNG'
        image.save()
    finally:
        # Keep file destinations out of packed image metadata where possible.
        image.filepath_raw = old_path
        image.file_format = old_format
        if packed is not None:
            image.pack(data=packed, data_len=len(packed))
    return str(path)

def world(context):
    if context.scene.world is None:
        context.scene.world = bpy.data.worlds.new('World')
    return context.scene.world

def load(context):
    value = world(context).get(KEY, '')
    if not value:
        return None
    try:
        data = json.loads(value)
    except Exception:
        raise RuntimeError('World bakeinfo is not a valid helper backup; it was left untouched.')
    if data.get('owner') != TAG:
        raise RuntimeError('World bakeinfo belongs to another tool; it was left untouched.')
    return data if data.get('state') == 'PREPARED' else None

def save(context, data):
    world(context)[KEY] = json.dumps(data)

def socket_id(socket):
    return socket.identifier

def endpoint(node, identifier, output=True):
    sockets = node.outputs if output else node.inputs
    return next((s for s in sockets if s.identifier == identifier), None)

def restore(context):
    data = load(context)
    if not data:
        return []
    warnings = []
    for entry in data['materials']:
        mat = bpy.data.materials.get(entry['name'])
        if not mat or not mat.node_tree:
            warnings.append('Missing material: ' + entry['name'])
            continue
        tree = mat.node_tree
        for name in entry['temporary']:
            node = tree.nodes.get(name)
            if node and node.get(TAG):
                tree.nodes.remove(node)
        for item in entry['surfaces']:
            output = tree.nodes.get(item['output'])
            if not output:
                warnings.append('Missing output: ' + item['output'])
                continue
            surface = output.inputs['Surface']
            for link in list(surface.links):
                tree.links.remove(link)
            if item['link']:
                name, identifier = item['link']
                node = tree.nodes.get(name)
                sock = endpoint(node, identifier) if node else None
                if sock:
                    tree.links.new(sock, surface)
                else:
                    warnings.append('Missing original socket in ' + mat.name)
        tree.nodes.active = tree.nodes.get(entry['active']) if entry['active'] else None
        for node in tree.nodes:
            node.select = node.name in entry['selected']
    scene = context.scene
    scene.render.engine = data['engine']
    scene.cycles.bake_type = data['bake_type']
    for key, value in data['settings'].items():
        setattr(scene.render.bake, key, value)
    if not warnings:
        data['state'] = 'RESTORED'
    data['restore_warnings'] = warnings
    save(context, data)
    return warnings

def surface_source(tree, output):
    link = next(iter(output.inputs['Surface'].links), None)
    if not link:
        raise RuntimeError('Material output has no Surface connection.')
    node, sock = link.from_node, link.from_socket
    while node.type == 'REROUTE':
        link = next(iter(node.inputs[0].links), None)
        if not link:
            raise RuntimeError('Unconnected Surface reroute.')
        node, sock = link.from_node, link.from_socket
    return node, sock

def channel_source(tree, output, channel):
    node, sock = surface_source(tree, output)
    if node.type == 'BSDF_PRINCIPLED':
        name = {'COLOR': 'Base Color', 'ROUGHNESS': 'Roughness', 'METAL': 'Metallic', 'EMISSION': 'Emission Color'}[channel]
        return node.inputs[name], node.inputs['Emission Strength'] if channel == 'EMISSION' else None
    if node.type == 'EMISSION':
        if channel in {'COLOR', 'EMISSION'}:
            return node.inputs['Color'], node.inputs['Strength'] if channel == 'EMISSION' else None
        return (1.0 if channel == 'ROUGHNESS' else 0.0), None
    if sock.type in {'RGBA', 'VALUE', 'VECTOR'}:
        if channel in {'COLOR', 'EMISSION'}:
            return sock, None
        return (1.0 if channel == 'ROUGHNESS' else 0.0), None
    raise RuntimeError(f'Unsupported Surface node "{node.name}" ({node.bl_idname}). Use a direct Principled BSDF, Emission, or color output. Shader mixes/groups are not guessed.')

def objects(context):
    selected = [o for o in context.selected_objects if o.type == 'MESH']
    settings = context.scene.rbh_settings
    if context.mode != 'OBJECT':
        raise RuntimeError('Switch to Object Mode first.')
    if not selected:
        raise RuntimeError('Select at least one mesh.')
    if settings.selected_to_active:
        active = context.view_layer.objects.active
        if active not in selected or len(selected) < 2:
            raise RuntimeError('Select source meshes, then the target mesh last (active).')
        return [o for o in selected if o != active], [active]
    return selected, selected

def materials(objects):
    return list(dict.fromkeys(s.material for o in objects for s in o.material_slots if s.material))

def prepare(context, channel):
    if load(context):
        raise RuntimeError('Restore the current preparation before preparing another channel.')
    settings = context.scene.rbh_settings
    sources, targets = objects(context)
    image = settings.image
    if image is None:
        active = context.view_layer.objects.active
        mat = active.active_material if active else None
        node = mat.node_tree.nodes.active if mat and mat.use_nodes else None
        if node and node.type == 'TEX_IMAGE':
            image = node.image
            settings.image = image
    if image is None:
        raise RuntimeError('Choose a target image or click New Image.')
    if image.source not in {'FILE', 'GENERATED'}:
        raise RuntimeError('Use a regular single FILE or GENERATED target image.')
    expected_space = 'Non-Color' if channel in {'METAL', 'ROUGHNESS', 'NORMAL'} else 'sRGB'
    if image.colorspace_settings.name != expected_space:
        # This is output-image metadata, not part of the source shader backup.
        # The baked image must retain the correct interpretation after Restore.
        image.colorspace_settings.name = expected_space
    for obj in targets:
        if not obj.data.uv_layers.active:
            raise RuntimeError('Target has no UV map: ' + obj.name)
        used_slots = {face.material_index for face in obj.data.polygons}
        missing = [i for i in used_slots
                   if i >= len(obj.material_slots)
                   or obj.material_slots[i].material is None]
        if missing:
            raise RuntimeError(
                f'{obj.name}: faces use empty material slots '
                + ', '.join(str(i + 1) for i in sorted(missing))
                + '. Assign materials to those faces. Unused empty slots are allowed.'
            )
    src_mats = materials(sources)
    all_mats = list(dict.fromkeys(src_mats + materials(targets)))
    plans = {}
    for mat in all_mats:
        if not mat.use_nodes:
            raise RuntimeError('Enable material nodes first: ' + mat.name)
        if mat in src_mats:
            # Avoid overwriting an image that is also a source texture.
            if any(n.type == 'TEX_IMAGE' and n.image == image and any(s.is_linked for s in n.outputs) for n in mat.node_tree.nodes):
                raise RuntimeError('Target image is also used as a source texture in ' + mat.name + '. Choose a different image.')
            outputs = [n for n in mat.node_tree.nodes if n.type == 'OUTPUT_MATERIAL' and n.is_active_output and n.target in {'ALL', 'CYCLES'}]
            if not outputs:
                raise RuntimeError('No active Cycles material output in ' + mat.name)
            plans[mat.name] = [(n, None if channel == 'NORMAL' else channel_source(mat.node_tree, n, channel)) for n in outputs]
    scene = context.scene
    data = {'owner': TAG, 'version': 1, 'state': 'PREPARED', 'channel': channel, 'image': image.name, 'sources': [o.name for o in sources], 'targets': [o.name for o in targets], 'selection': sorted(o.name for o in context.selected_objects), 'active': context.view_layer.objects.active.name, 'engine': scene.render.engine, 'bake_type': scene.cycles.bake_type, 'settings': {k: getattr(scene.render.bake, k) for k in ('use_selected_to_active', 'use_clear', 'margin', 'cage_extrusion', 'max_ray_distance', 'normal_space')}, 'materials': []}
    save(context, data)
    try:
        for mat in all_mats:
            tree = mat.node_tree
            entry = {'name': mat.name, 'active': tree.nodes.active.name if tree.nodes.active else None, 'selected': [n.name for n in tree.nodes if n.select], 'temporary': [], 'surfaces': []}
            data['materials'].append(entry)
            save(context, data)
            def temporary(kind):
                node = tree.nodes.new(kind)
                node[TAG] = True
                node.label = 'TEMP — Roblox Bake Helper'
                entry['temporary'].append(node.name)
                save(context, data)
                return node
            if channel != 'NORMAL':
                for output, (source, strength) in plans.get(mat.name, []):
                    link = next(iter(output.inputs['Surface'].links), None)
                    entry['surfaces'].append({'output': output.name, 'link': [link.from_node.name, socket_id(link.from_socket)] if link else None})
                    save(context, data)
                    emission = temporary('ShaderNodeEmission')
                    if isinstance(source, (int, float)):
                        emission.inputs['Color'].default_value = (source, source, source, 1)
                    elif source.is_output:
                        tree.links.new(source, emission.inputs['Color'])
                    elif source.is_linked:
                        tree.links.new(source.links[0].from_socket, emission.inputs['Color'])
                    else:
                        value = source.default_value
                        emission.inputs['Color'].default_value = (value, value, value, 1) if isinstance(value, (int, float)) else value
                    if channel == 'COLOR':
                        shader, _ = surface_source(tree, output)
                        if shader.type == 'BSDF_PRINCIPLED':
                            # Color is an unlit appearance map: include emissive
                            # color, but leave HDR intensity to the Emission map.
                            mix = temporary('ShaderNodeMixRGB')
                            mix.blend_type = 'MIX'
                            base_link = next(iter(emission.inputs['Color'].links), None)
                            if base_link:
                                tree.links.new(base_link.from_socket, mix.inputs[1])
                            else:
                                mix.inputs[1].default_value = emission.inputs['Color'].default_value
                            color_input = shader.inputs['Emission Color']
                            if color_input.is_linked:
                                tree.links.new(color_input.links[0].from_socket, mix.inputs[2])
                            else:
                                mix.inputs[2].default_value = color_input.default_value
                            power = shader.inputs['Emission Strength']
                            if power.is_linked:
                                limit = temporary('ShaderNodeMath')
                                limit.operation = 'MULTIPLY'
                                limit.inputs[1].default_value = 1
                                limit.use_clamp = True
                                tree.links.new(power.links[0].from_socket, limit.inputs[0])
                                tree.links.new(limit.outputs[0], mix.inputs[0])
                            else:
                                mix.inputs[0].default_value = max(0, min(1, power.default_value))
                            tree.links.new(mix.outputs[0], emission.inputs['Color'])
                    emission.inputs['Strength'].default_value = 1
                    if strength is not None:
                        if strength.is_linked:
                            tree.links.new(strength.links[0].from_socket, emission.inputs['Strength'])
                        else:
                            emission.inputs['Strength'].default_value = strength.default_value
                    tree.links.new(emission.outputs[0], output.inputs['Surface'])
            if mat in materials(targets):
                node = temporary('ShaderNodeTexImage')
                node.image = image
                for n in tree.nodes:
                    n.select = False
                node.select = True
                tree.nodes.active = node
        scene.render.engine = 'CYCLES'
        scene.cycles.bake_type = 'NORMAL' if channel == 'NORMAL' else 'EMIT'
        scene.render.bake.use_selected_to_active = settings.selected_to_active
        scene.render.bake.use_clear = settings.clear
        scene.render.bake.margin = settings.margin
        scene.render.bake.cage_extrusion = settings.extrusion
        scene.render.bake.max_ray_distance = settings.ray_distance
        scene.render.bake.normal_space = 'TANGENT'
        save(context, data)
    except Exception:
        restore(context)
        raise

class RBH_Settings(bpy.types.PropertyGroup):
    bake_name: bpy.props.StringProperty(name='Bake Name', description='Base name for images created by New Image and Bake Everything, for example Pistol becomes Pistol_Color', default='Bake')
    image: PointerProperty(name='Target Image', type=bpy.types.Image)
    selected_to_active: BoolProperty(name='Selected to Active', description='Selected source meshes bake onto the active target; off bakes selected meshes onto themselves')
    auto_restore: BoolProperty(name='Restore After Bake', default=True)
    clear: BoolProperty(name='Clear Image', default=True)
    margin: IntProperty(name='Margin (px)', default=8, min=0, max=256)
    extrusion: bpy.props.FloatProperty(name='Cage Extrusion', default=0.02, min=0, subtype='DISTANCE')
    ray_distance: bpy.props.FloatProperty(name='Max Ray Distance', default=0, min=0, subtype='DISTANCE')
    resolution: EnumProperty(name='Resolution', items=[(str(v), str(v), '') for v in (256, 512, 1024, 2048, 4096)], default='2048')
    channel: EnumProperty(name='Channel', items=CHANNELS, default='COLOR')
    auto_save: BoolProperty(name='Auto Save', description='Export completed maps as PNG files to the selected folder; existing files get numbered filenames', default=False)
    output_directory: bpy.props.StringProperty(name='Output Folder', subtype='DIR_PATH', default='')

class RBH_OT_prepare(bpy.types.Operator):
    bl_idname = 'rbh.prepare'
    bl_label = 'Prepare Bake'
    bl_description = 'Back up material connections in World bakeinfo, then prepare this channel without changing geometry'
    bl_options = {'REGISTER', 'UNDO'}
    channel: EnumProperty(items=CHANNELS)
    def execute(self, context):
        try:
            prepare(context, self.channel)
            self.report({'INFO'}, 'Prepared ' + self.channel + '; backup saved in World bakeinfo')
            return {'FINISHED'}
        except Exception as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}

class RBH_OT_restore(bpy.types.Operator):
    bl_idname = 'rbh.restore'
    bl_label = 'Restore Materials'
    bl_description = 'Restore original material links and bake settings from World bakeinfo, including after reopening the blend file'
    bl_options = {'REGISTER', 'UNDO'}
    def execute(self, context):
        try:
            warnings = restore(context)
            self.report({'WARNING'} if warnings else {'INFO'}, '; '.join(warnings) if warnings else 'Original materials restored')
            return {'FINISHED'}
        except Exception as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}

class RBH_OT_bake(bpy.types.Operator):
    bl_idname = 'rbh.bake'
    bl_label = 'Bake'
    bl_description = 'Bake the prepared channel in Cycles; restore materials afterward when enabled, including if baking fails'
    bl_options = {'REGISTER', 'UNDO'}
    def execute(self, context):
        try:
            data = load(context)
            if not data:
                raise RuntimeError('Prepare a channel first.')
            active = context.view_layer.objects.active
            if sorted(o.name for o in context.selected_objects) != data['selection'] or not active or active.name != data['active']:
                raise RuntimeError('Selection changed. Restore, select the intended objects, and prepare again.')
            settings = context.scene.rbh_settings
            output_folder(context)
            result = bpy.ops.object.bake(type='NORMAL' if data['channel'] == 'NORMAL' else 'EMIT')
            if result != {'FINISHED'}:
                raise RuntimeError('Bake did not finish.')
            image = bpy.data.images.get(data['image'])
            if image:
                image.pack()
                try:
                    saved_path = save_image(context, image)
                finally:
                    if not image.packed_file:
                        image.pack()
            else:
                saved_path = None
            self.report({'INFO'}, 'Bake finished; image packed.' + (' Saved: ' + saved_path if saved_path else ' Save the blend or export the image.'))
            return {'FINISHED'}
        except Exception as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        finally:
            if context.scene.rbh_settings.auto_restore:
                try:
                    warnings = restore(context)
                    if warnings:
                        self.report({'WARNING'}, '; '.join(warnings))
                except Exception as e:
                    self.report({'ERROR'}, 'Restore failed; backup retained: ' + str(e))

class RBH_OT_new_image(bpy.types.Operator):
    bl_idname = 'rbh.new_image'
    bl_label = 'New Image'
    bl_description = 'Create a separate bake target with the appropriate color space for the chosen channel'
    bl_options = {'REGISTER', 'UNDO'}
    def execute(self, context):
        try:
            create_image(context, context.scene.rbh_settings.channel)
            return {'FINISHED'}
        except Exception as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}

class RBH_OT_bake_everything(bpy.types.Operator):
    bl_idname = 'rbh.bake_everything'
    bl_label = 'Bake Everything'
    bl_description = 'Create separate object-named images and bake all five channels for the current selection, restoring materials between maps'
    bl_options = {'REGISTER', 'UNDO'}
    def execute(self, context):
        settings = context.scene.rbh_settings
        old_channel, old_auto_restore = settings.channel, settings.auto_restore
        completed = []
        try:
            if load(context):
                raise RuntimeError('Restore the prepared channel before Bake Everything.')
            objects(context)
            output_folder(context)
            settings.auto_restore = True
            for channel, label, _ in CHANNELS:
                settings.channel = channel
                image = create_image(context, channel)
                prepare(context, channel)
                if bpy.ops.rbh.bake() != {'FINISHED'}:
                    raise RuntimeError('Stopped during ' + label + '. Completed maps were retained.')
                if load(context):
                    raise RuntimeError('Restoration was incomplete; batch stopped and backup retained.')
                completed.append(image.name)
            self.report({'INFO'}, 'Finished all five maps: ' + ', '.join(completed))
            return {'FINISHED'}
        except Exception as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        finally:
            settings.channel = old_channel
            settings.auto_restore = old_auto_restore

class RBH_PT_panel(bpy.types.Panel):
    bl_label = 'Roblox Bake Helper'
    bl_idname = 'RBH_PT_panel'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Roblox Bake'
    @classmethod
    def poll(cls, context):
        return context.screen is not None and any(
            area.type == 'NODE_EDITOR'
            and area.spaces.active.tree_type == 'ShaderNodeTree'
            for area in context.screen.areas
        )

    def draw(self, context):
        layout = self.layout
        s = context.scene.rbh_settings
        layout.prop(s, 'bake_name')
        layout.prop(s, 'image')
        row = layout.row(align=True)
        row.prop(s, 'channel', text='')
        row.prop(s, 'resolution', text='')
        row.operator('rbh.new_image', text='New Image')
        layout.prop(s, 'selected_to_active')
        if s.selected_to_active:
            layout.label(text='Active object = TARGET', icon='INFO')
            layout.prop(s, 'extrusion')
            layout.prop(s, 'ray_distance')
        layout.prop(s, 'margin')
        layout.prop(s, 'clear')
        layout.prop(s, 'auto_restore')
        layout.prop(s, 'auto_save')
        if s.auto_save:
            layout.prop(s, 'output_directory')
        try:
            data = load(context)
        except Exception as e:
            layout.label(text=str(e), icon='ERROR')
            return
        col = layout.column(align=True)
        col.enabled = data is None
        for key, label, _ in CHANNELS:
            col.operator('rbh.prepare', text='Prepare ' + label).channel = key
        col.separator()
        col.operator('rbh.bake_everything', icon='RENDER_STILL')
        if data:
            layout.label(text='Prepared: ' + data['channel'], icon='CHECKMARK')
        row = layout.row(align=True)
        row.enabled = data is not None
        row.operator('rbh.bake', icon='RENDER_STILL')
        row.operator('rbh.restore', text='Restore', icon='LOOP_BACK')

classes = (RBH_Settings, RBH_OT_prepare, RBH_OT_restore, RBH_OT_bake, RBH_OT_new_image, RBH_OT_bake_everything, RBH_PT_panel)

_screen_layouts = None

def _refresh_sidebar():
    global _screen_layouts
    layouts = tuple(
        (window.as_pointer(), tuple(
            (area.as_pointer(), area.type,
             getattr(area.spaces.active, 'tree_type', ''))
            for area in window.screen.areas
        ))
        for window in bpy.context.window_manager.windows
    )
    if layouts != _screen_layouts:
        _screen_layouts = layouts
        for window in bpy.context.window_manager.windows:
            for area in window.screen.areas:
                if area.type == 'VIEW_3D':
                    area.tag_redraw()
    return 0.5

def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.rbh_settings = PointerProperty(type=RBH_Settings)
    if not bpy.app.timers.is_registered(_refresh_sidebar):
        bpy.app.timers.register(_refresh_sidebar, first_interval=0.5, persistent=True)
def unregister():
    # Preserve prepared material backups; they can be restored after re-enabling.
    if bpy.app.timers.is_registered(_refresh_sidebar):
        bpy.app.timers.unregister(_refresh_sidebar)
    del bpy.types.Scene.rbh_settings
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
if __name__ == '__main__':
    register()
