#!/usr/bin/env python3
"""Draws the store icon: three soft blobs that press each other flat, like on the desk.

    python3 desk-vscode/art/make_icon.py      writes art/icon-store.svg and icon.png
"""
import math, os, subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
SIZE, STEPS, GAP, MARGIN, CORNER = 128, 360, 3.5, 7, 28
BACK = "#1b1d22"
# x, y, radius, two colours for a soft light-to-dark fill, wobble phase
BLOBS = [
    (46, 66, 46, ("#7fb2ff", "#3d6dff"), 0.3),
    (99, 36, 30, ("#c39bff", "#8a4dff"), 1.9),
    (99, 94, 30, ("#5fe0b4", "#14a874"), 4.1),
]


def inside(px, py):
    """Whether a point is inside the icon's rounded square, a margin in from its edge."""
    lo, hi, rad = MARGIN, SIZE - MARGIN, CORNER - MARGIN
    cx, cy = min(max(px, lo + rad), hi - rad), min(max(py, lo + rad), hi - rad)
    return math.hypot(px - cx, py - cy) <= rad


def to_wall(x, y, dx, dy):
    """How far from (x, y) in direction (dx, dy) to the edge, a margin in."""
    near, far = 0.0, SIZE * 1.5
    for _ in range(160):
        mid = (near + far) / 2
        near, far = (mid, far) if inside(x + mid * dx, y + mid * dy) else (near, mid)
    return near


def outline(i):
    x, y, r, _, phase = BLOBS[i]
    radii = []
    for k in range(STEPS):
        a = k / STEPS * math.tau
        dx, dy = math.cos(a), math.sin(a)
        reach = r + 0.9 * math.sin(2 * a + phase) + 0.4 * math.sin(3 * a - phase)
        # pressed flat against each neighbour: stop at the line between the two, weighted by size
        for j, (ox, oy, orad, _, _) in enumerate(BLOBS):
            if j == i:
                continue
            vx, vy = ox - x, oy - y
            d = math.hypot(vx, vy)
            ux, uy = vx / d, vy / d
            wall = (d * d + r * r - orad * orad) / (2 * d) - GAP / 2  # power line, so a bigger blob pushes further
            facing = dx * ux + dy * uy
            if facing > 0:
                reach = min(reach, wall / facing)
        reach = min(reach, to_wall(x, y, dx, dy))  # and pressed flat against the edge of the icon
        radii.append(reach)
    # round off the corners where a flat side meets the curve
    for _ in range(160):
        radii = [(radii[k - 1] + 2 * radii[k] + radii[(k + 1) % STEPS]) / 4 for k in range(STEPS)]
    points = [(x + rr * math.cos(k / STEPS * math.tau), y + rr * math.sin(k / STEPS * math.tau)) for k, rr in enumerate(radii)]
    return "M" + "L".join(f"{px:.2f} {py:.2f}" for px, py in points) + "Z"


def svg():
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {SIZE} {SIZE}">', "<defs>"]
    for i, (_, _, _, (light, dark), _) in enumerate(BLOBS):
        parts.append(f'<radialGradient id="b{i}" cx="0.35" cy="0.3" r="0.85"><stop offset="0" stop-color="{light}"/>'
                     f'<stop offset="1" stop-color="{dark}"/></radialGradient>')
    parts.append("</defs>")
    parts.append(f'<rect width="{SIZE}" height="{SIZE}" rx="28" fill="{BACK}"/>')
    for i in range(len(BLOBS)):
        parts.append(f'<path d="{outline(i)}" fill="url(#b{i})" stroke-linejoin="round"/>')
    parts.append("</svg>")
    return "\n".join(parts) + "\n"


if __name__ == "__main__":
    source = os.path.join(HERE, "icon-store.svg")
    with open(source, "w") as f:
        f.write(svg())
    subprocess.run(["rsvg-convert", "-w", "256", "-h", "256", source, "-o", os.path.join(HERE, "..", "icon.png")], check=True)
    print("Wrote", source, "and icon.png")
