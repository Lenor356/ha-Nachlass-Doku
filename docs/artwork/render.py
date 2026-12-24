"""Erzeugt das Hausbild und die Kapitelbilder des Hausbuchs. Alles ist hier aus Grundkörpern gebaut.

    uv venv -p 3.13 v && uv pip install -p v bpy==5.3.1 pillow
    v/bin/python docs/artwork/render.py <zielordner> [house|chapters|icon|all] [entwurf]

Schreibt house-day.webp, house-night.webp, ch-<farbe>[2|3].webp, icon.png, icon@2x.png und hotspots.json
(Lage der Kapitel im Hausbild in Prozent; steht als HOTSPOTS in frontend/house.js).
"""

import itertools
import json
import math
import os
import sys

import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector
from PIL import Image

OUT = sys.argv[1]
WHAT = sys.argv[2] if len(sys.argv) > 2 else "all"
DRAFT = len(sys.argv) > 3
MATS = {}


def hexrgb(h):
    c = [int(h[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    return [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c] + [1]


def mat(color, rough=0.7, glow=0.0, metal=0.0):
    key = (color, rough, glow, metal)
    if key not in MATS:
        m = bpy.data.materials.new(str(key))
        m.use_nodes = True
        b = m.node_tree.nodes["Principled BSDF"]
        b.inputs["Base Color"].default_value = hexrgb(color)
        b.inputs["Roughness"].default_value = rough
        b.inputs["Metallic"].default_value = metal
        if glow:
            b.inputs["Emission Color"].default_value = hexrgb(color)
            b.inputs["Emission Strength"].default_value = glow
        MATS[key] = m
    return MATS[key]


# Farben
WALL, WALL2, OUTER = "#eef0ee", "#d5dfe0", "#f4f3ee"
FLOOR, SLAB, CONC = "#c79f70", "#f7f6f2", "#a9b2b6"
ROOF, PV, FRAME = "#48566a", "#16305c", "#dfe6ea"
SOIL, GRASS, PATH = "#8d7360", "#86aa62", "#c9ccc8"
PETROL, MUSTARD, BRICK, NAVY, PLUM = "#1f7a84", "#e0a52e", "#c2513f", "#34406b", "#7d5295"
DARK, WOOD, LEAF = "#2b333d", "#a87849", "#4f8a4a"


def finish(o, m, bevel):
    o.data.materials.append(m)
    if bevel:
        b = o.modifiers.new("b", "BEVEL")
        b.width, b.segments, b.limit_method = bevel, 3, "ANGLE"
    for p in o.data.polygons:
        p.use_smooth = True
    try:
        o.data.set_sharp_from_angle(angle=math.radians(40))
    except AttributeError:
        pass
    return o


def box(x, y, z, sx, sy, sz, color, bevel=0.03, rot=(0, 0, 0), **k):
    """Quader; x/y = Mitte, z = Unterkante."""
    bpy.ops.mesh.primitive_cube_add(size=1, location=(x, y, z + sz / 2), rotation=rot)
    o = bpy.context.object
    o.scale = (sx, sy, sz)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    return finish(o, mat(color, **k), min(bevel, sx / 3, sy / 3, sz / 3))


def cyl(x, y, z, r, h, color, r2=None, rot=(0, 0, 0), bevel=0.02, **k):
    bpy.ops.mesh.primitive_cone_add(
        vertices=48,
        radius1=r,
        radius2=r if r2 is None else r2,
        depth=h,
        location=(x, y, z + h / 2),
        rotation=rot,
    )
    return finish(bpy.context.object, mat(color, **k), bevel)


def ball(x, y, z, r, color, sub=3, scale=(1, 1, 1), **k):
    bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=sub, radius=r, location=(x, y, z))
    bpy.context.object.scale = scale
    return finish(bpy.context.object, mat(color, **k), 0)


def torus(x, y, z, r, t, color, rot=(0, 0, 0), **k):
    bpy.ops.mesh.primitive_torus_add(
        major_radius=r, minor_radius=t, major_segments=64, location=(x, y, z), rotation=rot
    )
    return finish(bpy.context.object, mat(color, **k), 0)


def mesh(verts, faces, color, bevel=0, **k):
    me = bpy.data.meshes.new("m")
    me.from_pydata(verts, [], faces)
    o = bpy.data.objects.new("m", me)
    bpy.context.collection.objects.link(o)
    return finish(o, mat(color, **k), bevel)


def pipe(points, r, color):
    for a, b in itertools.pairwise(points):
        a, b = Vector(a), Vector(b)
        d = b - a
        bpy.ops.mesh.primitive_cylinder_add(
            vertices=20,
            radius=r,
            depth=d.length + r,
            location=(a + b) / 2,
            rotation=d.to_track_quat("Z", "Y").to_euler(),
        )
        finish(bpy.context.object, mat(color, rough=0.4), 0)


def lamp_light(x, y, z, power, color=(1, 0.72, 0.4), r=0.18):
    bpy.ops.object.light_add(type="POINT", location=(x, y, z))
    bpy.context.object.data.energy, bpy.context.object.data.color = power, color
    bpy.context.object.data.shadow_soft_size = r


# ---------- Bausteine, im Haus und in den Kapitelbildern benutzt ----------
def pendant(x, y, z_ceiling, drop=0.55, s=1.0, color=MUSTARD, glow=2.5):
    cyl(x, y, z_ceiling - drop, 0.015 * s, drop, DARK, bevel=0)
    cyl(x, y, z_ceiling - drop - 0.26 * s, 0.3 * s, 0.28 * s, color, r2=0.07 * s)
    ball(x, y, z_ceiling - drop - 0.27 * s, 0.12 * s, "#ffe2a8", glow=glow)


def tank(x, y, z, s=1.0):
    cyl(x, y, z, 0.42 * s, 1.45 * s, BRICK, bevel=0.12 * s, rough=0.45)
    cyl(x, y - 0.40 * s, z + 0.95 * s, 0.11 * s, 0.06 * s, "#ffffff", rot=(math.pi / 2, 0, 0))
    box(x, y - 0.43 * s, z + 0.25 * s, 0.3 * s, 0.06 * s, 0.22 * s, DARK)


def rack(x, y, z, s=1.0, glow=3):
    box(x, y, z, 0.8 * s, 0.6 * s, 1.5 * s, DARK, bevel=0.04 * s)
    for i in range(4):
        zz = z + (0.16 + i * 0.33) * s
        box(x, y - 0.31 * s, zz, 0.66 * s, 0.04 * s, 0.24 * s, "#5d6b78")
        for j in range(3):
            ball(
                x + (-0.22 + j * 0.1) * s,
                y - 0.34 * s,
                zz + 0.12 * s,
                0.025 * s,
                "#58e0a0" if (i + j) % 3 else "#ffc857",
                glow=glow,
                sub=2,
            )


def tv(x, y, z, s=1.0, glow=0.8):
    box(x, y, z, 1.7 * s, 0.42 * s, 0.3 * s, WOOD)
    box(x, y + 0.05 * s, z + 0.4 * s, 1.35 * s, 0.06 * s, 0.78 * s, DARK)
    box(x, y + 0.01 * s, z + 0.45 * s, 1.25 * s, 0.02 * s, 0.68 * s, PLUM, glow=glow)
    ball(x + 0.28 * s, y, z + 0.86 * s, 0.1 * s, "#f3c6ff", glow=glow, scale=(1, 0.1, 1))
    mesh(
        [
            (x - 0.6 * s, y - 0.004, z + 0.47 * s),
            (x + 0.1 * s, y - 0.004, z + 0.47 * s),
            (x - 0.25 * s, y - 0.004, z + 0.85 * s),
        ],
        [(0, 1, 2)],
        "#b887d4",
        glow=glow,
    )


def speaker(x, y, z, s=1.0, glow=3):
    cyl(x, y, z, 0.16 * s, 0.3 * s, "#3b6d78", bevel=0.05 * s)
    torus(x, y, z + 0.3 * s, 0.12 * s, 0.018 * s, "#28c3cf", glow=glow)


def window(x, y, z, w, h, blind=0.55, s=1.0, glass="#bfe0ee", glow=0.25):
    """Fenster an einer Rückwand, Blick von vorn, mit Lamellen."""
    box(x, y, z, w, 0.1 * s, h, "#ffffff")
    box(
        x,
        y - 0.04 * s,
        z + 0.07 * s,
        w - 0.14 * s,
        0.06 * s,
        h - 0.14 * s,
        glass,
        glow=glow,
        rough=0.2,
    )
    box(x, y - 0.1 * s, z + h - 0.02 * s, w + 0.1 * s, 0.14 * s, 0.12 * s, "#6c8ea3")
    n = max(2, int(h * blind / (0.11 * s)))
    for i in range(n):
        box(
            x,
            y - 0.1 * s,
            z + h - (0.12 + i * 0.11) * s,
            w - 0.04 * s,
            0.12 * s,
            0.022 * s,
            "#7fa0b4",
            rot=(math.radians(28), 0, 0),
            bevel=0.005,
        )


def battery(x, y, z, s=1.0, glow=2):
    box(x, y, z, 0.62 * s, 0.34 * s, 1.0 * s, "#f3f6f4", bevel=0.07 * s)
    for i in range(4):
        box(
            x,
            y - 0.175 * s,
            z + (0.2 + i * 0.15) * s,
            0.3 * s,
            0.02 * s,
            0.09 * s,
            "#38b272" if i < 3 else "#c9d6ce",
            glow=glow if i < 3 else 0,
        )


def tree(x, y, z, s=1.0):
    cyl(x, y, z, 0.11 * s, 0.9 * s, WOOD, r2=0.07 * s)
    for dx, dy, dz, r in (
        (0, 0, 1.5, 0.68),
        (-0.42, -0.1, 1.2, 0.45),
        (0.42, 0.05, 1.25, 0.48),
        (0.1, -0.25, 1.95, 0.42),
    ):
        ball(x + dx * s, y + dy * s, z + dz * s, r * s, LEAF if r > 0.46 else "#69a55a", sub=2)


def panel_tilted(cx, cy, cz, w, h, tilt, cols, rows):
    """Solarmodul: Mitte, Breite, Länge entlang der Schräge."""
    r = (tilt, 0, 0)
    box(cx, cy, cz - 0.03, w, h, 0.06, FRAME, rot=r, bevel=0.01)
    n = Vector((0, -math.sin(tilt), math.cos(tilt)))
    u = Vector((0, math.cos(tilt), math.sin(tilt)))
    for i in range(cols):
        for j in range(rows):
            p = Vector((cx, cy, cz)) + n * 0.035 + u * ((j + 0.5) / rows - 0.5) * (h - 0.06)
            p.x += ((i + 0.5) / cols - 0.5) * (w - 0.06)
            box(
                p.x,
                p.y,
                p.z - 0.01,
                (w - 0.06) / cols - 0.03,
                (h - 0.06) / rows - 0.03,
                0.02,
                PV,
                rot=r,
                bevel=0,
                rough=0.22,
            )


def camera_dome(x, y, z, s=1.0, side=False):
    d = (0, math.pi / 2, 0) if side else (math.pi / 2, 0, 0)
    ox, oy = (0.12 * s, 0) if side else (0, -0.12 * s)
    cyl(x, y, z - 0.06 * s, 0.1 * s, 0.12 * s, "#ffffff", rot=d)
    ball(x + ox, y + oy, z, 0.11 * s, "#ffffff")
    ball(x + ox * 1.75, y + oy * 1.75, z - 0.01, 0.06 * s, DARK, rough=0.15)


# ---------- Haus ----------
SPOTS = {}


def house(night):
    F, B, L, R = -1.7, 1.7, -4.0, 4.0  # vorn, hinten, links, rechts
    g = 1 if night else 0
    # Gelände im Schnitt
    for x0, x1 in ((-7.6, L), (R, 7.4)):
        box((x0 + x1) / 2, 0.35, -2.75, x1 - x0, 4.1, 2.6, SOIL, bevel=0.05)
        box((x0 + x1) / 2, 0.35, -0.16, x1 - x0, 4.1, 0.16, GRASS, bevel=0.05)
    box(0, 2.06, -2.75, 8, 0.7, 2.6, SOIL)
    box(0, 2.06, -0.16, 8, 0.7, 0.16, GRASS)
    box(0, 0, -2.75, 8, 3.4, 0.3, CONC, bevel=0.02)
    for sx, sy, sz, r in (
        (-6.6, -1.68, -1.2, 0.16),
        (-5.3, -1.68, -1.9, 0.22),
        (5.2, -1.68, -0.9, 0.15),
        (6.6, -1.68, -1.8, 0.2),
    ):
        ball(sx, sy, sz, r, "#a48c79", sub=2, scale=(1.3, 0.3, 0.8))
    # Wände und Decken je Geschoss
    t = 0.16
    for z, h, inner in ((-2.45, 2.3, "#c6ced1"), (0.0, 2.4, WALL), (2.55, 2.3, WALL)):
        box(0, B - t / 2, z, 8 - 2 * t, t, h, inner, bevel=0)
        box(L + t / 2, 0, z, t, 3.4, h, inner if z < 0 else OUTER, bevel=0)
        box(R - t / 2, 0, z, t, 3.4, h, OUTER if z >= 0 else inner, bevel=0)
    box(0.35, 0.1, -2.45, 0.12, 3.2, 2.3, "#b7c1c5", bevel=0)
    box(0.35, 0.35, 0, 0.12, 2.7, 2.4, WALL2, bevel=0)
    box(-0.35, 0.35, 2.55, 0.12, 2.7, 2.3, WALL2, bevel=0)
    for z in (-0.15, 2.4, 4.8):
        box(0, 0, z, 8.06, 3.46, 0.16, SLAB, bevel=0.01)
    for z in (0.01, 2.56):
        box(0, -0.02, z, 7.66, 3.3, 0.02, FLOOR, bevel=0)
    # Dach, vorn mit Solarfeld
    ridge, eave, over = 6.75, 4.92, 0.14
    tilt = math.atan2(ridge - eave, 1.7)
    ln = math.hypot(1.7 + over, (1.7 + over) * math.tan(tilt))
    for s in (-1, 1):
        cy = s * (1.7 + over) / 2
        cz = ridge - abs(cy) * math.tan(tilt)
        box(0, cy, cz, 8.5, ln, 0.14, ROOF, rot=(-s * tilt, 0, 0), bevel=0.02)
    for x in (L + 0.08, R - 0.08):
        mesh(
            [
                (x - 0.08, F, eave),
                (x - 0.08, B, eave),
                (x - 0.08, 0, ridge),
                (x + 0.08, F, eave),
                (x + 0.08, B, eave),
                (x + 0.08, 0, ridge),
            ],
            [(0, 2, 1), (3, 4, 5), (0, 1, 4, 3), (1, 2, 5, 4), (2, 0, 3, 5)],
            OUTER,
        )
    cy = -(1.7 + over) / 2
    for i in range(5):
        panel_tilted(
            -2.6 + i * 1.3,
            cy - 0.12,
            ridge - abs(cy) * math.tan(tilt) + 0.22,
            1.22,
            1.95,
            tilt,
            3,
            5,
        )
    SPOTS["energy"] = (0.0, cy - 0.1, 5.95)
    box(2.9, 0.75, 5.6, 0.5, 0.5, 1.7, "#e6e2da")
    box(2.9, 0.75, 7.28, 0.6, 0.6, 0.1, ROOF)
    # Keller: Heizung links, Technik rechts
    tank(-2.9, 0.3, -2.45, 1.12)
    tank(-1.8, 0.45, -2.45, 0.85)
    pipe(
        [(-2.9, 0.3, -0.9), (-2.9, 0.3, -0.55), (-0.9, 0.3, -0.55), (-0.9, 0.3, -1.3)], 0.045, BRICK
    )
    pipe(
        [(-1.8, 0.45, -1.25), (-1.8, 0.45, -0.75), (-0.6, 0.45, -0.75), (-0.6, 0.45, -1.3)],
        0.045,
        "#4d86b8",
    )
    box(-0.75, 0.5, -1.75, 0.7, 0.3, 0.5, "#f3f6f4")
    SPOTS["heating"] = (-2.9, -0.2, -1.6)
    rack(1.25, 0.4, -2.45, 1.1, 3 + 3 * g)
    SPOTS["system"] = (1.25, 0, -1.6)
    battery(2.35, 0.8, -2.35, 1.0)
    for i, (dx, c) in enumerate(((0, "#b98c5e"), (0.02, "#c89d6f"))):
        box(3.0 + dx, -0.75, -2.45 + i * 0.47, 0.62 - i * 0.1, 0.6 - i * 0.1, 0.46, c)
    SPOTS["other"] = (3.0, -1.0, -1.75)
    # Erdgeschoss: Wohnen links, Küche rechts
    box(-2.1, -0.35, 0.02, 2.9, 1.7, 0.03, "#a9c7c9", bevel=0.01)
    tv(-1.55, 1.25, 0.02, 1.05, 0.8 + 0.6 * g)
    SPOTS["media"] = (-1.55, 1.2, 0.95)
    for dx, dy, dz, sx, sy, sz in (
        (0, 0, 0, 1.0, 1.9, 0.42),
        (-0.4, 0, 0.3, 0.3, 1.9, 0.55),
        (0, 0.9, 0.2, 1, 0.22, 0.42),
        (0, -0.9, 0.2, 1, 0.22, 0.42),
    ):
        box(-3.15 + dx, -0.3 + dy, 0.04 + dz, sx, sy, sz, PETROL, bevel=0.09)
    box(-2.95, 0.2, 0.46, 0.42, 0.16, 0.36, MUSTARD, bevel=0.07, rot=(0.2, 0, 0.3))
    cyl(-1.75, -0.55, 0.03, 0.42, 0.3, WOOD)
    pendant(-1.9, -0.5, 2.4, 0.5, 1.25, glow=3 + 9 * g)
    SPOTS["light"] = (-1.9, -0.5, 1.6)
    box(2.1, 1.28, 0.02, 2.7, 0.55, 0.85, "#dfe7e6")
    box(2.1, 1.26, 0.87, 2.76, 0.62, 0.06, WOOD)
    box(1.7, 1.42, 1.5, 1.7, 0.36, 0.55, "#b9cfd0")
    cyl(1.9, -0.55, 0.66, 0.62, 0.06, WOOD)
    cyl(1.9, -0.55, 0.03, 0.07, 0.64, DARK)
    for dx, dy in ((-0.85, 0), (0.85, 0.1), (0, 0.8)):
        cyl(1.9 + dx, -0.55 + dy, 0.03, 0.19, 0.42, MUSTARD if dy < 0.5 else PETROL)
    speaker(1.9, -0.55, 0.72, 1.3, 2 + 1 * g)
    SPOTS["voice"] = (1.9, -0.6, 1.0)
    pendant(1.9, -0.2, 2.4, 0.42, 0.9, color="#e9edeb", glow=3 + 9 * g)
    # Obergeschoss: Schlafen links, Arbeiten rechts
    window(-2.6, 1.6, 3.0, 1.5, 1.35, 0.6, 1.25, glass="#bfe0ee" if not night else "#27406b")
    box(-2.6, 0.1, 2.58, 1.7, 2.1, 0.32, WOOD)
    box(-2.6, 0.05, 2.86, 1.6, 2.0, 0.24, "#ffffff", bevel=0.09)
    box(-2.6, -0.3, 2.95, 1.66, 1.35, 0.22, "#7c9fb6", bevel=0.09)
    for dx in (-0.4, 0.4):
        box(-2.6 + dx, 0.78, 3.05, 0.62, 0.36, 0.2, "#f7f3ea", bevel=0.08)
    window(1.7, 1.6, 3.15, 1.5, 1.15, 0.3, 1.25, glass="#bfe0ee" if not night else "#27406b")
    box(1.7, 0.9, 3.25, 1.9, 0.7, 0.07, WOOD)
    for dx in (-0.85, 0.85):
        box(1.7 + dx, 0.9, 2.58, 0.07, 0.6, 0.68, DARK)
    box(1.7, 1.0, 3.38, 0.75, 0.05, 0.45, DARK)
    box(1.7, 0.97, 3.41, 0.68, 0.02, 0.39, "#8fc7dd", glow=0.7)
    cyl(1.75, 0.05, 2.95, 0.27, 0.1, BRICK)
    cyl(1.75, 0.05, 2.58, 0.05, 0.4, DARK)
    box(0.35, 0.9, 2.58, 0.8, 0.4, 1.5, "#dcd2c3")
    for i, c in enumerate((PETROL, BRICK, MUSTARD, NAVY, LEAF, PLUM)):
        box(0.07 + i * 0.11, 0.67, 3.3, 0.09, 0.1, 0.3 + 0.04 * (i % 3), c, bevel=0.01)
        box(
            0.07 + i * 0.11,
            0.67,
            2.75,
            0.09,
            0.1,
            0.34 - 0.03 * (i % 3),
            (NAVY, MUSTARD, PETROL)[i % 3],
            bevel=0.01,
        )
    # Rechte Hauswand: Tür, Kamera, Wärmepumpe
    box(4.03, -0.35, 0.0, 0.1, 0.95, 1.95, "#ffffff")
    box(4.07, -0.35, 0.02, 0.08, 0.8, 1.85, NAVY)
    box(4.12, -0.35, 1.25, 0.02, 0.42, 0.35, "#ffe2a8" if night else "#bfe0ee", glow=2 * g + 0.1)
    ball(4.16, -0.05, 0.95, 0.05, MUSTARD)
    box(4.45, -0.35, 2.12, 0.9, 1.4, 0.07, ROOF)
    box(4.5, -0.35, -0.0, 0.8, 1.2, 0.07, PATH)
    box(6.0, -0.35, -0.0, 2.4, 1.0, 0.03, PATH, bevel=0.01)
    camera_dome(4.08, 0.95, 1.95, 1.7, side=True)
    SPOTS["security"] = (4.2, -0.2, 1.4)
    box(4.03, 0.0, 3.1, 0.08, 1.7, 1.35, "#ffffff")
    box(
        4.07,
        0.0,
        3.17,
        0.04,
        1.56,
        1.21,
        "#ffd890" if night else "#bfe0ee",
        glow=2.2 * g + 0.2,
        rough=0.2,
    )
    box(4.13, 0.0, 4.4, 0.2, 1.84, 0.16, "#6c8ea3")
    for i in range(7):
        box(
            4.15,
            0.0,
            4.3 - i * 0.115,
            0.13,
            1.7,
            0.025,
            "#7fa0b4",
            rot=(0, math.radians(28), 0),
            bevel=0.005,
        )
    SPOTS["shade"] = (4.2, 0.0, 3.9)
    box(5.35, 1.35, 0.05, 1.35, 0.6, 1.05, "#f0f3f3", bevel=0.06)
    cyl(5.2, 1.04, 0.57 - 0.02, 0.4, 0.04, "#5d6b78", rot=(math.pi / 2, 0, 0))
    torus(5.2, 1.0, 0.57, 0.4, 0.03, "#ffffff", rot=(math.pi / 2, 0, 0))
    for a in range(4):
        box(
            5.2,
            1.0,
            0.57 - 0.035,
            0.68,
            0.02,
            0.07,
            "#b8c4ca",
            rot=(0, a * math.pi / 4, 0),
            bevel=0,
        )
    # Garten links
    tree(-6.4, 0.9, 0, 1.25)
    SPOTS["garden"] = (-6.1, 0.3, 1.5)
    for x, y, r in ((-4.6, 1.5, 0.42), (-5.1, 1.75, 0.35), (6.7, 1.9, 0.45), (7.0, 1.5, 0.3)):
        ball(x, y, r * 0.6, r, "#69a55a", sub=2)
    box(-5.35, -0.6, 0.0, 1.5, 0.5, 0.3, WOOD)
    for i, c in enumerate((BRICK, MUSTARD, PLUM, BRICK, MUSTARD)):
        ball(-5.9 + i * 0.28, -0.6, 0.5, 0.1, c, sub=2)
        cyl(-5.9 + i * 0.28, -0.6, 0.28, 0.015, 0.2, LEAF, bevel=0)
    box(-6.7, -0.85, 0.06, 0.62, 0.46, 0.2, DARK, bevel=0.09)
    box(-6.7, -0.85, 0.24, 0.4, 0.3, 0.06, MUSTARD, bevel=0.03)
    if night:
        for x, y, z, p in (
            (-1.9, -0.5, 1.35, 55),
            (1.9, -0.2, 1.5, 45),
            (-2.6, -0.4, 4.5, 26),
            (1.7, 0.1, 4.5, 34),
            (-2.4, -0.8, -0.5, 26),
            (2.3, -0.8, -0.5, 26),
            (4.7, -0.35, 2.0, 14),
            (-5.3, -1.0, 1.3, 8),
        ):
            lamp_light(x, y, z, p)
    else:
        for x, y, z, p in (
            (-1.9, -0.5, 1.35, 16),
            (1.9, -0.2, 1.5, 14),
            (-2.6, -0.4, 4.5, 8),
            (1.7, 0.1, 4.5, 8),
            (-2.4, -0.8, -0.5, 26),
            (2.3, -0.8, -0.5, 26),
        ):
            lamp_light(x, y, z, p, (1, 0.88, 0.72))


# ---------- Kapitelbilder: ein Gegenstand auf einer runden Scheibe ----------
def plinth(color):
    cyl(0, 0, -0.16, 1.35, 0.16, color, bevel=0.06)


def v_heating():
    plinth("#e9c4b8")
    tank(-0.3, 0.15, 0, 1.25)
    pipe(
        [(-0.3, 0.15, 1.8), (-0.3, 0.15, 2.05), (0.55, 0.15, 2.05), (0.55, 0.15, 1.1)], 0.06, BRICK
    )
    for i in range(4):
        box(0.4 + i * 0.2, 0.1, 0.3, 0.15, 0.22, 0.95, "#ffffff", bevel=0.06)


def v_light():
    plinth("#f1dca6")
    cyl(0.1, 0.1, 0, 0.45, 0.08, DARK)
    cyl(0.1, 0.1, 0.08, 0.045, 1.5, DARK, bevel=0)
    cyl(0.1, 0.1, 1.45, 0.72, 0.68, MUSTARD, r2=0.34, rough=0.5)
    ball(0.1, 0.1, 1.47, 0.24, "#ffe2a8", glow=5)
    lamp_light(0.1, 0.1, 1.2, 30)


def v_security():
    plinth("#c6cbe2")
    box(-0.1, 0.3, 0, 1.25, 0.16, 2.05, "#ffffff")
    box(-0.1, 0.22, 0.04, 1.05, 0.12, 1.92, NAVY)
    box(-0.1, 0.15, 1.25, 0.5, 0.03, 0.42, "#bfe0ee")
    ball(0.27, 0.1, 0.95, 0.07, MUSTARD)
    camera_dome(0.85, 0.3, 1.75, 1.9)
    box(-0.1, -0.35, 0, 1.0, 0.55, 0.05, "#8f97bd")


def v_energy():
    plinth("#bfe0cc")
    panel_tilted(-0.25, 0.1, 0.95, 1.5, 1.35, math.radians(42), 4, 4)
    cyl(-0.25, 0.3, 0, 0.06, 0.9, DARK)
    battery(0.8, -0.3, 0, 0.95)


def v_shade():
    plinth("#c3d7e2")
    window(0, 0.2, 0.12, 1.6, 1.85, 0.62, 1.5)
    box(0, 0.1, 0, 1.8, 0.4, 0.12, "#ffffff")


def v_media():
    plinth("#dcc9e6")
    tv(0, 0.2, 0, 1.2, 1.0)
    for dx in (-1.0, 1.0):
        box(dx, -0.05, 0, 0.28, 0.3, 0.95, DARK, bevel=0.05)
        cyl(dx, -0.21, 0.62, 0.09, 0.03, "#cbb3da", rot=(math.pi / 2, 0, 0))
        cyl(dx, -0.21, 0.32, 0.1, 0.03, "#cbb3da", rot=(math.pi / 2, 0, 0))


def v_garden():
    plinth("#a9c988")
    tree(-0.3, 0.3, 0, 1.05)
    cyl(0.65, -0.4, 0, 0.27, 0.42, "#4c94a8", r2=0.22)
    pipe([(0.85, -0.4, 0.12), (1.15, -0.4, 0.5)], 0.04, "#4c94a8")
    torus(0.5, -0.4, 0.42, 0.2, 0.03, "#3d7d8f", rot=(math.pi / 2, 0, 0))


def v_voice():
    plinth("#b3dfe2")
    cyl(0, 0.1, 0, 0.55, 1.05, "#f3f6f6", bevel=0.16)
    torus(0, 0.1, 1.05, 0.4, 0.05, "#28c3cf", glow=4)
    for r in (0.62, 0.86):
        torus(0, 0.1, 1.25 + (r - 0.6), r * 0.55, 0.028, PETROL)


def v_system():
    plinth("#ccd3da")
    rack(0, 0.15, 0, 1.35, 4)


def v_other():
    plinth("#ddd0bf")
    box(-0.25, 0.2, 0, 1.05, 0.95, 0.8, "#c89d6f")
    box(-0.25, 0.2, 0.8, 0.2, 0.96, 0.012, "#e6d2b8", bevel=0)
    box(0.6, -0.45, 0, 0.6, 0.55, 0.48, PETROL)
    box(-0.2, 0.2, 0.82, 0.62, 0.55, 0.45, MUSTARD)


# Weitere Motive je Art, damit gleichfarbige Themen nicht alle gleich aussehen
def fan(x, y, z, s=1.0):
    box(x, y + 0.3 * s, z, 1.6 * s, 0.6 * s, 1.25 * s, "#f0f3f3", bevel=0.07 * s)
    cyl(
        x - 0.18 * s, y - 0.02 * s, z + 0.62 * s, 0.47 * s, 0.04, "#5d6b78", rot=(math.pi / 2, 0, 0)
    )
    torus(
        x - 0.18 * s,
        y - 0.05 * s,
        z + 0.64 * s,
        0.47 * s,
        0.035 * s,
        "#ffffff",
        rot=(math.pi / 2, 0, 0),
    )
    for a in range(4):
        box(
            x - 0.18 * s,
            y - 0.05 * s,
            z + 0.6 * s,
            0.8 * s,
            0.03,
            0.08 * s,
            "#b8c4ca",
            rot=(0, a * math.pi / 4, 0),
            bevel=0,
        )


def v_heating2():
    plinth("#e9c4b8")
    fan(0, 0, 0, 1.12)


def v_heating3():
    plinth("#e9c4b8")
    for i in range(6):
        box(-0.7 + i * 0.25, 0.2, 0.25, 0.2, 0.26, 1.15, "#ffffff", bevel=0.08)
    for z in (0.45, 1.15):
        box(-0.08, 0.3, z, 1.4, 0.08, 0.1, "#dfe5e7")
    cyl(0.8, 0.2, 0.4, 0.12, 0.42, BRICK, rot=(0, math.pi / 2, 0), bevel=0.03)


def v_light2():
    plinth("#f1dca6")
    ball(0, 0, 1.25, 0.58, "#ffd98a", glow=1.6, sub=4)
    cyl(0, 0, 0.55, 0.28, 0.3, "#ffd98a", r2=0.42, glow=1.2, bevel=0)
    for z in (0.2, 0.32, 0.44):
        torus(0, 0, z, 0.25, 0.05, "#7a8791")
    cyl(0, 0, 0.0, 0.25, 0.5, "#9aa6ae")
    lamp_light(0, -0.9, 0.8, 14)


def v_light3():
    plinth("#f1dca6")
    cyl(-0.75, 0.3, 0, 0.05, 2.0, DARK, bevel=0)
    cyl(-0.75, 0.3, 0, 0.3, 0.07, DARK)
    pipe([(-0.75, 0.3, 1.98), (0.35, 0.1, 1.98)], 0.05, DARK)
    pendant(0.35, 0.1, 1.98, 0.3, 1.7, glow=5)
    lamp_light(0.35, 0.1, 0.9, 22)
    box(0.35, 0, 0, 0.8, 0.7, 0.4, WOOD)


def v_security2():
    plinth("#c6cbe2")
    cyl(0.3, 0.4, 0, 0.07, 1.7, "#8b95a3", bevel=0)
    cyl(0.3, 0.4, 0, 0.3, 0.08, "#8b95a3")
    box(
        0.05,
        0.0,
        1.3,
        0.52,
        1.15,
        0.5,
        "#ffffff",
        bevel=0.12,
        rot=(math.radians(10), 0, math.radians(-14)),
    )
    cyl(-0.09, -0.6, 1.2, 0.2, 0.16, DARK, rot=(math.radians(100), 0, math.radians(-14)))
    ball(-0.11, -0.68, 1.27, 0.11, "#4a6fd0", rough=0.1, scale=(1, 0.5, 1), glow=0.5)


def v_security3():
    plinth("#c6cbe2")
    box(0, 0, 0, 1.25, 0.5, 1.05, MUSTARD, bevel=0.12)
    pipe([(-0.38, 0, 1.0), (-0.38, 0, 1.4)], 0.1, "#8b95a3")
    pipe([(0.38, 0, 1.0), (0.38, 0, 1.4)], 0.1, "#8b95a3")
    torus(0, 0, 1.4, 0.38, 0.1, "#8b95a3", rot=(math.pi / 2, 0, 0))
    cyl(0, -0.26, 0.48, 0.13, 0.05, NAVY, rot=(math.pi / 2, 0, 0))
    box(0, -0.26, 0.22, 0.1, 0.05, 0.3, NAVY, bevel=0.01)


def v_energy2():
    plinth("#bfe0cc")
    box(0, 0.1, 0, 1.0, 0.55, 1.65, "#f3f6f4", bevel=0.12)
    box(0, 0.1, 1.65, 0.4, 0.3, 0.12, "#8b95a3")
    mesh(
        [
            (x, -0.2, z)
            for x, z in (
                (0.12, 1.4),
                (-0.3, 0.72),
                (-0.03, 0.72),
                (-0.12, 0.25),
                (0.3, 0.93),
                (0.03, 0.93),
            )
        ],
        [(0, 1, 2, 5), (2, 3, 4, 5)],
        "#1f9a5c",
        glow=0.6,
    )


def v_shade2():
    plinth("#c3d7e2")
    cyl(-0.1, 0.2, 0, 0.05, 1.9, "#ffffff", bevel=0)
    cyl(-0.1, 0.2, 1.35, 1.12, 0.55, "#6c9bb8", r2=0.05, bevel=0)
    ball(-0.1, 0.2, 1.95, 0.07, "#ffffff")
    box(0.35, -0.45, 0.18, 0.5, 1.0, 0.1, WOOD, rot=(0, 0, 0.3))
    box(0.45, -0.15, 0.22, 0.5, 0.4, 0.1, "#6c9bb8", rot=(0.7, 0, 0.3))


def v_shade3():
    plinth("#c3d7e2")
    ball(0.45, 0.55, 1.5, 0.42, "#ffc857", glow=1.2, sub=4)
    for dx in (-0.95, 0.5):
        box(dx, -0.1, 0, 0.09, 0.14, 1.55, "#ffffff")
    for i in range(7):
        box(
            -0.22,
            -0.1,
            0.18 + i * 0.2,
            1.4,
            0.24,
            0.035,
            "#6c8ea3",
            rot=(math.radians(32), 0, 0),
            bevel=0.01,
        )


def v_media2():
    plinth("#dcc9e6")
    for dx, h in ((-0.42, 1.75), (0.5, 1.25)):
        box(dx, 0.1, 0, 0.75, 0.65, h, DARK if dx < 0 else PLUM, bevel=0.07)
        for z, r in ((h * 0.3, 0.25), (h * 0.72, 0.16)):
            cyl(dx, -0.24, z - 0.02, r, 0.05, "#cbb3da", rot=(math.pi / 2, 0, 0))
            cyl(dx, -0.28, z - 0.02, r * 0.4, 0.05, "#f3ecf7", rot=(math.pi / 2, 0, 0))


def v_garden2():
    plinth("#a9c988")
    box(0, 0.15, 0, 1.7, 0.75, 0.42, WOOD)
    box(0, 0.15, 0.38, 1.55, 0.6, 0.08, "#6d5442")
    for i, (c, h) in enumerate(((BRICK, 0.75), (MUSTARD, 1.05), (PLUM, 0.8), (BRICK, 1.0))):
        x = -0.57 + i * 0.38
        cyl(x, 0.15, 0.45, 0.03, h, LEAF, bevel=0)
        ball(x, 0.15, 0.45 + h, 0.19, c)
        ball(x, 0.0, 0.45 + h, 0.08, "#ffe2a8")
        ball(x + 0.1, 0.12, 0.45 + h * 0.45, 0.1, "#69a55a", scale=(1.3, 0.5, 0.6))


def v_voice2():
    plinth("#b3dfe2")
    cyl(0, 0, 0, 0.5, 0.1, DARK)
    cyl(0, 0, 0.1, 0.05, 0.55, DARK, bevel=0)
    cyl(0, 0, 0.62, 0.34, 0.35, PETROL, bevel=0.08)
    cyl(0, 0, 0.95, 0.34, 0.55, "#dfe7ea", bevel=0.02)
    ball(0, 0, 1.5, 0.34, "#dfe7ea", sub=4)
    for z in (1.05, 1.22, 1.4):
        torus(0, 0, z, 0.345, 0.02, "#8b95a3")


def v_system2():
    plinth("#ccd3da")
    box(0, 0.05, 0.1, 1.7, 0.9, 0.35, "#f0f3f3", bevel=0.1)
    for x in (-0.65, 0.0, 0.65):
        cyl(x, 0.42, 0.35, 0.05, 1.2, DARK, bevel=0.02)
    for i in range(5):
        ball(
            -0.5 + i * 0.2, -0.41, 0.28, 0.045, "#2fbf84" if i != 3 else "#ffc857", glow=2.5, sub=2
        )


def v_other2():
    plinth("#ddd0bf")
    cyl(0, 0.15, 0.78, 0.85, 0.2, "#ffffff", rot=(math.pi / 2, 0, 0))
    torus(0, 0.1, 0.88, 0.83, 0.08, PETROL, rot=(math.pi / 2, 0, 0))
    pipe([(0, -0.0, 0.88), (0, -0.0, 1.38)], 0.04, DARK)
    pipe([(0, -0.0, 0.88), (0.32, -0.0, 1.05)], 0.05, BRICK)
    for a in range(12):
        ball(
            math.sin(a * math.pi / 6) * 0.66,
            0.04,
            0.88 + math.cos(a * math.pi / 6) * 0.66,
            0.035,
            DARK,
            sub=2,
        )


def v_other3():
    plinth("#ddd0bf")
    box(0, 0.1, 0, 1.45, 0.2, 1.4, "#ffffff", bevel=0.05)
    box(0, 0.09, 1.15, 1.5, 0.24, 0.36, BRICK, bevel=0.05)
    for i in range(12):
        box(
            -0.5 + (i % 4) * 0.333,
            -0.01,
            0.8 - (i // 4) * 0.3,
            0.2,
            0.03,
            0.18,
            MUSTARD if i == 6 else "#cdd6da",
            bevel=0.01,
        )
    for x in (-0.4, 0.4):
        torus(x, 0.08, 1.52, 0.1, 0.03, DARK, rot=(0, math.pi / 2, 0))


# ---------- Symbol der Integration: ein Haus, dessen Dach ein aufgeschlagenes Buch ist ----------
def symbol():
    box(0, 0, 0, 2.5, 1.7, 1.9, MUSTARD, bevel=0.1)
    mesh(
        [
            (-1.24, -0.84, 1.85),
            (1.24, -0.84, 1.85),
            (0, -0.84, 2.95),
            (-1.24, 0.84, 1.85),
            (1.24, 0.84, 1.85),
            (0, 0.84, 2.95),
        ],
        [(0, 1, 2), (3, 5, 4), (0, 2, 5, 3), (1, 4, 5, 2), (0, 3, 4, 1)],
        MUSTARD,
    )
    box(0, -0.86, 0, 0.72, 0.12, 1.25, "#ffffff", bevel=0.05)
    ball(0.2, -0.95, 0.6, 0.07, NAVY)
    tilt = math.radians(41)
    layers = [(0.07 * i, 0.07, "#ffffff" if i % 2 else "#c3ced3", 2.0, 1.98) for i in range(5)] + [
        (0.38, 0.15, PETROL, 2.3, 2.3)
    ]
    for side in (-1, 1):
        for off, thick, color, length, depth in layers:
            apex = 2.95 + off / math.cos(tilt)
            box(
                side * length / 2 * math.cos(tilt),
                0,
                apex - length / 2 * math.sin(tilt) - thick / 2,
                length,
                depth,
                thick,
                color,
                bevel=0.04 if color == PETROL else 0.005,
                rot=(0, side * tilt, 0),
            )
    cyl(0, 0, 3.37 - 1.17, 0.17, 2.34, PETROL, rot=(math.pi / 2, 0, 0), bevel=0.03)
    box(0, -1.17, 2.2, 0.24, 0.05, 1.1, BRICK, bevel=0.01)


# ---------- Bild ----------
def reset(night=False):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    MATS.clear()
    s = bpy.context.scene
    w = bpy.data.worlds.new("w")
    s.world = w
    w.use_nodes = True
    bg = w.node_tree.nodes["Background"]
    bg.inputs[0].default_value = (0.12, 0.2, 0.45, 1) if night else (0.82, 0.9, 1, 1)
    bg.inputs[1].default_value = 0.45 if night else 0.75
    for loc, energy, col, size in (
        ((7, -9, 13), 2.6, (1, 0.95, 0.87), 7),
        ((-9, -7, 6), 0.8, (0.8, 0.9, 1), 9),
    ):
        bpy.ops.object.light_add(type="SUN", location=loc)
        o = bpy.context.object
        o.rotation_euler = (-Vector(loc)).to_track_quat("-Z", "Y").to_euler()
        o.data.energy = energy * (0.16 if night else 1)
        o.data.color = (0.55, 0.7, 1) if night else col
        o.data.angle = math.radians(size)


def shoot(name, target, scale, w, h, samples, az, el, kind="webp"):
    s = bpy.context.scene
    d = Vector((math.sin(az) * math.cos(el), -math.cos(az) * math.cos(el), math.sin(el)))
    bpy.ops.object.camera_add(
        location=Vector(target) + d * 40, rotation=d.to_track_quat("Z", "Y").to_euler()
    )
    c = s.camera = bpy.context.object
    c.data.type, c.data.ortho_scale, c.data.clip_end = "ORTHO", scale, 200
    f = 0.4 if DRAFT else 1
    s.render.engine = "CYCLES"
    s.cycles.samples, s.cycles.use_denoising, s.cycles.max_bounces = (
        (24 if DRAFT else samples),
        True,
        6,
    )
    s.render.film_transparent = True
    s.render.resolution_x, s.render.resolution_y = int(w * f), int(h * f)
    s.view_settings.view_transform = "AgX"
    s.view_settings.look = "AgX - Medium High Contrast"
    s.view_settings.exposure = -0.1 if kind == "icon" else 0.35
    s.render.image_settings.file_format, s.render.image_settings.color_mode = "PNG", "RGBA"
    s.render.filepath = os.path.join(OUT, name + ".png")
    bpy.context.view_layer.update()
    spots = {k: world_to_camera_view(s, c, Vector(v)) for k, v in SPOTS.items()}
    bpy.ops.render.render(write_still=True)
    im = Image.open(s.render.filepath)
    if kind == "icon":
        im = im.crop(im.getbbox())
        side = max(im.size)
        square = Image.new("RGBA", (side, side))
        square.paste(im, ((side - im.width) // 2, (side - im.height) // 2))
        for file, size in (("icon@2x.png", 512), ("icon.png", 256)):
            square.resize((size, size), Image.LANCZOS).save(os.path.join(OUT, file), optimize=True)
    else:
        im.save(os.path.join(OUT, name + ".webp"), quality=84, alpha_quality=90, method=6)
    os.remove(s.render.filepath)
    return {k: [round(v.x * 100, 1), round((1 - v.y) * 100, 1)] for k, v in spots.items()}


os.makedirs(OUT, exist_ok=True)
AZ, EL = math.radians(27), math.radians(19)
if WHAT in ("house", "all"):
    for night in (False, True):
        reset(night)
        house(night)
        pos = shoot(
            "house-night" if night else "house-day", (0, 0, 1.75), 15.6, 1500, 1120, 160, AZ, EL
        )
    with open(os.path.join(OUT, "hotspots.json"), "w") as f:
        json.dump(pos, f)
if WHAT in ("chapters", "all"):
    SPOTS.clear()
    for n in [k[2:] for k in list(globals()) if k.startswith("v_")]:
        reset()
        globals()["v_" + n]()
        shoot("ch-" + n, (0, 0, 0.92), 3.1, 320, 320, 96, math.radians(27), math.radians(24))
if WHAT in ("icon", "all"):
    SPOTS.clear()
    reset()
    symbol()
    shoot("symbol", (0, 0, 1.6), 5, 900, 900, 160, math.radians(20), math.radians(14), "icon")
