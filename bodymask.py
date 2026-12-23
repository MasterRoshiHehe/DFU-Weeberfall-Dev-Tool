"""Body masks (spec research/body-mask-spec.md, user go 2026-12-23).

A body mask belongs to an IMAGE (a portrait or sprite PNG), not to an NPCFR record: many records share one portrait.
  file    Textures/BodyMasks/BodyMask_<image file name>   e.g. BodyMask_TFAC00I0.RCI_6900201_Low-0.png, BodyMask_69036_4-0.png
  size    the image's aspect at 1/4 size (256 for 1024 art), point-sampled
  colours Breasts red (255,0,0), Butt blue (0,0,255), Crotch green (0,255,0); transparent = nothing
  frames  frame 0's mask covers every frame; BodyMask_<stem>-<n>.png of another frame wins for that frame
  moods   _Hap/_Ang use their own mask, else the base mood's;  _Cen art uses its own mask only (no fallback)
A PNG text chunk "BodyMask" says who made it: "hand" (painted in the editor; a scan never replaces it unless asked)
or "scan". The game (Conversation Mode Touch) reads the colour under the click.
"""
import re
from pathlib import Path
from PIL import Image, ImageDraw, PngImagePlugin

PREFIX = "BodyMask_"
FOLDER = ("Textures", "BodyMasks")
SCALE = 4
PARTS = (("Breasts", (255, 0, 0)), ("Butt", (0, 0, 255)), ("Crotch", (0, 255, 0)))
COLOR = dict(PARTS)
MOODS = ("_Hap", "_Ang")


def mask_dir(weeb_dir):
    return Path(weeb_dir).joinpath(*FOLDER)


def mask_name(image_stem):
    """'TFAC00I0.RCI_6900201_Low-0' (or a path / file name) -> 'BodyMask_TFAC00I0.RCI_6900201_Low-0.png'."""
    s = Path(str(image_stem)).name
    if s.lower().endswith(".png"): s = s[:-4]
    return f"{PREFIX}{s}.png"


def split_frame(stem):
    """'X_Low-3' -> ('X_Low', 3); no frame number -> (stem, None)."""
    m = re.match(r"^(.*)-(\d+)$", stem)
    return (m.group(1), int(m.group(2))) if m else (stem, None)


def base_mood(chain):
    """'TFAC00I0.RCI_69002_Low_Hap' -> 'TFAC00I0.RCI_69002_Low' (None when it is no mood variant). _Cen art never
    falls back (its own mask or none)."""
    if "_cen" in chain.lower(): return None
    for m in MOODS:
        i = chain.find(m)
        if i > 0: return chain[:i] + chain[i + len(m):]
    return None


def lookup(mdir, image_stem):
    """The mask file the game uses for this image frame (its own, else frame 0's, else the base mood's), or None."""
    mdir = Path(mdir); stem = Path(str(image_stem)).name
    if stem.lower().endswith(".png"): stem = stem[:-4]
    chain, n = split_frame(stem)
    tries = [stem] + ([f"{chain}-0"] if n not in (None, 0) else [])
    b = base_mood(chain)
    if b: tries += [f"{b}-{n}"] * (n is not None) + [f"{b}-0"]
    for t in dict.fromkeys(tries):
        p = mdir / mask_name(t)
        if p.is_file(): return p
    return None


def mask_size(img_size):
    w, h = img_size
    return max(1, round(w / SCALE)), max(1, round(h / SCALE))


def blank(img_size):
    return Image.new("RGBA", mask_size(img_size), (0, 0, 0, 0))


def load(path):
    try:
        with Image.open(path) as im:
            return im.convert("RGBA")
    except Exception:
        return None


def who(path):
    """'hand', 'scan' or None (unknown / no file)."""
    try:
        with Image.open(path) as im:
            return (im.info or {}).get("BodyMask")
    except Exception:
        return None


def clean(im):
    """Snap every pixel to a part colour or transparent (no blended edges: the game compares exact colours)."""
    im = im.convert("RGBA"); px = im.load(); w, h = im.size
    cols = [c for _, c in PARTS]
    for y in range(h):
        for x in range(w):
            r, g, b, a = px[x, y]
            if a < 128: px[x, y] = (0, 0, 0, 0); continue
            best = min(cols, key=lambda c: (c[0] - r) ** 2 + (c[1] - g) ** 2 + (c[2] - b) ** 2)
            px[x, y] = best + (255,)
    return im


def save(path, im, hand=True):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    info = PngImagePlugin.PngInfo(); info.add_text("BodyMask", "hand" if hand else "scan")
    tmp = path.with_name(path.name + ".tmp")
    im.save(tmp, "PNG", pnginfo=info)
    tmp.replace(path)


def is_empty(im):
    return im is None or im.getchannel("A").getbbox() is None


def parts_in(im):
    """Part names present in a mask."""
    if im is None: return []
    cols = {c[:3] for n, c in (im.getcolors(1 << 20) or []) if c[3] >= 128}
    return [p for p, c in PARTS if c in cols]


def brush(im, x, y, r, part):
    """Paint (part name) or erase (part None) a round dab at mask pixel (x, y), radius r (mask pixels)."""
    d = ImageDraw.Draw(im)
    col = COLOR[part] + (255,) if part else (0, 0, 0, 0)
    if r <= 0.5: d.point((round(x), round(y)), fill=col)
    else: d.ellipse((x - r, y - r, x + r, y + r), fill=col)


def line(im, a, b, r, part):
    """Brush dabs along a stroke from a to b (mask pixels)."""
    (x0, y0), (x1, y1) = a, b
    n = max(1, int(max(abs(x1 - x0), abs(y1 - y0)) / max(0.5, r * 0.5)))
    for i in range(n + 1):
        t = i / n; brush(im, x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, r, part)


def fill(im, x, y, part):
    """Flood fill the connected area of the same colour at (x, y) with part (None = erase)."""
    x, y = int(x), int(y)
    if not (0 <= x < im.width and 0 <= y < im.height): return
    col = COLOR[part] + (255,) if part else (0, 0, 0, 0)
    if im.getpixel((x, y)) == col: return
    ImageDraw.floodfill(im, (x, y), col, thresh=0)


def from_boxes(img_size, boxes, art=None):
    """Mask from detector boxes [(part, score, (x0, y0, x1, y1)) in image pixels]: one filled ellipse per box, biggest
    first so smaller ones stay visible; with art (the RGBA image) the mask is cut to where the art is not transparent."""
    m = blank(img_size); d = ImageDraw.Draw(m); sx = m.width / img_size[0]; sy = m.height / img_size[1]
    for part, _, (x0, y0, x1, y1) in sorted(boxes, key=lambda b: -(b[2][2] - b[2][0]) * (b[2][3] - b[2][1])):
        d.ellipse((x0 * sx, y0 * sy, x1 * sx, y1 * sy), fill=COLOR[part] + (255,))
    if art is not None:
        a = art.getchannel("A").resize(m.size, Image.NEAREST).point(lambda v: 255 if v >= 128 else 0)
        m.putalpha(Image.composite(m.getchannel("A"), Image.new("L", m.size, 0), a))
        m = clean(m)
    return m


def overlay(mask, size, alpha=110):
    """The mask scaled to size (point-sampled) and see-through, for drawing over the art."""
    m = mask.resize(size, Image.NEAREST)
    a = m.getchannel("A").point(lambda v: alpha if v >= 128 else 0)
    m.putalpha(a)
    return m
