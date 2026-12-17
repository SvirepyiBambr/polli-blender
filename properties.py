"""Scene settings and add-on preferences."""

from __future__ import annotations

import os

import bpy
from bpy.props import (
    BoolProperty,
    EnumProperty,
    IntProperty,
    StringProperty,
)

from .api import DEFAULT_MODEL, MODELS

MODE_ITEMS = [
    (
        "TEXTURE",
        "Texture",
        "Generate an image and wire it into the active material",
    ),
    (
        "REFERENCE",
        "Reference",
        "Generate an image and place it in the scene as an image empty",
    ),
    (
        "HDRI",
        "HDRI",
        "Generate a 2:1 panorama and use it as the world environment",
    ),
]

MODEL_ITEMS = [(model_id, label, model_id) for model_id, label in MODELS]


def _on_mode_changed(self, context):
    if self.mode == "HDRI":
        self.width = 2048
        self.height = 1024
        self.auto_apply = True


class PollinationsSettings(bpy.types.PropertyGroup):
    prompt: StringProperty(
        name="Prompt",
        description="What to draw. Describe material, lighting and style",
        default="",
        options={"TEXTEDIT_UPDATE"},
    )
    mode: EnumProperty(
        name="Use as",
        description="Where the generated image goes",
        items=MODE_ITEMS,
        default="TEXTURE",
        update=_on_mode_changed,
    )
    model: EnumProperty(
        name="Model",
        description="Pollinations image model",
        items=MODEL_ITEMS,
        default=DEFAULT_MODEL,
    )
    width: IntProperty(
        name="Width",
        description="Image width in pixels",
        default=1024,
        min=64,
        max=4096,
    )
    height: IntProperty(
        name="Height",
        description="Image height in pixels",
        default=1024,
        min=64,
        max=4096,
    )
    seed: IntProperty(
        name="Seed",
        description="0 picks a random seed",
        default=0,
        min=0,
    )
    enhance: BoolProperty(
        name="Enhance prompt",
        description="Let Pollinations expand a short prompt",
        default=False,
    )
    auto_apply: BoolProperty(
        name="Apply when ready",
        description="Wire the finished image into the material, world or scene",
        default=True,
    )
    pack: BoolProperty(
        name="Pack into .blend",
        description="Embed the image so the .blend file opens without the cache",
        default=False,
    )
    status: StringProperty(name="Status", default="")
    busy: BoolProperty(name="Busy", default=False)
    last_file: StringProperty(name="Last image", default="")
    last_error: StringProperty(name="Last error", default="")
    target_object: StringProperty(name="Target object", default="", options={"HIDDEN"})
    sign_in_code: StringProperty(name="Sign-in code", default="")
    sign_in_url: StringProperty(name="Sign-in URL", default="")
    auth_message: StringProperty(name="Sign-in status", default="")


class PollinationsPreferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    api_key: StringProperty(
        name="API key",
        description="Key obtained by signing in; not shown or edited by hand",
        default="",
        options={"HIDDEN"},
    )
    timeout: IntProperty(
        name="Timeout (seconds)",
        description="How long to wait for one image",
        default=180,
        min=30,
        max=600,
    )
    account_name: StringProperty(
        name="Signed in as",
        description="Pollinations account that authorized the current key",
        default="",
    )

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        settings = getattr(scene, "pollinations", None)
        if self.account_name:
            layout.label(text="Signed in as %s" % self.account_name, icon="USER")
        elif settings is not None and settings.sign_in_code:
            box = layout.box()
            box.label(text="Enter this code at enter.pollinations.ai", icon="LOCKED")
            box.label(text=settings.sign_in_code)
            box.operator("pollinations.open_device_page", icon="URL")
        else:
            layout.operator("pollinations.sign_in", icon="USER")
        if self.account_name:
            layout.operator("pollinations.sign_out", icon="UNLINKED")
        layout.prop(self, "timeout")
        row = layout.row()
        row.operator("pollinations.open_keys", icon="URL")


def get_preferences(context=None):
    context = context or bpy.context
    addon = context.preferences.addons.get(__package__)
    if addon and addon.preferences:
        return addon.preferences
    return None


def get_api_key(context=None) -> str:
    prefs = get_preferences(context)
    if prefs and prefs.api_key:
        return prefs.api_key
    # Headless runs and CI can supply the key without saving preferences.
    return os.environ.get("POLLINATIONS_API_KEY", "")


def get_timeout(context=None) -> int:
    prefs = get_preferences(context)
    return prefs.timeout if prefs else 180


CLASSES = (PollinationsSettings, PollinationsPreferences)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.pollinations = bpy.props.PointerProperty(
        type=PollinationsSettings
    )


def unregister():
    del bpy.types.Scene.pollinations
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
