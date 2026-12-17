"""Fail if a layout uses an icon name Blender does not know.

An unknown icon raises inside draw(), which silently cuts off the rest of the
panel: the prefs box renders, then everything below it disappears.

    blender --background --python tests/icon_check.py
"""

from __future__ import annotations

import pathlib
import re
import sys

import bpy

ICON = re.compile(r'icon="([A-Z0-9_]+)"')
ROOT = pathlib.Path(__file__).resolve().parent.parent


def main() -> int:
    enum = bpy.types.UILayout.bl_rna.functions["operator"].parameters["icon"]
    valid = set(enum.enum_items.keys())
    if not valid:
        print("SKIP: icon enum not exposed in this build")
        return 0

    bad = []
    for path in sorted(ROOT.glob("*.py")):
        for lineno, line in enumerate(path.read_text().splitlines(), 1):
            for name in ICON.findall(line):
                if name not in valid:
                    bad.append("%s:%d %s" % (path.name, lineno, name))

    for item in bad:
        print("UNKNOWN ICON", item)
    print("icons checked, %d unknown" % len(bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
