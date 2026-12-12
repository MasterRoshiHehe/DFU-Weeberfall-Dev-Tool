# dfui.py - Daggerfall-style UI pieces made from the game's own UI textures (src/dfui/*.png):
# marble stone background, gold picture frame borders, stone and red buttons.
import random
from PIL import Image, ImageDraw

YELLOW = "#f1e52d"       # Daggerfall menu text
YELLOW_DIM = "#b7a800"
BOX = "#565657"          # the lighter panels of the Load Game screen
BOX_EDGE = "#676774"
MARBLE = "#434345"
FIELD = "#262628"        # dark inset for lists/entries
SCALE = 2                # textures are 320x200-era pixels

_src = {}


def _img(name, here):
    if name not in _src:
        _src[name] = Image.open(here / "dfui" / name).convert("RGBA")
    return _src[name]


def _seamless(patch):
    """Make a patch tile without seams: blend it with itself shifted by half, fading toward the edges."""
    import numpy as np
    a = np.asarray(patch.convert("RGBA")).astype(float); h, w = a.shape[:2]
    b = np.roll(np.roll(a, h // 2, 0), w // 2, 1)
    yy = np.minimum(np.arange(h), h - 1 - np.arange(h)) / (h / 2); xx = np.minimum(np.arange(w), w - 1 - np.arange(w)) / (w / 2)
    wgt = np.clip(np.minimum.outer(yy, xx) * 2.2, 0, 1)[..., None]
    return Image.fromarray((a * wgt + b * (1 - wgt)).astype("uint8"), "RGBA")


def _mirror_tile(patch):
    w, h = patch.size; t = Image.new("RGBA", (w * 2, h * 2))
    t.paste(patch, (0, 0)); t.paste(patch.transpose(Image.FLIP_LEFT_RIGHT), (w, 0))
    t.paste(patch.transpose(Image.FLIP_TOP_BOTTOM), (0, h)); t.paste(patch.transpose(Image.ROTATE_180), (w, h))
    return t


_tiles = {}


def marble_tile(here):
    """Seamless marble tile cut from the clean middle column of the Load Game screen."""
    if "m" not in _tiles:
        lg = _img("loadgame.png", here)
        t = _seamless(lg.crop((122, 64, 198, 120)))
        _tiles["m"] = t.resize((t.width * SCALE, t.height * SCALE), Image.NEAREST)
    return _tiles["m"]


def red_tile(here):
    """Red button face (like CANCEL / EXIT): the marble's grain recoloured to Daggerfall's button red."""
    if "r" not in _tiles:
        import numpy as np
        g = np.asarray(marble_tile(here).convert("L")).astype(float) / 255.0
        g = (g - g.min()) / max(1e-6, g.max() - g.min())
        lo, hi = np.array([70, 10, 2]), np.array([175, 40, 12])
        rgb = (lo + (hi - lo) * g[..., None]).astype("uint8")
        _tiles["r"] = Image.fromarray(rgb, "RGB").convert("RGBA")
    return _tiles["r"]


def fill(tile, w, h, seed=0):
    rnd = random.Random(seed); ox, oy = rnd.randrange(tile.width), rnd.randrange(tile.height)
    out = Image.new("RGBA", (w, h))
    for y in range(-oy, h, tile.height):
        for x in range(-ox, w, tile.width):
            out.paste(tile, (x, y))
    return out


def gold_frame(here, w, h, inner=None):
    """9-slice the gold picture frame (17 px border) to w x h; inner = image pasted in the middle."""
    f = _img("goldframe.png", here); b = 17; out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    if inner is not None: out.paste(inner, (0, 0))
    edges = {"t": f.crop((b, 0, 96 - b, b)), "b": f.crop((b, 96 - b, 96 - b, 96)),
             "l": f.crop((0, b, b, 96 - b)), "r": f.crop((96 - b, b, 96, 96 - b))}
    for x in range(b, w - b, 96 - 2 * b):
        out.alpha_composite(edges["t"].crop((0, 0, min(96 - 2 * b, w - b - x), b)), (x, 0))
        out.alpha_composite(edges["b"].crop((0, 0, min(96 - 2 * b, w - b - x), b)), (x, h - b))
    for y in range(b, h - b, 96 - 2 * b):
        out.alpha_composite(edges["l"].crop((0, 0, b, min(96 - 2 * b, h - b - y))), (0, y))
        out.alpha_composite(edges["r"].crop((0, 0, b, min(96 - 2 * b, h - b - y))), (w - b, y))
    for (sx, sy), (dx, dy) in (((0, 0), (0, 0)), ((96 - b, 0), (w - b, 0)), ((0, 96 - b), (0, h - b)), ((96 - b, 96 - b), (w - b, h - b))):
        out.alpha_composite(f.crop((sx, sy, sx + b, sy + b)), (dx, dy))
    return out


def panel(here, w, h, seed=0, frame=True):
    """Marble slab with a gold frame."""
    m = fill(marble_tile(here), w, h, seed)
    return gold_frame(here, w, h, m) if frame else m


def button(here, w, h, red=False, pressed=False, seed=0):
    """Daggerfall stone (or red) button: textured face, black outline, light/dark bevel."""
    img = fill(red_tile(here) if red else marble_tile(here), w, h, seed); d = ImageDraw.Draw(img)
    hi, lo = ((200, 90, 60, 255), (60, 10, 0, 255)) if red else ((150, 150, 160, 255), (30, 30, 32, 255))
    if pressed: hi, lo = lo, hi
    d.rectangle((0, 0, w - 1, h - 1), outline=(0, 0, 0, 255))
    d.line((1, 1, w - 2, 1), fill=hi); d.line((1, 1, 1, h - 2), fill=hi)
    d.line((1, h - 2, w - 2, h - 2), fill=lo); d.line((w - 2, 1, w - 2, h - 2), fill=lo)
    return img
