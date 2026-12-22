"""Operators: start a request, then apply the finished image on the main thread."""

from __future__ import annotations

import os
import time

import bpy

from .api import ImageJob, PollinationsError
from .auth import DeviceLogin
from .properties import get_api_key, get_timeout

# Jobs that still need their Blender-side result handled.
_PENDING: list[ImageJob] = []
_TIMER_RUNNING = False
_LOGIN: DeviceLogin | None = None
_AUTH_TIMER = False


def _cache_dir() -> str:
    path = bpy.utils.user_resource(
        "DATAFILES", path="pollinations", create=True
    )
    return path or os.path.join(os.path.expanduser("~"), ".cache", "pollinations")


def _set_status(text: str) -> None:
    scene = bpy.context.scene
    if scene and getattr(scene, "pollinations", None):
        scene.pollinations.status = text


def open_url(url: str) -> None:
    """Open a page in the user's browser; no-op in background mode."""
    if bpy.app.background:
        print("[Pollinations] open:", url)
        return
    try:
        bpy.ops.wm.url_open(url=url)
    except Exception as exc:  # noqa: BLE001 - browser may be unavailable
        print("[Pollinations] could not open browser:", exc)


def _load_image(filepath: str, pack: bool) -> bpy.types.Image:
    image = bpy.data.images.load(filepath, check_existing=False)
    image.name = "Pollinations " + os.path.basename(filepath)
    image.filepath = filepath
    if pack:
        image.pack()
    return image


def _target_object(settings) -> bpy.types.Object | None:
    if settings.target_object:
        obj = bpy.data.objects.get(settings.target_object)
        if obj:
            return obj
    return bpy.context.view_layer.objects.active if bpy.context.view_layer else None


def apply_texture(image: bpy.types.Image, settings) -> str:
    obj = _target_object(settings)
    if obj is None or obj.type != "MESH":
        raise PollinationsError(
            "Select a mesh object first, or switch Use as to Reference"
        )
    material = obj.active_material
    if material is None:
        material = bpy.data.materials.new(name="Pollinations Material")
        material.use_nodes = True
        obj.data.materials.append(material)
    material.use_nodes = True
    nodes = material.node_tree.nodes
    texture = nodes.new("ShaderNodeTexImage")
    texture.image = image
    texture.name = "Pollinations Texture"
    texture.label = image.name
    texture.location = (-400, 300)
    bsdf = next((node for node in nodes if node.type == "BSDF_PRINCIPLED"), None)
    if bsdf is not None:
        material.node_tree.links.new(
            texture.outputs["Color"], bsdf.inputs["Base Color"]
        )
    for node in nodes:
        node.select = node == texture
    nodes.active = texture
    return "Applied to %s / %s" % (obj.name, material.name)


def apply_hdri(image: bpy.types.Image, settings) -> str:
    image.colorspace_settings.name = "sRGB"
    scene = bpy.context.scene
    world = scene.world or bpy.data.worlds.new("Pollinations World")
    scene.world = world
    world.use_nodes = True
    tree = world.node_tree
    environment = next(
        (node for node in tree.nodes if node.type == "TEX_ENVIRONMENT"), None
    )
    if environment is None:
        environment = tree.nodes.new("ShaderNodeTexEnvironment")
        environment.location = (-400, 200)
    background = next(
        (node for node in tree.nodes if node.type == "BACKGROUND"), None
    )
    if background is None:
        background = tree.nodes.new("ShaderNodeBackground")
        background.location = (0, 200)
    environment.image = image
    tree.links.new(environment.outputs["Color"], background.inputs["Color"])
    background.inputs["Strength"].default_value = 1.0
    return "Set as world environment"


def add_reference(image: bpy.types.Image, settings) -> str:
    empty = bpy.data.objects.new("Pollinations Reference", None)
    empty.empty_display_type = "IMAGE"
    empty.empty_display_size = 2.0
    empty.empty_image_offset = (0.0, 0.0)
    empty.data = image
    collection = bpy.context.collection or bpy.context.scene.collection
    collection.objects.link(empty)
    empty.location = bpy.context.scene.cursor.location
    return "Added image empty"


def apply_image(image: bpy.types.Image, settings) -> str:
    if settings.mode == "HDRI":
        return apply_hdri(image, settings)
    if settings.mode == "REFERENCE":
        return add_reference(image, settings)
    return apply_texture(image, settings)


