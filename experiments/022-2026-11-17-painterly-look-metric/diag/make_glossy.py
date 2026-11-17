import sys

import bpy

src, dst = sys.argv[sys.argv.index("--") + 1 :][:2]
bpy.ops.wm.open_mainfile(filepath=src, load_ui=False)
for m in bpy.data.materials:
    t = m.node_tree
    if not t:
        continue
    for n in list(t.nodes):
        if n.bl_idname == "ShaderNodeBsdfDiffuse":
            g = t.nodes.new("ShaderNodeBsdfGlossy")
            g.distribution = "GGX"
            g.inputs["Color"].default_value = n.inputs["Color"].default_value
            g.inputs["Roughness"].default_value = 0.5
            for link in list(n.outputs["BSDF"].links):
                t.links.new(g.outputs["BSDF"], link.to_socket)
            t.nodes.remove(n)
bpy.ops.wm.save_as_mainfile(filepath=dst)
