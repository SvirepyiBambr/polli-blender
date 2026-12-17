"""3D Viewport sidebar panel."""

from __future__ import annotations

import os

import bpy

from .operators import active_login
from .properties import get_preferences


class VIEW3D_PT_pollinations(bpy.types.Panel):
    bl_label = "Pollinations"
    bl_idname = "VIEW3D_PT_pollinations"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Pollinations"

    def draw(self, context):
        layout = self.layout
        settings = context.scene.pollinations
        prefs = get_preferences(context)
        login = active_login()

        if prefs and prefs.api_key:
            box = layout.box()
            if prefs.account_name:
                box.label(text="Signed in as %s" % prefs.account_name, icon="USER")
            else:
                box.label(text="API key set", icon="KEY_HLT")
            box.operator("pollinations.sign_out", icon="UNLINKED")
        elif login is not None and not login.done and login.user_code:
            box = layout.box()
            box.label(text="Approve in your browser", icon="LOCKED")
            box.label(text="Code: %s" % login.user_code)
            box.operator("pollinations.open_device_page", icon="URL")
            box.operator("pollinations.sign_in", text="Restart sign-in", icon="FILE_REFRESH")
        else:
            box = layout.box()
            box.label(text="Sign in to generate", icon="USER")
            box.operator("pollinations.sign_in", icon="USER")
            box.label(text="Your own balance, revocable anytime", icon="INFO")

        layout.prop(settings, "prompt")
        layout.prop(settings, "mode", expand=True)

        col = layout.column(align=True)
        row = col.row(align=True)
        row.prop(settings, "width")
        row.prop(settings, "height")
        col.prop(settings, "model")
        row = col.row(align=True)
        row.prop(settings, "seed")
        row.prop(settings, "enhance", toggle=True)

        layout.prop(settings, "auto_apply")
        layout.prop(settings, "pack")

        row = layout.row()
        row.scale_y = 1.4
        row.enabled = not settings.busy
        row.operator(
            "pollinations.generate",
            text="Generating..." if settings.busy else "Generate",
            icon="IMAGE_DATA",
        )

        if settings.last_file:
            box = layout.box()
            box.label(text=os.path.basename(settings.last_file), icon="FILE_IMAGE")
            box.operator("pollinations.apply_last", icon="CHECKMARK")

        if settings.auth_message:
            layout.label(text=settings.auth_message, icon="USER")

        if settings.status:
            icon = "ERROR" if settings.last_error else "INFO"
            layout.label(text=settings.status, icon=icon)


CLASSES = (VIEW3D_PT_pollinations,)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