def _finish(job: ImageJob) -> None:
    scene = bpy.context.scene
    settings = scene.pollinations if scene else None
    if settings is None:
        return
    if job.status == "error":
        settings.last_error = job.error or "Unknown error"
        settings.status = "Error: " + settings.last_error[:160]
        print("[Pollinations] error:", job.error)
        return
    if job.status == "cancelled":
        settings.status = "Cancelled"
        return
    if not job.filepath or not os.path.exists(job.filepath):
        settings.last_error = "The image file was not written"
        settings.status = "Error: image file missing"
        return
    try:
        image = _load_image(job.filepath, settings.pack)
    except Exception as exc:  # noqa: BLE001 - show load failures in the panel
        settings.last_error = str(exc)
        settings.status = "Error loading image: " + str(exc)[:120]
        return
    settings.last_file = job.filepath
    settings.last_error = ""
    if not settings.auto_apply:
        settings.status = "Ready: %s" % os.path.basename(job.filepath)
        return
    try:
        result = apply_image(image, settings)
    except Exception as exc:  # noqa: BLE001 - show apply failures in the panel
        settings.last_error = str(exc)
        settings.status = "Image ready, not applied: " + str(exc)[:120]
        return
    elapsed = (job.finished_at or time.time()) - job.started_at
    settings.status = "%s (%.1fs, %s)" % (
        result,
        elapsed,
        os.path.basename(job.filepath),
    )


def _poll() -> float | None:
    global _TIMER_RUNNING
    scene = bpy.context.scene
    settings = scene.pollinations if scene else None
    for job in list(_PENDING):
        if not job.done:
            if settings is not None:
                settings.status = "%s: %s" % (job.status.capitalize(), job.prompt[:48])
            continue
        _PENDING.remove(job)
        _finish(job)
    if _PENDING:
        if settings is not None:
            settings.busy = True
        return 0.25
    if settings is not None:
        settings.busy = False
    _TIMER_RUNNING = False
    return None


def _ensure_timer() -> None:
    global _TIMER_RUNNING
    if _TIMER_RUNNING:
        return
    _TIMER_RUNNING = True
    bpy.app.timers.register(_poll, first_interval=0.2)


def active_login() -> DeviceLogin | None:
    return _LOGIN


def _auth_poll() -> float | None:
    global _LOGIN, _AUTH_TIMER
    scene = bpy.context.scene
    settings = getattr(scene, "pollinations", None)
    login = _LOGIN
    if login is None:
        _AUTH_TIMER = False
        return None
    if not login.done:
        # The code arrives from the worker thread; show it once it is there.
        if (
            login.user_code
            and settings is not None
            and settings.sign_in_code != login.user_code
        ):
            settings.sign_in_code = login.user_code
            settings.sign_in_url = login.verification_uri_complete
            settings.auth_message = (
                "Approve the request in your browser, then return here"
            )
            open_url(login.verification_uri_complete)
        return 0.5
    _LOGIN = None
    _AUTH_TIMER = False
    prefs = bpy.context.preferences.addons.get(__package__)
    prefs = prefs.preferences if prefs else None
    if login.status == "authorized" and prefs is not None:
        prefs.api_key = login.access_token
        who = login.username or login.name
        prefs.account_name = who or "Pollinations account"
        if settings is not None:
            settings.sign_in_code = ""
            settings.sign_in_url = ""
            settings.auth_message = (
                "Signed in as %s. Each request bills your own Pollen balance"
                % prefs.account_name
            )
        print("[Pollinations] signed in as", prefs.account_name)
    else:
        message = login.error or login.status
        if settings is not None:
            settings.sign_in_code = ""
            settings.auth_message = "Sign-in failed: " + message
        print("[Pollinations] sign-in failed:", message)
    return None


class POLLINATIONS_OT_generate(bpy.types.Operator):
    bl_idname = "pollinations.generate"
    bl_label = "Generate"
    bl_description = "Generate an image with Pollinations and use it"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return hasattr(context.scene, "pollinations") and not context.scene.pollinations.busy

    def execute(self, context):
        settings = context.scene.pollinations
        prompt = settings.prompt.strip()
        if not prompt:
            self.report({"ERROR"}, "Write a prompt first")
            return {"CANCELLED"}
        api_key = get_api_key(context)
        if not api_key:
            self.report(
                {"ERROR"},
                "Add your Pollinations API key in the add-on preferences",
            )
            return {"CANCELLED"}

        target = context.view_layer.objects.active if context.view_layer else None
        settings.target_object = target.name if target else ""

        job = ImageJob(
            prompt=prompt,
            api_key=api_key,
            model=settings.model,
            width=settings.width,
            height=settings.height,
            seed=settings.seed,
            enhance=settings.enhance,
            timeout=get_timeout(context),
            output_dir=_cache_dir(),
        )
        _PENDING.append(job)
        job.start()
        settings.busy = True
        settings.status = "Queued"
        settings.last_error = ""
        _ensure_timer()
        self.report({"INFO"}, "Requested an image from Pollinations")
        return {"FINISHED"}


