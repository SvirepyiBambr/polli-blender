"""Headless smoke test: sign in from the environment, generate one texture and
apply it to a cube.

    export POLLINATIONS_API_KEY=sk_...
    blender --background --python tests/smoke_test.py

Install the extension first:
    blender --command extension install-file -r user_default -e <zip>
"""

import importlib
import os
import sys
import time

import bpy

MODULE = "bl_ext.user_default.pollinations_image_studio"


def main() -> int:
    api_key = os.environ.get("POLLINATIONS_API_KEY", "")
    if not api_key:
        print("SKIP: set POLLINATIONS_API_KEY to run this test")
        return 0

    bpy.ops.preferences.addon_enable(module=MODULE)
    addon = importlib.import_module(MODULE)
    prefs = bpy.context.preferences.addons[MODULE].preferences
    prefs.api_key = api_key
    prefs.timeout = 240

    bpy.ops.mesh.primitive_cube_add()
    cube = bpy.context.object
    material = bpy.data.materials.new("Smoke Material")
    material.use_nodes = True
    cube.data.materials.append(material)

    settings = bpy.context.scene.pollinations
    settings.prompt = (
        "rusty painted metal plate, seamless tileable texture, top down, "
        "even lighting"
    )
    settings.mode = "TEXTURE"
    settings.width = 512
    settings.height = 512
    settings.pack = True
    settings.auto_apply = True

    bpy.ops.pollinations.generate()
    deadline = time.time() + 300
    while addon.operators._PENDING and time.time() < deadline:
        addon.operators._poll()
        time.sleep(0.5)

    print("status:", settings.status)
    if settings.last_error:
        print("error:", settings.last_error)
        return 1

    textures = [n for n in material.node_tree.nodes if n.type == "TEX_IMAGE"]
    if not textures:
        print("FAIL: no image texture node")
        return 1
    image = textures[0].image
    if tuple(image.size) != (512, 512):
        print("FAIL: unexpected size", tuple(image.size))
        return 1
    if not image.packed_file:
        print("FAIL: image was not packed")
        return 1
    bsdf = next(n for n in material.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    if not bsdf.inputs["Base Color"].is_linked:
        print("FAIL: Base Color is not linked")
        return 1

    out = os.path.join(
        bpy.app.tempdir or "/tmp", "pollinations-smoke.blend"
    )
    bpy.ops.wm.save_as_mainfile(filepath=out)
    print("PASS:", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
