"""Draws a violet (the flower) on a Tk canvas with plain shapes - no image files."""
import math

UPPER = "#5e35a8"    # back petals, darkest
SIDE = "#7c4fd0"
LOWER = "#8a5ee0"
OUTLINE = "#4a2a86"
VEIN = "#3a1d6b"
THROAT = "#f6f1ff"
EYE = "#f4c542"
STEM = "#5f8f4e"
LEAF = "#7aa862"
LEAF_DARK = "#557a42"


def _ellipse(cx, cy, a, b, angle_deg, offset, n=40):
    """Points of an ellipse whose near end touches (cx, cy), pointing at angle_deg."""
    ang = math.radians(angle_deg)
    ca, sa = math.cos(ang), math.sin(ang)
    ex, ey = cx + ca * offset, cy + sa * offset
    pts = []
    for i in range(n):
        t = 2 * math.pi * i / n
        x, y = a * math.cos(t), b * math.sin(t)
        pts += [ex + x * ca - y * sa, ey + x * sa + y * ca]
    return pts


def _petal(c, cx, cy, length, width, angle, fill, tag):
    c.create_polygon(_ellipse(cx, cy, length / 2, width / 2, angle, length * 0.42),
                     fill=fill, outline=OUTLINE, width=1, smooth=True, tags=tag)


def _leaf(c, x, y, length, width, angle, tag):
    c.create_polygon(_ellipse(x, y, length / 2, width / 2, angle, length * 0.45),
                     fill=LEAF, outline=LEAF_DARK, width=1, smooth=True, tags=tag)
    ang = math.radians(angle)
    c.create_line(x, y, x + math.cos(ang) * length * 0.8, y + math.sin(ang) * length * 0.8,
                  fill=LEAF_DARK, width=1, tags=tag)


def _ray(c, cx, cy, angle, r0, r1, tag):
    a = math.radians(angle)
    c.create_line(cx + math.cos(a) * r0, cy + math.sin(a) * r0,
                  cx + math.cos(a) * r1, cy + math.sin(a) * r1,
                  fill=VEIN, width=1, tags=tag)


def draw_violet(c, cx, cy, s, stem=True, tag="art"):
    """Draw one violet centred at (cx, cy); s is roughly the flower's radius in px."""
    if stem:
        c.create_line(cx, cy + s * 0.3, cx - s * 0.3, cy + s * 1.5, cx + s * 0.1, cy + s * 3.2,
                      smooth=True, width=max(2, s * 0.08), fill=STEM, capstyle="round", tags=tag)
        _leaf(c, cx - s * 0.12, cy + s * 2.0, s * 1.3, s * 0.75, -20, tag)
        _leaf(c, cx - s * 0.05, cy + s * 2.5, s * 1.2, s * 0.7, 195, tag)
    # back (upper) petals
    _petal(c, cx, cy, s * 1.2, s * 0.85, -120, UPPER, tag)
    _petal(c, cx, cy, s * 1.2, s * 0.85, -60, UPPER, tag)
    # side petals
    _petal(c, cx, cy, s * 1.05, s * 0.66, 12, SIDE, tag)
    _petal(c, cx, cy, s * 1.05, s * 0.66, 168, SIDE, tag)
    # big lower petal
    _petal(c, cx, cy, s * 1.1, s * 1.0, 90, LOWER, tag)
    # dark guide lines that real violets have
    for ang in (72, 90, 108):
        _ray(c, cx, cy, ang, s * 0.12, s * 0.55, tag)
    for ang in (8, 172):
        _ray(c, cx, cy, ang, s * 0.12, s * 0.38, tag)
    r = s * 0.17
    c.create_oval(cx - r, cy - r, cx + r, cy + r, fill=THROAT, outline="", tags=tag)
    r = s * 0.08
    c.create_oval(cx - r, cy - r, cx + r, cy + r, fill=EYE, outline="", tags=tag)