class POLLINATIONS_OT_apply_last(bpy.types.Operator):
    bl_idname = "pollinations.apply_last"
    bl_label = "Apply Last Image"
    bl_description = "Use the last generated image with the current settings"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        settings = context.scene.pollinations
        if not settings.last_file or not os.path.exists(settings.last_file):
            self.report({"ERROR"}, "No generated image yet")
            return {"CANCELLED"}
        try:
            image = _load_image(settings.last_file, settings.pack)
            result = apply_image(image, settings)
        except Exception as exc:  # noqa: BLE001 - reported to the user
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        settings.status = result
        return {"FINISHED"}


class POLLINATIONS_OT_open_keys(bpy.types.Operator):
    bl_idname = "pollinations.open_keys"
    bl_label = "Open Pollinations Account"
    bl_description = "Open enter.pollinations.ai to manage balance, budget or keys"

    def execute(self, context):
        open_url("https://enter.pollinations.ai")
        return {"FINISHED"}


class POLLINATIONS_OT_sign_in(bpy.types.Operator):
    bl_idname = "pollinations.sign_in"
    bl_label = "Sign in with Pollinations"
    bl_description = (
        "Open enter.pollinations.ai and authorize a key that spends from your "
        "own Pollen balance"
    )
    bl_options = {"REGISTER"}

    def execute(self, context):
        global _LOGIN, _AUTH_TIMER
        settings = context.scene.pollinations
        if _LOGIN is not None and not _LOGIN.done:
            self.report({"WARNING"}, "Sign-in is already waiting for approval")
            return {"CANCELLED"}
        login = DeviceLogin()
        _LOGIN = login.start()
        settings.sign_in_code = ""
        settings.sign_in_url = ""
        settings.auth_message = "Requesting a sign-in code…"
        if not _AUTH_TIMER:
            _AUTH_TIMER = True
            bpy.app.timers.register(_auth_poll, first_interval=1.0)
        self.report({"INFO"}, "Requesting a sign-in code")
        return {"FINISHED"}


class POLLINATIONS_OT_open_device_page(bpy.types.Operator):
    bl_idname = "pollinations.open_device_page"
    bl_label = "Open Approval Page"
    bl_description = "Open the Pollinations page that approves this sign-in"

    def execute(self, context):
        url = context.scene.pollinations.sign_in_url
        if not url:
            url = "https://enter.pollinations.ai/device"
        open_url(url)
        return {"FINISHED"}


class POLLINATIONS_OT_sign_out(bpy.types.Operator):
    bl_idname = "pollinations.sign_out"
    bl_label = "Sign Out"
    bl_description = (
        "Forget the local key. Revoke it on enter.pollinations.ai if it leaked"
    )
    bl_options = {"REGISTER"}

    def execute(self, context):
        global _LOGIN
        if _LOGIN is not None:
            _LOGIN.cancel()
            _LOGIN = None
        prefs = bpy.context.preferences.addons.get(__package__)
        prefs = prefs.preferences if prefs else None
        if prefs is not None:
            prefs.api_key = ""
            prefs.account_name = ""
        settings = context.scene.pollinations
        settings.sign_in_code = ""
        settings.sign_in_url = ""
        settings.auth_message = "Signed out"
        return {"FINISHED"}


CLASSES = (
    POLLINATIONS_OT_generate,
    POLLINATIONS_OT_apply_last,
    POLLINATIONS_OT_open_keys,
    POLLINATIONS_OT_sign_in,
    POLLINATIONS_OT_open_device_page,
    POLLINATIONS_OT_sign_out,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    global _TIMER_RUNNING, _AUTH_TIMER, _LOGIN
    if _TIMER_RUNNING:
        try:
            bpy.app.timers.unregister(_poll)
        except ValueError:
            pass
        _TIMER_RUNNING = False
    if _AUTH_TIMER:
        try:
            bpy.app.timers.unregister(_auth_poll)
        except ValueError:
            pass
        _AUTH_TIMER = False
    if _LOGIN is not None:
        _LOGIN.cancel()
        _LOGIN = None
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
