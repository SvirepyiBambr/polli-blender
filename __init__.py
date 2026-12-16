"""Pollinations Image Studio: generate textures, references and HDRIs inside
Blender with Pollinations models."""

from __future__ import annotations

from . import operators, properties, ui

__all__ = ["register", "unregister"]


def register():
    properties.register()
    operators.register()
    ui.register()


def unregister():
    ui.unregister()
    operators.unregister()
    properties.unregister()
