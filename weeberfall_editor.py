# weeberfall_editor.py - "Weeberfall Editor" tab of DfmodPacker: edit NPC Flat Replacer JSON with dropdowns,
# strict save, checks, PNG import, and two animated previews (original NPC vs replacement) with DynamicPortraits states.
import json
import math, os, re, shutil, sys, tempfile, time, wave
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, font as tkfont
from PIL import Image, ImageTk, ImageDraw

import dfdata as D

WEEB_DEFAULT = r"D:\Modding\DFU\mods\WeeberfallMain"
ARENA2_DEFAULT = r"E:\SteamLibrary\steamapps\common\The Elder Scrolls Daggerfall\DF\DAGGER\ARENA2"
import npcfr as N
import bodymask as BM
import bodyscan as BS
import game_link as GL

# Daggerfall UI theme: marble panels in gold frames, lighter grey boxes, yellow menu text, red/stone buttons (dfui.py)
import dfui
SRC = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)) / "src"
PANEL = "#3b342b"      # recessed stone box cut into the pillar
BOX_EDGE = "#1a1612"
BG = "#1d1915"         # dark inset for lists / entries
FG = "#ece8d4"         # text in fields and on the scene
TEXT = dfui.YELLOW     # Daggerfall menu text
DIM = "#cfcbbb"
ACCENT = "#8a1c0a"     # Daggerfall red (selection, main buttons)
STONE_BTN = "#6d6250"
TICK = "#1d1915"
WOOD, WOOD_FG = PANEL, dfui.YELLOW
BAD, WARN, WARN_LIGHT = "#7a2416", "#ffa070", "#ffb070"
WARN_SOFT = "#e8d27a"
VIEW_BG = "#121214"
FONT = ("Georgia", 10, "bold")
CHK = dict(bg=PANEL, fg=TEXT, selectcolor=TICK, activebackground=PANEL, activeforeground=TEXT, font=FONT, highlightthickness=0, bd=0)

# (key, label, kind, choices, optional)
FIELDS = [
    ("Replacement", "Label", "str", None, True),
    ("Category", "Category", "combo_str", None, True),
    ("Description", "Description", "str", None, True),
    ("Regions", "Regions", "regions", None, False),
    ("FactionId", "Faction", "combo_int", D.FACTIONS, False),
    ("BuildingType", "Building type", "combo_int", D.BUILDING_TYPES, False),
    ("LocationTypes", "Location types", "combo_int", D.LOCATION_TYPES, True),
    ("QualityMin", "Quality min", "int", None, False),
    ("QualityMax", "Quality max", "int", None, False),
    ("SocialGroup", "Social group", "combo_int", D.SOCIAL_GROUPS, True),
    ("NameBank", "Name bank", "combo_int", D.NAME_BANKS, True),
    ("Gender", "Gender", "combo_int", D.GENDERS, True),
    ("TextureArchive", "Original archive", "int", None, False),
    ("TextureRecord", "Original record", "int", None, False),
    ("ReplaceTextureArchive", "Replace archive", "int", None, False),
    ("ReplaceTextureRecord", "Replace record", "int", None, False),
    ("FlatPortrait", "Portrait ID", "int", None, False),
    ("FlatTextureName", "FlatTextureName", "str", None, False),
    ("UseExactDimensions", "Exact dimensions", "bool", None, False),
    ("Width", "Width", "float", None, True),
    ("Height", "Height", "float", None, True),
    ("Priority", "Priority", "combo_int", [(p, str(p)) for p in D.PRIORITIES], False),
]
# NpcTags: a list of fixed words on a record (NPC Flat Replacer ignores it) that Conversation Mode reads as NpcTag:<word>.
# Not free text: one picker per group below, built from TAG_GROUPS (the tags Conversation Mode knows). To add a group (e.g.
# Age), add a line here; each record gets at most one tag of each group. Unknown tags already in a file are kept.
TAG_GROUPS = [
    ("Khajiit form", ["Ohmes"],
     "Ohmes = elf-like with cat ears and tail (cat girls). - = cat-folk (Cathay etc.) "
     "or not a Khajiit. Conversation Mode: NYA voice and appearance lines."),
    ("Age", ["Child", "Young", "Adult", "Mature", "Elderly"],
     "How old the NPC looks, relative to their race's lifespan: Child, Young (18-25), Adult (26-39), Mature (40-59), "
     "Elderly (60+). - = untagged = Adult. Conversation Mode: lines, voice pitch, what they say when asked their age. "
     "Child safety still comes from the faction, not this tag."),
]


# Creature races (research/race-tag-spec.md, user 2026-12-20): NpcTags "Race:<Key>" for creatures/daedra/monsters whose
# name bank gives the wrong race; Conversation Mode shows and uses it instead. Fixed list: Conversation Mode's Web.txt
# [List:CreatureRaces] when the editor can find one (rows "True = Key|Display name", up to a blank line), else this copy.
CREATURE_RACES = [("FlameAtronach", "Flame Atronach"), ("FrostAtronach", "Frost Atronach"), ("StormAtronach", "Storm Atronach"),
                  ("DaedraSeductress", "Daedra Seductress"), ("Dremora", "Dremora"), ("Spriggan", "Spriggan"),
                  ("Centaur", "Centaur"), ("Giant", "Giant"), ("Ghost", "Ghost"), ("Goblin", "Goblin"), ("Harpy", "Harpy"),
                  ("Nymph", "Nymph"), ("Lamia", "Lamia")]
CREATURE_RACES_FROM = "built-in list"


def read_creature_races(text):
    """[List:CreatureRaces] rows of a Web.txt -> [(Key, Display name)] (empty when the table isn't there)."""
    out, on = [], False
    for line in text.splitlines():
        t = line.strip()
        if t.startswith("["): on = t.lower() == "[list:creatureraces]"; continue
        if on and not t and out: on = False; continue          # the table ends at a blank line (CM's Web.txt rule)
        if not on or not t or t.startswith(("#", "//", ";")): continue
        if "=" in t: t = t.split("=", 1)[1].strip()
        key, _, show = t.partition("|")
        key = "".join(key.strip().split())
        if key.lower().startswith("race:"): key = key[5:]
        show = show.strip() or key
        if key.lower() == "vampire": continue      # the editor offers Vampire itself, stored as the plain word (CM reads both)
        if key and all(k.lower() != key.lower() for k, _ in out): out.append((key, show))
    return out


def _load_creature_races():
    global CREATURE_RACES, CREATURE_RACES_FROM
    cands = []
    try:
        cfg = json.loads((Path(os.environ.get("APPDATA", "")) / "DfmodPacker" / "settings.json").read_text(encoding="utf-8-sig"))
        if cfg.get("cm_web"): cands.append(Path(cfg["cm_web"]))
        if cfg.get("streaming"): cands.append(Path(cfg["streaming"]) / "Web.txt")      # CM's loose override
    except Exception: pass
    cands.append(Path(r"F:\Moddings\DFU\OblivionConversation\ConversationMode-InWorld\Web.txt"))   # CM source on the dev PC
    for p in cands:
        try:
            if p.is_file():
                rows = read_creature_races(p.read_text(encoding="utf-8-sig", errors="replace"))
                if rows: CREATURE_RACES, CREATURE_RACES_FROM = rows, str(p); return
        except Exception: pass


_load_creature_races()
# Vampire sits in the same list (user 2026-12-21: no box of its own); it is still stored as the plain word "Vampire", which
# Conversation Mode reads as NpcTag:Vampire, so nothing changes for CM.
TAG_GROUPS.append(("Creature race", ["Race:" + k for k, _ in CREATURE_RACES] + ["Vampire"],
                   "Creature race, only for creatures/daedra/monsters whose name bank gives the wrong race (e.g. a Flame "
                   "Atronach on the Imperial bank). Conversation Mode shows and uses it instead of the name bank's race.\n"
                   "Vampire (secret) = this NPC is secretly a vampire: hidden in game (never shown in the NPC info); Conversation "
                   "Mode: clues, day/night behaviour and the reveal path.\n"
                   "- = the name bank's race, not a vampire. List: " + CREATURE_RACES_FROM + " (Conversation Mode's Web.txt "
                   "[List:CreatureRaces]) + Vampire."))
# Body sizes (body-mask spec 3d, user 2026-12-23: simple words only, for custom dialogue). Set by hand or by a body scan
# (Body page > Scan); stored as NpcTags "Breasts:<Size>" / "Butt:<Size>". Male NPCs: leave "-".
BREAST_SIZES = ("Small", "Medium", "Large", "Huge")
BUTT_SIZES = ("Normal", "Big")
TAG_GROUPS.append(("Breast size", ["Breasts:" + v for v in BREAST_SIZES],
                   "How big the breasts look: Small, Medium, Large, Huge. - = not set (men, or not judged). Conversation Mode: "
                   "NpcTag Breasts:<size> for lines and features. A body scan (Body page > Scan) can suggest it."))
TAG_GROUPS.append(("Butt size", ["Butt:" + v for v in BUTT_SIZES],
                   "How big the butt looks: Normal or Big. - = not set. Conversation Mode: NpcTag Butt:<size>. A body scan "
                   "(Body page > Scan) can suggest it."))
# Shown in the picker next to the stored word (the JSON keeps the plain word). Ages: human-equivalent years
# (research/age-tag-spec.md: user 2026-12-19: Young 18-25, Adult 26-39, Mature 40-59, Elderly 60+; Conversation Mode scales by race lifespan).
TAG_DISPLAY = {"Age": {"Young": "Young (18-25)", "Adult": "Adult (26-39)", "Mature": "Mature (40-59)", "Elderly": "Elderly (60+)"},
               "Creature race": dict({"Race:" + k: v for k, v in CREATURE_RACES}, Vampire="Vampire (secret)"),
               "Breast size": {"Breasts:" + v: v for v in BREAST_SIZES}, "Butt size": {"Butt:" + v: v for v in BUTT_SIZES}}
# Groups that follow the NPC: set on one record, copied to every record of the same replacement NPC in every file.
TAG_FOLLOWS_NPC = ("Age", "Creature race", "Breast size", "Butt size")


def tag_show(group, word):
    return TAG_DISPLAY.get(group, {}).get(word, word)


def tag_word(text, group=None):
    """Picker text -> the word stored in NpcTags (display names map back, e.g. "Daedra Seductress" -> Race:DaedraSeductress)."""
    t = (text or "").strip()
    for d in ([TAG_DISPLAY.get(group, {})] if group in TAG_DISPLAY else TAG_DISPLAY.values()):
        for word, shown in d.items():
            if shown == t: return word
    return t.split(" (", 1)[0].strip()
# Groups that only make sense for some records: the picker row is hidden unless this test passes (or a tag is already set).
TAG_GROUP_SHOW = {"Khajiit form": lambda r: r.get("NameBank") == 6}
for _g, _vals, _tip in TAG_GROUPS:
    FIELDS.append(("NpcTag:" + _g, _g, "taggroup", _vals, False))
# Weeberfall DE's Censored mode skips records with "CensoredHide": true (written only when ticked; NPC Flat Replacer ignores it)
FIELDS.append(("CensoredHide", "Hide when censored", "flag", None, False))
# Look (censor step 2, format research/npc-sidecar-format.md): {"Role": "Courtesan"} overrides the vanilla job (the bard
# fix); the Censored view edits LookCen (same shape). Any Role turns the Bards guild lines/knowledge/"Bard" job answer off;
# Courtesan also turns the Red Lantern variants on; Entertainer only turns the bard parts off; Prisoner (user 2026-12-23) = held
# captive where they stand (CM lines/web by Builder 2). CM: NpcRole:<word>.
LOOK_ROLES = ("Courtesan", "Entertainer", "Prisoner")
FIELDS.append(("Look", "Role", "look", LOOK_ROLES, False))
# Outfit look tags (research/npc-look-tags-brainstorm.md, user 2026-12-22/23): sidecar key "Outfit" (regular art) / "OutfitCen"
# (the _Cen version), its own key so it never overrides a file default Look Role. Object keys:
# "Type": Armour / Leather / Clothing / None (nude); "Exposure": Full / Partial / Bikini (one 3-step scale, named per outfit);
# "Quality": Fine / Common / Ragged; "Garment" (Clothing only); "Exposed": bare parts ["Breasts:One"|"Breasts:Both", "Butt", "Crotch"].
OUTFITS = (("Armour", "Armour"), ("Leather", "Leather armour"), ("Clothing", "Clothing"), ("None", "None (nude)"))
EXPOSURES = ("Full", "Partial", "Bikini")
EXPOSURE_NAMES = {"Armour": ("Full plate", "Partial", "Bikini armour"), "Leather": ("Full", "Partial", "Bikini"),
                  "Clothing": ("Full", "Revealing", "Bikini")}
QUALITIES = ("Fine", "Common", "Ragged")
GARMENTS = ("Dress", "Robe", "Tunic", "Shirt+Trousers", "Skirt", "Wrap")
OUTFIT_KEYS = ("Type", "Exposure", "Quality", "Garment", "Exposed")
for _k, _t in (("LookOutfit", "Outfit"), ("LookExposure", "Exposure"), ("LookQuality", "Quality"), ("LookGarment", "Garment"),
               ("LookBareBreasts", "Bare breasts"), ("LookBare", "Bare")):
    FIELDS.append((_k, _t, "outfit", None, False))
OUTFIT_FIELDS = ("LookOutfit", "LookExposure", "LookQuality", "LookGarment", "LookBareBreasts", "LookBare")
# Activity (user 2026-12-23 07:27 local, answers 07:36): what the NPC's sprite is doing, MULTI-PICK, hand-set only (no scan).
# Interior Shuffle reads it for poses (Dancing = Stand, Bend over = Sit). Sidecar key "Activity" (regular sprite) /
# "ActivityCen" (the _Cen sprite, Censored view): list of plain words. Follows the NPC like Role. "SecondPerson" /
# "SecondPersonCen": Male / Female when the sprite shows a second person (= the partner of Oral / Intercourse).
# Lewd words are never kept on a record whose Age tag is Child.
ACTIVITIES = (("Standing", "Standing"), ("Sitting", "Sitting"), ("Dancing", "Dancing"), ("BentOver", "Bend over"),
              ("PleasuringSelf", "Pleasuring self"), ("PleasureOral", "Pleasure oral"), ("PleasureHands", "Pleasure hands"),
              ("Intercourse", "Intercourse"))
ACTIVITY_LEWD = ("PleasuringSelf", "PleasureOral", "PleasureHands", "Intercourse")
ACTIVITY_OLD = {"OralMale": "PleasureOral", "OralFemale": "PleasureOral", "OralOther": "PleasureOral", "IntercourseMale": "Intercourse",
                "IntercourseFemale": "Intercourse"}      # editor 0.7.45 single words
FIELDS.append(("Activity", "Activity", "activity", ACTIVITIES, False))
FIELDS.append(("SecondPerson", "Second person", "second", None, False))
# Censored view only: per mood, may the censored version borrow the regular Lower portrait (no _Low_Cen art)?
LOWER_MOODS = (("Neutral", "Neutral"), ("Happy", "Hap"), ("Angry", "Ang"))
FIELDS.append(("CenLowerFrom", "Lower borrow", "lowerfrom", None, False))
# NpcTags: our own list of plain words on a record (NPC Flat Replacer ignores it); Conversation Mode reads each word as
# the web condition NpcTag:<word>, case-insensitive. Khajiit forms for now: Ohmes; untagged Khajiit = cat-folk.
KHAJIIT_FORMS = ("Ohmes",)
TAG_NONE = "-"


def group_tag(r, group):
    """The tag of TAG_GROUPS group set on record r, or None."""
    vals = next(v for g, v, _ in TAG_GROUPS if g == group)
    tags = r.get("NpcTags") if r else None
    for t in tags if isinstance(tags, list) else []:
        if str(t).lower() == "race:vampire" and "Vampire" in vals: return "Vampire"     # CM 0.81.2 spelling, same meaning
        for v in vals:
            if str(t).lower() == v.lower(): return v
    return None


def set_group_tag(r, group, value):
    """Set group's tag on r (None = none), keeping every other tag; removes NpcTags when it ends up empty."""
    vals = {v.lower() for g, vs, _ in TAG_GROUPS if g == group for v in vs}
    if "vampire" in vals: vals.add("race:vampire")
    tags = [t for t in r.get("NpcTags") if str(t).lower() not in vals] if isinstance(r.get("NpcTags"), list) else []
    if value: tags.append(value)
    if tags: N.set_field(r, "NpcTags", tags)
    else: r.pop("NpcTags", None)
SPEC_KEYS = {f[0] for f in FIELDS} | {"NpcTags", "LookCen", "BodyMask", "BodyMaskCen", "Outfit", "OutfitCen", "Activity", "ActivityCen", "SecondPerson", "SecondPersonCen"}   # body masks: Body page only
NEW_RECORD = {"Replacement": "", "Category": "", "Description": "", "Regions": [-1], "FactionId": -1, "BuildingType": -1,
              "QualityMin": 1, "QualityMax": 20, "NameBank": 0, "Gender": 1, "TextureArchive": 182, "TextureRecord": 0,
              "ReplaceTextureArchive": 69000, "ReplaceTextureRecord": 0, "FlatTextureName": "-1", "UseExactDimensions": False,
              "FlatPortrait": 6900000, "Priority": 10}


_BTN_IMGS = []


# Every dropdown list opens where it fits: upward when there is no room below on the visible screen (the Windows work
# area, i.e. above the taskbar), clamped so the whole list shows. Patched into every ttk.Combobox of the app.
def _work_area_bottom(w):
    try:
        import ctypes
        class R(ctypes.Structure): _fields_ = [("l", ctypes.c_long), ("t", ctypes.c_long), ("r", ctypes.c_long), ("b", ctypes.c_long)]
        r = R()
        if ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(r), 0): return r.b
    except Exception: pass
    return w.winfo_screenheight()

def _monitor_work(x, y):
    """Work area (l t r b, taskbar excluded) of the monitor that holds screen point x, y; None if not on Windows."""
    try:
        import ctypes
        from ctypes import wintypes
        class MI(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("mon", wintypes.RECT), ("work", wintypes.RECT), ("flags", wintypes.DWORD)]
        h = ctypes.windll.user32.MonitorFromPoint(wintypes.POINT(int(x), int(y)), 2)     # MONITOR_DEFAULTTONEAREST
        mi = MI(); mi.cb = ctypes.sizeof(MI)
        if h and ctypes.windll.user32.GetMonitorInfoW(h, ctypes.byref(mi)):
            r = mi.work; return r.left, r.top, r.right, r.bottom
    except Exception: pass
    return None


def fit_dropdowns(root):
    """Replace Tk's own popdown placement. Tk only knows the main screen, so with several monitors a list could open on the
    wrong monitor or behind the taskbar. The list opens right under (or, if it does not fit, right above) its box, on the
    monitor the box is on, inside that monitor's work area and the app window. Call once after the Tk root exists."""
    def mon(x, y):
        try: x, y = int(float(x)), int(float(y))
        except ValueError: x = y = 0
        r = _monitor_work(x, y)
        if r is None: r = (0, 0, root.winfo_screenwidth(), _work_area_bottom(root))
        return "%d %d %d %d" % r
    root.tk.createcommand("weeb_monitor", mon)
    root.tk.eval(r"""
proc ttk::combobox::PlacePopdown {cb popdown} {
    set x [winfo rootx $cb]; set y [winfo rooty $cb]; set w [winfo width $cb]; set h [winfo height $cb]
    set H [winfo reqheight $popdown]
    set top [winfo toplevel $cb]
    lassign [weeb_monitor [expr {$x + $w / 2}] [expr {$y + $h / 2}]] ml mt mr mb
    set limit [expr {min($mb, [winfo rooty $top] + [winfo height $top])}]
    set upper [expr {max($mt, [winfo rooty $top])}]
    if {$y + $h + $H > $limit && $y - $H >= $upper} {
        set Y [expr {$y - $H}]
    } elseif {$y + $h + $H > $limit} {
        set Y [expr {max($mt, $limit - $H)}]
    } else {
        set Y [expr {$y + $h}]
    }
    # as wide as the longest entry (never narrower than the box), kept on the box's monitor
    set W $w
    catch {
        set lf [$popdown.f.l cget -font]
        foreach v [$cb cget -values] { set W [expr {max($W, [font measure $lf $v] + 28)}] }
    }
    set W [expr {min($W, $mr - $ml)}]
    if {$x + $W > $mr} { set x [expr {$mr - $W}] }
    if {$x < $ml} { set x $ml }
    wm geometry $popdown ${W}x${H}+${x}+${Y}
}
""")


def btn_face(text, accent=False, size=12):
    """PhotoImage of a Daggerfall button with the text drawn in (stone, or red for main/active)."""
    from PIL import ImageDraw
    f = df_font(size); tw, th = df_size(text, f); w = tw + 22 + (size - 12); h = th + 8 + (size - 12) // 2
    face = dfui.button(SRC, w, h, red=accent, seed=hash(text) & 0xffff).convert("RGBA")
    df_text(ImageDraw.Draw(face), ((w - tw) // 2, (h - th) // 2 + 1), text, f, TEXT)
    img = ImageTk.PhotoImage(face); _BTN_IMGS.append(img)
    return img, w, h


def btn(parent, text, cmd, accent=False, size=12, **kw):
    """Daggerfall button: stone (or red for main actions) face with bevel and yellow text."""
    b = tk.Button(parent, text=text, command=cmd, relief="flat", bd=0, highlightthickness=0, padx=10, pady=2,
                  bg=PANEL, fg=TEXT, activebackground=PANEL, activeforeground="#ffffff", cursor="hand2",
                  font=("Georgia", 9, "bold"), compound="center", **kw)
    try:
        img, w, h = btn_face(text, accent, size)
        b.config(image=img, text="", padx=0, pady=0, width=w, height=h)
    except Exception:
        b.config(relief="raised", bd=2, bg=ACCENT if accent else STONE_BTN)
    return b


def skin(outer, inner_pad=8, seed=0):
    """Panels are see-through: the background art under them is painted into every frame and label
    (Glass), so the menus are written straight onto the pillars. Returns the frame to fill."""
    inner = tk.Frame(outer, bg=PANEL)
    inner.pack(fill="both", expand=True, padx=inner_pad, pady=inner_pad)
    return inner


def lab(parent, text, **kw):
    kw.setdefault("bg", PANEL); kw.setdefault("fg", TEXT); kw.setdefault("font", FONT)
    return tk.Label(parent, text=text, **kw)


# ---------------------------------------------------------------- see-through widgets
_DFMAP = str.maketrans({"≥": ">=", "≤": "<=", "…": "...", "▲": "Up", "▼": "Dn", "×": "x", "⚠": "!", "✖": "X", "•": "-", "—": "-", "–": "-"})
_DFONTS = {}


def df_font(px=16):
    """The Daggerfall pixel font (src/daggerfall.otf); crisp at multiples of 8 px."""
    if px not in _DFONTS:
        try:
            from PIL import ImageFont
            _DFONTS[px] = ImageFont.truetype(str(SRC / "daggerfall.otf"), px)
        except Exception:
            _DFONTS[px] = _pil_font(px - 2)
    return _DFONTS[px]


def df_text(draw, xy, text, font, fill, shadow=1):
    """Daggerfall-style text: hard pixels with a black drop shadow."""
    draw.fontmode = "1"; x, y = xy; text = str(text).translate(_DFMAP)
    for dx, dy in ((shadow, shadow), (shadow, 0), (0, shadow), (-1, 0), (0, -1)):
        draw.text((x + dx, y + dy), text, font=font, fill=(0, 0, 0, 255))
    draw.text((x, y), text, font=font, fill=fill)


def df_size(text, font):
    from PIL import ImageDraw
    d = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    lines = str(text).translate(_DFMAP).split("\n")
    asc, desc = font.getmetrics()
    return int(max((d.textlength(l, font=font) for l in lines), default=0)), (asc + desc + 2) * len(lines)


def _pil_font(px, bold=True):
    from PIL import ImageFont
    names = (["georgiab.ttf", "Georgia Bold.ttf", "DejaVuSerif-Bold.ttf"] if bold else ["georgia.ttf", "DejaVuSerif.ttf"])
    for n in names:
        try: return ImageFont.truetype(n, px)
        except Exception: pass
    try: return ImageFont.load_default(px)
    except Exception: return ImageFont.load_default()


class Glass:
    """Crops the window background (app.bg_pil, in canvas pixels) for whatever sits at a widget's spot."""
    app = None; cv = None

    @classmethod
    def crop(cls, w, width=None, height=None):
        bg = getattr(cls.app, "bg_pil", None) if cls.app else None
        if bg is None: return None
        x = w.winfo_rootx() - cls.cv.winfo_rootx(); y = w.winfo_rooty() - cls.cv.winfo_rooty()
        width = width or w.winfo_width(); height = height or w.winfo_height()
        if width < 2 or height < 2: return None
        return bg.crop((x, y, x + width, y + height)).convert("RGBA")

    @classmethod
    def paint(cls, root):
        """Repaint every see-through piece under root (frames get a background label, OText re-renders)."""
        stack = [root]
        while stack:
            w = stack.pop()
            if isinstance(w, OText): w.render(); continue
            if getattr(w, "_solid", False): continue          # solid box (readable text over any art): not see-through
            if isinstance(w, tk.Frame) and not isinstance(w, tk.Toplevel):
                g = getattr(w, "_glass", None)
                if g is not None and not g.winfo_exists(): g = None     # its children were cleared (e.g. a closed form)
                if g is None:
                    g = w._glass = tk.Label(w, bd=0, highlightthickness=0, padx=0, pady=0, bg=PANEL)
                    g.place(x=0, y=0, relwidth=1, relheight=1, bordermode="outside"); g.lower()
                im = cls.crop(w)
                if im is not None: g.img = ImageTk.PhotoImage(im); g.config(image=g.img)
            elif isinstance(w, tk.Canvas) and hasattr(w, "_glass_item"):
                im = cls.crop(w)
                if im is not None:
                    w._glass_img = ImageTk.PhotoImage(im)
                    w.coords(w._glass_item, w.canvasx(0), w.canvasy(0)); w.itemconfig(w._glass_item, image=w._glass_img)
                    w.tag_lower(w._glass_item)
            stack.extend(c for c in w.winfo_children() if c is not getattr(w, "_glass", None))


class OText(tk.Label):
    """Label drawn as an image: the background art under it plus outlined text, so it reads on the pillars.
    Optional tick box / radio dot in front (see OCheck). config(text=, fg=) and cget work like a Label."""
    BOX = 13

    def __init__(self, parent, text="", fg=TEXT, size=12, wraplength=0, anchor="w", justify="left", indicator=None, solid=False, **kw):
        super().__init__(parent, bd=0, highlightthickness=0, padx=0, pady=0, bg=PANEL, **kw)
        self._solid = solid            # plain panel colour behind the text (boxes floating over the scene)
        self._text, self._fg, self._wrap, self._anchor, self._justify = text, fg, wraplength, anchor, justify
        self._font = df_font(size); self._ind = indicator; self._img = None; self._size = (0, 0)
        self.bind("<Configure>", self._on_conf)
        self.render()

    def _on_conf(self, e):
        pos = (self.winfo_rootx(), self.winfo_rooty(), e.width, e.height)
        if pos != getattr(self, "_pos", None):
            self._pos = pos
            if not getattr(self, "_rj", None): self._rj = self.after_idle(self._rerender)

    def _rerender(self):
        self._rj = None; self.render()

    def configure(self, cnf=None, **kw):
        if cnf: kw.update(cnf)
        changed = False
        for k, a in (("text", "_text"), ("fg", "_fg"), ("wraplength", "_wrap"), ("justify", "_justify")):
            if k in kw: setattr(self, a, kw.pop(k)); changed = True
        r = super().configure(**kw) if kw else None
        if changed: self.render()
        return r
    config = configure

    def cget(self, k):
        return {"text": self._text, "fg": self._fg}.get(k) if k in ("text", "fg") else super().cget(k)
    __getitem__ = cget

    def _wrapped(self, d):
        lines = []
        for para in str(self._text).translate(_DFMAP).split("\n"):
            if not self._wrap: lines.append(para); continue
            cur = ""
            for word in para.split(" "):
                t = (cur + " " + word) if cur else word
                if cur and d.textlength(t, font=self._font) > self._wrap: lines.append(cur); cur = word
                else: cur = t
            lines.append(cur)
        return lines

    def indicator_on(self): return False

    def render(self):
        from PIL import ImageDraw
        d = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
        lines = self._wrapped(d) if self._text != "" else []
        asc, desc = self._font.getmetrics(); lh = asc + desc + 2
        tw = int(max((d.textlength(l, font=self._font) for l in lines), default=0)) + 6
        ind = self.BOX + 6 if self._ind else 0
        nw, nh = tw + ind, max(lh * max(1, len(lines)) + 2, self.BOX + 4 if self._ind else 0)
        if not lines and not self._ind: nw, nh = 1, 1
        aw, ah = (self.winfo_width(), self.winfo_height()) if self.winfo_ismapped() else (1, 1)
        W, H = max(nw, aw if aw > 1 else 0), max(nh, ah if ah > 1 else 0)
        im = Glass.crop(self, W, H) if self.winfo_ismapped() and not getattr(self, "_solid", False) else None
        if im is None: im = Image.new("RGBA", (W, H), PANEL)
        dr = ImageDraw.Draw(im)
        x0 = 0 if self._anchor in ("w", "nw", "sw") else (W - nw) // 2 if self._anchor in ("center", "n", "s") else W - nw
        y0 = (H - nh) // 2
        if self._ind:
            b = self.BOX; bx, by = x0 + 1, y0 + (nh - b) // 2
            on = self.indicator_on()
            if self._ind == "radio":
                dr.ellipse((bx, by, bx + b, by + b), fill=(20, 16, 12, 220), outline=(0, 0, 0, 255), width=2)
                if on: dr.ellipse((bx + 4, by + 4, bx + b - 4, by + b - 4), fill=self._fg)
            else:
                dr.rectangle((bx, by, bx + b, by + b), fill=(20, 16, 12, 220), outline=(0, 0, 0, 255), width=2)
                if on: dr.line((bx + 3, by + b // 2, bx + b // 2 - 1, by + b - 4, bx + b - 3, by + 3), fill=self._fg, width=2)
        for i, l in enumerate(lines):
            lw = d.textlength(l, font=self._font)
            lx = x0 + ind + 2 + ((tw - 4 - lw) / 2 if self._justify == "center" else 0)
            df_text(dr, (lx, y0 + 1 + i * lh), l, self._font, self._fg)
        self._img = ImageTk.PhotoImage(im); self._size = (W, H)
        super().configure(image=self._img, width=W, height=H)


class OCheck(OText):
    """Tick box (value=None, BooleanVar) or radio button (value given) drawn like OText."""

    def __init__(self, parent, text, variable, value=None, command=None, **kw):
        self._var, self._val, self._cmd = variable, value, command
        super().__init__(parent, text, indicator="check" if value is None else "radio", **kw)
        self.config(cursor="hand2")
        self.bind("<Button-1>", self._click)
        self._tr = variable.trace_add("write", lambda *a: self.render())

    def indicator_on(self):
        try: v = self._var.get()
        except Exception: return False
        return bool(v) if self._val is None else v == self._val

    def _click(self, e):
        if self._val is None: self._var.set(not bool(self._var.get()))
        else: self._var.set(self._val)
        if self._cmd: self._cmd()


def olab(parent, text, **kw):
    return OText(parent, text, **kw)


class SpriteBrowser:
    """Grid (squares with the texture name under them) or list (name + description, small sprite on the right) of
    NPC sprites, one tile per texture. Pictures load lazily while scrolling. The editor fills it with set_items()."""
    LIST_H, CELL_W, CELL_H = 46, 92, 112

    def __init__(self, ed, parent, cfg_key, on_pick, loader, tip=None, on_double=None):
        self.ed, self.cfg_key, self.on_pick, self.loader, self.tipfn, self.on_double = ed, cfg_key, on_pick, loader, tip, on_double
        self.items, self.sel, self.on, self._tk, self.queue, self.job, self._w = [], None, False, {}, [], None, 0
        self.frame = F = tk.Frame(parent, bg=PANEL)
        hdr = tk.Frame(F, bg=PANEL); hdr.pack(fill="x", pady=(6, 0))
        self.title = olab(hdr, "", size=16); self.title.pack(side="left")
        self.mode = tk.StringVar(value=ed.app.cfg.get(cfg_key, "Grid"))
        cb = ttk.Combobox(hdr, textvariable=self.mode, values=["Grid", "List"], state="readonly", width=6, style="Stone.TCombobox")
        cb.pack(side="right"); Tip(cb, lambda e: "Grid of squares, or a list with the sprite on the right")
        self.mode.trace_add("write", lambda *a: (ed.app.cfg.__setitem__(cfg_key, self.mode.get()), ed.save_cfg_soon(), self.draw()))
        self.bar = tk.Frame(F, bg=PANEL); self.bar.pack(fill="x")          # the editor adds its buttons here
        self.info = olab(F, "", fg=DIM, wraplength=300); self.info.pack(fill="x", pady=(2, 0))
        fr = tk.Frame(F, bg=PANEL); fr.pack(fill="both", expand=True, pady=(2, 0))
        cv = self.cv = tk.Canvas(fr, bg=BG, highlightthickness=0, relief="sunken", bd=2)
        sb = ttk.Scrollbar(fr, command=cv.yview, style="Stone.Vertical.TScrollbar")
        cv.config(yscrollcommand=lambda a, b: (sb.set(a, b), self.load_visible()))
        sb.pack(side="right", fill="y"); cv.pack(side="left", fill="both", expand=True)
        cv.bind("<Configure>", lambda e: self.draw() if e.width != self._w else self.load_visible())
        cv.bind("<Button-1>", self.click); cv.bind("<Double-Button-1>", self.double)
        cv.bind("<Button-4>", lambda e: cv.yview_scroll(-2, "units")); cv.bind("<Button-5>", lambda e: cv.yview_scroll(2, "units"))
        cv.bind_all("<MouseWheel>", lambda e: cv.yview_scroll(int(-e.delta / 40), "units")
                    if self.on and ed._over(e, cv) else None, add="+")
        for k in ("Up", "Down", "Left", "Right"):
            cv.bind(f"<{k}>", lambda e, k=k: self.step(-1 if k in ("Up", "Left") else 1, k in ("Up", "Down")))
        cv.bind("<Return>", lambda e: self.on_double and self.sel_index() is not None and self.on_double(self.items[self.sel_index()]))
        Tip(cv, self.tip)

    def set_items(self, items, title, info):
        self.items = items; self.title.config(text=title); self.info.config(text=info)
        if self.sel not in {it["key"] for it in items}: self.sel = None
        self.draw()

    def layout(self):
        W = max(self.cv.winfo_width() - 6, 50)
        if self.mode.get() == "Grid":
            cols = max(1, W // self.CELL_W); return cols, W / cols, self.CELL_H
        return 1, W, self.LIST_H

    def box(self, i):
        cols, cw, ch = self.layout(); x0, y0 = 3 + (i % cols) * cw, 3 + (i // cols) * ch
        return x0, y0, x0 + cw, y0 + ch

    def draw(self):
        cv = self.cv; cv.delete("all"); self._w = cv.winfo_width(); self.queue = []
        cols, cw, ch = self.layout(); grid = self.mode.get() == "Grid"
        for i, e in enumerate(self.items):
            x0, y0, x1, y1 = self.box(i); sel = e["key"] == self.sel
            cv.create_rectangle(x0 + 1, y0 + 1, x1 - 1, y1 - 1, outline=ACCENT if sel else "#3a332a",
                                fill=ACCENT if sel else "", tags=(f"bg{i}",))
            n = len(e["refs"]); name = e["name"] + (f" ({n})" if n > 1 else "")
            if e.get("mark"): cv.create_text(x0 + 5, y0 + 4, anchor="nw", text=e["mark"], fill=WARN_SOFT, font=("Segoe UI", 9, "bold"))
            if grid:
                cv.create_text((x0 + x1) / 2, y1 - 9, text=name, fill=FG, font=("Segoe UI", 8), width=cw - 4)
            else:
                cv.create_text(x0 + 6, y0 + ch / 2 - 7, anchor="w", text=name, fill=FG, font=("Segoe UI", 9, "bold"))
                cv.create_text(x0 + 6, y0 + ch / 2 + 8, anchor="w", text=str(e.get("desc", ""))[:60], fill=DIM,
                               font=("Segoe UI", 8), width=max(40, cw - ch - 14))
        rows = -(-len(self.items) // cols)
        cv.config(scrollregion=(0, 0, cw * cols, rows * ch + 6))
        if not self.items:
            cv.create_text(max(cv.winfo_width(), 100) / 2, 30, text="Nothing in this view", fill=DIM, font=("Segoe UI", 9))
        self.load_visible()

    def visible(self):
        if not self.items: return range(0)
        cols, cw, ch = self.layout(); top = self.cv.canvasy(0); bot = top + self.cv.winfo_height()
        r0 = max(0, int((top - 3) // ch)); r1 = int((bot - 3) // ch) + 1
        return range(r0 * cols, min(len(self.items), (r1 + 1) * cols))

    def load_visible(self):
        if not self.items or not self.on: return
        want = [i for i in self.visible() if not self.cv.find_withtag(f"im{i}")]
        self.queue = want + [i for i in self.queue if i not in want]
        if want and not self.job: self.job = self.cv.after(1, self.work)

    def work(self):
        self.job = None; t0 = time.perf_counter(); vis = set(self.visible())
        while self.queue and time.perf_counter() - t0 < 0.04:
            i = self.queue.pop(0)
            if i in vis and i < len(self.items) and not self.cv.find_withtag(f"im{i}"): self.put_thumb(i)
        if self.queue: self.job = self.cv.after(1, self.work)

    def put_thumb(self, i):
        e = self.items[i]; x0, y0, x1, y1 = self.box(i); grid = self.mode.get() == "Grid"
        bw, bh = (x1 - x0 - 8, y1 - y0 - 24) if grid else (y1 - y0 - 6, y1 - y0 - 6)
        cx = (x0 + x1) / 2 if grid else x1 - 4 - bw / 2
        cy = y0 + 4 + bh / 2 if grid else (y0 + y1) / 2
        k = (e["key"], int(bw), int(bh)); ph = self._tk.get(k)
        if ph is None:
            try: im = self.loader(e["key"])
            except Exception: im = None
            if im is None:
                self.cv.create_text(cx, cy, text="?", fill=WARN_SOFT, font=("Segoe UI", 14, "bold"), tags=(f"im{i}",)); return
            s = min(bw / im.width, bh / im.height)
            w, h = max(1, round(im.width * s)), max(1, round(im.height * s))
            ph = self._tk[k] = ImageTk.PhotoImage(im.resize((w, h), Image.NEAREST if s >= 1 else Image.BOX))
        self.cv.create_image(cx, cy, image=ph, tags=(f"im{i}",))

    def clear_cache(self): self._tk.clear()

    def index_at(self, e):
        cols, cw, ch = self.layout(); x, y = self.cv.canvasx(e.x) - 3, self.cv.canvasy(e.y) - 3
        if x < 0 or y < 0 or x >= cols * cw: return None
        i = int(y // ch) * cols + int(x // cw)
        return i if 0 <= i < len(self.items) else None

    def sel_index(self):
        return next((n for n, it in enumerate(self.items) if it["key"] == self.sel), None)

    def mark(self, key, see=True):
        """Highlight the tile with this key (no callback)."""
        old = self.sel_index(); self.sel = key; new = self.sel_index()
        for n in (old, new):
            if n is None: continue
            on = n == new
            self.cv.itemconfig(f"bg{n}", outline=ACCENT if on else "#3a332a", fill=ACCENT if on else "")
        if see and new is not None:
            x0, y0, x1, y1 = self.box(new); top = self.cv.canvasy(0); h = self.cv.winfo_height()
            try: total = float(str(self.cv.cget("scrollregion")).split()[3]) or 1.0
            except Exception: total = 1.0
            if y0 < top: self.cv.yview_moveto(max(0, y0 - 3) / total)
            elif y1 > top + h: self.cv.yview_moveto((y1 + 3 - h) / total)

    def select(self, i, cycle=False):
        it = self.items[i]; again = it["key"] == self.sel
        self.mark(it["key"]); self.on_pick(it, cycle and again)

    def click(self, e):
        self.cv.focus_set(); i = self.index_at(e)
        if i is not None: self.select(i, cycle=True)

    def double(self, e):
        i = self.index_at(e)
        if i is not None and self.on_double: self.on_double(self.items[i])

    def step(self, d, vertical=False):
        if not self.items: return
        cols = self.layout()[0] if vertical else 1; cur = self.sel_index()
        self.select(0 if cur is None else max(0, min(len(self.items) - 1, cur + d * cols)))

    def tip(self, e):
        i = self.index_at(e)
        return self.tipfn(self.items[i]) if (i is not None and self.tipfn) else ""


# Listbox keyboard fix: Tk's Up/Down move from the listbox's *active* item, which selection_set() does not update.
# After a click elsewhere, a jump from the sprite browser or a list refill, Down then started from a stale spot and
# skipped rows. Every selection_set of a single row now also makes that row active (all lists in the tool).
_tk_selection_set = tk.Listbox.selection_set


def _selection_set_and_activate(self, first, last=None):
    _tk_selection_set(self, first, last)
    if last is None:
        try: self.activate(first)
        except tk.TclError: pass


tk.Listbox.selection_set = _selection_set_and_activate
tk.Listbox.select_set = _selection_set_and_activate


# ---------------------------------------------------------------- animation
class Player:
    """Draws frames as one image item on the main canvas, fitted into a box, at a fixed frame time
    (time-based, so it keeps the game rate even if Tk lags)."""

    def __init__(self, canvas, anchor="center"):
        self.cv = canvas; self.anchor = anchor; self.box = (0, 0, 10, 10)
        self.frames = []; self.ft = 0.2; self.t0 = time.perf_counter(); self._cache = {}
        self.override = None   # (frames, overlay, t_start, duration)
        self._comp = {}; self.empty_text = ""; self._last = None; self.state = "normal"
        self.item = canvas.create_image(0, 0, anchor=anchor, tags=("edview",))
        self.text = CText(canvas, width=160, fill=DIM)

    def set_box(self, x, y, w, h):
        self.box = (x, y, max(10, w), max(10, h)); self._cache = {}; self._last = None
        tx, ty = (x, y - h / 2) if self.anchor == "s" else (x, y)
        self.cv.coords(self.item, x, y); self.text.place(tx, ty, "center", max(80, w)); self.draw(force=True)

    def set(self, frames, frame_time, empty_text=""):
        self.frames = [f for f in frames if f is not None]; self.ft = frame_time; self.t0 = time.perf_counter()
        self._cache = {}; self.override = None; self.empty_text = empty_text; self._last = None; self.draw(force=True)

    def play(self, frames, overlay, duration):
        self.override = ([f for f in frames if f is not None], [f for f in overlay if f is not None], time.perf_counter(), duration)
        self._last = None; self._comp = {}; self._cache = {}

    zrect = None    # (left, top, w, h) on the canvas: zoomed view (enlarged portrait); only the part inside clip is drawn
    clip = None

    def fit_rect(self):
        """(left, top, w, h) where the first frame is drawn unzoomed."""
        if not self.frames: return None
        img = self.frames[0]; x, y, bw, bh = self.box
        s = min(bw / img.width, bh / img.height)
        if s >= 1: s = max(1, int(s))
        w, h = max(1, int(img.width * s)), max(1, int(img.height * s))
        if self.anchor == "s": return (x - w / 2, y - h, w, h)
        return (x - w / 2, y - h / 2, w, h)

    world = None    # (w, h) in-game size; with ppu set, frames are drawn at that size (stretched like a billboard)
    ppu = None
    clip_y = None   # with world: nothing is drawn below this canvas y (the tray) or outside the canvas

    def _world_view(self):
        """(w, h) of the full billboard and the visible part (x0, y0, x1, y1) in its pixels, for the clip."""
        w, h = max(1, int(self.world[0] * self.ppu)), max(1, int(self.world[1] * self.ppu))
        x, foot = self.box[0], self.box[1]; left, top = x - w / 2, foot - h
        cw = max(1, self.cv.winfo_width()); bottom = self.clip_y if self.clip_y is not None else foot
        x0, y0 = max(0, int(-left)), max(0, int(-top))
        x1, y1 = min(w, int(cw - left) + 1), min(h, int(bottom - top))
        return w, h, left, top, (x0, y0, x1, y1)

    def _photo(self, img, key):
        _, _, bw, bh = self.box
        if key not in self._cache and self.world and self.ppu:
            w, h, left, top, (x0, y0, x1, y1) = self._world_view()
            if x1 <= x0 or y1 <= y0:
                ph = ImageTk.PhotoImage(Image.new("RGBA", (1, 1), (0, 0, 0, 0)))
            else:                               # only the visible part is scaled (deep zoom stays cheap)
                fx, fy = img.width / w, img.height / h
                ph = ImageTk.PhotoImage(img.resize((x1 - x0, y1 - y0), Image.NEAREST, box=(x0 * fx, y0 * fy, x1 * fx, y1 * fy)))
            ph._at = (left + x0, top + y0)
            self._cache[key] = ph
        if key not in self._cache and self.zrect and self.clip:
            left, top, W2, H2 = self.zrect; c0, c1, c2, c3 = self.clip
            x0, y0, x1, y1 = max(left, c0), max(top, c1), min(left + W2, c2), min(top + H2, c3)
            if x1 - x0 < 1 or y1 - y0 < 1:
                ph = ImageTk.PhotoImage(Image.new("RGBA", (1, 1), (0, 0, 0, 0))); ph._at = (c0, c1)
            else:                               # only the visible part is scaled (deep zoom stays cheap)
                fx, fy = img.width / W2, img.height / H2
                sb = ((x0 - left) * fx, (y0 - top) * fy, (x1 - left) * fx, (y1 - top) * fy)
                ph = ImageTk.PhotoImage(img.resize((int(x1 - x0), int(y1 - y0)), Image.NEAREST, box=sb)); ph._at = (int(x0), int(y0))
            self._cache[key] = ph
        if key not in self._cache:
            s = min(bw / img.width, bh / img.height)
            if s >= 1: s = max(1, int(s))
            w, h = max(1, int(img.width * s)), max(1, int(img.height * s))
            self._cache[key] = ImageTk.PhotoImage(img.resize((w, h), Image.NEAREST))
        return self._cache[key]

    def draw(self, force=False):
        now = time.perf_counter(); img = None; key = None
        if self.override and now - self.override[2] >= self.override[3]:
            self.override = None
        if self.override:
            fr, ov, ts, dur = self.override; el = now - ts; idx = int(el / D.PORTRAIT_FRAME_TIME)
            if fr:
                i = len(fr) - 1 if dur - el < D.PORTRAIT_FRAME_TIME else idx % len(fr); base = fr[i]; key = ("o", id(fr), i)
            elif self.frames:
                i = int((now - self.t0) / self.ft) % len(self.frames); base = self.frames[i]; key = ("i", i)
            else:
                base = None
            if ov:
                j = idx % len(ov); key = (key or ("none",)) + ("ov", id(ov), j)
                if key not in self._comp:
                    o = ov[j]
                    if base is None: comp = o
                    else:
                        comp = base.copy(); comp.alpha_composite(o.resize(base.size, Image.NEAREST) if o.size != base.size else o)
                    self._comp[key] = comp
                img = self._comp[key]
            else:
                img = base
        elif self.frames:
            i = int((now - self.t0) / self.ft) % len(self.frames); img = self.frames[i]; key = ("i", i)
        if key == self._last and not force: return
        self._last = key
        if img is None:
            self.cv.itemconfig(self.item, image=""); self.text.config(text=self.empty_text)
        else:
            self._cur = self._photo(img, key)      # keep a reference: caches get cleared while it is shown
            at = getattr(self._cur, "_at", None)
            if at is not None:
                self.cv.itemconfig(self.item, image=self._cur, anchor="nw"); self.cv.coords(self.item, *at)
            else:
                self.cv.itemconfig(self.item, image=self._cur, anchor=self.anchor)
                if at is None and getattr(self, "_was_at", False): self.cv.coords(self.item, self.box[0], self.box[1])
            self._was_at = at is not None
            self.text.config(text="")


class CText:
    """Text on the scene in the Daggerfall font (drawn as an image item). config(text=)/cget like a Label."""

    def __init__(self, canvas, width=200, fill=FG, size=12, justify="center", font=None):
        self.cv = canvas; self._t = ""; self.width = width; self.fill = fill; self.font = df_font(size); self._img = None
        self.it = canvas.create_image(0, 0, anchor="n", tags=("edview",))

    def place(self, x, y, anchor="n", width=None):
        self.cv.coords(self.it, x, y); self.cv.itemconfig(self.it, anchor=anchor)
        if width and width != self.width: self.width = width; self._render()

    def _render(self):
        from PIL import ImageDraw
        if not self._t: self.cv.itemconfig(self.it, image=""); return
        d = ImageDraw.Draw(Image.new("RGBA", (1, 1))); lines = []
        for para in self._t.translate(_DFMAP).split("\n"):
            cur = ""
            for word in para.split(" "):
                t = (cur + " " + word) if cur else word
                if cur and d.textlength(t, font=self.font) > self.width: lines.append(cur); cur = word
                else: cur = t
            lines.append(cur)
        asc, desc = self.font.getmetrics(); lh = asc + desc + 2
        W = int(max(d.textlength(l, font=self.font) for l in lines)) + 6; H = lh * len(lines) + 4
        im = Image.new("RGBA", (W, H), (0, 0, 0, 0)); dr = ImageDraw.Draw(im)
        for i, l in enumerate(lines):
            df_text(dr, ((W - 6 - d.textlength(l, font=self.font)) / 2, 1 + i * lh), l, self.font, self.fill)
        self._img = ImageTk.PhotoImage(im); self.cv.itemconfig(self.it, image=self._img)

    def config(self, text=""):
        if text == self._t: return
        self._t = text; self._render()

    def cget(self, k): return self._t


def play_wav(path, loop=False):
    """Plays a WAV without blocking (Windows). Converts float/24-bit to 16-bit first so winsound can play it.
    winsound plays one sound at a time: a new one stops the previous."""
    try:
        import winsound
    except ImportError:
        return
    try:
        winsound.PlaySound(None, 0)
        if not path: return
        import dfmod_pack
        ch, rate, pcm = dfmod_pack.read_wav(Path(path), normalize=False)
        tmp = Path(tempfile.gettempdir()) / f"dfmodpacker_preview{'_loop' if loop else ''}.wav"
        with wave.open(str(tmp), "wb") as w:
            w.setnchannels(ch); w.setsampwidth(2); w.setframerate(rate); w.writeframes(pcm.tobytes())
        winsound.PlaySound(str(tmp), winsound.SND_FILENAME | winsound.SND_ASYNC | (winsound.SND_LOOP if loop else 0))
    except Exception:
        pass


# ---------------------------------------------------------------- editor
class Tip:
    """Hover tooltip for a widget; text_fn(event) -> text or "" (Listbox: per item under the mouse)."""
    def __init__(self, widget, text_fn):
        self.w, self.fn, self.top, self.last = widget, text_fn, None, None
        widget.bind("<Motion>", self.move, add="+"); widget.bind("<Leave>", self.hide, add="+")

    def move(self, e):
        t = self.fn(e)
        if not t: self.hide(); return
        if t != self.last or not self.top:
            self.hide(); self.last = t
            self.top = tk.Toplevel(self.w); self.top.wm_overrideredirect(True)
            try: self.top.attributes("-topmost", True)
            except tk.TclError: pass
            tk.Label(self.top, text=t, justify="left", bg="#1d1915", fg="#ece8d4", bd=1, relief="solid",
                     wraplength=min(420, max(200, self.w.winfo_toplevel().winfo_width() // 3)), padx=6, pady=4,
                     font=("Segoe UI", 9)).pack()
        # keep the tooltip inside the app window: flip left/up of the cursor when it would stick out
        win = self.w.winfo_toplevel(); self.top.update_idletasks()
        tw, th = self.top.winfo_reqwidth(), self.top.winfo_reqheight()
        wx, wy, ww, wh = win.winfo_rootx(), win.winfo_rooty(), win.winfo_width(), win.winfo_height()
        x, y = e.x_root + 16, e.y_root + 12
        if x + tw > wx + ww - 4: x = e.x_root - tw - 8
        if y + th > wy + wh - 4: y = e.y_root - th - 8
        x = max(wx + 4, min(x, wx + ww - tw - 4)); y = max(wy + 4, min(y, wy + wh - th - 4))
        self.top.geometry(f"+{x}+{y}")

    def hide(self, e=None):
        if self.top: self.top.destroy()
        self.top = None; self.last = None


class Editor:
    def __init__(self, app, canvas):
        self.app = app; self.cv = canvas; cfg = app.cfg
        Glass.app, Glass.cv = app, canvas
        self.npcfr_dir = tk.StringVar(value=cfg.get("npcfr", ""))
        self.arena2_dir = tk.StringVar(value=cfg.get("arena2") or (ARENA2_DEFAULT if Path(ARENA2_DEFAULT).is_dir() else ""))
        self.streaming_dir = tk.StringVar(value=cfg.get("streaming", ""))
        wd = cfg.get("weeb") or (WEEB_DEFAULT if Path(WEEB_DEFAULT).is_dir() else "")
        self.weeb_dir = tk.StringVar(value=wd)
        self.sfw_dir = tk.StringVar(value=cfg.get("sfw", "")); self.censored = tk.BooleanVar(value=bool(cfg.get("censored", False)))
        self.cen_portrait = tk.BooleanVar(value=bool(cfg.get("cen_portrait", False)))   # Regular / Censored (_Cen set)
        self.censored.set(self.cen_portrait.get())     # one switch for portrait + sprite (the portrait window's button)
        self.sfw_index = None; self._size_cache = {}; self._iss_cache = {}
        self.others = list(cfg.get("others", [])); self.patch_dir = tk.StringVar(value=cfg.get("patch_dir", ""))
        self.view = tk.StringVar(value="All")
        self.files = []; self.fi = None; self.ri = None; self.fmap = []; self.rmap = []; self._loading = False; self._prev_job = None
        self._undo, self._redo, self._snap_tag, self._snap_t, self._hold_snap = [], [], None, 0.0, False
        top = self.cv.winfo_toplevel()
        for seq, fn in (("<Control-z>", self.undo), ("<Control-Z>", self.undo), ("<Control-y>", self.redo), ("<Control-Y>", self.redo),
                        ("<Control-Shift-z>", self.redo), ("<Control-Shift-Z>", self.redo)):
            top.bind(seq, lambda e, fn=fn: self._key_undo(e, fn), add="+")
        # keyboard shortcuts (editor tab only)
        for cls in ("Entry", "Text"):     # Tk's Ctrl+D deletes a character there; we use it for Copy record
            for seq in ("<Control-d>", "<Control-D>"): top.bind_class(cls, seq, lambda e: None)
        for seq, fn, typing_ok in (("<Control-s>", self.save_file, True), ("<Control-S>", self.save_file, True), ("<Control-Shift-s>", self.save_all_btn, True),
                                   ("<Control-Shift-S>", self.save_all_btn, True),
                                   ("<Control-n>", self.new_npc_dialog, True), ("<Control-N>", self.new_npc_dialog, True),
                                   ("<Control-d>", self.dup_record, True), ("<Control-D>", self.dup_record, True),
                                   ("<Control-f>", self.focus_filter, True), ("<Control-F>", self.focus_filter, True),
                                   ("<Delete>", self.del_record, False),
                                   ("<Up>", lambda: self.step_record(-1), False), ("<Down>", lambda: self.step_record(1), False),
                                   ("<Control-Up>", lambda: self.move(-1), False), ("<Control-Down>", lambda: self.move(1), False),
                                   ("<F5>", self.reload, True)):
            top.bind(seq, lambda e, fn=fn, t=typing_ok: self._key_cmd(e, fn, t), add="+")
        self.index = D.AssetIndex([]); self.xml_index = D.AssetIndex([]); self.a2 = D.Arena2(None); self.res = D.PortraitResolver(self.index, self.a2)
        self.low = tk.BooleanVar(value=False); self.mood = tk.StringVar(value=""); self.sound = tk.BooleanVar(value=True)
        self.orig_src = tk.StringVar(value=cfg.get("orig_src", "weeb"))
        self.style()
        self.build_left(); self.build_mid(); self.build_right()
        self.panels = [self.left, self.mid, self.right]
        self.setup_dnd(); self.bind_edit()
        self.cv.after(200, self.tick)

    # ---------- layout pieces
    def style(self):
        st = ttk.Style(self.cv)
        st.configure("Stone.TCombobox", fieldbackground=BG, foreground=FG, background=STONE_BTN, arrowcolor=TEXT,
                     bordercolor="#000000", lightcolor=STONE_BTN, darkcolor="#000000", selectbackground=ACCENT, selectforeground="#ffffff")
        st.map("Stone.TCombobox", fieldbackground=[("readonly", BG)], foreground=[("readonly", FG)])
        st.configure("Stone.Vertical.TScrollbar", background=STONE_BTN, troughcolor=BG, bordercolor="#000000", arrowcolor=TEXT)
        st.configure("Stone.Treeview", background=BG, fieldbackground=BG, foreground=FG, bordercolor="#000000")
        st.configure("Stone.Treeview.Heading", background=STONE_BTN, foreground=TEXT, font=("Georgia", 9, "bold"))
        st.configure("Stone.TCombobox", arrowcolor=TEXT)
        st.configure("Bad.Stone.TCombobox", fieldbackground=BAD, foreground=FG, background=STONE_BTN, arrowcolor=TEXT)
        st.map("Bad.Stone.TCombobox", fieldbackground=[("readonly", BAD)], foreground=[("readonly", FG)])
        st.map("Stone.Treeview", background=[("selected", ACCENT)])
        self.cv.option_add("*TCombobox*Listbox.background", BG)
        self.cv.option_add("*TCombobox*Listbox.foreground", FG)
        self.cv.option_add("*TCombobox*Listbox.selectBackground", ACCENT)


    def build_left(self):
        self.left = tk.Frame(self.cv, bg=PANEL); f = skin(self.left, seed=1)
        f.config(padx=6, pady=6)
        top = tk.Frame(f, bg=PANEL); top.pack(fill="x")
        btn(top, "Folders", self.folders_dialog).pack(side="left")
        btn(top, "Reload", self.reload).pack(side="left", padx=4)
        bm = btn(top, "Mods", self.others_dialog); bm.pack(side="left")
        Tip(bm, lambda e: "Other mods (folders, .zip or .dfmod) to read NPCFR records and graphics from, for making patches")
        btn(top, "Check", self.check_dialog, accent=True).pack(side="right")
        self.mig_btn = btn(top, "Migrate", self.migrate_btn)
        Tip(self.mig_btn, lambda e: "Move the Conversation Mode / Dynamic Portraits / censor keys (portrait focus, tags, mouth, NPC tags, "
                                    "Look...) out of your NPCFR files into ConversationMode next to them. Shown until it is done once")
        self.build_filter(f)
        self.lists = L = tk.Frame(f, bg=PANEL); L.pack(fill="both", expand=True)
        self.build_patch_mode(f)
        self._br_all = False; self._br_pil = {}
        self.bl = SpriteBrowser(self, f, "br_left_mode", self.bl_pick, lambda k: self.br_frame0(k, "orig"),
                                tip=lambda it: self.br_tip(it, "orig"))
        hdr = tk.Frame(L, bg=PANEL); hdr.pack(fill="x", pady=(6, 0))
        olab(hdr, "Category files").pack(side="left")
        self.nf_btn = btn(hdr, "New file", self.toggle_new_file); self.nf_btn.pack(side="left", padx=(6, 0))
        Tip(self.nf_btn, lambda e: "Make a new, empty category file in your NPCFR folder (click again to close)")
        self.view_cb = ttk.Combobox(hdr, textvariable=self.view, values=["All", "Weeberfall"], state="readonly", width=12, style="Stone.TCombobox")
        self.view_cb.pack(side="right"); self.view.trace_add("write", lambda *a: self.apply_filter())
        Tip(self.view_cb, lambda e: "Show all files, only Weeberfall's, only one other mod's, or only your patch")
        self.nf_box = tk.Frame(L, bg=PANEL); self.nf_on = False; self.nf_hdr = hdr   # New file form, shown under the header
        self.flb = self._listbox(L, 6, "extended"); self.flb.bind("<<ListboxSelect>>", lambda e: self.pick_file()); Tip(self.flb, self.file_tip)
        olab(L, "Records").pack(anchor="w", pady=(6, 0))
        self.rlb = self._listbox(L, 6); self.rlb.config(selectmode="extended")
        self.rlb.bind("<<ListboxSelect>>", lambda e: self.pick_record()); Tip(self.rlb, self.rec_tip)
        self.rlb.bind("<Button-3>", self.ctx_record)
        row = tk.Frame(f, bg=PANEL); row2 = tk.Frame(f, bg=PANEL)
        for t, c in (("New NPC", self.new_npc_dialog), ("Copy", self.dup_record), ("Delete", self.del_record)):
            btn(row, t, c).pack(side="left", padx=(0, 3))
        bp = btn(row2, "Patch", self.patch_record); bp.pack(side="left", padx=(3, 0))
        Tip(bp, lambda e: "Copy this record into your patch file (Priority +1) to override it with your own content")
        for t, c in (("▼", lambda: self.move(1)), ("▲", lambda: self.move(-1))):
            btn(row, t, c).pack(side="right", padx=(3, 0))
        bi = btn(row2, "Import", self.import_pngs); bi.pack(side="left")
        be = btn(row2, "Export", self.export_zip); be.pack(side="left", padx=(3, 0))
        Tip(bi, lambda e: "Import a folder of PNGs as new records"); Tip(be, lambda e: "Export a zip: FlatReplacements + .dfmod + portrait sounds")
        sb2 = btn(row2, "Build", self.toggle_build, accent=True); sb2.pack(side="right", padx=(3, 0))
        Tip(sb2, lambda e: "Open or close the Build panel on the right: pick every output folder (.dfmod, JSONs, sounds) and build")
        self.build_sfw = tk.BooleanVar(value=False)   # never remembered: the censor patch is opt-in per session
        self.save_btn = btn(row2, "Save", self.save_file, accent=True); self.save_btn.pack(side="right")
        Tip(self.save_btn, lambda e: f"Save this file (Ctrl+S). Ctrl+Shift+S saves all changed files ({len(self.dirty_files())} now).")
        self.status = olab(f, "", fg=DIM, wraplength=310)
        # buttons + status keep their room at the bottom; the two lists shrink instead
        top.pack_configure(side="top")
        self.status.pack(side="bottom", fill="x", pady=(4, 0), before=top)
        row2.pack(side="bottom", fill="x", pady=(4, 0), after=self.status)
        row.pack(side="bottom", fill="x", pady=(4, 0), after=row2)
        self._rows = (row, row2)

    def _listbox(self, parent, h, mode="browse"):
        fr = tk.Frame(parent, bg=PANEL); fr.pack(fill="both", expand=True, pady=(2, 0))
        lb = tk.Listbox(fr, height=h, exportselection=False, selectmode=mode, bg=BG, fg=FG, relief="sunken", bd=2, selectbackground=ACCENT,
                        selectforeground="white", highlightthickness=0, activestyle="none")
        sb = ttk.Scrollbar(fr, command=lb.yview, style="Stone.Vertical.TScrollbar"); lb.config(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y"); lb.pack(side="left", fill="both", expand=True)
        return lb

    def build_mid(self):
        """Sprites stand on the two podiums of the background; portraits sit between them; controls at the top."""
        self.views = {}
        # podiums are canvas items (not baked into the background) so the wheel zoom can bring them closer
        self.plat_items = {k: self.cv.create_image(0, 0, anchor="nw", tags=("edview",)) for k in ("orig", "repl")}; self._plat_imgs = {}
        # gold frame + the dialogue menu's marble square behind each portrait (created first = drawn underneath)
        self.pframes = [self.cv.create_image(0, 0, anchor="center", tags=("edview",)) for _ in range(2)]; self._pf_imgs = [None, None]
        for k, title in (("orig", "Original NPC"), ("repl", "Replacement NPC")):
            self.views[k] = dict(flat=Player(self.cv, "s"), portrait=Player(self.cv), rec=None,
                                 title=CText(self.cv, width=300, size=16, fill=TEXT),
                                 finfo=CText(self.cv, width=300, fill=FG), pinfo=CText(self.cv, width=200, fill=FG))
            self.views[k]["title"].config(text=title)
        # small variant boxes next to each portrait: rows Up / Down (_Low), columns Neutral / Happy / Angry
        self.variants = {"repl": []}; self._var_imgs = {}
        for k in ("repl",):
            for low in (False, True):
                for mood in ("", "_Hap", "_Ang"):
                    bgi = self.cv.create_rectangle(0, 0, 1, 1, fill="#1a1612", outline="#000000", width=1, tags=("edview", "var"))
                    im = self.cv.create_image(0, 0, anchor="center", tags=("edview", "var"))
                    for it in (bgi, im):
                        self.cv.tag_bind(it, "<Button-1>", lambda e, l=low, m=mood: self.var_click(l, m))
                    self.variants[k].append(dict(low=low, mood=mood, bg=bgi, im=im))
        # enlarge button in each portrait frame's corner -> pop-out window with the portrait big
        self.big_btns = {}; self._big = {}
        for k in ("orig", "repl"):
            b = self.cv.create_rectangle(0, 0, 1, 1, fill="#2a2018", outline=TEXT, width=1, tags=("edview", "bigbtn"))
            t = self.cv.create_text(0, 0, text="+", fill=TEXT, font=("Arial", 12, "bold"), tags=("edview", "bigbtn"))
            for it in (b, t):
                self.cv.tag_bind(it, "<Button-1>", lambda e, k=k: self.portrait_popup(k))
                self.cv.tag_bind(it, "<Enter>", lambda e: self.cv.config(cursor="hand2"))
                self.cv.tag_bind(it, "<Leave>", lambda e: self.cv.config(cursor=""))
            self.big_btns[k] = (b, t)
        # Regular / Censored button in the replacement portrait frame's top-left corner: the same button switches back
        self.cen_btn = btn(self.cv, "Regular", self.toggle_cen_portrait)
        Tip(self.cen_btn, lambda e: "Regular or Censored, for the portrait AND the sprite. Censored shows and edits Weeberfall DE's "
                                    "_Cen files (<name>_Cen-N.png, <name>_Low_Cen-N.png, <archive>_<record>_Cen-N.png ...) with every "
                                    "feature: dropped portraits and sprites are saved as _Cen frames, spots, mouth, tags, moods. "
                                    "Click again to switch back.")
        self.cen_btn_win = self.cv.create_window(0, 0, window=self.cen_btn, anchor="sw", tags=("edview",))
        self.mirror_btn = btn(self.cv, "Mirror", self.mirror_settings)
        Tip(self.mirror_btn, lambda e: self.mirror_tip())
        self.mirror_win = self.cv.create_window(0, 0, window=self.mirror_btn, anchor="sw", tags=("edview",))
        self.paint_cen_btn()
        # player-height arrows at the scene edges (hover shows the value)
        self.show_player = tk.BooleanVar(value=self.app.cfg.get("player_h", True))
        self.pmark = {k: self.cv.create_image(0, 0, tags=("edview", "pmark")) for k in ("orig", "repl")}
        try:
            arr = Image.open(SRC / "PlayerArrow.png").convert("RGBA"); arr = arr.resize((arr.width * 2, arr.height * 2), Image.NEAREST)
            self._parr = {"orig": ImageTk.PhotoImage(arr), "repl": ImageTk.PhotoImage(arr.transpose(Image.FLIP_LEFT_RIGHT))}
            for k, it in self.pmark.items(): self.cv.itemconfig(it, image=self._parr[k])
        except Exception: self._parr = {}
        self.ptip = CText(self.cv, width=300, fill=TEXT); self.cv.addtag_withtag("pmark", self.ptip.it)
        for it in self.pmark.values():
            self.cv.tag_bind(it, "<Enter>", lambda e: self.player_tip(e, True))
            self.cv.tag_bind(it, "<Motion>", lambda e: self.player_tip(e, True))
            self.cv.tag_bind(it, "<Leave>", lambda e: self.player_tip(e, False))
        # big buttons over the podiums: flip the left pillar to the original NPCs, the right one to the replacers
        self.pod_btns = {}
        for k, cmd, tip in (("orig", lambda: self.flip_left(), "Flip the left side between the file lists and a browser of the original NPCs"),
                            ("repl", lambda: self.flip_right(), "Flip the right side between the record fields and a browser of the replacers")):
            b = btn(self.cv, "Browse", cmd, accent=True, size=16); Tip(b, lambda e, t=tip: t)
            self.pod_btns[k] = (b, self.cv.create_window(0, 0, window=b, anchor="n", tags=("edview",)))
        # enlarged portrait overlay (instead of a new window)
        self._bigk = None
        self.big_bg = self.cv.create_image(0, 0, anchor="nw", state="hidden", tags=("edview", "bigov"))
        self.bigP = Player(self.cv, "s"); self.big_lip = self.cv.create_image(0, 0, anchor="nw", state="hidden", tags=("edview", "bigov"))
        self.big_title = CText(self.cv, width=400, fill=TEXT)
        for x in (self.bigP.item, self.bigP.text.it, self.big_title.it): self.cv.addtag_withtag("bigov", x)
        self.cv.tag_bind(self.big_bg, "<Button-1>", lambda e: self.close_big())
        it_ = self.bigP.item
        self.cv.tag_bind(it_, "<ButtonPress-1>", self.big_press); self.cv.tag_bind(it_, "<B1-Motion>", self.big_motion)
        self.cv.tag_bind(it_, "<ButtonRelease-1>", self.big_release)
        self.cv.tag_bind(it_, "<ButtonPress-2>", self.big_press); self.cv.tag_bind(it_, "<B2-Motion>", self.big_motion)
        self.cv.tag_bind(it_, "<ButtonRelease-2>", lambda e: self.big_release(e, close=False))
        self.cv.tag_bind(self.bigP.item, "<Double-Button-1>", lambda e: self._bigk and self.edit_image(self._bigk, "portrait"))
        self.cv.winfo_toplevel().bind("<Escape>", lambda e: self.close_big() if self._bigk else None, add="+")
        self.var_labels = {t: CText(self.cv, width=120, fill=TEXT) for t in ("Neutral", "Happy", "Angry", "Up", "Down")}
        for t, c in self.var_labels.items(): c.config(text=t)
        self.mid = tk.Frame(self.cv, bg=PANEL); f = skin(self.mid, inner_pad=2)
        # compact controls (under the Up/Down x mood grid): a tab bar on top, one page per kind of work below it.
        # Every page sits in one fixed-size box (the size of the largest page), so switching never moves the layout
        # and nothing grows past the tray.
        tabs = tk.Frame(f, bg=PANEL); tabs.pack(anchor="w")
        body = tk.Frame(f, bg=PANEL); body.pack(anchor="w", pady=(4, 0)); self._pg_body = body
        P = {k: tk.Frame(body, bg=PANEL) for k, _ in self.PAGES}; self._pages = P
        self.pf_on = tk.BooleanVar(value=False); self.mo_on = tk.BooleanVar(value=False); self.bm_on = tk.BooleanVar(value=False)
        self.ss_on = tk.BooleanVar(value=False)
        # -- Preview: play reactions, what the scene shows
        pv = P["preview"]
        r1 = tk.Frame(pv, bg=PANEL); r1.pack(anchor="w")
        for t, res in (("Greeting", "_Grt"), ("Win", "_Win"), ("Lose", "_Los")):
            btn(r1, t, lambda r=res: self.trigger(r)).pack(side="left", padx=(0, 3))
        OCheck(r1, "Sound", self.sound).pack(side="left", padx=(6, 0))
        tg = tk.Frame(pv, bg=PANEL); tg.pack(anchor="w", pady=(4, 0))
        ph_ = OCheck(tg, "Player height", self.show_player, command=lambda: (self.app.cfg.__setitem__("player_h", self.show_player.get()),
                                                                             self.save_cfg_soon(), self.fit_world()))
        ph_.grid(row=0, column=0, sticky="w")
        Tip(ph_, lambda e: "Show arrows at the player's height at the scene edges (DFU: 1.8 units for every race)")
        sc = OCheck(tg, "Play sprite sound", self.ss_on, command=self.ss_toggle); sc.grid(row=1, column=0, sticky="w")
        Tip(sc, lambda e: self.ss_tip())
        # -- Spots: where the dialogue mod zooms, and how it shows the portrait
        sp = P["spots"]
        sr = tk.Frame(sp, bg=PANEL); sr.grid(row=0, column=0, columnspan=2, sticky="w"); self._pf_sr = sr
        self.pf_slide = tk.BooleanVar(value=False)
        sl_ = OCheck(sr, "Slide in", self.pf_slide, command=self.pf_slide_set); sl_.pack(side="left")
        Tip(sl_, lambda e: "Portrait spots, per portrait (Up and Down separately): in the dialogue mod this portrait slides up "
                           "into view while the camera zooms in, and back down when the talk ends (PortraitFocus.<part>.SlideIn). "
                           "Saved like the spots, for every record with the same sprite + portrait.")
        olab(sr, " delay").pack(side="left")
        self.pf_delay = tk.StringVar(value="0")
        de_ = tk.Entry(sr, textvariable=self.pf_delay, bg=BG, fg=FG, insertbackground=FG, relief="sunken", bd=2, width=4)
        de_.pack(side="left", padx=(3, 0)); olab(sr, "s").pack(side="left")
        for ev in ("<Return>", "<FocusOut>"): de_.bind(ev, lambda e: self.pf_slide_set())
        self._pf_delay_ent = de_
        Tip(de_, lambda e: "Seconds to wait after the talk starts before this portrait slides in (PortraitFocus.<part>.SlideDelay). "
                           "Enter to set. Only used when Slide in is ticked.")
        self.pf_angle_btn = btn(sp, "Angle: None", self.pf_angle_cycle); self.pf_angle_btn.grid(row=1, column=0, sticky="w", pady=(3, 0))
        Tip(self.pf_angle_btn, lambda e: "Portrait spots: how the dialogue mod handles viewing this portrait from above/below "
                                         "(per portrait: Up and Down separately). None = as is; Skew = tilt the portrait to match "
                                         "the sprite's foreshortening; Level = move the camera to the spot's height and look "
                                         "straight at it during the zoom. Click to cycle.")
        self.pf_view_btn = btn(sp, "View: Front", self.pf_view_cycle); self.pf_view_btn.grid(row=1, column=1, sticky="w", padx=(6, 0), pady=(3, 0))
        Tip(self.pf_view_btn, lambda e: "Portrait spots, per portrait (Up and Down separately): the angle the portrait was drawn "
                                        "from, so the dialogue mod moves the player's view to match (PortraitFocus.<part>.Viewpoint). "
                                        "Front = as now. Above = the view looks down at the NPC (no crouch). Below = the player "
                                        "crouches and tilts the view up slightly. Side = the player circles around the NPC: pick "
                                        "Left/Right and the angle (0-180, default 90) on the row below. Any view but Front replaces Angle. Click to cycle.")
        self.pf_anchor_btn = btn(sp, "Anchor: None", self.pf_anchor_cycle); self.pf_anchor_btn.grid(row=2, column=0, columnspan=2, sticky="w", pady=(3, 0))
        Tip(self.pf_anchor_btn, lambda e: "Portrait spots, per portrait (Up and Down separately), where the dialogue mod pins the "
                                          "portrait on screen (PortraitFocus.<part>.Anchor). Left/Right (only for portraits with "
                                          "solid sides): pinned to that screen edge instead of stretched or fitted. Top/Bottom: still "
                                          "stretched or fitted, but pinned to the top or bottom of the screen. Dynamic: centres the fitted portrait on where "
                                          "you clicked inside this part's square on the sprite in game; it always stays fully on "
                                          "screen. No effect with Stretch. DynamicFollow: like Dynamic, then the view follows the mouse cursor. Click to cycle.")
        vr = tk.Frame(sp, bg=PANEL); vr.grid(row=3, column=0, columnspan=2, sticky="w", pady=(3, 0)); self._pf_side_row = vr
        self.pf_side_btn = btn(vr, "Side: Left", self.pf_side_flip); self.pf_side_btn.pack(side="left")
        Tip(self.pf_side_btn, lambda e: "View Side: which way the player circles around the NPC (the player's left or right). Click to switch.")
        self.pf_vang = tk.IntVar(value=90)
        sc_ = tk.Scale(vr, from_=0, to=180, orient="horizontal", variable=self.pf_vang, length=150, showvalue=True,
                       bg=PANEL, fg=TEXT, troughcolor=BG, highlightthickness=0, bd=0, sliderlength=14, width=10,
                       font=("Georgia", 8))
        sc_.pack(side="left", padx=(8, 0)); olab(vr, "deg").pack(side="left", padx=(3, 0))
        sc_.bind("<ButtonRelease-1>", lambda e: self.pf_side_set())
        Tip(sc_, lambda e: "View Side: how far the player circles around the NPC, 0-180 degrees (90 = facing it from the side, "
                           "180 = from behind). Saved as PortraitFocus.<part>.ViewAngle.")
        # -- Tags: what a Down portrait shows (for voicelines)
        tp = P["tags"]
        self._lt_hint = olab(tp, "Pick a Down portrait above to tag it."); self._lt_hint.pack(anchor="w")
        lt = tk.Frame(tp, bg=PANEL); lt.pack(anchor="w"); self._lt_row = lt
        self.lt_vars = {}; self.lt_btns = {}
        for c_, k_ in enumerate(self.LT_SHOW):
            v_ = tk.BooleanVar(value=False); self.lt_vars[k_] = v_
            OCheck(lt, k_, v_, command=self.lt_set).grid(row=0, column=c_, sticky="w", padx=(0, 6))
            b_ = btn(lt, "Clothing?", lambda k_=k_: self.lt_cloth_cycle(k_)); b_.grid(row=1, column=c_, sticky="w", padx=(0, 6))
            self.lt_btns[k_] = b_
            Tip(b_, lambda e, k_=k_: f"Clothing of the {k_.lower()} in this Down expression: Clothing? (not set) / Clothed / "
                                     "Skimpy (a provocative outfit that shows a little by design) / Exposed (clothed but deliberately exposing) / "
                                     "Not clothed / Covering (not clothed, covered with the arms). "
                                     "Click to cycle; setting one also ticks the part.")
        Tip(lt, lambda e: f"{self.LT_MOODS.get(self.mood.get(), 'Neutral')} Down portrait tags, per expression (the Neutral/Happy/Angry "
                          "picked above): which body parts the portrait shows, each with its own clothing state. For custom "
                          "voicelines in the dialogue mod. Saved as PortraitTags in the record and every record with the same "
                          "sprite + portrait.")
        # -- Mouth: lip-sync mouth placement on the portrait
        mr = P["mouth"]; self._mo_row = mr
        self.mo_has = tk.BooleanVar(value=False)
        mr0 = tk.Frame(mr, bg=PANEL); mr0.grid(row=0, column=0, columnspan=5, sticky="w")
        mh_ = OCheck(mr0, "On for this portrait", self.mo_has, command=self.mo_has_set); mh_.pack(side="left")
        Tip(mh_, lambda e: "This portrait (Up/Down + expression) gets the talking mouth in the dialogue mod.")
        self.mo_pf = tk.BooleanVar(value=False)
        mp_ = OCheck(mr0, "Per frame", self.mo_pf, command=self.mo_pf_set); mp_.pack(side="left", padx=(12, 0))
        Tip(mp_, lambda e: "For animated portraits: stop the animation on one frame; moving the mouth then only changes that "
                           "frame (Frames in the JSON, keyed by the PNG's -N number). Frames you don't set use the base placement.")
        btn(mr, "<", lambda: self.mo_step(-1)).grid(row=1, column=0, sticky="w", pady=(3, 0))
        self.mo_flab = olab(mr, "frame -"); self.mo_flab.grid(row=1, column=1, sticky="w", padx=4, pady=(3, 0))
        btn(mr, ">", lambda: self.mo_step(1)).grid(row=1, column=2, sticky="w", pady=(3, 0))
        mr2 = tk.Frame(mr, bg=PANEL); mr2.grid(row=2, column=0, columnspan=5, sticky="w", pady=(3, 0))
        b1_ = btn(mr2, "Copy to next", self.mo_copy_next); b1_.pack(side="left")
        Tip(b1_, lambda e: "Per frame: copy this frame's placement to the next frame and go there (quick for frame ranges).")
        b2_ = btn(mr2, "Use base", self.mo_clear_frame); b2_.pack(side="left", padx=(6, 0))
        Tip(b2_, lambda e: "Per frame: remove this frame's own placement, so it uses the base placement again.")
        mr3 = tk.Frame(mr, bg=PANEL); mr3.grid(row=3, column=0, columnspan=5, sticky="w", pady=(3, 0))
        self.mo_rot = tk.DoubleVar(value=0.0)
        self.mo_rlab = olab(mr3, "Roll: 0 deg"); self.mo_rlab.pack(side="left")
        r0_ = btn(mr3, "Level", lambda: self.mo_rotate(0)); r0_.pack(side="left", padx=(6, 0))
        Tip(self.mo_rlab, lambda e: "Roll the mouth like in an image editor: point just outside a corner of the mouth box "
                                    "(the cursor changes), then click and drag around it. Shift snaps to 15 degrees. "
                                    "Keys: [ ] (Shift = faster). Minus = counterclockwise. With Per frame ticked it only changes this frame.")
        Tip(r0_, lambda e: "Reset the roll to 0 (level).")
        mr4 = tk.Frame(mr, bg=PANEL); mr4.grid(row=4, column=0, columnspan=5, sticky="w", pady=(3, 0))
        olab(mr4, "Copy to:").pack(side="left")
        for t_, tg_ in (("Neutral", ("Neutral",)), ("Happy", ("Happy",)), ("Angry", ("Angry",)), ("All", None), ("Up/Down", "part")):
            cb_ = btn(mr4, t_, lambda tg_=tg_: self.mo_copy_to(tg_)); cb_.pack(side="left", padx=(3, 0))
            Tip(cb_, lambda e, t_=t_: ("Copy this mouth placement (incl. roll and per-frame values) to the other part's portrait "
                                       "with the same expression (Up <-> Down)." if t_ == "Up/Down" else
                                       f"Copy this mouth placement (incl. roll and per-frame values) to "
                                       f"{'the other expressions' if t_ == 'All' else 'the ' + t_ + ' expression'} of this part (Up or Down). "
                                       "If a target already has its own placement, click again within 4 s to overwrite it."))
        # -- Body: paint the body mask (BodyMask_<image>.png) on the portrait or the sprite
        bp = P["body"]
        self.bm_target = tk.StringVar(value=self.app.cfg.get("bm_target", "portrait"))
        self.bm_part = tk.StringVar(value="Breasts"); self.bm_size = tk.IntVar(value=int(self.app.cfg.get("bm_size", 6)))
        self.bm_fill = tk.BooleanVar(value=False); self.bm_pf = tk.BooleanVar(value=False)
        b0 = tk.Frame(bp, bg=PANEL); b0.grid(row=0, column=0, sticky="w")
        olab(b0, "Paint on:").pack(side="left")
        for v_, t_ in (("portrait", "Portrait"), ("sprite", "Sprite")):
            OCheck(b0, t_, self.bm_target, value=v_, command=self.bm_target_set).pack(side="left", padx=(6, 0))
        bpf = OCheck(b0, "Per frame", self.bm_pf, command=self.bm_pf_set); bpf.pack(side="left", padx=(12, 0))
        Tip(bpf, lambda e: "For animations where the body moves: stop on one frame and paint a mask for just that frame "
                           "(BodyMask_<image>-<n>.png). Frames without their own mask use frame 0's.")
        btn(b0, "<", lambda: self.bm_step(-1)).pack(side="left", padx=(6, 0))
        self.bm_flab = olab(b0, "frame 0"); self.bm_flab.pack(side="left", padx=3)
        btn(b0, ">", lambda: self.bm_step(1)).pack(side="left")
        b1 = tk.Frame(bp, bg=PANEL); b1.grid(row=1, column=0, sticky="w", pady=(3, 0))
        for t_, col_ in [(n_, c_) for n_, c_ in BM.PARTS] + [("Eraser", None)]:
            rb_ = OCheck(b1, t_, self.bm_part, value=t_); rb_.pack(side="left", padx=(0, 8))
            Tip(rb_, lambda e, t_=t_, col_=col_: "Rub out the mask (transparent = nothing)." if col_ is None else
                f"Paint the {t_.lower()} ({'red' if col_ == (255, 0, 0) else 'blue' if col_ == (0, 0, 255) else 'green'} in the file).")
        fl_ = OCheck(b1, "Fill", self.bm_fill); fl_.pack(side="left", padx=(4, 0))
        Tip(fl_, lambda e: "Click fills the connected area of one colour (e.g. the inside of an outline) instead of painting.")
        b2 = tk.Frame(bp, bg=PANEL); b2.grid(row=2, column=0, sticky="w", pady=(3, 0))
        olab(b2, "Brush").pack(side="left")
        bs_ = tk.Scale(b2, from_=1, to=40, orient="horizontal", variable=self.bm_size, length=150, showvalue=True,
                       bg=PANEL, fg=TEXT, troughcolor=BG, highlightthickness=0, bd=0, sliderlength=14, width=10, font=("Georgia", 8),
                       command=lambda v: (self.app.cfg.__setitem__("bm_size", int(float(v))), self.save_cfg_soon()))
        bs_.pack(side="left", padx=(6, 0))
        Tip(bs_, lambda e: "Brush radius in mask pixels (the mask is a quarter of the image size). Mouse wheel over the "
                           "picture zooms as usual.")
        bu_ = btn(b2, "Undo", self.bm_undo); bu_.pack(side="left", padx=(8, 0))
        Tip(bu_, lambda e: "Take back the last stroke, fill or clear (this session).")
        bc_ = btn(b2, "Clear", self.bm_clear); bc_.pack(side="left", padx=(4, 0))
        Tip(bc_, lambda e: "Empty this mask (the file goes to the Recycle Bin; Undo brings it back).")
        self.bm_scan_btn = btn(b2, "Scan", lambda: self.toggle_scan()); self.bm_scan_btn.pack(side="left", padx=(12, 0))
        Tip(self.bm_scan_btn, lambda e: "Body scan settings and results (in the right column; this button closes it again). "
                                        "Anime detectors find the breasts / butt / crotch, a tagger suggests size tags and clothing.")
        b3 = tk.Frame(bp, bg=PANEL); b3.grid(row=3, column=0, sticky="w", pady=(3, 0))
        bfs_ = btn(b3, "From sprite", self.bm_from_sprite); bfs_.pack(side="left")
        Tip(bfs_, lambda e: "Make this portrait's mask from the sprite's mask, using the portrait spot (Spots page) that places "
                            "this portrait (Up or Down) on the sprite. Cut to where the portrait has art. Undo takes it back.")
        bcp_ = btn(b3, "Copy", self.bm_copy); bcp_.pack(side="left", padx=(8, 0))
        Tip(bcp_, lambda e: "Copy the mask shown now (portrait or sprite) to paste it on another picture.")
        bps_ = btn(b3, "Paste", self.bm_paste); bps_.pack(side="left", padx=(4, 0))
        Tip(bps_, lambda e: "Paste the copied mask on the picture shown now (scaled to its size). Undo takes it back. "
                            "Happy/Angry and later frames already use the Neutral / frame 0 mask when they have none of their own.")
        olab(b3, "Keys: E eraser, B breasts/butt, Ctrl+wheel brush", fg=DIM, size=10).pack(side="left", padx=(10, 0))
        self.bm_info = olab(bp, "", fg=DIM, wraplength=640, justify="left"); self.bm_info.grid(row=4, column=0, sticky="w", pady=(3, 0))
        # -- Files: portrait files, frames, sounds, where the original comes from
        fp = P["files"]
        r3b = tk.Frame(fp, bg=PANEL); r3b.pack(anchor="w")
        btn(r3b, "Portrait files…", self.coverage_dialog).pack(side="left")
        r3c = tk.Frame(fp, bg=PANEL); r3c.pack(anchor="w", pady=(3, 0))
        sb_ = btn(r3c, "Sprite sound…", self.ss_dialog); sb_.pack(side="left")
        Tip(sb_, lambda e: self.ss_tip())
        r3 = tk.Frame(fp, bg=PANEL); r3.pack(anchor="w", pady=(4, 0)); self._orig_row = (r3, r3b)
        olab(r3, "Original from:").pack(side="left")
        self._radio(r3, "Weeberfall", self.orig_src, "weeb")
        self._radio(r3, "arena2", self.orig_src, "vanilla")
        # tab bar
        self._tab_btns = {}; self._tab_faces = {}
        for k, t in self.PAGES:
            b = btn(tabs, t, lambda k=k: self.show_page(k)); b.pack(side="left", padx=(0, 3)); self._tab_btns[k] = b
            Tip(b, lambda e, k=k: self.PAGE_TIPS[k])
            try: self._tab_faces[k] = (btn_face(t, False, 12), btn_face(t, True, 12))
            except Exception: self._tab_faces[k] = None
        # fixed box = largest page with every optional row showing
        mw_, mh_ = 0, 0
        for k, pg in P.items():
            pg.grid(row=0, column=0, sticky="nw"); pg.update_idletasks()
            mw_, mh_ = max(mw_, pg.winfo_reqwidth()), max(mh_, pg.winfo_reqheight()); pg.grid_remove()
        body.config(width=mw_, height=mh_); body.grid_propagate(False); body.pack_propagate(False)
        vr.grid_remove(); lt.pack_forget()
        self._page = None; self.show_page("preview")
        sp0 = self.app.cfg.get("ed_page")
        if sp0 in P and sp0 != "preview": self.cv.after(300, lambda: self.show_page(sp0))

    PAGES = (("preview", "Preview"), ("spots", "Spots"), ("tags", "Tags"), ("mouth", "Mouth"), ("body", "Body"), ("files", "Files"))
    PAGE_TIPS = {
        "preview": "Play the greeting/win/lose reactions and choose what the scene shows (censored, player height, sprite sound).",
        "spots": "Portrait spots: shows the portrait picked in Up/Down on the replacement sprite. Drag to move, corner to resize, "
                 "arrow keys nudge (Shift = 10 px), + / - resize. Per portrait: slide in, angle, view, anchor. Saved as PortraitFocus.",
        "tags": "Down portrait tags per expression (body parts + clothing) for the dialogue mod's voicelines. Saved as PortraitTags.",
        "mouth": "Mouth overlay: place the lip-sync mouth on the portrait picked in Up/Down + expression. The shapes play in a loop. "
                 "Drag to move, corners to resize, arrow keys nudge (Shift = 10 px), + / - resize, [ ] rotate. Saved as MouthOverlay.",
        "body": "Body mask: paint where the breasts, butt and crotch are on the portrait picked in Up/Down + expression, or on "
                "the sprite. Conversation Mode's Touch reads it. Saved as Textures/BodyMasks/BodyMask_<image>.png in the Weeberfall "
                "mod when you let go of the mouse. Keys: E eraser, B breasts/butt, Ctrl+wheel brush size.",
        "files": "Portrait file list, fill missing frames, sprite sounds, and where the original NPC's art comes from.",
    }

    def show_page(self, k):
        """Switch the control page; Spots and Mouth pages also switch the scene into that editing mode."""
        if k == self._page: return
        old = self._page; self._page = k
        for n, pg in self._pages.items():
            (pg.grid if n == k else pg.grid_remove)()
        for n, b in self._tab_btns.items():
            fc = self._tab_faces.get(n)
            if fc:
                img, w, h = fc[1 if n == k else 0]; b.config(image=img, width=w, height=h)
        if (k == "spots") != self.pf_on.get():
            self.pf_on.set(k == "spots"); self.pf_toggle()
        if (k == "mouth") != self.mo_on.get():
            self.mo_on.set(k == "mouth"); self.mo_toggle()
        if (k == "body") != self.bm_on.get():
            self.bm_on.set(k == "body"); self.bm_toggle()
        if k != "body" and getattr(self, "scan_on", False): self.toggle_scan(False)   # its button lives on the Body page
        if old is not None:
            self.app.cfg["ed_page"] = k; self.save_cfg_soon()
        self._lt_vis = None
        try: self.lt_show(); self.pf_view_show()
        except Exception: pass
        self.cv.after_idle(self.repaint)

    # ---------- body masks (bodymask.py): paint on the portrait (Up/Down + expression) or the replacement sprite
    def bm_dir(self):
        return BM.mask_dir(self.weeb_dir.get()) if self.weeb_dir.get() else None

    def bm_paths(self):
        """Frame PNG paths of what is painted on: the shown replacement portrait or the replacement sprite."""
        r = self.cur()
        if r is None: return []
        if self.bm_target.get() == "sprite":
            ra, rr = r.get("ReplaceTextureArchive"), r.get("ReplaceTextureRecord")
            if not (isinstance(ra, int) and isinstance(rr, int) and ra > 0): return []
            return list(self.index.flat_frames(ra, rr))
        return list(self.mo_files()[1])

    def bm_player(self):
        return self.views["repl"]["flat"] if self.bm_target.get() == "sprite" else self.mo_target()

    def bm_rect(self):
        """((x0, y0, W, H) of the whole picture on the canvas, (cx0, cy0, cx1, cy1) the part that is visible)."""
        P = self.bm_player()
        if self.cv.itemcget(P.item, "state") == "hidden" or not P.frames: return None
        cw, ch = max(1, self.cv.winfo_width()), max(1, self.cv.winfo_height())
        if self.bm_target.get() == "sprite":
            R = self.pf_rect()
            if R is None: return None
            bottom = P.clip_y if P.clip_y is not None else ch
            return R, (0, 0, cw, min(ch, bottom))
        R = self.mo_rect()
        if R is None: return None
        clip = P.clip if (P.zrect and P.clip) else (0, 0, cw, ch)
        return R, clip

    def bm_fnum(self):
        return getattr(self, "_bm_fnum", 0) if self.bm_pf.get() else 0

    def bm_state(self):
        """(image name, image path, mask shown now (PIL or None), where it comes from: "own" / another slot / "old PNG ...")
        for the current target. Masks live on the records (BodyMask / BodyMaskCen, bodymask.py)."""
        paths = self.bm_paths(); r = self.cur()
        if not paths or r is None: return None
        n = min(self.bm_fnum(), len(paths) - 1); img = paths[n]; stem = Path(img).stem
        d = getattr(self, "_bm_drag", None)
        if d and d["stem"] == stem: return stem, img, d["m"], "own"
        e, slot = BM.rec_lookup(r, stem)
        if e is not None:
            so = BM.slot_of(stem); own = BM.slot_name(so[1], so[2])
            return stem, img, self.bm_decode(e), "own" if slot == own else f"the {slot} mask"
        md = self.bm_dir(); fb = BM.lookup(md, stem) if md else None
        if fb is not None: return stem, img, BM.load(fb), f"old PNG {fb.name}"
        return stem, img, None, None

    def bm_decode(self, e):
        c = self.__dict__.setdefault("_bm_dec", {}); hit = c.get(id(e))
        if hit is not None and hit[0] is e: return hit[1]
        if len(c) > 400: c.clear()
        m = BM.decode(e); c[id(e)] = (e, m); return m

    def bm_recs(self, img):
        """(file index, record) of every editable record that uses this image (the mask is written to all of them)."""
        return self.bs_recs_for(self.bs_parse(img))

    def bm_write(self, img, m, by="hand", snap=True, refresh=True):
        """Store mask m for this image on every editable record that uses it; an empty mask removes the slot, or stays as an
        empty entry when a fallback (frame 0 / base expression / old PNG) would show through otherwise. -> records changed."""
        stem = Path(img).stem; recs = self.bm_recs(img)
        if not recs: self.say("No editable record uses this picture (records from other mods are read-only)."); return 0
        if snap: self.snap(fi=sorted({i for i, _ in recs}))
        entry = None if BM.is_empty(m) else BM.encode(m, by)
        for i, x in recs:
            if entry is None:
                BM.rec_set(x, stem, None)
                md = self.bm_dir()
                if BM.rec_lookup(x, stem)[0] is not None or (md and BM.lookup(md, stem)):
                    w_, h_ = m.size if m is not None else (1, 1)
                    BM.rec_set(x, stem, {"W": w_, "H": h_, "By": by, "Rows": [""] * h_})
            else: BM.rec_set(x, stem, json.loads(json.dumps(entry)))
            self.files[i].dirty = True
        if refresh: self._iss_cache = {}; self.fill_files()     # bulk callers (scan Apply) refresh once at the end
        self._bm_ver = getattr(self, "_bm_ver", 0) + 1; self._bm_last = None; self._bm_info_for = 0
        return len(recs)

    def bm_toggle(self):
        on = self.bm_on.get()
        if not on: self.bm_pf.set(False); self.bm_unfreeze(); self.bm_hide(); self._bm_drag = None
        else: self._bm_last = None
        self.bm_show_info(); self.cv.after_idle(self.repaint)

    def bm_target_set(self):
        self.app.cfg["bm_target"] = self.bm_target.get(); self.save_cfg_soon()
        self.bm_pf.set(False); self.bm_unfreeze(); self._bm_last = None; self.bm_show_info()

    def bm_freeze(self):
        paths = self.bm_paths(); n = getattr(self, "_bm_fnum", 0)
        if not paths: return
        try: im = D.open_rgba(paths[n % len(paths)])
        except Exception: im = None
        if im is None: return
        P = self.views["repl"]["flat"] if self.bm_target.get() == "sprite" else self.views["repl"]["portrait"]
        if getattr(P, "_bm_frozen", None) is None or P.frames is not P._bm_frozen: P._bm_keep = P.frames
        P._bm_frozen = [im]; P.frames = P._bm_frozen; P._cache = {}; P._comp = {}; P._last = None; P.draw(force=True)
        self._bm_frozen_obj = P

    def bm_unfreeze(self):
        P = getattr(self, "_bm_frozen_obj", None)
        if P is not None:
            if getattr(P, "_bm_frozen", None) is not None and P.frames is P._bm_frozen:
                P.frames = P._bm_keep; P._cache = {}; P._last = None; P.draw(force=True)
            P._bm_frozen = None
        self._bm_frozen_obj = None

    def bm_pf_set(self):
        if self.bm_pf.get():
            if not self.bm_paths(): self.bm_pf.set(False); return self.say("No frames found for this picture.")
            self._bm_fnum = 0; self.bm_freeze()
        else: self.bm_unfreeze()
        self._bm_last = None; self.bm_show_info()

    def bm_step(self, d):
        if not self.bm_pf.get():
            self.bm_pf.set(True); self.bm_pf_set(); return
        n = len(self.bm_paths())
        if n: self._bm_fnum = (getattr(self, "_bm_fnum", 0) + d) % n; self.bm_unfreeze(); self.bm_freeze()
        self._bm_last = None; self.bm_show_info()

    def bm_show_info(self):
        try:
            n = len(self.bm_paths()); self.bm_flab.config(text=f"frame {self.bm_fnum()}" + (f"/{n - 1}" if n > 1 else ""))
            st = self.bm_state() if self.bm_on.get() else None
            if st is None: t = "Nothing to paint on: this record has no " + ("replacement sprite." if self.bm_target.get() == "sprite" else "portrait.")
            else:
                stem, img, m, src = st
                so = BM.slot_of(stem); where = f"{'BodyMaskCen' if so and so[0] == BM.KEY_CEN else 'BodyMask'} {BM.slot_name(so[1], so[2]) if so else '?'}"
                parts = BM.parts_in(m) if m is not None else []
                e, _ = BM.rec_lookup(self.cur(), stem) if src == "own" else (None, None)
                how = {"hand": "painted by hand", "scan": "from a scan"}.get((e or {}).get("By"), "") if src == "own" else ""
                t = (f"{where}: " + (", ".join(parts) if parts else "empty") + (f" ({how})" if how else "") if src == "own" else
                     f"{where}: none of its own, the game uses {src} (painting makes it its own)" if src else
                     f"{where}: none yet. Paint, or right-click the picture and scan it.")
                t += f"  [{Path(img).name}]"
            self.bm_info.config(text=t)
        except Exception: pass

    def bm_items(self):
        if getattr(self, "_bm_it", None): return self._bm_it
        cv = self.cv
        it = cv.create_image(0, 0, anchor="nw", state="hidden", tags=("edview", "bodymask"))
        ring = cv.create_oval(0, 0, 1, 1, outline="#ffffff", width=1, state="hidden", tags=("edview", "bodymask"))
        cv.tag_bind(it, "<ButtonPress-1>", self.bm_press); cv.tag_bind(it, "<B1-Motion>", self.bm_motion)
        cv.tag_bind(it, "<ButtonRelease-1>", self.bm_release); cv.tag_bind(it, "<Motion>", self.bm_hover)
        cv.tag_bind(it, "<Enter>", lambda e: cv.config(cursor="crosshair"))
        cv.tag_bind(it, "<Leave>", lambda e: (cv.config(cursor=""), cv.itemconfig(ring, state="hidden")))
        self._bm_it = dict(img=it, ring=ring); return self._bm_it

    def bm_hide(self):
        I = getattr(self, "_bm_it", None)
        if I:
            for x in I.values(): self.cv.itemconfig(x, state="hidden")
        self._bm_last = None

    def bm_tick(self):
        if not self.bm_on.get(): return
        RC = self.bm_rect(); st = self.bm_state() if RC else None
        who = (str(st[0]), st[3]) if st else None
        if who != getattr(self, "_bm_info_for", 0): self._bm_info_for = who; self.bm_show_info()   # picture changed
        if RC is None or st is None: self.bm_hide(); return
        (x0, y0, W, H), (c0, c1, c2, c3) = RC
        mp, img, m, src = st
        key = (x0, y0, W, H, c0, c1, c2, c3, str(mp), id(m), getattr(self, "_bm_ver", 0))
        if key == getattr(self, "_bm_last", None): return
        self._bm_last = key; I = self.bm_items()
        vx0, vy0, vx1, vy1 = max(x0, c0), max(y0, c1), min(x0 + W, c2), min(y0 + H, c3)
        if vx1 - vx0 < 1 or vy1 - vy0 < 1: self.cv.itemconfig(I["img"], state="hidden"); return
        vw, vh = int(vx1 - vx0), int(vy1 - vy0)
        if m is None: ov = Image.new("RGBA", (vw, vh), (0, 0, 0, 1))      # (nearly) clear: still catches the clicks
        else:
            box = ((vx0 - x0) / W * m.width, (vy0 - y0) / H * m.height, (vx1 - x0) / W * m.width, (vy1 - y0) / H * m.height)
            ov = m.resize((vw, vh), Image.NEAREST, box=box)
            a = ov.getchannel("A").point(lambda v: (125 if src == "own" else 70) if v >= 128 else 1)
            ov.putalpha(a)
        self._bm_photo = ImageTk.PhotoImage(ov)
        self.cv.itemconfig(I["img"], image=self._bm_photo, state="normal"); self.cv.coords(I["img"], vx0, vy0)
        self.cv.tag_raise(I["img"]); self.cv.tag_raise(I["ring"])

    def bm_xy(self, e):
        """Canvas event -> mask pixel (x, y), with the mask size; None when off the picture."""
        RC = self.bm_rect(); st = self.bm_state()
        if RC is None or st is None: return None
        (x0, y0, W, H), _ = RC
        try: iw, ih = D.open_rgba(st[1]).size
        except Exception: return None
        mw, mh = BM.mask_size((iw, ih))
        return (self.cv.canvasx(e.x) - x0) / W * mw, (self.cv.canvasy(e.y) - y0) / H * mh, (mw, mh), (iw, ih)

    def bm_hover(self, e):
        I = self.bm_items(); RC = self.bm_rect(); st = self.bm_state()
        if RC is None or st is None: return
        (x0, y0, W, H), _ = RC
        try: iw = D.open_rgba(st[1]).width
        except Exception: return
        r = max(1.0, self.bm_size.get() * W / BM.mask_size((iw, 1))[0])
        x, y = self.cv.canvasx(e.x), self.cv.canvasy(e.y)
        self.cv.coords(I["ring"], x - r, y - r, x + r, y + r)
        self.cv.itemconfig(I["ring"], state="hidden" if self.bm_fill.get() else "normal"); self.cv.tag_raise(I["ring"])

    def bm_editable(self):
        """(image path, a copy of the mask to paint on: own, fallback or blank, at the right size); None if it can't be painted."""
        st = self.bm_state()
        if st is None: self.say("Nothing to paint on here."); return None
        stem, img, m, src = st
        if not self.bm_recs(img): self.say("No editable record uses this picture (records from other mods are read-only)."); return None
        try: size = D.open_rgba(img).size
        except Exception: return None
        m = m.copy() if m is not None else BM.blank(size)
        if m.size != BM.mask_size(size): m = m.resize(BM.mask_size(size), Image.NEAREST)
        return img, m

    def bm_press(self, e):
        self._pf_click = True; self.cv.focus_set()
        xy = self.bm_xy(e)
        if xy is None: return
        ed = self.bm_editable()
        if ed is None: return
        img, m = ed; x, y = xy[0], xy[1]
        part = None if self.bm_part.get() == "Eraser" else self.bm_part.get()
        if self.bm_fill.get():
            BM.fill(m, x, y, part); self._bm_drag = None; self.bm_commit(img, m); return
        BM.brush(m, x, y, self.bm_size.get(), part)
        self._bm_drag = dict(img=img, stem=Path(img).stem, m=m, last=(x, y), part=part)
        self._bm_ver = getattr(self, "_bm_ver", 0) + 1; self.bm_tick()

    def bm_motion(self, e):
        d = getattr(self, "_bm_drag", None)
        if not d: return
        xy = self.bm_xy(e)
        if xy is None: return
        BM.line(d["m"], d["last"], (xy[0], xy[1]), self.bm_size.get(), d["part"]); d["last"] = (xy[0], xy[1])
        self._bm_ver = getattr(self, "_bm_ver", 0) + 1; self.bm_tick(); self.bm_hover(e)

    def bm_release(self, e):
        d = getattr(self, "_bm_drag", None)
        if d: self._bm_drag = None; self.bm_commit(d["img"], d["m"])

    def bm_commit(self, img, m, what=None):
        n = self.bm_write(img, m)
        if n:
            so = BM.slot_of(Path(img).stem)
            self.say((what or f"BodyMask {BM.slot_name(so[1], so[2])}: {', '.join(BM.parts_in(m)) or 'empty'}")
                     + f" on {n} record(s) that use {Path(img).name}. Save to keep it (Ctrl+Z / Undo takes it back).")
        self.bm_tick(); self.bm_show_info()

    def bm_clear(self):
        st = self.bm_state()
        if st is None: return self.say("Nothing to clear here.")
        stem, img, m, src = st
        if m is None or BM.is_empty(m): return self.say("No mask to clear here.")
        self.bm_commit(img, BM.blank(D.open_rgba(img).size), what="Cleared the mask")

    def bm_undo(self):
        self.undo(); self._bm_ver = getattr(self, "_bm_ver", 0) + 1; self._bm_last = None; self._bm_info_for = 0
        self.bm_tick(); self.bm_show_info()

    def bm_from_sprite(self):
        """Portrait mask from the sprite's mask through PortraitFocus: the portrait square sits at (X, Y) on the billboard,
        side Size x billboard height (docs/portrait-focus.md)."""
        if self.bm_target.get() != "portrait": return self.say("Pick Paint on: Portrait first (this copies the sprite's mask onto it).")
        r = self.cur(); st = self.bm_state()
        if r is None or st is None: return self.say("Nothing to paint on here.")
        ra, rr = r.get("ReplaceTextureArchive"), r.get("ReplaceTextureRecord")
        sp = list(self.index.flat_frames(ra, rr)) if isinstance(ra, int) and isinstance(rr, int) and ra > 0 else []
        sm = None
        if sp:
            e_, _ = BM.rec_lookup(r, Path(sp[0]).stem)
            if e_ is not None: sm = self.bm_decode(e_)
            else:
                md = self.bm_dir(); fb = BM.lookup(md, Path(sp[0]).stem) if md else None
                sm = BM.load(fb) if fb else None
        if sm is None or BM.is_empty(sm): return self.say("This NPC's sprite has no body mask yet: scan or paint the sprite first.")
        part, _ = self.mo_key(); X, Y, S = self.pf_get(r, part)
        R = self.pf_rect()
        if R: ratio = R[3] / max(1e-6, R[2])                 # billboard height / width as shown (stretched like in game)
        else:
            try: w0, h0 = D.open_rgba(sp[0]).size; ratio = h0 / w0
            except Exception: ratio = sm.height / sm.width
        stem, img = st[0], st[1]
        try: art = D.open_rgba(img)
        except Exception: return self.say("Could not read the portrait.")
        mw, mh = BM.mask_size(art.size); sw, sh = sm.size
        a, c = S * ratio * sw / mw, (X - 0.5 * S * ratio) * sw
        e, f = S * sh / mh, (Y - 0.5 * S) * sh
        m = sm.transform((mw, mh), Image.AFFINE, (a, 0, c, 0, e, f), resample=Image.NEAREST, fillcolor=(0, 0, 0, 0))
        cut = art.getchannel("A").resize((mw, mh), Image.BILINEAR).point(lambda v: 255 if v >= 128 else 0)
        m.putalpha(Image.composite(m.getchannel("A"), Image.new("L", m.size, 0), cut))
        if BM.is_empty(m): return self.say(f"The sprite's mask does not reach this portrait's {part} spot (check it on the Spots page).")
        self.bm_commit(img, m, what=f"Made from the sprite's mask through the {part} spot ({', '.join(BM.parts_in(m))})")

    def bm_copy(self):
        st = self.bm_state()
        if st is None or st[2] is None or BM.is_empty(st[2]): return self.say("No mask here to copy.")
        self._bm_clip = (st[2].copy(), Path(st[1]).name); self.say(f"Copied the mask of {Path(st[1]).name}. Paste puts it on another picture.")

    def bm_paste(self):
        clip = getattr(self, "_bm_clip", None)
        if not clip: return self.say("Copy a mask first.")
        ed = self.bm_editable()
        if ed is None: return
        img, cur = ed
        self.bm_commit(img, clip[0].resize(cur.size, Image.NEAREST), what=f"Pasted the mask of {clip[1]}")

    def bm_hotkey(self, e, what):
        """Body page keys: E = eraser, B = brush (Breasts <-> Butt). Not while typing in a field."""
        if not self.bm_on.get() or not self.cv.winfo_ismapped(): return None
        w = self.app.focus_get()
        if isinstance(w, (tk.Entry, tk.Text, tk.Spinbox, ttk.Entry, ttk.Combobox)): return None
        if what == "eraser": self.bm_part.set("Eraser")
        else: self.bm_part.set("Butt" if self.bm_part.get() == "Breasts" else "Breasts")
        self.say(f"Body mask: {self.bm_part.get()}"); return "break"

    def bm_wheel(self, e, d):
        """Ctrl+wheel on the Body page = brush size; elsewhere it zooms as before."""
        if not self.bm_on.get(): return self.wheel_zoom(e, d)
        self.bm_size.set(min(40, max(1, self.bm_size.get() + (1 if d > 0 else -1))))
        self.app.cfg["bm_size"] = self.bm_size.get(); self.save_cfg_soon()
        try: self.bm_hover(e)
        except Exception: pass
        return "break"

    # ---------- body scan (bodyscan.py): settings + background scan + review (spec 2b); replaces the right menu like Build
    BS_PARTS = tuple(n for n, _ in BM.PARTS)
    BS_ROW_H = 48

    def scan_panel(self, parent):
        cfg = self.app.cfg; P = tk.Frame(parent, bg=PANEL)
        self.bs_masks = tk.BooleanVar(value=cfg.get("bs_masks", True))
        self.bs_part = {p: tk.BooleanVar(value=(cfg.get("bs_parts") or {}).get(p, True)) for p in self.BS_PARTS}
        self.bs_bsize = tk.BooleanVar(value=cfg.get("bs_bsize", True)); self.bs_usize = tk.BooleanVar(value=cfg.get("bs_usize", True))
        self.bs_cloth = tk.BooleanVar(value=cfg.get("bs_cloth", True)); self.bs_pad = tk.BooleanVar(value=cfg.get("bs_pad", True))
        self.bs_outfit = tk.BooleanVar(value=cfg.get("bs_outfit", True))
        self.bs_frames = tk.StringVar(value=cfg.get("bs_frames", "first"))
        self.bs_fem = tk.BooleanVar(value=cfg.get("bs_fem", True)); self.bs_male = tk.BooleanVar(value=cfg.get("bs_male", False))
        th0 = cfg.get("bs_th") or {}
        self.bs_th = {p: tk.StringVar(value=str(th0.get(p, BS.THRESH["crotch"]["Crotch"] if p == "Crotch" else BS.THRESH["parts"][p])))
                      for p in self.BS_PARTS}
        def keep(*a):
            th = {}
            for p, v in self.bs_th.items():
                try: th[p] = min(0.95, max(0.05, float(v.get())))
                except ValueError: pass
            cfg.update(bs_masks=self.bs_masks.get(), bs_parts={p: v.get() for p, v in self.bs_part.items()}, bs_bsize=self.bs_bsize.get(),
                       bs_usize=self.bs_usize.get(), bs_cloth=self.bs_cloth.get(), bs_pad=self.bs_pad.get(), bs_frames=self.bs_frames.get(), bs_th=th,
                       bs_fem=self.bs_fem.get(), bs_male=self.bs_male.get(), bs_outfit=self.bs_outfit.get())
            self.save_cfg_soon()
        for v in (self.bs_masks, self.bs_bsize, self.bs_usize, self.bs_cloth, self.bs_pad, self.bs_frames, self.bs_fem, self.bs_male, self.bs_outfit,
                  *self.bs_part.values(), *self.bs_th.values()):
            v.trace_add("write", keep)
        olab(P, "Body scan", size=16).pack(anchor="w")
        def row(): r_ = tk.Frame(P, bg=PANEL); r_.pack(anchor="w", fill="x", pady=(3, 0)); return r_
        def tick(parent_, text, var, tip, **kw):
            c_ = OCheck(parent_, text, var, **kw); c_.pack(side="left", padx=(0, 8)); Tip(c_, lambda e: tip); return c_
        r1 = row()
        tick(r1, "Body masks", self.bs_masks, "Paint a body mask (BodyMask_<image>.png) from what the detector finds. "
             "Conversation Mode's Touch reads it.")
        tick(r1, "Clothing", self.bs_cloth, "Fill the Down portrait tags (Tags page): the parts that show and their clothing "
             "(Clothed / Skimpy / Exposed / Not clothed / Covering), per expression. Skimpy is the weak spot.")
        tick(r1, "Outfit", self.bs_outfit, "Suggest the Outfit tags (record panel: Outfit, Exposure, Quality, Garment, Bare parts) "
             "from the sprite and the Up portraits, per regular / censored version. Rough guesses: check them.")
        r1b = row(); olab(r1b, "Parts:").pack(side="left", padx=(0, 6))
        for p in self.BS_PARTS:
            tick(r1b, p, self.bs_part[p], f"Look for the {p.lower()} (mask colour and the Down portrait tags).")
        r2 = row()
        tick(r2, "Breast size", self.bs_bsize, "Suggest the NPC's Breast size tag (Small / Medium / Large / Huge) from its portraits.")
        tick(r2, "Butt size", self.bs_usize, "Suggest the NPC's Butt size tag (Normal / Big). Rough: the tagger can't tell much more.")
        r3 = row()
        tick(r3, "Frame 0", self.bs_frames, "Scan only frame 0 of each picture (its mask covers every frame).", value="first")
        tick(r3, "All frames", self.bs_frames, "Scan every frame (each frame gets its own mask: for animations where the body moves).", value="all")
        tick(r3, "Pad", self.bs_pad, "Put a white border around the picture before detecting: finds much more on close-ups (on).")
        r3b = row(); olab(r3b, "Records:").pack(side="left", padx=(0, 6))
        tick(r3b, "Female", self.bs_fem, "Scan records whose NPC is female (Gender, or the replaced vanilla NPC's gender when the "
             "record has none). Scan files / Scan records only; Scan picture always scans.")
        tick(r3b, "Male", self.bs_male, "Scan records whose NPC is male (Gender, or the replaced vanilla NPC's gender when the "
             "record has none). Off: male records are skipped.")
        olab(P, "Min score:").pack(anchor="w", pady=(3, 0)); r4 = row()
        for p in self.BS_PARTS:
            olab(r4, p, size=10).pack(side="left")
            sp_ = tk.Spinbox(r4, from_=0.05, to=0.95, increment=0.05, textvariable=self.bs_th[p], width=4, bg=BG, fg=FG,
                             buttonbackground=PANEL, insertbackground=FG, relief="sunken", bd=2, format="%.2f")
            sp_.pack(side="left", padx=(2, 5))
            Tip(sp_, lambda e, p=p: f"How sure the detector must be to mark the {p.lower()} (lower = more finds, more mistakes). "
                                    f"Tested: {'0.50 (0.40 gave a false hit)' if p == 'Crotch' else '0.20'}.")
        self.bs_models = olab(P, "", fg=DIM, wraplength=330, justify="left"); self.bs_models.pack(anchor="w", pady=(3, 0))
        r5 = row()
        b_ = btn(r5, "Scan files", self.bs_scan_selected); b_.pack(side="left")
        Tip(b_, lambda e: "Scan every portrait (Up, Down, expressions, Censored) and sprite used by the JSON files selected on the "
                          "left (Ctrl/Shift-click to pick several). Right-click files or pictures to scan them too.")
        b_ = btn(r5, "Scan records", self.bs_scan_sel_recs); b_.pack(side="left", padx=(3, 0))
        Tip(b_, lambda e: "Scan the portraits and sprites of the records selected in the record list (Ctrl/Shift-click to pick "
                          "several). Right-click records to scan them too.")
        r5b = row()
        b_ = btn(r5b, "Scan picture", self.bs_scan_shown); b_.pack(side="left")
        Tip(b_, lambda e: "Scan the picture the Body page paints on (portrait or sprite).")
        self.bs_stop_btn = btn(r5b, "Stop", self.bs_stop); self.bs_stop_btn.pack(side="left", padx=(3, 0))
        self.bs_prog = olab(P, "", wraplength=330, justify="left"); self.bs_prog.pack(anchor="w", pady=(4, 0))
        self.bs_sum = olab(P, "", fg=DIM, wraplength=330, justify="left"); self.bs_sum.pack(anchor="w", pady=(2, 0))
        bot = tk.Frame(P, bg=PANEL); bot.pack(side="bottom", fill="x", pady=(4, 0))
        ba_ = btn(bot, "Apply ticked", self.bs_apply, accent=True); ba_.pack(side="left")
        Tip(ba_, lambda e: "Write the ticked rows: masks are saved at once, tags go into the records (Save to keep them).")
        bd_ = btn(bot, "Discard", self.bs_discard); bd_.pack(side="left", padx=(3, 0))
        Tip(bd_, lambda e: "Forget this scan's results (nothing is written).")
        btn(bot, "All", lambda: self.bs_tick_all(True)).pack(side="right")
        btn(bot, "None", lambda: self.bs_tick_all(False)).pack(side="right", padx=(0, 3))
        lf = tk.Frame(P, bg=PANEL); lf.pack(fill="both", expand=True, pady=(4, 0))
        self.bs_cv = cv = tk.Canvas(lf, bg=BG, highlightthickness=0, relief="sunken", bd=2, width=320)
        sb = ttk.Scrollbar(lf, command=cv.yview, style="Stone.Vertical.TScrollbar"); cv.config(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y"); cv.pack(side="left", fill="both", expand=True)
        cv.bind("<Configure>", lambda e: self.bs_draw()); cv.bind("<Button-1>", self.bs_click)
        cv.bind("<MouseWheel>", lambda e: (cv.yview_scroll(-1 if e.delta > 0 else 1, "units"), "break")[1])
        cv.bind("<Button-4>", lambda e: cv.yview_scroll(-1, "units")); cv.bind("<Button-5>", lambda e: cv.yview_scroll(1, "units"))
        Tip(cv, lambda e: "Tick the changes to make. Click a row to show its picture on the Body page.")
        self.bs_rows = []; self.bs_thread = None; self.bs_q = None
        return P

    def toggle_scan(self, on=None):
        on = (not self.scan_on) if on is None else on
        if on == self.scan_on: return
        if on:
            if self.br.on: self.flip_right(False)
            if self.build_on: self.toggle_build(False)
            self.spanel.pack(fill="both", expand=True, after=self.rform); self.rform.pack_forget()
            self.bs_show_models()
        else:
            self.rform.pack(fill="both", expand=True, before=self.spanel); self.spanel.pack_forget()
        self.scan_on = on
        try:
            img, w, h = btn_face("Scan", on, 12); self.bm_scan_btn.config(image=img, width=w, height=h)
        except Exception: pass
        self.repaint()
        if on: self.cv.after_idle(self.bs_draw)

    def bs_need(self, opts=None):
        o = opts or self.bs_opts(); need = []
        if o["masks"] or o["cloth"]: need += ["parts", "crotch"]
        if o["bsize"] or o["usize"] or o["cloth"] or o.get("outfit"): need += ["tagger", "tags"]
        return need

    def bs_show_models(self):
        need = self.bs_need(); miss = BS.missing(need)
        mb = sum(BS.MODELS[k]["size"] for k in miss) / 1e6
        src = " and ".join(sorted({BS.host(k) for k in miss}))
        self.bs_models.config(text="Models: ready." if not miss else
                              f"Models: {len(need) - len(miss)} of {len(need)} downloaded; the first scan downloads {mb:.0f} MB "
                              f"({src}) to {BS.model_dir()}.")

    def bs_opts(self):
        th = {}
        for p, v in self.bs_th.items():
            try: th[p] = min(0.95, max(0.05, float(v.get())))
            except ValueError: pass
        parts = [p for p, v in self.bs_part.items() if v.get()]
        return dict(masks=self.bs_masks.get() and bool(parts), parts=parts, bsize=self.bs_bsize.get(), usize=self.bs_usize.get(),
                    cloth=self.bs_cloth.get() and bool(parts), pad=self.bs_pad.get(), all=self.bs_frames.get() == "all", th=th,
                    outfit=self.bs_outfit.get())

    @staticmethod
    def bs_parse(path):
        """What a picture is, from its file name: kind, NPC numbers, Down / expression / Censored, frame."""
        stem = Path(path).stem; chain, n = BM.split_frame(stem); low = chain.lower()
        j = dict(path=str(path), stem=stem, chain=chain, frame=n or 0, cen="_cen" in low, low="_low" in low,
                 mood="_Hap" if "_hap" in low else "_Ang" if "_ang" in low else "")
        m = re.search(r"\.(?:rci|cif)_(\d+)", chain, re.I)
        if D.is_portrait_name(stem) and m: j.update(kind="portrait", fp=int(m.group(1)))
        else:
            m = re.match(r"^(\d+)_(\d+)", chain)
            j.update(kind="sprite", ra=int(m.group(1)), rr=int(m.group(2))) if m else j.update(kind="other")
        return j

    def bs_record_images(self, r, every):
        """Loose PNGs of one record: its portraits (Up/Down, expressions, Censored) and its replacement sprite (+ _Cen)."""
        ix = getattr(self, "unc_index", None) or self.index; out = []
        fp = r.get("FlatPortrait")
        if isinstance(fp, int) and fp >= 0:
            for low in ("", "_Low"):
                for mood in ("", "_Hap", "_Ang"):
                    for cen in ("", "_Cen"):
                        for cif in D.CIF_CANDIDATES:
                            fr = ix.frames(f"{cif}_{fp}{low}{mood}{cen}")
                            if fr: out += fr if every else fr[:1]; break
        ra, rr = r.get("ReplaceTextureArchive"), r.get("ReplaceTextureRecord")
        if isinstance(ra, int) and isinstance(rr, int) and ra > 0:
            for cen in ("", "_Cen"):
                fr = ix.frames(f"{ra:03d}_{rr}{cen}")
                out += fr if every else fr[:1]
        return out

    def bs_gender(self, r):
        """0 male / 1 female / None unknown: the record's Gender, else the replaced vanilla flat's (FLATS.CFG; FlatReplacer
        keeps the vanilla gender when Gender is missing or -1)."""
        g = r.get("Gender")
        if g in (0, 1): return g
        ta, tr = r.get("TextureArchive"), r.get("TextureRecord")
        if isinstance(ta, int) and isinstance(tr, int) and getattr(self, "a2", None) is not None and self.a2.ok:
            try: return self.a2.flat_gender(ta, tr)
            except Exception: return None
        return None

    def bs_scan_recs(self, recs, what):
        """Scan the pictures of these records (list of record dicts), skipping the genders that are unticked."""
        o = self.bs_opts(); paths = []; skipped = {0: 0, 1: 0}; unknown = 0
        want = {0: self.bs_male.get(), 1: self.bs_fem.get()}
        if not (want[0] or want[1]): return self.say("Tick Female and/or Male under Records in the scan settings first.")
        for r in recs:
            g = self.bs_gender(r)
            if g is None: unknown += 1
            elif not want[g]: skipped[g] += 1; continue
            paths += self.bs_record_images(r, o["all"])
        note = "; ".join(t for t in (f"{skipped[0]} male record(s) skipped" if skipped[0] else "",
                                     f"{skipped[1]} female record(s) skipped" if skipped[1] else "",
                                     f"{unknown} with unknown gender scanned" if unknown else "") if t)
        self.bs_skip_note = note
        if not paths: return self.say(f"{what}: no loose PNG portraits or sprites to scan" + (f" ({note})." if note else "."))
        self.bs_start(paths, what + (f" ({note})" if note else ""))

    def bs_scan_sel_recs(self):
        if self.fi is None: return self.say("Pick a JSON file and select records on the left first.")
        ris = [self.rmap[i] for i in self.rlb.curselection() if i < len(self.rmap)] or ([self.ri] if self.ri is not None else [])
        if not ris: return self.say("Select one or more records in the record list first.")
        self.bs_scan_record_ids(self.fi, ris)

    def bs_scan_record_ids(self, fi, ris):
        f = self.files[fi]; recs = [f.records[i] for i in ris if i < len(f.records)]
        names = ", ".join(str(r.get("Description") or f"record {i + 1}") for i, r in zip(ris, recs[:3])) + (f" +{len(recs) - 3}" if len(recs) > 3 else "")
        self.bs_scan_recs(recs, f"{len(recs)} record(s) in {f.name}: {names}")

    def bs_scan_selected(self):
        fis = [self.fmap[i] for i in self.flb.curselection() if i < len(self.fmap)] or ([self.fi] if self.fi is not None else [])
        if not fis: return self.say("Pick one or more JSON files on the left first.")
        self.bs_scan_files(fis)

    def bs_scan_files(self, fis):
        names = ", ".join(self.files[i].name for i in fis[:3]) + (f" +{len(fis) - 3}" if len(fis) > 3 else "")
        self.bs_scan_recs([r for fi in fis for r in self.files[fi].records], f"{len(fis)} file(s): {names}")

    def bs_scan_shown(self):
        paths = self.bm_paths()
        if not paths: return self.say("Nothing to scan: the Body page has no picture for this record.")
        self.bs_start(paths if self.bs_frames.get() == "all" else [paths[min(self.bm_fnum(), len(paths) - 1)]], Path(paths[0]).name)

    def bs_scan_paths(self, paths, every):
        paths = [p for p in paths if p]
        if not paths: return
        self.bs_start(paths if every else paths[:1], Path(paths[0]).name)

    def bs_start(self, paths, what):
        if self.bs_thread is not None and self.bs_thread.is_alive(): return self.say("A body scan is already running (Stop it first).")
        o = self.bs_opts()
        if not (o["masks"] or o["bsize"] or o["usize"] or o["cloth"] or o["outfit"]): return self.say("Nothing ticked to scan for (Body scan settings).")
        try: import onnxruntime  # noqa: F401
        except Exception:
            return messagebox.showerror("Body scan", "onnxruntime is missing. The exe includes it; when running from source: "
                                                     "pip install onnxruntime")
        need = self.bs_need(o); miss = BS.missing(need)
        if miss:
            mb = sum(BS.MODELS[k]["size"] for k in miss) / 1e6
            lst = "\n".join(f"- {BS.MODELS[k]['file']} ({BS.MODELS[k]['size'] / 1e6:.0f} MB, {BS.host(k)})" for k in miss)
            if not messagebox.askyesno("Body scan", f"The scan needs {len(miss)} model file(s), {mb:.0f} MB in all:\n{lst}\n\n"
                                       f"They are saved in\n{BS.model_dir()}\nand only downloaded once. (The models zip of the "
                                       "GitHub release, unpacked next to the exe, saves the GitHub part.)\n\nDownload now?"): return
        if not self.scan_on:
            if self._page != "body": self.show_page("body")
            self.toggle_scan(True)
        if self.bs_rows and not messagebox.askyesno("Body scan", "Forget the results of the last scan (not applied yet)?"): return
        import queue, threading
        jobs = [self.bs_parse(p) for p in dict.fromkeys(str(p) for p in paths)]
        jobs = [j for j in jobs if j["kind"] != "other"]
        self.bs_rows = []; self.bs_empty = ""; self.bs_draw(); self.bs_sum.config(text="")
        self.bs_jobs = jobs; self.bs_res = {}; self.bs_o = o; self.bs_what = what; self.bs_t0 = time.time()
        self.bs_q = queue.Queue(); self.bs_cancel = threading.Event()
        self.bs_thread = threading.Thread(target=self.bs_work, args=(jobs, o, miss, self.bs_q, self.bs_cancel), daemon=True)
        self.bs_thread.start(); self.bs_prog.config(text=f"Scanning {what}…"); self.cv.after(150, self.bs_poll)

    @staticmethod
    def bs_work(jobs, o, miss, q, cancel):
        """Background thread: download models, then detect + tag each picture. Only puts plain data on the queue."""
        try:
            for k in miss:
                BS.download(k, progress=lambda d, t, k=k: q.put(("dl", k, d, t)), cancel=cancel.is_set)
            sc = BS.Scanner(thresh=o["th"], pad=o["pad"])
            for i, j in enumerate(jobs):
                if cancel.is_set(): break
                q.put(("at", i))
                try:
                    with Image.open(j["path"]) as im0: im = im0.convert("RGBA")
                except Exception as ex:
                    q.put(("img", i, dict(error=str(ex)))); continue
                det = o["masks"] or (o["cloth"] and j["kind"] == "portrait" and j["low"])
                boxes = [b for b in sc.detect(im) if b[0] in o["parts"]] if det else []
                tag = (j["kind"] == "portrait" and (o["bsize"] or o["usize"] or (o["cloth"] and j["low"]))) or \
                      (o.get("outfit") and (j["kind"] == "sprite" or (j["kind"] == "portrait" and not j["low"])))
                scores = sc.scores(im) if tag else None
                mask = BM.from_boxes(im.size, boxes, art=im) if o["masks"] and boxes else None
                th = im.copy(); th.thumbnail((44, 44))
                q.put(("img", i, dict(boxes=boxes, scores=scores, mask=mask, size=im.size, thumb=th)))
            q.put(("done", cancel.is_set()))
        except Exception as ex:
            q.put(("err", f"{type(ex).__name__}: {ex}"))

    def bs_poll(self):
        q = self.bs_q
        if q is None: return
        end = None
        try:
            while True:
                m = q.get_nowait()
                if m[0] == "dl":
                    self.bs_prog.config(text=f"Downloading {BS.MODELS[m[1]]['file']}: {m[2] / 1e6:.0f} / {m[3] / 1e6:.0f} MB…")
                elif m[0] == "at":
                    j = self.bs_jobs[m[1]]
                    self.bs_prog.config(text=f"Scanning {m[1] + 1} / {len(self.bs_jobs)}: {Path(j['path']).name}")
                elif m[0] == "img": self.bs_res[m[1]] = m[2]
                else: end = m
        except Exception: pass
        if end is None: self.cv.after(150, self.bs_poll); return
        self.bs_q = None; self.bs_show_models()
        if end[0] == "err":
            self.bs_prog.config(text=f"Scan failed: {end[1]}")
            return messagebox.showerror("Body scan", f"The scan stopped:\n{end[1]}")
        try: self.bs_review(stopped=end[1])
        except Exception as ex:
            self.bs_prog.config(text=f"Review failed: {ex}"); messagebox.showerror("Body scan", f"Could not build the review:\n{ex}")

    def bs_stop(self):
        if self.bs_thread is not None and self.bs_thread.is_alive():
            self.bs_cancel.set(); self.bs_prog.config(text="Stopping after this picture…")
        else: self.say("No body scan running.")

    # review rows: dict(kind mask|size|cloth, on, title, detail, hand, thumb (PIL), job, ...)
    def bs_recs_for(self, j):
        """(file index, record) of every editable record that uses this picture."""
        out = []
        for i, f in enumerate(self.files):
            if getattr(f, "source", None) not in (None, "Patch"): continue
            for x in f.records:
                if j["kind"] == "portrait" and x.get("FlatPortrait") == j["fp"]: out.append((i, x))
                elif j["kind"] == "sprite" and x.get("ReplaceTextureArchive") == j["ra"] and x.get("ReplaceTextureRecord") == j["rr"]:
                    out.append((i, x))
        return out

    @staticmethod
    def bs_name(r):
        return str(r.get("Description") or r.get("Label") or f"portrait {r.get('FlatPortrait')}")

    def bs_review(self, stopped=False):
        o = self.bs_o; rows = []; found = nothing = errors = male = 0
        sizes = {}                     # FlatPortrait -> [scores]
        osp, opo = {}, {}              # outfit: (ra, rr, cen) / (fp, cen) -> [scores] from sprites and Up portraits
        for i, j in enumerate(self.bs_jobs):
            res = self.bs_res.get(i)
            if res is None: continue
            if res.get("error"): errors += 1; continue
            parts = sorted({b[0] for b in res["boxes"]}, key=self.BS_PARTS.index)
            if res.get("scores") is not None and not j["cen"] and j["kind"] == "portrait": sizes.setdefault(j["fp"], []).append(res["scores"])
            if res.get("scores") is not None and o.get("outfit"):
                if j["kind"] == "sprite": osp.setdefault((j["ra"], j["rr"], j["cen"]), []).append(res["scores"])
                elif j["kind"] == "portrait" and not j["low"]: opo.setdefault((j["fp"], j["cen"]), []).append(res["scores"])
            if o["masks"] or (o["cloth"] and j.get("low")):
                if parts: found += 1
                else: nothing += 1
            if o["masks"] and res.get("mask") is not None:
                tg = self.bs_recs_for(j)
                if tg:
                    so = BM.slot_of(j["stem"]); own = BM.slot_name(so[1], so[2])
                    cur = [x.get(so[0], {}).get(own) if isinstance(x.get(so[0]), dict) else None for _, x in tg]
                    hand = any(isinstance(c, dict) and c.get("By") == "hand" for c in cur)
                    c0 = next((c for c in cur if isinstance(c, dict)), None); now = BM.parts_in(BM.decode(c0)) if c0 else []
                    rows.append(dict(kind="mask", on=not hand, hand=hand, job=j, res=res, recs=tg,
                                     title=f"Mask: {', '.join(parts)}",
                                     detail=f"{Path(j['path']).name} ({len(tg)} record(s)); now: " +
                                            (f"{', '.join(now) or 'empty'} (painted by hand, kept unless ticked)" if hand else
                                             f"{', '.join(now) or 'empty'} (old scan, replaced)" if c0 else "none")))
            if o["cloth"] and j["kind"] == "portrait" and j["low"] and parts and res.get("scores") is not None:
                cl = BS.cloth_from(res["scores"]); mood = self.LT_MOODS[j["mood"]]
                key = "PortraitTagsCen" if j["cen"] else "PortraitTags"
                entry = {"Show": parts, "Clothing": {p: cl[p] for p in parts}}
                tg = self.bs_recs_for(j)
                if not tg: continue
                cur = [x.get(key, {}).get(mood) if isinstance(x.get(key), dict) else None for _, x in tg]
                if all(c == entry for c in cur): continue
                setn = sum(1 for c in cur if c)
                desc = ", ".join(f"{p} {cl[p]}" for p in parts)
                rows.append(dict(kind="cloth", on=setn == 0, hand=setn > 0, job=j, res=res, key=key, mood=mood, entry=entry, recs=tg,
                                 title=f"Down {mood}{' (Censored)' if j['cen'] else ''} tags: {desc}",
                                 detail=f"{self.bs_name(tg[0][1])} ({len(tg)} record(s)); now: " +
                                        (f"set on {setn} of {len(tg)} (by hand, kept unless ticked)" if setn else "not set")))
        # one size row per NPC (same sprite + portrait), from the best scores over all its portraits
        if o["bsize"] or o["usize"]:
            seen = set()
            for fp, sl in sizes.items():
                bsz, usz = BS.sizes_from(sl)
                if bsz is None: male += 1; continue
                for i, f in enumerate(self.files):
                    if getattr(f, "source", None) not in (None, "Patch"): continue
                    for x in f.records:
                        if x.get("FlatPortrait") != fp: continue
                        npc = (x.get("ReplaceTextureArchive"), x.get("ReplaceTextureRecord"), fp)
                        if npc in seen: continue
                        seen.add(npc); recs = [(i, x)] + self.npc_twins(x)
                        thumb = next((self.bs_res[k]["thumb"] for k, j in enumerate(self.bs_jobs)
                                      if j.get("fp") == fp and k in self.bs_res and "thumb" in self.bs_res[k]), None)
                        for g, want, on_ in (("Breast size", f"Breasts:{bsz}", o["bsize"]), ("Butt size", f"Butt:{usz}", o["usize"])):
                            if not on_: continue
                            cur = {group_tag(y, g) for _, y in recs}
                            if cur == {want}: continue
                            now = sorted(tag_show(g, c) for c in cur if c)
                            rows.append(dict(kind="size", on=not now, hand=bool(now), group=g, value=want, recs=recs, thumb=thumb,
                                             job=dict(kind="portrait", fp=fp, low=False, mood="", cen=False, frame=0, recs=recs),
                                             title=f"{g}: {tag_show(g, want)}",
                                             detail=f"{self.bs_name(x)} ({len(recs)} record(s)); now: " +
                                                    (f"{', '.join(now)} (set by hand, kept unless ticked)" if now else "-")))
        if o.get("outfit") and (osp or opo):
            seen = set()
            for i, f in enumerate(self.files):
                if getattr(f, "source", None) not in (None, "Patch"): continue
                for x in f.records:
                    ra, rr, fp = x.get("ReplaceTextureArchive"), x.get("ReplaceTextureRecord"), x.get("FlatPortrait")
                    for cen in (False, True):
                        if (ra, rr, fp, cen) in seen: continue
                        sl = osp.get((ra, rr, cen), []) + opo.get((fp, cen), [])
                        if not sl: continue
                        seen.add((ra, rr, fp, cen))
                        want = BS.outfit_from(sl)
                        if not want: continue
                        recs = [(i, x)] + self.npc_twins(x); key = "OutfitCen" if cen else "Outfit"
                        curs = [self.outfit_of(y.get(key)) for _, y in recs]
                        if all(c == want for c in curs): continue
                        hand = any(curs)
                        thumb = next((self.bs_res[k]["thumb"] for k, j in enumerate(self.bs_jobs) if k in self.bs_res
                                      and "thumb" in self.bs_res[k] and j["cen"] == cen and
                                      ((j["kind"] == "sprite" and (j["ra"], j["rr"]) == (ra, rr)) or (j["kind"] == "portrait" and j.get("fp") == fp))), None)
                        now = next((c for c in curs if c), None)
                        rows.append(dict(kind="outfit", on=not hand, hand=hand, key=key, value=want, recs=recs, thumb=thumb,
                                         job=dict(kind="sprite", ra=ra, rr=rr, low=False, mood="", cen=cen, frame=0, recs=recs),
                                         title=f"Outfit{' (Censored)' if cen else ''}: {self.outfit_text(want)}",
                                         detail=f"{self.bs_name(x)} ({len(recs)} record(s)); now: " +
                                                (f"{self.outfit_text(now)} (set by hand, kept unless ticked)" if now else "-")))
        n = len(self.bs_res); dt = time.time() - self.bs_t0
        kinds = {j["kind"] for j in self.bs_jobs}
        if rows: self.bs_empty = ""
        elif not found:
            self.bs_empty = (f"Nothing found in {n} picture(s): the detector saw no {' / '.join(p.lower() for p in o['parts'])} "
                             "(a lower Min score finds more, with more mistakes). Nothing to apply.")
        else:
            self.bs_empty = (f"Parts found in {found} picture(s), but nothing to change: every mask, tag and clothing value "
                             "already matches. Nothing to apply.")
        if not rows and kinds == {"sprite"}:
            self.bs_empty += "\n\nSprites only get masks and Outfit; Breast size, Butt size and Clothing come from portraits."
        if not rows: self.bs_empty += "\n\nThe Scan button on the Body page (lit while open) closes this panel."
        self.bs_rows = rows; self.bs_draw()
        self.bs_prog.config(text=(f"Stopped after {n} of {len(self.bs_jobs)} picture(s)" if stopped else f"Scanned {n} picture(s)")
                                 + f" in {dt:.0f} s ({self.bs_what}).")
        self.bs_sum.config(text=f"{found} with parts, {nothing} with nothing found" + (f", {errors} unreadable" if errors else "")
                                + (f", {male} male (no size tags)" if male else "") + f". {len(rows)} change(s) to review, "
                                f"{sum(r['on'] for r in rows)} ticked. Nothing is written until Apply.")
        self.cv.after(60, self.bs_relabel)

    def bs_relabel(self):
        """Draw the panel's text lines again once their new size is laid out (a label that grows can keep a blank image)."""
        for lb in (self.bs_models, self.bs_prog, self.bs_sum):
            try: lb.render()
            except Exception: pass

    def bs_draw(self):
        cv = getattr(self, "bs_cv", None)
        if cv is None: return
        cv.delete("all"); w = max(200, cv.winfo_width() - 6)
        self._bs_photos = []; self._bs_ys = []
        if not self.bs_rows:
            t = getattr(self, "bs_empty", "") or ("Scan results show here. Nothing is written until Apply ticked.\n\n"
                                                  "The Scan button on the Body page (lit while open) closes this panel.")
            cv.create_text(8, 8, anchor="nw", text=t, fill=FG if getattr(self, "bs_empty", "") else DIM, width=w - 16)
            cv.config(scrollregion=(0, 0, w, 40)); return
        y = 2
        for n, r in enumerate(self.bs_rows):
            bg = cv.create_rectangle(0, y, w + 10, y + 1, fill="#25201a" if n % 2 else BG, width=0)
            t = cv.create_text(76, y + 3, anchor="nw", text=r["title"], fill=WARN_SOFT if r["hand"] else FG, width=w - 80,
                               font=("TkDefaultFont", 9, "bold"))
            d = cv.create_text(76, cv.bbox(t)[3] + 1, anchor="nw", text=r["detail"], fill=DIM, width=w - 80, font=("TkDefaultFont", 8))
            h = max(self.BS_ROW_H, cv.bbox(d)[3] - y + 4); cy = y + h // 2
            cv.coords(bg, 0, y, w + 10, y + h); cv.tag_lower(bg)
            cv.create_rectangle(6, cy - 7, 20, cy + 7, outline=FG, width=1)
            if r["on"]: cv.create_text(13, cy, text="✔", fill=WARN_SOFT, font=("TkDefaultFont", 10, "bold"))
            th = r.get("thumb") or (r.get("res") or {}).get("thumb")
            if th is not None:
                im = th
                if r["kind"] == "mask":
                    im = th.copy(); im.alpha_composite(BM.overlay(r["res"]["mask"], im.size, 110))
                ph = ImageTk.PhotoImage(im); self._bs_photos.append(ph)
                cv.create_image(48, cy, image=ph)
            self._bs_ys.append((y, y + h)); y += h
        cv.config(scrollregion=(0, 0, w, y + 4))

    def bs_click(self, e):
        y = self.bs_cv.canvasy(e.y)
        n = next((k for k, (a, b) in enumerate(getattr(self, "_bs_ys", [])) if a <= y < b), None)
        if n is None or n >= len(self.bs_rows): return
        r = self.bs_rows[n]
        if e.x < 26:
            r["on"] = not r["on"]; self.bs_draw(); self.bs_count()
        else: self.bs_open(r)

    def bs_count(self):
        t = self.bs_sum.cget("text"); tk_ = sum(r["on"] for r in self.bs_rows)
        self.bs_sum.config(text=re.sub(r"\d+ ticked", f"{tk_} ticked", t))

    def bs_tick_all(self, on):
        for r in self.bs_rows: r["on"] = on
        self.bs_draw(); self.bs_count()

    def bs_open(self, r):
        """Show the row's picture on the Body page: its record, Up/Down + expression, Censored view, portrait or sprite."""
        j = r["job"]; recs = r.get("recs") or self.bs_recs_for(j)
        if not recs: return self.say("No editable record uses this picture.")
        fi, x = next(((i, y) for i, y in recs if i == self.fi), recs[0])
        self.select_file(fi)
        ri = next((k for k, y in enumerate(self.files[fi].records) if y is x), None)
        if ri is not None: self.select_rec(ri)
        if bool(j.get("cen")) != self.cen_portrait.get(): self.toggle_cen_portrait()
        tgt = "sprite" if j["kind"] == "sprite" else "portrait"
        if self.bm_target.get() != tgt: self.bm_target.set(tgt); self.bm_target_set()
        if tgt == "portrait": self.pick_variant(bool(j.get("low")), j.get("mood", ""))
        if self._page != "body": self.show_page("body")
        if j.get("frame"):
            self.bm_pf.set(True); self.bm_pf_set(); self._bm_fnum = j["frame"]; self.bm_unfreeze(); self.bm_freeze(); self.bm_show_info()
        self.say(f"Showing {Path(j['path']).name if 'path' in j else self.bs_name(x)} on the Body page"
                 + (" (the scan's mask is saved when you Apply)." if r["kind"] == "mask" else "."))

    def bs_apply(self):
        rows = [r for r in self.bs_rows if r["on"]]
        if not rows: return self.say("No ticked rows to apply.")
        nm = sum(1 for r in rows if r["kind"] == "mask"); nt = len(rows) - nm
        with self.busy("Applying the scan results…", tasks=[t for t, n in (("Body masks", nm), ("Tags", nt)) if n] + ["Refreshing the lists"]) as B:
            fis = {i for r in rows for i, _ in r["recs"]}
            if fis: self.snap(fi=sorted(fis))
            nmask = nrec = km = kt = 0
            for r in rows:
                if r["kind"] == "mask":
                    if self.bm_write(r["job"]["path"], r["res"]["mask"], by="scan", snap=False, refresh=False): nmask += 1
                    km += 1; B.step("Body masks", km, nm, Path(r["job"]["path"]).name)
                    continue
                if r["kind"] == "size":
                    for i, x in r["recs"]:
                        if group_tag(x, r["group"]) != r["value"]: set_group_tag(x, r["group"], r["value"]); self.files[i].dirty = True; nrec += 1
                elif r["kind"] == "outfit":
                    vals = {k: r["value"].get(k) for k in OUTFIT_KEYS}
                    for i, x in r["recs"]:
                        if self.outfit_of(x.get(r["key"])) != r["value"]: self.set_look_vals(x, r["key"], vals); self.files[i].dirty = True; nrec += 1
                elif r["kind"] == "cloth":
                    for i, x in r["recs"]:
                        t = json.loads(json.dumps(x.get(r["key"]))) if isinstance(x.get(r["key"]), dict) else {}
                        if t.get(r["mood"]) == r["entry"]: continue
                        t[r["mood"]] = json.loads(json.dumps(r["entry"])); N.set_field(x, r["key"], t); self.files[i].dirty = True; nrec += 1
                kt += 1; B.step("Tags", kt, nt)
            self.bs_rows = [r for r in self.bs_rows if not r["on"]]
            if not self.bs_rows: self.bs_empty = ("Applied: masks and tags are in the records now (Save to keep them, Ctrl+Z undoes it).\n\n"
                                                  "The Scan button on the Body page (lit while open) closes this panel.")
            self.bs_draw(); self.bs_count()
            self._iss_cache = {}; self.fill_files()
            try:
                if self.cur() is not None: self.load_fields(self.cur())
                self._lt_vis = None; self.lt_show()
            except Exception: pass
            self._bm_ver = getattr(self, "_bm_ver", 0) + 1; self._bm_last = None; self._bm_info_for = 0; self.bm_tick()
            B.done("Refreshing the lists")
        self.say(f"Applied: {nmask} mask(s) and {nrec} tag change(s) written to the records. Save to keep them (Ctrl+Z undoes it).")

    def bs_discard(self):
        if not self.bs_rows: return self.say("No scan results to discard.")
        n = len(self.bs_rows); self.bs_rows = []; self.bs_empty = ""; self.bs_draw(); self.bs_sum.config(text="")
        self.say(f"Discarded {n} scan result(s); nothing was written.")

    def pick_variant(self, low, mood):
        if low and self.pf_on.get() and not self.has_low():
            return self.say("This NPC has no lower portrait, so it has no lower portrait spot.")
        self.low.set(low); self.mood.set(mood); self.refresh_preview()

    # portrait settings keys: the censored portrait set keeps its own spots / mouth / tags (same shape, "Cen" suffix)
    @property
    def K_PF(self): return "PortraitFocusCen" if self.cen_portrait.get() else "PortraitFocus"
    @property
    def K_MO(self): return "MouthOverlayCen" if self.cen_portrait.get() else "MouthOverlay"
    @property
    def K_PT(self): return "PortraitTagsCen" if self.cen_portrait.get() else "PortraitTags"

    PF_ANGLES = ("None", "Skew", "Level")

    def pf_angle(self, r, part):
        pend = getattr(self, "_pf_angle_tmp", {}).get(part)
        if pend: return pend
        d = r.get(self.K_PF) if isinstance(r.get(self.K_PF), dict) else {}
        a = (d.get(part) or {}).get("Angle") if isinstance(d.get(part), dict) else None
        return a if a in self.PF_ANGLES else "None"

    def pf_angle_cycle(self):
        r = self.cur()
        if r is None or not self.pf_on.get(): return self.say("Open the Spots page first.")
        part = self.pf_part(); a = self.pf_angle(r, part)
        if self.pf_view(r, part) != "Front":
            return self.say("Angle has no effect while View is not Front (the view setting decides the camera).")
        self._pf_angle_tmp = {part: self.PF_ANGLES[(self.PF_ANGLES.index(a) + 1) % 3]}
        try: self.pf_commit(part)
        finally: self._pf_angle_tmp = {}
        self.pf_angle_show()

    def pf_angle_show(self):
        r = self.cur(); a = self.pf_angle(r, self.pf_part()) if r is not None else "None"
        t = "Angle: n/a" if r is not None and self.pf_view(r, self.pf_part()) != "Front" else f"Angle: {a}"
        if getattr(self, "_pf_angle_txt", None) != t:
            self._pf_angle_txt = t
            try:
                img, w, h = btn_face(t, False, 12); self.pf_angle_btn.config(image=img, width=w, height=h)
            except Exception: self.pf_angle_btn.config(text=t)

    PF_ANCHORS = ("None", "Left", "Right", "Top", "Bottom", "Dynamic", "DynamicFollow")   # Left/Right only for solid-sided portraits

    def pf_solid(self, fp, part):
        """True when the portrait's frame 0 has a solid side: opaque pixels (alpha >= 128) in the outermost pixel column
        on at least 2% of the height, on either side (anywhere, e.g. only the top)."""
        if not isinstance(fp, int): return False
        key = (fp, part); cache = self.__dict__.setdefault("_pf_solid_c", {})
        if key in cache: return cache[key]
        res = False
        try:
            for cif in D.CIF_CANDIDATES:
                fr = self.res.ix.frames(f"{cif}_{fp}{'_Low' if part == 'Lower' else ''}")
                if not fr: continue
                im = D.open_rgba(fr[0])
                if im is None: break
                a_ = im.getchannel("A"); w, h = im.size
                cnt = [sum(1 for y in range(h) if a_.getpixel((x, y)) >= 128) / h for x in (0, w - 1)]
                res = max(cnt) >= 0.02
                break
        except Exception: res = False
        cache[key] = res; return res

    def pf_anchor(self, r, part):
        pend = getattr(self, "_pf_anchor_tmp", {}).get(part)
        if pend: return pend
        d = r.get(self.K_PF) if isinstance(r.get(self.K_PF), dict) else {}
        a = (d.get(part) or {}).get("Anchor") if isinstance(d.get(part), dict) else None
        return a if a in self.PF_ANCHORS else "None"

    def pf_anchor_cycle(self):
        r = self.cur()
        if r is None or not self.pf_on.get(): return self.say("Open the Spots page first.")
        part = self.pf_part()
        opts = self.PF_ANCHORS if self.pf_solid(r.get("FlatPortrait"), part) else ("None", "Top", "Bottom", "Dynamic", "DynamicFollow")
        a = self.pf_anchor(r, part); i = opts.index(a) if a in opts else 0
        self._pf_anchor_tmp = {part: opts[(i + 1) % len(opts)]}
        try: self.pf_commit(part)
        finally: self._pf_anchor_tmp = {}
        self.pf_anchor_show()

    def pf_anchor_show(self):
        r = self.cur(); part = self.pf_part()
        t = f"Anchor: {self.pf_anchor(r, part)}" if r is not None else "Anchor: None"
        if getattr(self, "_pf_anchor_txt", None) != t:
            self._pf_anchor_txt = t
            try:
                img, w, h = btn_face(t, False, 12); self.pf_anchor_btn.config(image=img, width=w, height=h)
            except Exception: self.pf_anchor_btn.config(text=t)

    PF_VIEWS = ("Front", "Above", "Below", "Left", "Right")

    def pf_view(self, r, part):
        pend = getattr(self, "_pf_view_tmp", {}).get(part)
        if pend: return pend
        d = r.get(self.K_PF) if isinstance(r.get(self.K_PF), dict) else {}
        v = (d.get(part) or {}).get("Viewpoint") if isinstance(d.get(part), dict) else None
        return v if v in self.PF_VIEWS else "Front"

    PF_VIEW_CYCLE = ("Front", "Above", "Below", "Side")

    def pf_view_cycle(self):
        r = self.cur()
        if r is None or not self.pf_on.get(): return self.say("Open the Spots page first.")
        part = self.pf_part(); v = self.pf_view(r, part)
        cur = "Side" if v in ("Left", "Right") else v
        nxt = self.PF_VIEW_CYCLE[(self.PF_VIEW_CYCLE.index(cur) + 1) % len(self.PF_VIEW_CYCLE)]
        self._pf_view_tmp = {part: "Left" if nxt == "Side" else nxt}
        try: self.pf_commit(part)
        finally: self._pf_view_tmp = {}
        self.pf_view_show(); self.pf_angle_show()

    def pf_vangle(self, r, part):
        pend = getattr(self, "_pf_vang_tmp", {}).get(part)
        if pend is not None: return pend
        d = r.get(self.K_PF) if isinstance(r.get(self.K_PF), dict) else {}
        v = (d.get(part) or {}).get("ViewAngle", 90) if isinstance(d.get(part), dict) else 90
        try: return int(round(min(max(float(v), 0.0), 180.0)))
        except (TypeError, ValueError): return 90

    def pf_side_flip(self):
        r = self.cur()
        if r is None: return
        part = self.pf_part(); v = self.pf_view(r, part)
        if v not in ("Left", "Right"): return
        self._pf_view_tmp = {part: "Right" if v == "Left" else "Left"}
        try: self.pf_commit(part)
        finally: self._pf_view_tmp = {}
        self.pf_view_show()

    def pf_side_set(self):
        r = self.cur()
        if r is None or self.pf_view(r, self.pf_part()) not in ("Left", "Right"): return
        part = self.pf_part(); self._pf_vang_tmp = {part: int(self.pf_vang.get())}
        try: self.pf_commit(part)
        finally: self._pf_vang_tmp = {}

    def pf_view_show(self):
        r = self.cur(); v = self.pf_view(r, self.pf_part()) if r is not None else "Front"
        side = v in ("Left", "Right")
        t = f"View: {'Side' if side else v}"
        if getattr(self, "_pf_view_txt", None) != t:
            self._pf_view_txt = t
            try:
                img, w, h = btn_face(t, False, 12); self.pf_view_btn.config(image=img, width=w, height=h)
            except Exception: self.pf_view_btn.config(text=t)
        if side != getattr(self, "_pf_side_vis", False):
            self._pf_side_vis = side; self.cv.after_idle(self.repaint)
        if side:
            self._pf_side_row.grid()
            st = f"Side: {v}"
            if getattr(self, "_pf_side_txt", None) != st:
                self._pf_side_txt = st
                try:
                    img, w, h = btn_face(st, False, 12); self.pf_side_btn.config(image=img, width=w, height=h)
                except Exception: self.pf_side_btn.config(text=st)
            a = self.pf_vangle(r, self.pf_part())
            if self.pf_vang.get() != a: self.pf_vang.set(a)
        else:
            self._pf_side_row.grid_remove()

    LT_SHOW = ("Breasts", "Butt", "Crotch")
    LT_CLOTH = ("", "Clothed", "Skimpy", "Exposed", "Not clothed", "Covering")
    LT_MOODS = {"": "Neutral", "_Hap": "Happy", "_Ang": "Angry"}

    def lt_get(self, r):
        """{part: clothing ("" = not set)} of the current Down expression; older files (Show + one Clothing) give that
        clothing to every shown part."""
        t = r.get(self.K_PT) if isinstance(r.get(self.K_PT), dict) else {}
        e = t.get(self.LT_MOODS.get(self.mood.get(), "Neutral"))
        e = e if isinstance(e, dict) else {}
        norm = lambda v: next((c for c in self.LT_CLOTH if c and isinstance(v, str) and c.lower() == v.lower()), "")
        show = [p_ for x in (e.get("Show") or []) if isinstance(x, str)
                for p_ in self.LT_SHOW if p_.lower() == x.lower()] if isinstance(e.get("Show"), list) else []
        cl = e.get("Clothing")
        if isinstance(cl, dict):
            cd = {p_: norm(v) for k, v in cl.items() if isinstance(k, str) for p_ in self.LT_SHOW if p_.lower() == k.lower()}
            return {k: cd.get(k, "") for k in show}
        return {k: norm(cl) for k in show}

    def lt_show(self):
        r = self.cur()
        on = r is not None and self.low.get() and self.has_low(r.get("FlatPortrait"))
        if on != getattr(self, "_lt_vis", None):
            self._lt_vis = on
            if on: self._lt_hint.pack_forget(); self._lt_row.pack(anchor="w")
            else: self._lt_row.pack_forget(); self._lt_hint.pack(anchor="w")
            self.cv.after_idle(self.repaint)
        if not on: return
        parts = self.lt_get(r); txt = self.__dict__.setdefault("_lt_txts", {})
        for k, v in self.lt_vars.items():
            if v.get() != (k in parts): v.set(k in parts)
            t = parts.get(k) or "Clothing?"
            if txt.get(k) != t:
                txt[k] = t
                try:
                    img, w, h = btn_face(t, False, 12); self.lt_btns[k].config(image=img, width=w, height=h)
                except Exception: self.lt_btns[k].config(text=t)

    def lt_set(self, part=None, cloth=None):
        r = self.cur()
        if r is None or not self.low.get(): return
        old = self.lt_get(r)
        if part is not None: self.lt_vars[part].set(True)
        parts = {k: (cloth if k == part and cloth is not None else old.get(k, "")) for k in self.LT_SHOW if self.lt_vars[k].get()}
        tags = json.loads(json.dumps(r.get(self.K_PT))) if isinstance(r.get(self.K_PT), dict) else {}
        mood = self.LT_MOODS.get(self.mood.get(), "Neutral")
        if parts:
            e = {"Show": list(parts)}
            cd = {k: v for k, v in parts.items() if v}
            if cd: e["Clothing"] = cd
            tags[mood] = e
        else: tags.pop(mood, None)
        sig = (r.get("ReplaceTextureArchive"), r.get("ReplaceTextureRecord"), r.get("FlatPortrait"))
        hits = [(i, x) for i, f in enumerate(self.files) if getattr(f, "source", None) in (None, "Patch") for x in f.records
                if (x.get("ReplaceTextureArchive"), x.get("ReplaceTextureRecord"), x.get("FlatPortrait")) == sig]
        if not any(x is r for _, x in hits): hits.append((self.fi, r))
        self.snap(fi=sorted({i for i, _ in hits}))
        for i, x in hits:
            if tags: N.set_field(x, self.K_PT, json.loads(json.dumps(tags)))
            else: x.pop(self.K_PT, None)
            self.files[i].dirty = True
        self.fill_files()
        try:
            extra = {k: v for k, v in r.items() if k not in SPEC_KEYS}
            self.extra.delete("1.0", "end"); self.extra.insert("1.0", json.dumps(extra, ensure_ascii=False) if extra else "")
        except Exception: pass
        self.lt_show()
        desc = ", ".join(f"{k} {v or '(clothing not set)'}" for k, v in parts.items()) or "no part"
        self.say(f"Down {mood} tags: {desc}"
                 + (f" (also on {len(hits) - 1} other record(s) with the same sprite + portrait)" if len(hits) > 1 else "") + ". Save to keep it.")

    def lt_cloth_cycle(self, part):
        r = self.cur()
        if r is None or not self.low.get(): return
        cl = self.lt_get(r).get(part, "")
        self.lt_set(part=part, cloth=self.LT_CLOTH[(self.LT_CLOTH.index(cl) + 1) % len(self.LT_CLOTH)])

    # ---------- mouth overlay (MouthOverlay): lip-sync mouth placed on the portrait, looping through the shapes
    MO_SHAPES = ("P B M", "K S T EE", "EH AE", "AA", "AO ER", "UW OW W", "F V", "L")     # Rhubarb A..H
    MO_DEF = (0.5, 0.5, 0.12)

    def mo_default(self):
        """Where a newly switched-on mouth starts: the centre of the portrait, or with the enlarged portrait zoomed in,
        the centre of the part you can see (sized to fit it)."""
        P = self.bigP
        if getattr(self, "_bigk", None) == "repl" and P.zrect and P.clip:
            l, t, w, h = P.zrect; c0, c1, c2, c3 = P.clip
            x0, y0, x1, y1 = max(l, c0), max(t, c1), min(l + w, c2), min(t + h, c3)
            if x1 > x0 and y1 > y0:
                X, Y = ((x0 + x1) / 2 - l) / w, ((y0 + y1) / 2 - t) / h
                return round(X, 4), round(Y, 4), round(min(self.MO_DEF[2], (y1 - y0) / h * 0.3), 4)
        return self.MO_DEF

    def mo_imgs(self):
        if getattr(self, "_mo_src", None) is None:
            self._mo_src = []
            for n in self.MO_SHAPES:
                try: self._mo_src.append(Image.open(SRC / "mouth" / f"{n}.png").convert("RGBA"))
                except Exception: pass
        return self._mo_src

    def mo_key(self):
        """(part, mood) of the portrait shown on the right: Up/Down + Neutral/Happy/Angry."""
        r = self.cur()
        low = self.low.get() and r is not None and self.has_low(r.get("FlatPortrait"))
        return ("Lower" if low else "Upper"), self.LT_MOODS.get(self.mood.get(), "Neutral")

    def mo_entry(self, r):
        d = r.get(self.K_MO) if isinstance(r.get(self.K_MO), dict) else {}
        part, mood = self.mo_key()
        pd = next((v for k, v in d.items() if isinstance(k, str) and k.lower() == part.lower() and isinstance(v, dict)), {})
        return next((v for k, v in pd.items() if isinstance(k, str) and k.lower() == mood.lower() and isinstance(v, dict)), None)

    def mo_vals(self, e, fnum):
        """(X, Y, Size, Rotation) for file frame fnum (None = base)."""
        num = lambda v, d: float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else d
        X, Y, S, R = num(e.get("X"), self.MO_DEF[0]), num(e.get("Y"), self.MO_DEF[1]), num(e.get("Size"), self.MO_DEF[2]), num(e.get("Rotation"), 0.0)
        fr = e.get("Frames") if isinstance(e.get("Frames"), dict) else {}
        o = fr.get(str(fnum)) if fnum is not None else None
        if isinstance(o, dict):
            X, Y, S, R = num(o.get("X"), X), num(o.get("Y"), Y), num(o.get("Size"), S), num(o.get("Rotation"), R)
        return X, Y, S, R

    def mo_files(self):
        """File frame numbers of the shown portrait in play order (loopFrames json applied), and their PIL frames by number."""
        r = self.cur(); fp = r.get("FlatPortrait") if r else None
        if not isinstance(fp, int): return [], {}
        part, _ = self.mo_key(); suf = ("_Low" if part == "Lower" else "") + self.mood.get()
        for cif in D.CIF_CANDIDATES:
            paths = self.res.ix.frames(f"{cif}_{fp}{suf}")
            if not paths: continue
            order = list(range(len(paths))); cfg = self.res.ix.get(f"{cif}_{fp}{suf}-0", ".json")
            if cfg:
                try:
                    lf = [i for i in json.loads(Path(cfg).read_text("utf-8-sig")).get("loopFrames") or [] if 0 <= i < len(paths)]
                    if lf: order = lf
                except Exception: pass
            return order, paths
        return [], {}

    def mo_target(self):
        return self.bigP if getattr(self, "_bigk", None) == "repl" else self.views["repl"]["portrait"]

    def mo_toggle(self):
        on = self.mo_on.get()
        if not on: self.mo_pf.set(False); self.mo_unfreeze()
        self._lt_vis = None; self.lt_show(); self.pf_view_show(); self.mo_sync(); self.cv.after_idle(self.repaint)

    def mo_peers(self, r):
        """(file index, record) of every editable record sharing r's FlatPortrait; the game keys MouthOverlay by portrait."""
        fp = r.get("FlatPortrait")
        if isinstance(fp, int) and fp >= 0:
            key = lambda x: x.get("FlatPortrait") == fp
        else:
            sig = (r.get("ReplaceTextureArchive"), r.get("ReplaceTextureRecord"), fp)
            key = lambda x: (x.get("ReplaceTextureArchive"), x.get("ReplaceTextureRecord"), x.get("FlatPortrait")) == sig
        hits = [(i, x) for i, f in enumerate(self.files) if getattr(f, "source", None) in (None, "Patch")
                for x in f.records if key(x)]
        if not any(x is r for _, x in hits): hits.append((self.fi, r))
        return hits

    def mo_sync(self):
        """Refresh the row (tick box, frame label) for the shown portrait; called when the record or variant changes."""
        r = self.cur()
        if not self.mo_on.get() or r is None:
            self.mo_hide(); return
        e = self.mo_entry(r); self.mo_has.set(e is not None)
        if (id(r), r.get("FlatPortrait")) != getattr(self, "_mo_warned", None):
            self._mo_warned = (id(r), r.get("FlatPortrait"))
            mine = json.dumps(r.get(self.K_MO), sort_keys=True)
            odd = [x for _, x in self.mo_peers(r) if json.dumps(x.get(self.K_MO), sort_keys=True) != mine]
            if odd:
                self.say(f"Warning: {len(odd)} other record(s) with portrait {r.get('FlatPortrait')} have a different mouth "
                         "placement; the game uses one per portrait. Any change here is copied to all of them.")
        order, paths = self.mo_files(); self._mo_order, self._mo_paths = order, paths
        if self.mo_pf.get():
            if not paths: self.mo_pf.set(False); self.mo_unfreeze()
            else:
                self._mo_fnum = min(getattr(self, "_mo_fnum", 0), len(paths) - 1); self.mo_freeze()
        self.mo_flab.config(text=f"frame {self._mo_fnum} of 0-{len(paths) - 1}" if self.mo_pf.get() and paths
                            else f"{len(paths)} frame(s)")
        self._mo_last = None
        self.mo_rot_show()

    def mo_freeze(self):
        """Per frame: show only the chosen file frame on the replacement portrait (and the enlarged one)."""
        try: im = D.open_rgba(self._mo_paths[self._mo_fnum])
        except Exception: im = None
        if im is None: return
        P = self.views["repl"]["portrait"]          # the enlarged portrait copies its frames from this one
        if getattr(P, "_mo_frozen", None) is None or P.frames is not P._mo_frozen: P._mo_keep = P.frames
        P._mo_frozen = [im]; P.frames = P._mo_frozen; P._cache = {}; P._comp = {}; P._last = None; P.draw(force=True)

    def mo_unfreeze(self):
        P = self.views["repl"]["portrait"]
        if getattr(P, "_mo_frozen", None) is not None and P.frames is P._mo_frozen:   # not replaced by a new record meanwhile
            P.frames = P._mo_keep; P._cache = {}; P._last = None; P.draw(force=True)
        P._mo_frozen = None

    def mo_pf_set(self):
        if self.mo_pf.get():
            if not getattr(self, "_mo_paths", None): self.mo_pf.set(False); return self.say("No portrait frames found for this portrait.")
            self._mo_fnum = 0; self.mo_freeze()
        else: self.mo_unfreeze()
        self.mo_sync()

    def mo_step(self, d):
        if not self.mo_pf.get():
            self.mo_pf.set(True); self.mo_pf_set(); return
        n = len(self._mo_paths)
        if n: self._mo_fnum = (self._mo_fnum + d) % n; self.mo_unfreeze(); self.mo_freeze(); self.mo_sync()

    def mo_cur_fnum(self):
        """File frame number shown right now (None when it can't be told)."""
        if self.mo_pf.get(): return getattr(self, "_mo_fnum", 0)
        P = self.mo_target(); order = getattr(self, "_mo_order", [])
        if not order or not P.frames or P.override: return None
        i = int((time.perf_counter() - P.t0) / P.ft) % len(P.frames)
        return order[i] if i < len(order) else None

    def mo_write(self, fn, msg=None):
        """fn(dict MouthOverlay-copy, part, mood) changes it; written to every record with the same FlatPortrait (the game reads it per portrait)."""
        r = self.cur()
        if r is None: return
        mo = json.loads(json.dumps(r.get(self.K_MO))) if isinstance(r.get(self.K_MO), dict) else {}
        part, mood = self.mo_key(); fn(mo, part, mood)
        for k in [k for k, v in mo.items() if not v]: mo.pop(k)
        hits = self.mo_peers(r)
        self.snap(tag="mouth", fi=sorted({i for i, _ in hits}))
        for i, x in hits:
            if mo: N.set_field(x, self.K_MO, json.loads(json.dumps(mo)))
            else: x.pop(self.K_MO, None)
            self.files[i].dirty = True
        self.fill_files()
        try:
            extra = {k: v for k, v in r.items() if k not in SPEC_KEYS}
            self.extra.delete("1.0", "end"); self.extra.insert("1.0", json.dumps(extra, ensure_ascii=False) if extra else "")
        except Exception: pass
        self._mo_last = None
        if msg: self.say(msg + (f" (also on {len(hits) - 1} other record(s) with the same portrait)" if len(hits) > 1 else "") + ". Save to keep it.")

    def mo_has_set(self):
        part, mood = self.mo_key(); on = self.mo_has.get()
        def f(mo, part, mood):
            pd = mo.setdefault(part, {})
            if on:
                if mood not in pd: pd[mood] = dict(zip(("X", "Y", "Size"), self.mo_default()))
            else: pd.pop(mood, None)
        self.mo_write(f, f"Mouth {'on' if on else 'off'} for the {part.lower()} {mood.lower()} portrait")

    def mo_set_vals(self, X, Y, S, R, tag=None):
        fnum = self._mo_fnum if self.mo_pf.get() else None
        X, Y, S = min(max(X, -0.5), 1.5), min(max(Y, -0.5), 1.5), min(max(S, 0.01), 2.0); R = ((R + 180) % 360) - 180
        v = {"X": round(X, 4), "Y": round(Y, 4), "Size": round(S, 4)}
        if abs(R) > 0.05: v["Rotation"] = round(R, 1)
        def f(mo, part, mood):
            e = mo.setdefault(part, {}).setdefault(mood, dict(zip(("X", "Y", "Size"), self.MO_DEF)))
            if fnum is None:
                fr = e.get("Frames"); e.clear(); e.update(v)
                if fr: e["Frames"] = fr
            else:
                e.setdefault("Frames", {})[str(fnum)] = v
                e["Frames"] = dict(sorted(e["Frames"].items(), key=lambda kv: int(kv[0]) if kv[0].isdigit() else 0))
        self.mo_has.set(True)
        self.mo_write(f, f"Mouth {'frame ' + str(fnum) if fnum is not None else 'base'}: X {X:.3f}, Y {Y:.3f}, Size {S:.3f}"
                      + (f", roll {R:+.0f} degrees" if abs(R) > 0.05 else ""))
        self.mo_rot_show()

    def mo_rotate(self, d):
        """d = -1/+1: roll by 1 degree (10 with Shift); 0: reset; None: take the slider value."""
        r = self.cur(); en = self.mo_entry(r) if r is not None else None
        if en is None: return self.say("Turn the mouth on for this portrait first.")
        X, Y, S, rot = self.mo_vals(en, getattr(self, "_mo_fnum", 0) if self.mo_pf.get() else None)
        if d is None: rot = float(self.mo_rot.get())
        elif d == 0: rot = 0.0
        else: rot += d * (10 if getattr(self, "_mo_shift", False) else 1)
        self._mo_shift = False
        self.mo_set_vals(X, Y, S, rot)

    def mo_copy_to(self, target):
        """Copy the shown portrait's mouth entry to other moods of the same part (target = tuple of moods, None = all
        others) or to the other part ("part"). Existing targets need a second click within 4 s."""
        r = self.cur(); en = self.mo_entry(r) if r is not None else None
        if en is None: return self.say("Turn the mouth on for this portrait first.")
        part, mood = self.mo_key()
        if target == "part":
            if not self.has_low(r.get("FlatPortrait")): return self.say("This NPC has no Down portrait to copy to.")
            dst = [("Lower" if part == "Upper" else "Upper", mood)]
        else:
            dst = [(part, m) for m in (target or ("Neutral", "Happy", "Angry")) if m != mood]
        if not dst: return self.say("That is the expression you are on.")
        d = r.get(self.K_MO) if isinstance(r.get(self.K_MO), dict) else {}
        has = lambda p_, m_: any(isinstance(k, str) and k.lower() == p_.lower() and isinstance(v, dict) and
                                 any(isinstance(k2, str) and k2.lower() == m_.lower() for k2 in v) for k, v in d.items())
        taken = [f"{'Up' if p_ == 'Upper' else 'Down'} {m_}" for p_, m_ in dst if has(p_, m_)]
        key = (id(r), part, mood, str(target)); now = time.perf_counter()
        last = getattr(self, "_mo_cp_arm", None)
        if taken and not (last and last[0] == key and now - last[1] < 4):
            self._mo_cp_arm = (key, now)
            return self.say(f"{', '.join(taken)} already {'has' if len(taken) == 1 else 'have'} a mouth placement. "
                            "Click again within 4 s to overwrite.")
        self._mo_cp_arm = None
        src = json.loads(json.dumps(en))
        def f(mo, _p, _m):
            for p_, m_ in dst:
                pd = mo.setdefault(p_, {})
                for k in [k for k in pd if isinstance(k, str) and k.lower() == m_.lower()]: pd.pop(k)
                pd[m_] = json.loads(json.dumps(src))
        names = ", ".join(f"{'Up' if p_ == 'Upper' else 'Down'} {m_}" for p_, m_ in dst)
        self.mo_write(f, f"Mouth copied to {names}")

    def mo_rot_show(self):
        r = self.cur(); en = self.mo_entry(r) if r is not None else None
        rot = self.mo_vals(en, getattr(self, "_mo_fnum", 0) if self.mo_pf.get() else None)[3] if en is not None else 0.0
        if abs(self.mo_rot.get() - rot) > 0.01 or getattr(self, "_mo_rtxt", None) is None:
            self.mo_rot.set(round(rot)); self._mo_rtxt = f"Roll: {rot:+.0f} deg" if rot else "Roll: 0 deg"
            try: self.mo_rlab.config(text=self._mo_rtxt)
            except Exception: pass

    def mo_copy_next(self):
        if not self.mo_pf.get(): return self.say("Tick Per frame first.")
        r = self.cur(); e = self.mo_entry(r) if r else None
        if e is None: return self.say("Turn the mouth on for this portrait first.")
        vals = self.mo_vals(e, self._mo_fnum); self.mo_step(1); self.mo_set_vals(*vals)

    def mo_clear_frame(self):
        if not self.mo_pf.get(): return self.say("Tick Per frame first.")
        fnum = self._mo_fnum
        def f(mo, part, mood):
            e = mo.get(part, {}).get(mood)
            if isinstance(e, dict) and isinstance(e.get("Frames"), dict):
                e["Frames"].pop(str(fnum), None)
                if not e["Frames"]: e.pop("Frames")
        self.mo_write(f, f"Mouth frame {fnum} uses the base placement again")

    MO_RZ = 16    # size of the invisible rotate zones outside the mouth box corners

    def mo_items(self):
        if getattr(self, "_mo_it", None): return self._mo_it
        cv = self.cv; it = cv.create_image(0, 0, anchor="center", state="hidden", tags=("edview", "mouth"))
        hs = [cv.create_rectangle(0, 0, 1, 1, fill="#ff60c0", outline="black", state="hidden", tags=("edview", "mouth")) for _ in range(4)]
        box = cv.create_rectangle(0, 0, 1, 1, outline="#ff60c0", dash=(3, 3), state="hidden", tags=("edview", "mouth"))
        cv.tag_bind(it, "<ButtonPress-1>", lambda e: self.mo_press(e, "move"))
        cv.tag_bind(it, "<Enter>", lambda e: cv.config(cursor="fleur")); cv.tag_bind(it, "<Leave>", lambda e: cv.config(cursor=""))
        self._mo_rz_img = ImageTk.PhotoImage(Image.new("RGBA", (self.MO_RZ, self.MO_RZ), (0, 0, 0, 0)))
        rz = [cv.create_image(0, 0, image=self._mo_rz_img, anchor="center", state="hidden", tags=("edview", "mouth")) for _ in range(4)]
        for z in rz:
            cv.tag_bind(z, "<ButtonPress-1>", lambda e: self.mo_press(e, "rotate"))
            cv.tag_bind(z, "<Enter>", lambda e: cv.config(cursor="exchange")); cv.tag_bind(z, "<Leave>", lambda e: cv.config(cursor=""))
            cv.tag_bind(z, "<B1-Motion>", self.mo_motion); cv.tag_bind(z, "<ButtonRelease-1>", self.mo_release)
        for h, c in zip(hs, self.PF_CORNERS):
            cv.tag_bind(h, "<ButtonPress-1>", lambda e, c=c: self.mo_press(e, c))
            cv.tag_bind(h, "<Enter>", lambda e: cv.config(cursor="sizing")); cv.tag_bind(h, "<Leave>", lambda e: cv.config(cursor=""))
        for x in [it, box] + hs:
            cv.tag_bind(x, "<B1-Motion>", self.mo_motion); cv.tag_bind(x, "<ButtonRelease-1>", self.mo_release)
        self._mo_it = dict(img=it, handles=hs, box=box, rot=rz); return self._mo_it

    def mo_hide(self):
        I = getattr(self, "_mo_it", None)
        if I:
            for x in [I["img"], I["box"]] + I["handles"] + I["rot"]: self.cv.itemconfig(x, state="hidden")
        self._mo_last = None

    def mo_rect(self):
        P = self.mo_target(); bb = self.cv.bbox(P.item)
        if not bb or self.cv.itemcget(P.item, "state") == "hidden" or not P.frames: return None
        if P.zrect: return tuple(int(v) for v in P.zrect)
        return bb[0], bb[1], bb[2] - bb[0], bb[3] - bb[1]

    def mo_tick(self):
        if not self.mo_on.get(): return
        r = self.cur(); e = self.mo_entry(r) if r is not None else None; R = self.mo_rect()
        if e is None or R is None or not self.mo_imgs(): self.mo_hide(); return
        fnum = self.mo_cur_fnum(); tmp = getattr(self, "_mo_tmp", None)
        X, Y, S, rot = tmp if tmp else self.mo_vals(e, fnum)
        shape = int(time.perf_counter() / 0.18) % len(self._mo_src)
        key = (R, X, Y, S, rot, shape, self.mo_target() is self.bigP)
        if key == getattr(self, "_mo_last", None): return
        self._mo_last = key; I = self.mo_items(); x0, y0, W, H = R
        side = max(2, int(round(S * H))); cx, cy = x0 + X * W, y0 + Y * H
        ck = (shape, side, round(rot, 1)); cache = self.__dict__.setdefault("_mo_cache", {})
        if ck not in cache:
            im = self._mo_src[shape].resize((side, side), Image.NEAREST)
            if abs(rot) > 0.05: im = im.rotate(-rot, resample=Image.NEAREST, expand=True)
            if len(cache) > 64: cache.clear()
            cache[ck] = ImageTk.PhotoImage(im)
        self.cv.itemconfig(I["img"], image=cache[ck], state="normal"); self.cv.coords(I["img"], cx, cy)
        sel = getattr(self, "_mo_sel", False); hs = 4
        self.cv.coords(I["box"], cx - side / 2, cy - side / 2, cx + side / 2, cy + side / 2)
        self.cv.itemconfig(I["box"], state="normal" if sel else "hidden")
        for h, (sx, sy) in zip(I["handles"], self.PF_CORNERS):
            hx, hy = cx + sx * side / 2, cy + sy * side / 2
            self.cv.coords(h, hx - hs, hy - hs, hx + hs, hy + hs); self.cv.itemconfig(h, state="normal")
        off = hs + self.MO_RZ / 2 - 2          # rotate zones sit diagonally just outside each corner handle
        for z, (sx, sy) in zip(I["rot"], self.PF_CORNERS):
            self.cv.coords(z, cx + sx * (side / 2 + off), cy + sy * (side / 2 + off)); self.cv.itemconfig(z, state="normal")
        for x in I["rot"] + [I["img"], I["box"]] + I["handles"]: self.cv.tag_raise(x)

    def mo_press(self, e, mode):
        r = self.cur(); en = self.mo_entry(r) if r is not None else None
        if en is None: return
        self._pf_click = True; self._mo_sel = True; self._pf_sel = False; self.cv.focus_set()
        if not getattr(self, "_pf_keys", False): self._pf_keys = True; self.pf_bind_keys()
        self._mo_drag = dict(mode=mode, x=e.x, y=e.y, v=self.mo_vals(en, self.mo_cur_fnum() if self.mo_pf.get() else None))
        self._mo_last = None

    def mo_motion(self, e):
        d = getattr(self, "_mo_drag", None); R = self.mo_rect()
        if not d or R is None: return
        _, _, W, H = R; X, Y, S, rot = d["v"]; dx, dy = e.x - d["x"], e.y - d["y"]
        if d["mode"] == "move": X, Y = X + dx / W, Y + dy / H
        elif d["mode"] == "rotate":
            x0, y0 = R[0], R[1]; ccx, ccy = x0 + X * W, y0 + Y * H
            a0 = math.degrees(math.atan2(d["y"] - ccy, d["x"] - ccx)); a1 = math.degrees(math.atan2(e.y - ccy, e.x - ccx))
            rot = rot + (a1 - a0)                     # canvas y points down, so a growing angle = clockwise
            if e.state & 0x1: rot = round(rot / 15) * 15
            rot = ((rot + 180) % 360) - 180
            self._mo_tmp = (X, Y, S, rot); self.say(f"Mouth roll: {rot:+.0f} degrees (release to set, Shift = 15 degree steps)")
            return
        else:
            sx, sy = d["mode"]; side0 = S * H; side = max(2.0, side0 + max(sx * dx, sy * dy))
            X, Y, S = X + sx * (side - side0) / 2 / W, Y + sy * (side - side0) / 2 / H, side / H
        self._mo_tmp = (X, Y, S, rot)
        self.say(f"Mouth: X {X:.3f}, Y {Y:.3f}, Size {S:.3f} (release to set)")

    def mo_release(self, e):
        d = getattr(self, "_mo_drag", None); self._mo_drag = None; t = getattr(self, "_mo_tmp", None); self._mo_tmp = None
        if d and t: self.mo_set_vals(*t)

    def mo_key_press(self, e, dx=0, dy=0, ds=0, dr=0):
        if not (getattr(self, "_mo_sel", False) and self.mo_on.get()): return None
        r = self.cur(); en = self.mo_entry(r) if r is not None else None; R = self.mo_rect()
        if en is None or R is None: return None
        step = 10 if (e.state & 0x1) else 1; _, _, W, H = R
        X, Y, S, rot = self.mo_vals(en, self.mo_cur_fnum() if self.mo_pf.get() else None)
        self.mo_set_vals(X + dx * step / W, Y + dy * step / H, S + ds * step * 2 / H, rot + dr * step * (1 if step == 1 else 1.5))
        return "break"

    def pf_slide_of(self, r, part):
        """(SlideIn, SlideDelay) of a part; a top-level SlideIn (older files) counts for both parts."""
        d = r.get(self.K_PF) if isinstance(r.get(self.K_PF), dict) else {}
        pd = d.get(part) if isinstance(d.get(part), dict) else {}
        on = bool(pd.get("SlideIn", d.get("SlideIn", False)))
        try: dl = max(0.0, float(pd.get("SlideDelay", 0) or 0))
        except (TypeError, ValueError): dl = 0.0
        return on, dl

    def pf_delay_get(self):
        try: return round(min(max(float(self.pf_delay.get().replace(",", ".")), 0.0), 60.0), 2)
        except ValueError: return None

    def pf_slide_show(self, r):
        on, dl = self.pf_slide_of(r, self.pf_part()) if r is not None else (False, 0.0)
        if self.pf_slide.get() != on: self.pf_slide.set(on)
        if self.cv.focus_get() is not getattr(self, "_pf_delay_ent", None):
            t = f"{dl:g}"
            if self.pf_delay.get() != t: self.pf_delay.set(t)

    def pf_slide_set(self):
        r = self.cur()
        if r is None: return
        if self.pf_delay_get() is None:
            self.pf_slide_show(r); return self.say("Delay must be a number of seconds.")
        part = self.pf_part()
        self._pf_slide_tmp = {part: (self.pf_slide.get(), self.pf_delay_get())}
        try: self.pf_commit(part)
        finally: self._pf_slide_tmp = {}

    def pf_toggle(self):
        if self.pf_on.get() and self.low.get() and not self.has_low():
            self.low.set(False); self.refresh_preview()
        self.draw_pfocus(); self.draw_variants()

    def draw_variants(self):
        """Fill the variant boxes: first idle frame of each Up/Down x mood state. A state without its own files
        (falls back like the game) is dimmed; the state being previewed gets a yellow outline."""
        cur = (self.low.get(), self.mood.get()); t = getattr(self, "_var_t", 32)
        for k in self.variants:
            rec = self.views[k]["rec"]
            for v in self.variants[k]:
                sel = (v["low"], v["mood"]) == cur
                off = v["low"] and self.pf_on.get() and not self.has_low(rec)
                for it_ in (v["bg"], v["im"]): self.cv.itemconfig(it_, state="hidden" if off else "normal")
                self.cv.itemconfig(v["bg"], outline=TEXT if sel else "#000000", width=2 if sel else 1)
                img = None
                if rec is not None:
                    fr, src, cif = self.res.idle(rec, v["low"], v["mood"])
                    want = ("_Low" if v["low"] else "") + v["mood"]
                    exact = bool(cif) and (src.startswith(f"{cif}_{rec}{want} (") or src.startswith(f"{cif}_{rec}{want}{D.CEN} ("))
                    if fr:
                        im = fr[0].copy(); im.thumbnail((t - 4, t - 4), Image.NEAREST)
                        if not exact:
                            from PIL import ImageEnhance
                            im = ImageEnhance.Brightness(im).enhance(0.35)
                        img = ImageTk.PhotoImage(im)
                self._var_imgs[(k, v["low"], v["mood"])] = img
                self.cv.itemconfig(v["im"], image=img or "")

    def _radio(self, parent, text, var, value):
        OCheck(parent, text, var, value, command=self.refresh_preview).pack(side="left", padx=(4, 0))

    def build_right(self):
        self.right = tk.Frame(self.cv, bg=PANEL); outer = skin(self.right, seed=2)
        outer.config(padx=6, pady=6)
        self.rform = RF = tk.Frame(outer, bg=PANEL); RF.pack(fill="both", expand=True)
        self.br = SpriteBrowser(self, outer, "br_right_mode", self.br_pick, lambda k: self.br_frame0(k, "repl"),
                                tip=lambda it: self.br_tip(it, "repl"), on_double=lambda it: self.flip_right(False))
        self.bpanel = self.build_panel(outer); self.build_on = False
        self.spanel = self.scan_panel(outer); self.scan_on = False
        self.gpanel = self.game_panel(outer); self.game_on = False
        self.br_all_btn = btn(self.br.bar, "Show all", self.br_show_all)
        Tip(self.br_all_btn, lambda e: "Show every replacer in the view, not only the ones for the NPC picked on the left")
        hr = tk.Frame(RF, bg=PANEL); hr.pack(fill="x")
        olab(hr, "Record", size=16).pack(side="left")
        # Game link opens at the bottom of this column, so its button sits there too (away from Sync / Live sync)
        self.gbar = gb = tk.Frame(outer, bg=PANEL)
        first = outer.pack_slaves(); gb.pack(side="bottom", fill="x", pady=(6, 0), **({"before": first[0]} if first else {}))
        sg = btn(gb, "Game link", self.toggle_game); sg.pack(side="left")
        sy = btn(hr, "Sync", self.sync_panel); sy.pack(side="right")
        self.live_on = tk.BooleanVar(value=False)
        lc = OCheck(hr, "Live sync", self.live_on, command=lambda: self.say(
            "Live sync on: every edit you make now also goes to all other records of this replacement NPC (same sprite + portrait), "
            "sizes scaled to the NPC each one replaces." if self.live_on.get() else "Live sync off."))
        lc.pack(side="right", padx=(0, 6))
        Tip(lc, lambda e: "Live sync: while ticked, every edit to the shown record is also made on every other record of the same "
                          "replacement NPC (same replacement sprite and, when set, the same portrait) in all your files.\n"
                          "Not synced: what the record replaces and where it appears (original/replacement archive and record, "
                          "portrait, Regions, Faction, Building type, Quality, Location types, Social group, Priority).\n"
                          "Width/Height are scaled by how tall each record's replaced vanilla NPC is compared with this one's; "
                          "everything else is copied as it is. Ctrl+Z undoes an edit in every file at once.")
        Tip(sy, lambda e: "Sync across replacements: copy chosen JSON entries (Age, mouth, portrait spots, ...) to every other "
                          "record of the same replacement NPC in other files. Shows what would change before anything does.")
        Tip(sg, lambda e: "Game link: pick an NPC in the running game to open its record here, and see record and image "
                          "edits in game live (needs the Weeberfall Dev Tool Link mod)")
        cvs = tk.Canvas(RF, bg=PANEL, highlightthickness=0); sb = ttk.Scrollbar(RF, command=cvs.yview, style="Stone.Vertical.TScrollbar")
        cvs._glass_item = cvs.create_image(0, 0, anchor="nw")
        cvs.config(yscrollcommand=lambda a, b: (sb.set(a, b), self.repaint())); sb.pack(side="right", fill="y"); cvs.pack(side="left", fill="both", expand=True)
        form = tk.Frame(cvs, bg=PANEL); win = cvs.create_window(0, 0, window=form, anchor="nw")
        form.bind("<Configure>", lambda e: cvs.config(scrollregion=cvs.bbox("all")))
        cvs.bind("<Configure>", lambda e: cvs.itemconfig(win, width=e.width))
        cvs.bind_all("<MouseWheel>", lambda e: cvs.yview_scroll(int(-e.delta / 120), "units") if self._over(e, cvs) else None, add="+")
        form.columnconfigure(1, weight=1)
        self.w = {}
        for row, (key, text, kind, choices, optional) in enumerate(FIELDS):
            use = tk.BooleanVar(value=True)
            if optional:
                OCheck(form, text, use, command=lambda k=key: self.on_change(k)).grid(row=row, column=0, sticky="w")
            else:
                lab_ = olab(form, text); lab_.grid(row=row, column=0, sticky="w", padx=(OText.BOX + 6, 0))
            var = tk.StringVar(); cell = tk.Frame(form, bg=PANEL); cell.grid(row=row, column=1, sticky="ew", pady=1)
            if kind in ("bool", "flag"):
                var = tk.BooleanVar(); widget = OCheck(cell, "", var)
                widget.pack(side="left")
                if kind == "flag":
                    Tip(widget, lambda e: "Weeberfall DE, Censored on: this record is skipped, so NPC Flat Replacer uses another "
                                          "Weeberfall record or the vanilla-archive files for this NPC. Saved as \"CensoredHide\": true.")
            elif kind == "look":
                widget = ttk.Combobox(cell, textvariable=var, values=["-"] + list(choices), state="readonly", height=6, width=8,
                                      style="Stone.TCombobox")
                widget.pack(side="left", fill="x", expand=True)
                lb_ = btn(cell, "For file", self.look_for_file); lb_.pack(side="right", padx=(3, 0))
                Tip(lb_, lambda e: "Make this record's Role the default of the whole file (every record without its own Role "
                                   "uses it). Saved in the file's ConversationMode sidecar (\"Default\").")
                Tip(widget, lambda e: ("Censored version: " if self.cen_portrait.get() else "")
                    + "the role this NPC plays in Conversation Mode instead of its vanilla job (the bard fix). Any Role turns "
                      "the Bards guild lines, knowledge and \"Bard\" job answer off; Courtesan also turns the Red Lantern "
                      "variants on; Entertainer only turns the bard parts off; Prisoner = held captive here (Conversation Mode reads it as NpcRole:Prisoner). - = the vanilla job, as today. With a file default, None = no Role even though the file has one. "
                      "Follows the NPC into its other records. Saved as \"" + self.K_LOOK + "\".")
            elif kind == "activity":
                self.ac_var = {c: tk.BooleanVar() for c, _ in ACTIVITIES}
                pk = btn(cell, "Pick", lambda: self.activity_menu(self.w["Activity"]["widget"])); pk.pack(side="right", padx=(3, 0))
                widget = tk.Label(cell, textvariable=var, bg=BG, fg=FG, anchor="w", cursor="hand2", width=1)
                widget.pack(side="left", fill="x", expand=True, ipady=2)
                widget.bind("<Button-1>", lambda e: self.activity_menu(self.w["Activity"]["widget"]))
                for w_ in (widget, pk):
                    Tip(w_, lambda e: ("Censored version: " if self.cen_portrait.get() else "")
                        + "what this NPC's sprite shows; tick every one that fits (click Pick for each). Partner of Pleasure "
                          "oral / hands and Intercourse = Second person below. Lewd acts are never kept on a record tagged Age Child. "
                          "Interior Shuffle reads it for poses (Dancing counts as standing, Bend over as sitting). "
                          "Follows the NPC into its other records. Saved as \"" + self.K_ACTIVITY + "\".")
            elif kind == "second":
                widget = ttk.Combobox(cell, textvariable=var, values=["-", "Male", "Female"], state="readonly", height=4,
                                      width=8, style="Stone.TCombobox")
                widget.pack(side="left", fill="x", expand=True)
                Tip(widget, lambda e: ("Censored version: " if self.cen_portrait.get() else "")
                    + "the sprite also shows a second person: Male or Female (the partner of Pleasure oral / hands and Intercourse). "
                      "- = only this NPC. Follows the NPC into its other records. Saved as \"" + self.K_SECOND + "\".")
            elif kind == "outfit":
                if not hasattr(self, "of_var"):
                    self.of_var = dict(outfit=tk.StringVar(), exp=tk.StringVar(), qual=tk.StringVar(), garm=tk.StringVar(),
                                       br=tk.StringVar(), butt=tk.BooleanVar(), crotch=tk.BooleanVar())
                    for k_ in ("outfit", "exp", "qual", "garm", "br"):
                        self.of_var[k_].trace_add("write", lambda *a: self.on_change("LookOutfit"))
                var = self.of_var; widget = cell
                def cb_(v_, vals, tip):
                    c_ = ttk.Combobox(cell, textvariable=v_, values=vals, state="readonly", height=8, width=8, style="Stone.TCombobox")
                    c_.pack(side="left", fill="x", expand=True); Tip(c_, tip); return c_
                if key == "LookOutfit":
                    self.of_outfit = cb_(var["outfit"], ["-"] + [n for _, n in OUTFITS],
                                         lambda e: self.of_tip("What this NPC wears: Armour, Leather armour, Clothing or None (nude)."))
                elif key == "LookExposure":
                    self.of_exp = cb_(var["exp"], ["-"],
                                      lambda e: self.of_tip("How much the outfit covers: Full (Full plate for armour) / Partial "
                                                            "(Revealing for clothes) / Bikini."))
                elif key == "LookQuality":
                    self.of_qual = cb_(var["qual"], ["-"] + list(QUALITIES),
                                       lambda e: self.of_tip("Fine / Common / Ragged (wealth reads: nobles, merchants, beggars)."))
                elif key == "LookGarment":
                    self.of_garm = cb_(var["garm"], ["-"] + list(GARMENTS),
                                       lambda e: self.of_tip("Clothing only: what the garment is, so lines can name it (dress, robe, ...)."))
                elif key == "LookBareBreasts":
                    self.of_br = cb_(var["br"], ["-", "One", "Both"],
                                     lambda e: self.of_tip("Breasts that are actually bare in this outfit (topless = Both)."))
                else:
                    for k_, t_ in (("butt", "Butt"), ("crotch", "Crotch")):
                        c_ = OCheck(cell, t_, var[k_], command=lambda: self.on_change("LookOutfit")); c_.pack(side="left", padx=(0, 4))
                        Tip(c_, lambda e, t_=t_: self.of_tip(f"The {t_.lower()} is actually bare in this outfit."))
            elif kind == "lowerfrom":
                var = {m: tk.BooleanVar() for m, _ in LOWER_MOODS}; widget = cell
                for m, _ in LOWER_MOODS:
                    OCheck(cell, m, var[m], command=lambda: self.on_change("CenLowerFrom")).pack(side="left", padx=(0, 8))
                Tip(cell, lambda e: "Censored version without its own _Low_Cen portrait: in these moods it may show the regular "
                                    "Lower portrait. Nothing ticked = no Lower (as in Censored mode). Follows the NPC into its "
                                    "other records. Saved as \"CenLowerFrom\".")
            elif kind == "regions":
                widget = tk.Label(cell, textvariable=var, bg=BG, fg=FG, anchor="w"); widget.pack(side="left", fill="x", expand=True, ipady=2)
                btn(cell, "…", self.regions_dialog).pack(side="right", padx=(3, 0))
            elif kind == "taggroup":
                g = key.split(":", 1)[1]; gtip = next(t for gg, _, t in TAG_GROUPS if gg == g)
                widget = ttk.Combobox(cell, textvariable=var, values=[TAG_NONE] + [tag_show(g, c) for c in choices], state="readonly",
                                      height=10, width=8, style="Stone.TCombobox")
                widget.pack(side="left", fill="x", expand=True)
                kb = btn(cell, "Selected", lambda g=g: self.group_on_selection(g)); kb.pack(side="right", padx=(3, 0))
                Tip(kb, lambda e, g=g: f"Give every selected record (Shift/Ctrl-click in Records) this record's {g}.")
                Tip(widget, lambda e, gtip=gtip: gtip + " Saved in \"NpcTags\" (NPC Flat Replacer ignores it).")
            elif kind.startswith("combo"):
                vals = (list(choices) if choices and isinstance(choices[0], str)
                        else [D.label(choices, v) for v, _ in choices] if choices else [])
                widget = ttk.Combobox(cell, textvariable=var, values=vals, height=20, style="Stone.TCombobox")
                widget.pack(side="left", fill="x", expand=True)
            else:
                widget = tk.Entry(cell, textvariable=var, bg=BG, fg=FG, insertbackground=FG, relief="sunken", bd=2, width=4)
                widget.pack(side="left", fill="x", expand=True, ipady=2)
            if key in ("Replacement", "FlatPortrait"):
                btn(cell, "Auto", lambda k=key: self.auto(k)).pack(side="right", padx=(3, 0))
            if key == "Width":
                fb = btn(cell, "Fit", self.fit_dimensions); fb.pack(side="right", padx=(3, 0))
                xb = btn(cell, "XML", self.import_xml); xb.pack(side="right", padx=(3, 0))
                Tip(xb, lambda e: self.xml_tip())
                Tip(fb, lambda e: "Set Width/Height from the replacement PNG: 320 px tall = the original NPC's in-game height, "
                                  "width from the PNG's aspect ratio (taller PNGs get taller). The XML scale is taken into account.")
            if key == "Height":
                sb_ = btn(cell, "Copy", lambda: self.copy_size_menu(sb_)); sb_.pack(side="right", padx=(3, 0))
                Tip(sb_, lambda e: self.twins_tip())
            if kind not in ("lowerfrom", "outfit", "activity"): var.trace_add("write", lambda *a, k=key: self.on_change(k))
            self.w[key] = dict(var=var, use=use, kind=kind, widget=widget, optional=optional, cell=cell,
                               label=None if optional else lab_)
            Tip(widget, lambda e, k=key: "\n".join(getattr(self, "_field_msgs", {}).get(k, [])))
        row = len(FIELDS)
        olab(form, "Other fields (JSON)").grid(row=row, column=0, columnspan=2, sticky="w", pady=(8, 0))
        self.extra = tk.Text(form, height=4, bg=BG, fg=FG, insertbackground=FG, relief="sunken", bd=2, font=("Consolas", 9))
        self.extra.grid(row=row + 1, column=0, columnspan=2, sticky="ew")
        self.extra.bind("<KeyRelease>", lambda e: self.on_change("__extra__"))
        self.msg = olab(form, "", fg=WARN, wraplength=300)
        self.msg.grid(row=row + 2, column=0, columnspan=2, sticky="ew", pady=(6, 0))

    @staticmethod
    def _over(e, w):
        x, y = w.winfo_rootx(), w.winfo_rooty()
        return x <= e.x_root <= x + w.winfo_width() and y <= e.y_root <= y + w.winfo_height()

    # ---------- scene: black backdrop, a pillar on each window edge (menus written on them), two platforms
    _art = None

    @classmethod
    def art(cls):
        if cls._art is None:
            cls._art = {}
            for k in ("PillarL", "PillarR", "Platform", "Editor background NEW", "tray"):
                try:
                    im = Image.open(SRC / f"{k}.png").convert("RGBA")
                    cls._art[k] = im if k.startswith("Editor") or k == "tray" else im.crop(im.getbbox())
                except Exception: cls._art[k] = None
        return cls._art

    SHAFT_X = (90, 508)     # brick shaft columns in PillarL/PillarR.png (both 598 px wide)
    PLATFORM_STAND = 0.25   # where feet go on Platform.png (fraction of its height, centre of the top surface)

    def compose_bg(self, W, H):
        """Builds the editor background for this window size and remembers where everything sits (self.geo)."""
        art = self.art(); bg = Image.new("RGBA", (W, H), (0, 0, 0, 255)); room = art.get("Editor background NEW")
        if room is not None:      # tavern room, scaled to cover the window
            sc = max(W / room.width, H / room.height); rw, rh = round(room.width * sc), round(room.height * sc)
            bg.alpha_composite(room.resize((rw, rh), Image.NEAREST), ((W - rw) // 2, (H - rh) // 2))
        lx, rx = self.draw_pillars(bg, W, H)
        self.mid.update_idletasks(); ch, cw = self.mid.winfo_reqheight(), self.mid.winfo_reqwidth()
        mw = rx - lx; plat = art.get("Platform")
        # bottom tray: [original portrait]  variant grid + controls  [replacement portrait]
        vt = int(max(36, min(64, H * 0.065)))                           # variant box size
        gw, gh = 44 + 3 * (vt + 22), 18 + 2 * (vt + 4)                  # grid incl. labels
        center_w, center_h = max(cw, gw), gh + 6 + ch                   # grid above the compact controls
        # narrow window: the controls get their own full-width row under the portraits instead of squeezing between them
        narrow = (mw - center_w - 40) / 2 - 40 < 80
        if narrow:
            ps = int(max(36, min(220, H * 0.2, (mw - gw - 40) / 2 - 40))); fs = ps + 36
            th_ = int(max(fs + 34, gh + 8) + 6 + ch + 46)
        else:
            ps = int(max(90, min(220, H * 0.2, (mw - center_w - 40) / 2 - 40)))    # portrait size; frame = ps + 36
            fs = ps + 36
            th_ = int(max(fs + 30, center_h + 8) + 40)
        ttop = H - th_
        tray = art.get("tray")
        ratio = (plat.height / plat.width) if plat else 0.58
        pwid = int(min(mw / 2 * 0.86, H * 0.22 / ratio)); ph = int(pwid * ratio)
        pbot = ttop + 6; ptop = pbot - ph
        cx = {"orig": lx + mw / 4, "repl": lx + mw * 3 / 4}
        if tray is not None:      # tray in front of the platform steps
            bg.alpha_composite(self.nine(tray, mw + 40, th_, 22, 21, 21, 21), (lx - 20, ttop))
        self._tray = dict(ps=ps, vt=vt, fs=fs, th=th_, gw=gw, gh=gh, ch=ch, narrow=narrow)
        # feet go a bit lower on the podium than its stand point: about 2 cm on screen, at most 45% of the podium
        try: down = self.cv.winfo_fpixels("2c")
        except Exception: down = 75
        foot = ptop + min(ph * self.PLATFORM_STAND + down, ph * 0.45)
        self.geo = dict(lx=lx, rx=rx, cx=cx, foot=foot, foot0=foot, ptop=ptop, pbot=pbot, pwid=pwid, ph=ph, ch=ch, ttop=ttop)
        self._plat_key = None
        return bg.convert("RGB")

    @staticmethod
    def pillar_widths(W):
        return max(330, round(W * 0.235)), max(340, round(W * 0.24))

    def draw_pillars(self, bg, W, H):
        """Only the brick shaft of each pillar, scaled so it fills the menu's width edge to edge. -> (lx, rx)."""
        art = self.art(); wl, wr = self.pillar_widths(W)
        for k, w, x in (("PillarL", wl, 0), ("PillarR", wr, W - wr)):
            im = art.get(k)
            if im is None: continue
            sx0, sx1 = self.SHAFT_X; sc = w / (sx1 - sx0); h = H / sc; cy = im.height * 0.52
            im = im.crop((sx0, round(cy - h / 2), sx1, round(cy + h / 2))).resize((w, H), Image.NEAREST)
            bg.alpha_composite(im, (x, 0))
        return wl, W - wr

    def compose_projects_bg(self, W, H, art_img=None):
        """Projects page: the editor's tavern room between the same pillars (art_img only if the room is missing)."""
        bg = Image.new("RGBA", (W, H), (0, 0, 0, 255))
        art_img = self.art().get("Editor background NEW") or art_img
        if art_img is not None:
            sc = max(W / art_img.width, H / art_img.height); rw, rh = round(art_img.width * sc), round(art_img.height * sc)
            bg.alpha_composite(art_img.convert("RGBA").resize((rw, rh), Image.NEAREST), ((W - rw) // 2, (H - rh) // 2))
        self.draw_pillars(bg, W, H)
        return bg.convert("RGB")

    @staticmethod
    def nine(im, w, h, t, b, l, r):
        """Stretch an image to w x h keeping its borders (t/b/l/r px) unscaled."""
        W0, H0 = im.size; out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        xs = [(0, l, 0, l), (l, W0 - r, l, w - r), (W0 - r, W0, w - r, w)]
        ys = [(0, t, 0, t), (t, H0 - b, t, h - b), (H0 - b, H0, h - b, h)]
        for sx0, sx1, dx0, dx1 in xs:
            for sy0, sy1, dy0, dy1 in ys:
                if dx1 > dx0 and dy1 > dy0:
                    out.paste(im.crop((sx0, sy0, sx1, sy1)).resize((dx1 - dx0, dy1 - dy0), Image.NEAREST), (dx0, dy0))
        return out

    def place(self, W, H, top, tf=None):
        """Menus fill the pillars edge to edge, sprites stand on the platforms, portraits above them,
        portrait controls under the platforms."""
        g = getattr(self, "geo", None)
        if not g: return
        lx, rx = max(260, g["lx"]), min(W - 280, g["rx"])
        self.cv.coords(self.wins[self.left], 0, top); self.cv.itemconfig(self.wins[self.left], width=lx, height=H - top)
        self.cv.coords(self.wins[self.right], rx, 0); self.cv.itemconfig(self.wins[self.right], width=W - rx, height=H)
        T = self._tray; ps, vt, fs, th, gw, gh, ch = T["ps"], T["vt"], T["fs"], T["th"], T["gw"], T["gh"], T["ch"]
        mx = (g["lx"] + g["rx"]) / 2; top_in = g["ttop"] + 22; bot_in = g["ttop"] + th - 20
        narrow = T.get("narrow")
        cy = top_in + 4 + fs / 2 if narrow else (top_in + bot_in) / 2 - 8
        if getattr(self, "_pf_size", None) != fs:
            self._pf_size = fs
            try:
                inner = Image.open(SRC / "portrait_bg.png").convert("RGBA").resize((fs, fs), Image.NEAREST)
                fr = ImageTk.PhotoImage(dfui.gold_frame(SRC, fs, fs, inner)); self._pf_imgs = [fr, fr]
                for it in self.pframes: self.cv.itemconfig(it, image=fr)
            except Exception: pass
        self._var_t = vt; sprite_top = 46 + 34
        for k in ("orig", "repl"):
            V = self.views[k]; sgn = 1 if k == "orig" else -1
            edge = g["lx"] + 10 if k == "orig" else g["rx"] - 10
            px_ = edge + sgn * fs / 2
            self.cv.coords(self.pframes[0 if k == "orig" else 1], px_, cy)
            V["portrait"].set_box(px_, cy, ps, ps)
            V["pinfo"].place(px_, cy + fs / 2 + 1, "n", fs + 40)
            x = g["cx"][k]
            V["title"].place(x, 30, "s", 300)
            self.cv.coords(self.pod_btns[k][1], x, 36)
            V["flat"].set_box(x, g["foot"], (g["rx"] - g["lx"]) / 2 * 0.9, max(60, g["foot"] - sprite_top))
            V["finfo"].place(x, max(g["foot"] + 8, g["ptop"] + (g["pbot"] - g["ptop"]) * 0.55), "n", int(g["pwid"] * 1.05))
            bx, by = px_ + fs / 2 - 13, cy - fs / 2 + 13                # enlarge button in the frame's top-right corner
            self.cv.coords(self.big_btns[k][0], bx - 9, by - 9, bx + 9, by + 9); self.cv.coords(self.big_btns[k][1], bx, by)
            if k == "repl":     # above the replacement portrait frame: Regular/Censored + Mirror
                self.cv.coords(self.cen_btn_win, px_ - fs / 2, cy - fs / 2 - 2)
                self.cv.coords(self.mirror_win, px_ - fs / 2 + self.cen_btn.winfo_reqwidth() + 4, cy - fs / 2 - 2)
        # replacement's Up/Down x mood grid, labelled, centred above the controls; the pair is centred in the tray
        gx0 = mx - gw / 2 + 22
        gy0 = (max(top_in + 18, cy - gh / 2 + 16) if narrow else max(top_in + 18, cy - (gh + 6 + ch) / 2 + 16))
        cwid = vt + 22
        for i, t in enumerate(("Neutral", "Happy", "Angry")):
            self.var_labels[t].place(gx0 + i * cwid + cwid / 2, gy0 - 16, "n", cwid + 10)
        for j, t in enumerate(("Up", "Down")):
            self.var_labels[t].place(gx0 - 24, gy0 + j * (vt + 4) + vt / 2 - 7, "n", 50)
        for i, v in enumerate(self.variants["repl"]):
            row, col = divmod(i, 3)
            x0 = gx0 + col * cwid + 11; y0 = gy0 + row * (vt + 4)
            self.cv.coords(v["bg"], x0, y0, x0 + vt, y0 + vt); self.cv.coords(v["im"], x0 + vt / 2, y0 + vt / 2)
        my = max(gy0 + gh - 10, cy + fs / 2 + 34) if narrow else gy0 + gh - 16 + 6
        self.cv.coords(self.wins[self.mid], mx, my); self.cv.itemconfig(self.wins[self.mid], anchor="n")
        self.fit_world()
        self.draw_variants()
        self.repaint()

    def repaint(self):
        """See-through panels: re-crop the background under every frame/label (debounced)."""
        if getattr(self, "_rp_job", None): self.cv.after_cancel(self._rp_job)
        def go():
            self._rp_job = None
            self.cv.update_idletasks()       # widgets must be at their new spots before cropping
            for p in self.panels: Glass.paint(p)
            if getattr(self.app, "mode", None) == "edit": Glass.paint(self.app.tabs)
        self._rp_job = self.cv.after(40, go)

    def set_visible(self, on):
        self.cv.itemconfig("edview", state="normal" if on else "hidden")
        if on:
            self.cv.tag_raise("edview")
            if getattr(self, "_bigk", None) is None: self.cv.itemconfig("bigov", state="hidden")
            else:
                for b in self.pod_btns.values(): self.cv.itemconfig(b[1], state="hidden")
            self.cv.itemconfig(self.ptip.it, state="hidden")
            if not self.show_player.get(): self.cv.itemconfig("pmark", state="hidden")
            if not self.pf_on.get(): self.cv.itemconfig("pfocus", state="hidden")
            else: self.draw_pfocus()
            try: self.draw_variants()
            except Exception: pass

    # ---------- folders / loading
    def folders_dialog(self):
        d = tk.Toplevel(self.cv, bg=PANEL, padx=10, pady=10); d.title("Editor folders"); d.transient(self.cv.winfo_toplevel())
        rows = (("NPCFR FlatReplacements folder (the JSON files)", self.npcfr_dir),
                ("Weeberfall mod folder (its sprites + CifRci portraits are used for the original NPCs)", self.weeb_dir),
                ("Daggerfall arena2 folder (only for 'Vanilla Daggerfall' originals, optional)", self.arena2_dir),
                ("DFU StreamingAssets folder (loose Textures/Sound, optional)", self.streaming_dir),
                ("Censor patch folder (e.g. WeeberfallSFW; for the Censored toggle, optional)", self.sfw_dir))
        sd = getattr(self, "shuffle_dirs", None)
        if sd:      # Interior Shuffle page: empty = <StreamingAssets>/InteriorShuffle and NpcPoses (the only ones the game reads)
            rows += (("Interior Shuffle rules folder (empty = StreamingAssets\\InteriorShuffle; the game reads only that one)", sd[0]),
                     ("NPC poses folder (empty = StreamingAssets\\NpcPoses; the game reads only that one)", sd[1]))
        for text, var in rows:
            lab(d, text).pack(anchor="w")
            r = tk.Frame(d, bg=PANEL); r.pack(fill="x", pady=(2, 8))
            tk.Entry(r, textvariable=var, width=70, bg=BG, fg=FG, insertbackground=FG, relief="sunken", bd=2).pack(side="left", fill="x", expand=True, ipady=3)
            btn(r, "…", lambda v=var: v.set(filedialog.askdirectory(initialdir=v.get() or None, parent=d) or v.get())).pack(side="right", padx=(4, 0))
        lab(d, "PNG/WAV files are also looked up in the packer's Mods folder: " + self.app.mods.get(), fg=DIM, wraplength=520, justify="left").pack(anchor="w")
        def ok():
            d.destroy(); sh = getattr(self.app, "shuffle", None)
            if sh is not None: sh.keep_cfg(); sh.reload()
            self.reload()
        btn(d, "OK", ok, accent=True).pack(anchor="e", pady=(8, 0))

    def save_cfg(self):
        self.app.cfg.update(npcfr=self.npcfr_dir.get(), arena2=self.arena2_dir.get(), streaming=self.streaming_dir.get(),
                            weeb=self.weeb_dir.get(), orig_src=self.orig_src.get(), sfw=self.sfw_dir.get(),
                            censored=self.censored.get(), cen_portrait=self.cen_portrait.get(), others=self.others, patch_dir=self.patch_dir.get())
        self.app.store_cfg()

    def reload(self):
        if any(f.dirty for f in self.files) and not messagebox.askyesno("Weeberfall Editor", "Unsaved changes will be lost. Reload?"):
            return
        with self.busy("Loading NPC files and textures…"):
            self._reload()

    def _reload(self):
        self.save_cfg()
        roots = self.index_roots()
        npc = Path(self.npcfr_dir.get()) if self.npcfr_dir.get() else None
        if npc and npc.is_dir() and npc.name.lower() != "flatreplacements" and (npc / "FlatReplacements").is_dir():
            npc = npc / "FlatReplacements"
        self.status.config(text="Scanning folders…"); self.cv.update_idletasks()
        with self.busy("Loading NPC files and textures…", tasks=["Scanning textures", "Reading NPC files"]) as B:
            self.a2 = D.Arena2(self.arena2_dir.get()); self.reload_index_only(); B.done("Scanning textures", f"{len(self.index.files)} PNG/WAV")
            js = sorted(npc.glob("*.json")) if npc and npc.is_dir() else []; files = []
            for k, p_ in enumerate(js, 1):
                files.append(N.NpcFile(p_)); B.step("Reading NPC files", k, len(js), p_.name)
            if not js: B.done("Reading NPC files", "none")
            self.files = files               # swapped in whole: repaints during the load still see the old list
        for f in self.files: f.source = None
        self.load_others()
        cats = sorted({r.get("Category") for f in self.files for r in f.records if r.get("Category")})
        self.w["Category"]["widget"].config(values=cats)
        facs = {r.get("FactionId") for f in self.files for r in f.records if isinstance(r.get("FactionId"), int)}
        known = {v for v, _ in D.FACTIONS}
        self.w["FactionId"]["widget"].config(values=["-1 - Any"] + [str(v) for v in sorted(facs - known - {-1})] + [D.label(D.FACTIONS, v) for v, _ in D.FACTIONS])
        self.fi = self.ri = None; self.fill_files(); self.rlb.delete(0, "end")
        bad = sum(1 for f in self.files if f.error)
        self.status.config(text=f"{len(self.files)} files, {sum(len(f.records) for f in self.files)} records"
                                f"{f', {bad} with invalid JSON (⚠)' if bad else ''}. {len(self.index.files)} PNG/WAV found."
                                + ("" if self.a2.ok else " No arena2 set (only needed for vanilla originals).")
                                if self.files else "Set the NPCFR folder under Folders…")
        if self.files: self.flb.selection_set(0); self.pick_file()
        self.show_migrate()

    def show_migrate(self):
        try:
            if N.needs_migrate(self.npcfr_folder()): self.mig_btn.pack(side="right", padx=(0, 4))
            else: self.mig_btn.pack_forget()
        except Exception: pass

    def migrate_btn(self):
        """One click: every CM key of your NPCFR files goes into ConversationMode/<same name> (npcfr.migrate_folder
        checks it three times and changes nothing if anything is off)."""
        npc = self.npcfr_folder()
        if not npc: return messagebox.showinfo("Migrate", "Set the NPCFR folder under Folders first.")
        if any(f.dirty for f in self.files):
            return messagebox.showinfo("Migrate", "Save or reload your changed files first, so the move starts from what is on disk.")
        if not messagebox.askyesno("Migrate", f"Move the Conversation Mode, Dynamic Portraits and censor keys out of the files in\n{npc}\n"
                                   f"into\n{npc.parent / N.SIDE_FOLDER}\n\nThe NPC Flat Replacer keys stay exactly as they are. "
                                   "Everything is checked before and after writing; if any check fails nothing is changed. "
                                   "The old files go to the Recycle Bin.\n\nThe game needs the versions of Conversation Mode, "
                                   "Dynamic Portraits, WeeberfallCensor and the game link that read this folder.\n\nMove them now?"):
            return
        with self.busy("Moving the CM keys…"):
            try: ok, lines = N.migrate_folder(npc, D.trash_many)
            except Exception as ex: ok, lines = False, [f"Migrate stopped before writing anything: {ex}"]
            self._reload()
        (messagebox.showinfo if ok else messagebox.showerror)("Migrate", "\n".join(lines))
        self.say(lines[0])

    def fill_files(self):
        ytop = self.flb.yview()[0]
        self.flb.delete(0, "end"); act = self.filter_active(); self.fmap = []
        view = self.view.get()
        for fi, f in enumerate(self.files):
            src = getattr(f, "source", None)
            if view != "All" and (src or "Weeberfall") != view: continue
            hits = sum(1 for r in f.records if self.rec_matches(r)) if act else len(f.records)
            if act and not hits: continue
            self.fmap.append(fi)
            iss = [x for r in f.records for x in self.issues(r, f)]
            mark = "⚠ " if f.error or any(l == "error" for l, _, _ in iss) else ("! " if iss else "")
            self.flb.insert("end", f"{mark}{'* ' if f.dirty else ''}{f'[{src}] ' if src else ''}{f.name}  ({f'{hits}/' if act else ''}{len(f.records)})")
            if f.error or any(l == "error" for l, _, _ in iss): self.flb.itemconfig("end", fg=WARN_LIGHT)
            elif iss: self.flb.itemconfig("end", fg=WARN_SOFT)
            if fi in (getattr(self, "_hl", None) or {}).get("files", ()): self.flb.itemconfig("end", bg=self.HL_BG)
        if self.fi in self.fmap: self.flb.selection_set(self.fmap.index(self.fi))
        self.flb.yview_moveto(ytop)          # keep the scroll position when the list is rebuilt

    def issues(self, r, f=None):
        f = f or (self.files[self.fi] if self.fi is not None else None)
        key = json.dumps(r, sort_keys=True, default=str) + f"|{f.archive if f else None}"
        c = self._iss_cache.get(id(r))
        if c and c[0] == key: return c[1]
        res = N.record_issues(r, f.archive if f else None, self.index, self.res) + self.censor_issues(r) + self.xml_issues(r) + self.ss_issues(r)
        self._iss_cache[id(r)] = (key, res); return res

    def png_size(self, p):
        try: m = p.stat().st_mtime
        except OSError: return None
        k = (str(p), m)
        if k not in self._size_cache:
            try:
                with Image.open(p) as im: self._size_cache[k] = im.size
            except Exception: self._size_cache[k] = None
        return self._size_cache[k]

    def censor_issues(self, r):
        """Weeberfall DE's _Cen twins of this record's sprite / portraits: NPC Flat Replacer stretches both to the same box,
        so a different PNG size distorts one of them. (Fewer _Cen frames is fine: the game ends the chain there.)"""
        base = getattr(self, "unc_index", None)
        if base is None: return []
        out = []; ra, rr, fp = r.get("ReplaceTextureArchive"), r.get("ReplaceTextureRecord"), r.get("FlatPortrait")
        stems = []
        if isinstance(ra, int) and isinstance(rr, int): stems.append(("ReplaceTextureRecord", f"{ra:03d}_{rr}", f"sprite {ra}_{rr}"))
        if isinstance(fp, int) and fp > 502:
            for cif in D.CIF_CANDIDATES:
                for low in ("", "_Low"):
                    for mood in ("", "_Hap", "_Ang"):
                        st = f"{cif}_{fp}{low}{mood}"
                        if base.get(f"{st}{D.CEN}-0"): stems.append(("FlatPortrait", st, "portrait " + st.split("_", 1)[1]))
        for key, st, what in stems:
            c, u = base.get(f"{st}{D.CEN}-0"), base.get(f"{st}-0")
            if not c or not u: continue
            cs, us = self.png_size(c), self.png_size(u)
            if cs and us and cs != us: out.append(("warn", key, f"censored {what}: {cs[0]}x{cs[1]}px, regular is {us[0]}x{us[1]}px"))
        return out

    def add_to_manifest(self, folder, sibling, names):
        """List new files in the mod's .dfmod.json (next to an existing sibling's entry) so the packer includes them."""
        for root in (folder, folder.parent, folder.parent.parent):
            for mf in root.glob("*.dfmod.json"):
                try:
                    d = json.loads(mf.read_text(encoding="utf-8-sig")); fl = d.get("Files") or []
                    ref = next((x for x in fl if Path(str(x).replace("\\", "/")).name.lower() == sibling.lower()), None)
                    if ref is None: continue
                    pre = str(ref).replace("\\", "/").rsplit("/", 1)[0]; have = {str(x).lower() for x in fl}
                    fl += [f"{pre}/{n}" for n in names if f"{pre}/{n}".lower() not in have]
                    d["Files"] = fl; mf.write_text(json.dumps(d, indent=4, ensure_ascii=False), encoding="utf-8")
                    return mf.name
                except Exception as ex:
                    self.say(f"Could not update {mf.name}: {ex}")
        return None

    def file_tip(self, e):
        if not self.files: return ""
        i = self.flb.nearest(e.y); bb = self.flb.bbox(i)
        if bb is None or not (bb[1] <= e.y <= bb[1] + bb[3]) or i >= len(self.fmap): return ""
        f = self.files[self.fmap[i]]; lines = []
        if f.error: lines.append(f"Invalid JSON: {f.error}. Read with fixes: {', '.join(f.fixes) or 'none'}. Saving writes strict JSON.")
        bad = [(n + 1, x) for n, r in enumerate(f.records) for x in self.issues(r, f)]
        for n, (l, k, m) in bad[:12]: lines.append(f"#{n}: {m}")
        if len(bad) > 12: lines.append(f"... {len(bad) - 12} more")
        return "\n".join(lines)

    def rec_tip(self, e):
        if self.fi is None: return ""
        recs = self.files[self.fi].records; i = self.rlb.nearest(e.y); bb = self.rlb.bbox(i)
        if bb is None or not (bb[1] <= e.y <= bb[1] + bb[3]) or i >= len(self.rmap): return ""
        r = recs[self.rmap[i]]; iss = self.issues(r)
        rows = self.report_rows(r)
        rep_line = ""
        if rows is not None:
            game = [x for x in rows if x[8] == "game"]; van = [x for x in rows if x[8] == "vanilla"]
            regs = sorted({D.REGIONS[x[0]] for x in game if 0 <= x[0] < len(D.REGIONS)})
            n = sum(x[5] for x in game)
            mods = sorted({x[7] for x in game if x[7]})
            rep_line = (f"In game: NPC {r.get('TextureArchive')}_{r.get('TextureRecord')} is placed {n}x in {len(regs)} region(s)"
                        + (f": {', '.join(regs[:6])}{' ...' if len(regs) > 6 else ''}" if regs else " (not found in any interior)")
                        + (f"; vanilla {sum(x[5] for x in van)}x" if self.report.get("vanilla") else "")
                        + (f"; in interiors from {', '.join(mods[:4])}{' ...' if len(mods) > 4 else ''}" if mods else ""))
            ro = self.npc_roles(r.get("TextureArchive"), r.get("TextureRecord"))
            if ro:
                rep_line += "\nRoles: " + ", ".join(f"{self.role_name(nf) or '?'} ({n}x)" for nf, n in sorted(ro.items(), key=lambda t: -t[1])[:5])
        return "\n".join([rep_line] * bool(rep_line) + [("Error: " if l == "error" else "") + m + ("" if k in self.w or k is None else "") for l, k, m in iss])

    def role_name(self, nf):
        if nf is None or nf < 0: return ""
        R = getattr(self, "report", None) or {}
        return (R.get("roles") or {}).get(nf) or f"faction {nf}"

    def npc_roles(self, a, rec, kind=None, bt=None):
        """{npcFaction: count} for NPC a_rec in the report (optionally only vanilla/game rows, one building type)."""
        out = {}
        for row in ((getattr(self, "report", None) or {}).get("by") or {}).get((a, rec), []):
            if kind and row[8] != kind: continue
            if bt is not None and row[2] != bt: continue
            if row[9] is not None and row[9] >= 0: out[row[9]] = out.get(row[9], 0) + row[5]
        return out

    def mark_fields(self, r):
        """Red fields on the right for problems that can be fixed there; their tooltip says what is wrong."""
        self._field_msgs = {}
        for l, k, m in (self.issues(r) if r else []):
            if k in self.w: self._field_msgs.setdefault(k, []).append(m)
        for key, w in self.w.items():
            bad = key in self._field_msgs; wid = w["widget"]
            if isinstance(wid, ttk.Combobox): wid.config(style="Bad.Stone.TCombobox" if bad else "Stone.TCombobox")
            elif isinstance(wid, (tk.Entry, tk.Label)) and w["kind"] not in ("bool", "flag"): wid.config(bg=BAD if bad else BG)
            elif w["kind"] in ("bool", "flag"): w["cell"].config(bg="#a02a18" if bad else PANEL)

    def rec_label(self, i, r):
        return f"{i + 1}. {r.get('Description') or r.get('Replacement') or N.replacement_label(r)}"

    def fill_records(self):
        same = getattr(self, "_rlb_fi", None) == self.fi; ytop = self.rlb.yview()[0] if same else 0.0
        self._rlb_fi = self.fi
        self.rlb.delete(0, "end"); self.rmap = []
        if self.fi is None: return
        act = self.filter_active()
        for i, r in enumerate(self.files[self.fi].records):
            if act and not self.rec_matches(r): continue
            self.rmap.append(i)
            self.rlb.insert("end", self.rec_label(i, r))
            iss = self.issues(r)
            if any(l == "error" for l, _, _ in iss): self.rlb.itemconfig("end", fg=WARN_LIGHT)
            elif iss: self.rlb.itemconfig("end", fg=WARN_SOFT)
            if (self.fi, i) in (getattr(self, "_hl", None) or {}).get("recs", ()): self.rlb.itemconfig("end", bg=self.HL_BG)
        self.rlb.yview_moveto(ytop)

    def pick_file(self):
        s = self.flb.curselection()
        if not s: return
        a = self.flb.index("active")          # several selected (for a body scan): show the last clicked one
        row = a if a in s else (self.fmap.index(self.fi) if self.fi in self.fmap and self.fmap.index(self.fi) in s else s[0])
        if len(s) > 1 and self.fmap[row] == self.fi: return     # only the selection grew
        self.fi = self.fmap[row]; f = self.files[self.fi]; self.fill_records()
        if f.error:
            self.msg.config(text=f"{f.name} is not valid JSON ({f.error}). Read with fixes: {', '.join(f.fixes) or 'none'}. "
                                 "Saving writes strict JSON.")
        if self.rmap: self.rlb.selection_set(0); self.pick_record()
        else: self.ri = None

    def cur(self):
        pm = getattr(self, "pm", None)
        if pm is not None:
            return pm["items"][pm["sel"]]["draft"] if pm["sel"] is not None and pm["items"] else None
        if self.fi is None or self.ri is None: return None
        recs = self.files[self.fi].records
        return recs[self.ri] if 0 <= self.ri < len(recs) else None

    def shown_row(self):
        """The record shown on the right: the last clicked one of the selection (Shift/Ctrl-click select several)."""
        s = self.rlb.curselection()
        if not s: return None
        a = self.rlb.index("active")
        if a in s: return a
        if self.ri in self.rmap and self.rmap.index(self.ri) in s: return self.rmap.index(self.ri)
        return s[0]

    def selected_records(self):
        """Indices (in the current file) of every selected record; the shown one if nothing else."""
        if self.fi is None: return []
        rows = [self.rmap[i] for i in self.rlb.curselection() if i < len(self.rmap)]
        return rows or ([self.ri] if self.ri is not None else [])

    def pick_record(self):
        row = self.shown_row()
        if row is None: return
        if getattr(self, "ss_on", None) is not None and self.ss_on.get() and self.rmap[row] != self.ri:
            self.ss_on.set(False); play_wav(None)
        if self.rmap[row] == self.ri and len(self.rlb.curselection()) > 1: return    # only the selection grew
        if self.rmap[row] != self.ri:                   # a new NPC always starts on the upper neutral portrait
            self.low.set(False); self.mood.set("")
        self.ri = self.rmap[row]; self.load_fields(self.cur())

    def has_low(self, rec=None):
        """True when this portrait ID has its own lower (_Low) portrait files (any mood)."""
        if rec is None:
            r = self.cur(); rec = r.get("FlatPortrait") if r else None
        if not isinstance(rec, int): return False
        try:
            return any(self.res.ix.frames(f"{cif}_{rec}_Low{m}") for cif in D.CIF_CANDIDATES for m in ("", "_Hap", "_Ang"))
        except Exception: return False

    def load_fields(self, r):
        """Fill the right-hand form from record r and refresh the preview."""
        self._loading = True
        try:
            for key, w in self.w.items():
                present = key in r; w["use"].set(present or not w["optional"]); v = r.get(key)
                if w["kind"] in ("bool", "flag"): w["var"].set(bool(v))
                elif w["kind"] == "regions": w["var"].set(self.regions_text(v))
                elif w["kind"] == "taggroup":
                    g = key.split(":", 1)[1]; t = group_tag(r, g); w["var"].set(tag_show(g, t) if t else TAG_NONE)
                elif w["kind"] == "look": self.load_look(r, w)
                elif w["kind"] == "activity":
                    on_ = self.activity_of(r)
                    for c_, v_ in self.ac_var.items(): v_.set(c_ in on_)
                    w["var"].set(", ".join(dict(ACTIVITIES)[c_] for c_ in on_) or "-")
                elif w["kind"] == "second":
                    sp_ = r.get(self.K_SECOND); w["var"].set(sp_ if sp_ in ("Male", "Female") else "-")
                elif w["kind"] == "outfit":
                    if key == "LookOutfit": self.load_outfit(r, w)
                elif w["kind"] == "lowerfrom":
                    lf = r.get("CenLowerFrom") if isinstance(r.get("CenLowerFrom"), dict) else {}
                    for m, short in LOWER_MOODS: w["var"][m].set(bool(lf.get(m, lf.get(short))))
                elif w["kind"] == "combo_int": w["var"].set("" if v is None else D.label(FIELDS_BY[key][3] or [], v) if key != "FactionId" else D.label([(-1, "Any")] + D.FACTIONS, v))
                else: w["var"].set("" if v is None else str(v))
                if type(w["widget"]) is tk.Entry: w["widget"].config(bg=BG)
            extra = {k: v for k, v in r.items() if k not in SPEC_KEYS}
            self.extra.delete("1.0", "end"); self.extra.insert("1.0", json.dumps(extra, ensure_ascii=False) if extra else "")
        finally:
            self._loading = False
        self.tag_rows(r); self.view_rows()
        self.show_msgs(); self.refresh_preview(); self.pod_btn_text()

    @property
    def K_LOOK(self): return "LookCen" if self.cen_portrait.get() else "Look"

    @property
    def K_OUTFIT(self): return "OutfitCen" if self.cen_portrait.get() else "Outfit"

    @property
    def K_ACTIVITY(self): return "ActivityCen" if self.cen_portrait.get() else "Activity"

    @property
    def K_SECOND(self): return "SecondPersonCen" if self.cen_portrait.get() else "SecondPerson"

    def activity_menu(self, w):
        """Pick list under the Activity box (above it when there is no room before the taskbar); one tick per click."""
        r = self.cur()
        if r is None: return
        child = group_tag(r, "Age") == "Child"
        m = tk.Menu(self.cv, tearoff=0, bg=BG, fg=FG, activebackground=ACCENT, activeforeground="#ffffff", selectcolor=FG)
        for c, t in ACTIVITIES:
            if c == ACTIVITY_LEWD[0]: m.add_separator()
            m.add_checkbutton(label=t, variable=self.ac_var[c], command=lambda: self.on_change("Activity"),
                              state="disabled" if child and c in ACTIVITY_LEWD else "normal")
        m.update_idletasks()
        x, y = w.winfo_rootx(), w.winfo_rooty() + w.winfo_height(); mh = m.winfo_reqheight()
        if y + mh > _work_area_bottom(w): y = max(0, w.winfo_rooty() - mh)
        try: m.tk_popup(x, y)
        finally: m.grab_release()

    def activity_of(self, r):
        """Activity words of r in the current view (list; an editor 0.7.45 single word is read as a list of one)."""
        v = r.get(self.K_ACTIVITY); v = [v] if isinstance(v, str) else v if isinstance(v, list) else []
        out = []
        for a in v:
            a = ACTIVITY_OLD.get(a, a)
            if a in dict(ACTIVITIES) and a not in out: out.append(a)
        return out

    def view_rows(self):
        """Lower borrow is a Censored-view setting: its row shows only there."""
        w = self.w.get("CenLowerFrom")
        if not w: return
        for wid in (w["label"], w["cell"]):
            if wid is None: continue
            if self.cen_portrait.get(): wid.grid()
            else: wid.grid_remove()

    def rec_file(self):
        """The editable file the shown record belongs to (None in Patch mod mode)."""
        if getattr(self, "pm", None) is not None or self.fi is None: return None
        f = self.files[self.fi]
        return f if getattr(f, "source", None) in (None, "Patch") else None

    def look_default_role(self, f, k):
        d = (f.side or {}).get("Default") if f is not None and isinstance(f.side, dict) else None
        v = d.get(k) if isinstance(d, dict) else None
        return v.get("Role") if isinstance(v, dict) else None

    def load_look(self, r, w):
        k = self.K_LOOK; f = self.rec_file(); v = r.get(k)
        role = v.get("Role") if isinstance(v, dict) else None
        dr = self.look_default_role(f, k)
        if dr:
            first = f"File default ({dr})"
            w["widget"].config(values=[first, "None"] + list(LOOK_ROLES))
            nulls = f.side_nulls.get(N.SC.identity(r), ()) if f is not None else ()
            w["var"].set(role if role else "None" if (k in nulls or isinstance(v, dict)) else first)
        else:
            w["widget"].config(values=["-"] + list(LOOK_ROLES)); w["var"].set(role or "-")

    def set_look(self, x, f, k, role, explicit_none):
        """Role on one record (other Look keys are kept); explicit_none = no Role even though the file has a default."""
        look = dict(x.get(k)) if isinstance(x.get(k), dict) else {}
        if role: look["Role"] = role
        else: look.pop("Role", None)
        if look: N.set_field(x, k, look)
        else: x.pop(k, None)
        if f is not None:
            ident = N.SC.identity(x); nl = f.side_nulls.setdefault(ident, set())
            if explicit_none and not look: nl.add(k)
            else: nl.discard(k)
            if not nl: f.side_nulls.pop(ident, None)

    @staticmethod
    def outfit_text(o):
        o = o or {}; on = o.get("Type"); bits = [dict(OUTFITS).get(on, on or "-")]
        if o.get("Exposure") in EXPOSURES and on in EXPOSURE_NAMES: bits.append(EXPOSURE_NAMES[on][EXPOSURES.index(o["Exposure"])])
        bits += [o[k] for k in ("Quality", "Garment") if o.get(k)]
        if o.get("Exposed"): bits.append("bare " + ", ".join(e.replace("Breasts:", "breasts ").lower() for e in o["Exposed"]))
        return ", ".join(bits)

    def of_tip(self, t):
        return (("Censored version: " if self.cen_portrait.get() else "") + t + " Follows the NPC into its other records. "
                "Saved as \"" + self.K_OUTFIT + "\" (Type, Exposure, Quality, Garment, Exposed). Conversation Mode does not read these yet.")

    @staticmethod
    def outfit_of(v):
        """Outfit keys of a Look object -> dict with only the keys that are set (canonical words)."""
        v = v if isinstance(v, dict) else {}
        return {k: v[k] for k in OUTFIT_KEYS if v.get(k) not in (None, "", [])}

    def outfit_vals(self, w, r=None):
        """Form -> {key: value or None}. Exposure/Quality/Garment only where they fit the outfit; switching the outfit keeps
        the Exposure step (its name changes with the outfit)."""
        V = w["var"]; on = {n: c for c, n in OUTFITS}.get(V["outfit"].get())
        names = EXPOSURE_NAMES.get(on, ())
        cur = self.outfit_of(r.get(self.K_OUTFIT)) if r is not None else {}
        ex = (EXPOSURES[names.index(V["exp"].get())] if V["exp"].get() in names else
              cur.get("Exposure") if V["exp"].get() != "-" and cur.get("Exposure") in EXPOSURES and names else None)
        q = V["qual"].get() if V["qual"].get() in QUALITIES and on not in (None, "None") else None
        g = V["garm"].get() if V["garm"].get() in GARMENTS and on == "Clothing" else None
        bare = []
        if V["br"].get() == "One": bare.append("Breasts:One")
        elif V["br"].get() == "Both": bare.append("Breasts:Both")
        if V["butt"].get(): bare.append("Butt")
        if V["crotch"].get(): bare.append("Crotch")
        if on == "None": ex = q = g = None
        return dict(Type=on, Exposure=ex if on else None, Quality=q, Garment=g, Exposed=bare or None)

    def set_look_vals(self, x, k, vals):
        """Set / remove these keys in record x's object k (Outfit / OutfitCen; other keys in it are kept)."""
        look = dict(x.get(k)) if isinstance(x.get(k), dict) else {}
        for kk, vv in vals.items():
            if vv in (None, "", []): look.pop(kk, None)
            else: look[kk] = list(vv) if isinstance(vv, list) else vv
        if look: N.set_field(x, k, look)
        else: x.pop(k, None)

    def load_outfit(self, r, w):
        V = w["var"]; o = self.outfit_of(r.get(self.K_OUTFIT)); on = o.get("Type")
        name = dict(OUTFITS).get(on, "-")
        names = EXPOSURE_NAMES.get(on, ())
        was = self._loading; self._loading = True
        try:
            V["outfit"].set(name)
            self.of_exp.config(values=["-"] + list(names), state="readonly" if names else "disabled")
            ex = o.get("Exposure"); V["exp"].set(names[EXPOSURES.index(ex)] if ex in EXPOSURES and names else "-")
            self.of_qual.config(state="readonly" if on and on != "None" else "disabled"); V["qual"].set(o.get("Quality") or "-")
            self.of_garm.config(state="readonly" if on == "Clothing" else "disabled"); V["garm"].set(o.get("Garment") or "-")
            bare = o.get("Exposed") or []
            V["br"].set("One" if "Breasts:One" in bare else "Both" if "Breasts:Both" in bare else "-")
            V["butt"].set("Butt" in bare); V["crotch"].set("Crotch" in bare)
        finally: self._loading = was

    def look_for_file(self):
        r = self.cur(); f = self.rec_file()
        if r is None or f is None: return self.say("Pick a record of one of your files first.")
        if not f.side_mode():
            return self.say("File defaults live in the ConversationMode sidecar: click Migrate (top left) first.")
        k = self.K_LOOK; v = r.get(k); role = v.get("Role") if isinstance(v, dict) else None
        d = f.side_default
        if role: d[k] = {"Role": role}
        else: d.pop(k, None)
        f.dirty = True; self.fill_files(); self.load_fields(r)
        self.say(f"{f.name}: file default Role {'= ' + role if role else 'removed'}"
                 f"{' (censored version)' if k == 'LookCen' else ''}. Records without their own Role use it (not saved yet).")

    def tag_rows(self, r):
        """Show a tag group's picker only where it applies (TAG_GROUP_SHOW), e.g. Khajiit form only for the Khajiit name bank."""
        for g, test in TAG_GROUP_SHOW.items():
            w = self.w.get("NpcTag:" + g)
            if not w: continue
            show = r is not None and (test(r) or group_tag(r, g) is not None)
            for wid in (w["label"], w["cell"]):
                if wid is None: continue
                if show: wid.grid()
                else: wid.grid_remove()

    def regions_text(self, v):
        if not isinstance(v, list) or not v: return "(blank)"
        if -1 in v: return "All regions"
        return ", ".join(D.REGIONS[i] if 0 <= i < len(D.REGIONS) else str(i) for i in v)

    # ---------- editing
    def on_change(self, key):
        if self._loading: return
        r = self.cur()
        if r is None: return
        if key in ("TextureArchive", "TextureRecord", "ReplaceTextureArchive", "ReplaceTextureRecord", "FlatTextureName", "Description"):
            self.br_refresh_soon()
            if key in ("TextureArchive", "TextureRecord"): self.cv.after_idle(self.pod_btn_text)
        pm = getattr(self, "pm", None)
        if pm is None:
            f = self.files[self.fi]
            fis = self.live_files(r)
            wk = (self.w.get(key) or {}).get("kind")
            if wk in ("look", "outfit", "lowerfrom", "activity", "second"):        # these follow the NPC: its twins' files go in the same undo step
                fis = sorted(set(fis if isinstance(fis, list) else [fis]) | {i for i, _ in self.npc_twins(r)})
            self.snap(("field", self.fi, self.ri, key), fi=fis)
        if key == "__extra__":
            txt = self.extra.get("1.0", "end").strip()
            try:
                extra = json.loads(txt) if txt else {}
                assert isinstance(extra, dict)
            except Exception:
                self.extra.config(bg=BAD); return
            self.extra.config(bg=BG)
            for k in [k for k in r if k not in SPEC_KEYS and k not in extra]: del r[k]
            for k, v in extra.items():
                if k not in SPEC_KEYS: r[k] = v
        else:
            w = self.w[key]
            if w["kind"] == "taggroup":
                g = key.split(":", 1)[1]; v = tag_word(w["var"].get(), g); v = None if v in ("", TAG_NONE) else v
                set_group_tag(r, g, v)
                if g in TAG_FOLLOWS_NPC and pm is None: self.tag_to_twins(r, g, v)
            elif w["kind"] == "look":
                k = self.K_LOOK; ch = w["var"].get(); role = ch if ch in LOOK_ROLES else None; none = ch == "None"
                f0 = self.rec_file(); self.set_look(r, f0, k, role, none)
                if pm is None:
                    tw = [(i, x) for i, x in self.npc_twins(r) if x.get(k) != r.get(k)]
                    if tw:
                        for i, x in tw: self.set_look(x, self.files[i], k, role, none); self.files[i].dirty = True
                        self.say(f"Role: {role or 'none'} also set on {len(tw)} other record(s) of this NPC (not saved yet).")
            elif w["kind"] in ("activity", "second"):
                if w["kind"] == "activity":
                    k = self.K_ACTIVITY; words = [c for c, _ in ACTIVITIES if self.ac_var[c].get()]
                    if group_tag(r, "Age") == "Child" and any(c in ACTIVITY_LEWD for c in words):
                        words = [c for c in words if c not in ACTIVITY_LEWD]
                        for c in ACTIVITY_LEWD: self.ac_var[c].set(False)
                        self.say("Lewd acts are never kept on a record tagged Age Child.")
                    val = words or None; what = "Activity"
                    w["var"].set(", ".join(dict(ACTIVITIES)[c] for c in words) or "-")
                else:
                    k = self.K_SECOND; val = w["var"].get() if w["var"].get() in ("Male", "Female") else None; what = "Second person"
                tw = self.npc_twins(r) if pm is None else []
                for x in [r] + [x for _, x in tw]:
                    if val and not (w["kind"] == "activity" and x is not r and group_tag(x, "Age") == "Child"
                                    and any(c in ACTIVITY_LEWD for c in val)):
                        N.set_field(x, k, list(val) if isinstance(val, list) else val)
                    elif x is r or not val: x.pop(k, None)
                for i, x in tw: self.files[i].dirty = True
                if tw: self.say(f"{what} also set on {len(tw)} other record(s) of this NPC (not saved yet).")
            elif w["kind"] == "outfit":
                w = self.w["LookOutfit"]; k = self.K_OUTFIT; vals = self.outfit_vals(w, r)
                self.set_look_vals(r, k, vals); self.load_outfit(r, w)
                if pm is None:
                    tw = [(i, x) for i, x in self.npc_twins(r) if x.get(k) != r.get(k)]
                    if tw:
                        for i, x in tw: self.set_look_vals(x, k, vals); self.files[i].dirty = True
                        self.say(f"Outfit also set on {len(tw)} other record(s) of this NPC (not saved yet).")
            elif w["kind"] == "lowerfrom":
                vals = {m: bool(w["var"][m].get()) for m, _ in LOWER_MOODS}
                if any(vals.values()): N.set_field(r, key, vals)
                else: r.pop(key, None)
                if pm is None:
                    tw = [(i, x) for i, x in self.npc_twins(r) if x.get(key) != r.get(key)]
                    if tw:
                        for i, x in tw:
                            if key in r: N.set_field(x, key, dict(r[key]))
                            else: x.pop(key, None)
                            self.files[i].dirty = True
                        self.say(f"Lower borrow also set on {len(tw)} other record(s) of this NPC (not saved yet).")
            elif w["kind"] == "flag":
                if w["var"].get(): N.set_field(r, key, True)
                else: r.pop(key, None)
                if key == "CensoredHide" and pm is None: self.flag_to_twins(r, key, bool(w["var"].get()))
            elif not w["use"].get():
                r.pop(key, None)
            elif w["kind"] != "regions":
                ok, val = self.parse(w)
                if type(w["widget"]) is tk.Entry: w["widget"].config(bg=BG if ok else BAD)
                if not ok: self.msg.config(text=f"{key}: not a valid value"); return
                N.set_field(r, key, val)
        if pm is not None:
            pm["items"][pm["sel"]]["edited"] = True; self.pm_fill_items()
        else:
            f.dirty = True; self.fill_files()
            if self.ri in self.rmap:
                row = self.rmap.index(self.ri); self.rlb.delete(row); self.rlb.insert(row, self.rec_label(self.ri, r)); self.rlb.selection_set(row)
        if key == "NameBank": self.tag_rows(r)
        if pm is None: self.live_push(r, key)
        self.show_msgs()
        if key in ("TextureArchive", "TextureRecord", "ReplaceTextureArchive", "ReplaceTextureRecord", "FlatPortrait",
                   "Width", "Height", "UseExactDimensions"):
            if self._prev_job: self.cv.after_cancel(self._prev_job)
            self._prev_job = self.cv.after(350, self.refresh_preview)

    # ---------- undo / redo (Ctrl+Z / Ctrl+Y): snapshots of one file's records; typing in one field is one step
    def snap(self, tag=None, fi=None):
        """fi: one file index or a list of them (one undo step for all)."""
        if self._hold_snap or self._loading: return
        fi = self.fi if fi is None else fi
        if fi is None: return
        now = time.time()
        if tag is not None and tag == self._snap_tag and now - self._snap_t < 2.0:
            self._snap_t = now; return
        self._snap_tag, self._snap_t = tag, now
        self._undo.append(self._state(fi)); del self._undo[:-300]; self._redo.clear()

    def _state(self, fis):
        fis = fis if isinstance(fis, list) else [fis]
        return [(self.files[i], json.loads(json.dumps(self.files[i].records)), self.files[i].dirty, self.ri if i == self.fi else None)
                for i in fis]

    def _key_cmd(self, e, fn, typing_ok):
        if getattr(self.app, "mode", "edit") != "edit": return
        if getattr(self, "pm", None) is not None: return      # Patch mod mode: record shortcuts are off
        if isinstance(e.widget, tk.Toplevel) and e.widget is not self.cv.winfo_toplevel(): return
        w = e.widget
        if not typing_ok and isinstance(w, (tk.Entry, tk.Text, ttk.Combobox, ttk.Entry, tk.Listbox)): return   # keep normal keys there
        fn(); return "break"

    def focus_filter(self):
        e = getattr(self, "flt_entry", None)
        if e: e.focus_set(); e.select_range(0, "end")

    def step_record(self, d):
        if self.fi is None or not self.rmap: return
        row = self.rmap.index(self.ri) if self.ri in self.rmap else -1
        row = max(0, min(len(self.rmap) - 1, row + d))
        self.rlb.selection_clear(0, "end"); self.rlb.selection_set(row); self.rlb.see(row); self.pick_record()

    # ---------- Fix all: the Auto fixes for every Weeberfall / patch record, picked from a list first
    def fix_candidates(self):
        out = []   # (fi, ri, key, old, new)
        for fi, f in enumerate(self.files):
            if getattr(f, "source", None) not in (None, "Patch"): continue
            for ri, r in enumerate(f.records):
                if r.get("Replacement") and r["Replacement"] != N.replacement_label(r):
                    out.append((fi, ri, "Replacement", r["Replacement"], N.replacement_label(r)))
                fp, ra, rr = r.get("FlatPortrait"), r.get("ReplaceTextureArchive"), r.get("ReplaceTextureRecord")
                if isinstance(fp, int) and isinstance(ra, int) and isinstance(rr, int) and fp >= 1000 and not self.res.determine_cif(fp):
                    a = N.auto_portrait(r)
                    if a != fp and self.res.determine_cif(a): out.append((fi, ri, "FlatPortrait", fp, a))
        return out

    def fix_all_dialog(self):
        cands = self.fix_candidates()
        if not cands: return messagebox.showinfo("Fix all", "Nothing to fix: no stale Replacement labels or Portrait IDs that Auto would change.")
        d = tk.Toplevel(self.cv, bg=PANEL, padx=8, pady=8); d.title("Fix all"); d.geometry("900x520"); d.transient(self.cv.winfo_toplevel())
        lab(d, f"{len(cands)} fix(es). Untick (click) any you don't want, then Apply. Nothing is saved until you Save the files; Ctrl+Z undoes it all.", wraplength=860, justify="left").pack(anchor="w")
        fr = tk.Frame(d, bg=PANEL); fr.pack(fill="both", expand=True, pady=4)
        sb = tk.Scrollbar(fr); sb.pack(side="right", fill="y")
        lb = tk.Listbox(fr, selectmode="multiple", bg=BG, fg=FG, selectbackground=ACCENT, highlightthickness=0, exportselection=False,
                        yscrollcommand=sb.set, font=("Consolas", 10)); lb.pack(fill="both", expand=True); sb.config(command=lb.yview)
        for fi, ri, k, old, new in cands:
            lb.insert("end", f"{self.files[fi].name} #{ri + 1}  {k}: {old}  ->  {new}")
        lb.selection_set(0, "end")
        row = tk.Frame(d, bg=PANEL); row.pack(fill="x")
        btn(row, "All", lambda: lb.selection_set(0, "end")).pack(side="left")
        btn(row, "None", lambda: lb.selection_clear(0, "end")).pack(side="left", padx=4)

        def apply():
            pick = [cands[i] for i in lb.curselection()]
            if not pick: return d.destroy()
            self.snap(fi=sorted({c[0] for c in pick}))
            for fi, ri, k, old, new in pick:
                N.set_field(self.files[fi].records[ri], k, new); self.files[fi].dirty = True
            self._iss_cache = {}; d.destroy()
            self.fill_files(); self.fill_records_keep(); self.show_msgs()
            if self.cur() is not None and self.ri in self.rmap: self.pick_record()
            self.say(f"Fixed {len(pick)} value(s) in {len({c[0] for c in pick})} file(s) (not saved yet; Ctrl+Z undoes).")
        btn(row, "Apply", apply, accent=True).pack(side="right"); btn(row, "Cancel", d.destroy).pack(side="right", padx=4)
        d.apply = apply

    def _key_undo(self, e, fn):
        if getattr(self.app, "mode", "edit") != "edit": return
        if isinstance(e.widget, tk.Toplevel) and e.widget is not self.cv.winfo_toplevel(): return
        fn(); return "break"

    def _restore(self, src, dst, what):
        if not src: return self.say(f"Nothing to {what}.")
        st = [x for x in src.pop() if x[0] in self.files]
        if not st: return self.say(f"Nothing to {what} (file was closed).")
        dst.append(self._state([self.files.index(x[0]) for x in st]))
        for f, recs, dirty, ri_ in st: f.records = recs; f.dirty = dirty
        f, _, _, ri = st[0]
        if self.fi is not None and self.files[self.fi] in [x[0] for x in st]:
            f, _, _, ri = next(x for x in st if x[0] is self.files[self.fi])
        self._snap_tag = None; self._iss_cache = {}
        fi = self.files.index(f)
        self.fill_files(); self.select_file(fi); self.fill_records()
        if f.records: self.select_rec(min(ri if ri is not None else 0, len(f.records) - 1))
        self.say(f"{what.capitalize()}: {f.name} ({len(self._undo)} undo / {len(self._redo)} redo left). Files moved on disk are not undone.")

    def undo(self): self._restore(self._undo, self._redo, "undo")
    def redo(self): self._restore(self._redo, self._undo, "redo")

    def parse(self, w):
        kind, raw = w["kind"], w["var"].get()
        if kind == "bool": return True, bool(raw)
        s = str(raw).strip()
        if kind in ("str", "combo_str"): return True, s
        if kind in ("int", "combo_int"):
            v = D.parse_label(s); return (v is not None), v
        if kind == "float":
            try: return True, float(s)
            except ValueError: return False, None
        return True, s

    def show_msgs(self):
        r = self.cur()
        if r is None: self.msg.config(text=""); self.mark_fields(None); return
        probs = self.issues(r)
        self.msg.config(text="\n".join(("✖ " if l == "error" else "• ") + m for l, _, m in probs), fg=WARN if probs else DIM)
        self.mark_fields(r)

    def auto(self, key):
        r = self.cur()
        if r is None: return
        try:
            v = N.replacement_label(r) if key == "Replacement" else N.auto_portrait(r)
        except Exception: return
        self.w[key]["use"].set(True); self.w[key]["var"].set(str(v))

    def regions_dialog(self):
        r = self.cur()
        if r is None: return
        cur = r.get("Regions") if isinstance(r.get("Regions"), list) else [-1]
        d = tk.Toplevel(self.cv, bg=PANEL, padx=10, pady=10); d.title("Regions"); d.transient(self.cv.winfo_toplevel())
        allv = tk.BooleanVar(value=-1 in cur)
        tk.Checkbutton(d, text="All regions (-1)", variable=allv, **CHK).pack(anchor="w")
        lb = tk.Listbox(d, selectmode="multiple", height=24, width=40, exportselection=False, bg=BG, fg=FG,
                        selectbackground=ACCENT, highlightthickness=0)
        for i, n in enumerate(D.REGIONS):
            lb.insert("end", f"{i:2d}  {n}")
            if i in cur: lb.selection_set(i)
        lb.pack(fill="both", expand=True, pady=6)

        def ok():
            v = [-1] if allv.get() or not lb.curselection() else list(lb.curselection())
            self.snap(); N.set_field(r, "Regions", v); self.w["Regions"]["var"].set(self.regions_text(v))
            self.files[self.fi].dirty = True; self.fill_files(); self.show_msgs(); d.destroy()
        btn(d, "OK", ok, accent=True).pack(anchor="e")

    def new_record(self, template=None):
        if self.fi is None: return
        f = self.files[self.fi]; r = json.loads(json.dumps(template if template is not None else NEW_RECORD))
        if template is None and f.archive and f.archive >= 69000:
            used = [x.get("ReplaceTextureRecord", -1) for x in f.records if x.get("ReplaceTextureArchive") == f.archive]
            r["ReplaceTextureArchive"] = f.archive; r["ReplaceTextureRecord"] = max([-1] + [u for u in used if isinstance(u, int)]) + 1
            r["FlatPortrait"] = N.auto_portrait(r); r["Replacement"] = N.replacement_label(r)
            cats = [x.get("Category") for x in f.records if x.get("Category")]
            if cats: r["Category"] = cats[0]
        self.snap(); f.records.append(r); f.dirty = True; self.fill_files(); self.fill_records()
        self.select_rec(len(f.records) - 1)

    def dup_record(self):
        r = self.cur()
        if r is not None: self.new_record(r)

    def del_record(self):
        r = self.cur()
        if r is None or not messagebox.askyesno("Weeberfall Editor", f"Delete record {self.ri + 1}?"): return
        self.snap(); f = self.files[self.fi]; del f.records[self.ri]; f.dirty = True; self.fill_files(); self.fill_records()
        if f.records: self.select_rec(min(self.ri, len(f.records) - 1))

    def move(self, d):
        r = self.cur()
        if r is None: return
        recs = self.files[self.fi].records; j = self.ri + d
        if not 0 <= j < len(recs): return
        self.snap(); recs[self.ri], recs[j] = recs[j], recs[self.ri]; self.files[self.fi].dirty = True
        self.fill_files(); self.fill_records(); self.select_rec(j)

    def note_new_png(self, p):
        self.__dict__.setdefault("_new_pngs", set()).add(str(p))

    def unbuilt_note(self):
        n = len(getattr(self, "_new_pngs", ()))
        return (f" {n} image(s) you added or pasted are saved on disk but not in the game yet: click Build > Save & build "
                "to put them in the .dfmod.") if n else ""

    def save_file(self):
        if self.fi is None: return
        f = self.files[self.fi]
        if getattr(f, "source", None) not in (None, "Patch"):
            return messagebox.showinfo("Save", f"{f.name} belongs to {f.source} and is read-only here.\n\n"
                                       "Select a record and click Patch to copy it into your patch file, then change it there.")
        probs = f.save()
        if probs:
            messagebox.showerror("Not saved", f"{f.name} has problems that would make bad JSON:\n\n" + "\n".join(m for _, m in probs[:20]))
            return
        self.fill_files(); self.fill_records()
        if self.ri is not None and self.ri in self.rmap: self.rlb.selection_set(self.rmap.index(self.ri))
        self.status.config(text=f"Saved {f.name}." + self.unbuilt_note())

    def dirty_files(self):
        return [f for f in self.files if f.dirty and getattr(f, "source", None) in (None, "Patch")]

    def save_all(self):
        """Saves every changed Weeberfall / patch file. -> list of 'file: problem' for files that were not saved."""
        bad = []; n = 0; todo = self.dirty_files()
        with self.busy("Saving…", tasks=["Saving files"]) as B:
            for k, f in enumerate(todo, 1):
                probs = f.save()
                if probs: bad.append(f"{f.name}: {probs[0][1]}")
                else: n += 1
                B.step("Saving files", k, len(todo), f.name)
        ri = self.ri; self.fill_files(); self.fill_records()
        if ri is not None and ri in self.rmap: self.rlb.selection_set(self.rmap.index(ri))
        self.status.config(text=f"Saved {n} file(s)." + (f" {len(bad)} not saved: " + "; ".join(bad[:3]) if bad else "") + self.unbuilt_note())
        return bad

    def save_all_btn(self):
        if not self.dirty_files(): return self.say("Nothing to save.")
        bad = self.save_all()
        if bad: messagebox.showerror("Not saved", "These files have problems that would make bad JSON:\n\n" + "\n".join(bad[:20]))

    # ---------- checks
    def check_dialog(self):
        if not self.files: return
        res = N.check_all(self.files, self.index, self.res)
        d = tk.Toplevel(self.cv, bg=PANEL, padx=8, pady=8); d.title("Check"); d.geometry("980x560")
        counts = {}
        for r in res: counts[r[0]] = counts.get(r[0], 0) + 1
        lab(d, "   ".join(f"{k}: {v}" for k, v in counts.items()) or "No problems found.").pack(anchor="w")
        show = {k: tk.BooleanVar(value=k != "overlap") for k in ("error", "conflict", "warn", "overlap")}
        row = tk.Frame(d, bg=PANEL); row.pack(fill="x")
        tree = ttk.Treeview(d, columns=("lvl", "file", "rec", "msg"), show="headings", style="Stone.Treeview")
        for c, t, wd in (("lvl", "Level", 70), ("file", "File", 220), ("rec", "#", 40), ("msg", "Problem", 620)):
            tree.heading(c, text=t); tree.column(c, width=wd, stretch=(c == "msg"))

        def fill():
            tree.delete(*tree.get_children())
            for i, r in enumerate(res):
                if show[r[0]].get(): tree.insert("", "end", iid=str(i), values=r)
        for k, v in show.items():
            tk.Checkbutton(row, text=k, variable=v, command=fill, **CHK).pack(side="left")
        lab(row, "  (overlap = several records can replace the same NPC at the same priority; double-click to open)", fg=DIM).pack(side="left")
        tree.pack(fill="both", expand=True, pady=4); fill()
        fb = btn(row, "Fix all…", lambda: (d.destroy(), self.fix_all_dialog()), accent=True); fb.pack(side="right")
        Tip(fb, lambda e: "Apply the Auto fixes everywhere (stale Replacement labels, Portrait IDs whose portraits only exist under "
                          "the Auto number), after a list to pick from.")

        def goto(e):
            s = tree.selection()
            if not s: return
            lvl, fname, rec, _ = res[int(s[0])]
            for i, f in enumerate(self.files):
                if f.name == fname:
                    self.select_file(i)
                    if rec: self.select_rec(rec - 1)
        tree.bind("<Double-1>", goto)

    # ---------- PNG import
    def import_pngs(self):
        if self.fi is None: return messagebox.showinfo("Weeberfall Editor", "Pick a category file first.")
        folder = filedialog.askdirectory(title="Folder with replacement PNGs")
        if not folder: return
        f = self.files[self.fi]; pngs = sorted(Path(folder).glob("*.png"), key=lambda p: p.name.lower())
        named, other = {}, []
        for p in pngs:
            m = re.match(r"^(\d+)_(\d+)-(\d+)$", p.stem)
            if m: named.setdefault((int(m.group(1)), int(m.group(2))), []).append(p)
            else: other.append(p)
        copies = []
        if other:
            arch = f.archive or 69000
            used = {x.get("ReplaceTextureRecord") for x in f.records if x.get("ReplaceTextureArchive") == arch} | \
                   {rec for (a, rec) in named if a == arch} | {int(k[0].split("_")[1].split("-")[0]) for k in self.index.files
                                                                if k[1] == ".png" and re.match(rf"^0*{arch}_\d+-0$", k[0])}
            nxt = 0
            if messagebox.askyesno("Import PNGs", f"{len(other)} PNG(s) don't use the archive_record-frame naming.\n\n"
                                   f"Give each one its own record in archive {arch} (next free numbers) and copy them into a Textures folder you pick?"):
                for p in other:
                    while nxt in used: nxt += 1
                    used.add(nxt); named[(arch, nxt)] = [p]; copies.append((p, f"{arch}_{nxt}-0.png")); nxt += 1
        existing = {(x.get("ReplaceTextureArchive"), x.get("ReplaceTextureRecord")) for x in f.records}
        new = [k for k in sorted(named) if k not in existing]
        if not new: return messagebox.showinfo("Import PNGs", "Every PNG in that folder already has a record in this file.")
        inside = any(str(Path(folder).resolve()).lower().startswith(str(Path(r).resolve()).lower())
                     for r in [self.app.mods.get(), self.streaming_dir.get(), self.weeb_dir.get()] if r)
        if not inside or copies:
            if not copies:
                copies = [(p, p.name) for k in new for p in named[k]]
            dest = filedialog.askdirectory(title="Copy the PNGs into which Textures folder? (Cancel = don't copy)", initialdir=self.app.mods.get() or None)
            if dest:
                for src, nm in copies:
                    shutil.copy2(src, Path(dest) / nm)
        tmpl = self.cur() or NEW_RECORD
        self.snap(fi=self.files.index(f))
        for a, rec in new:
            r = json.loads(json.dumps(tmpl)); r["ReplaceTextureArchive"], r["ReplaceTextureRecord"] = a, rec
            r["FlatPortrait"] = N.auto_portrait(r)
            if "Replacement" in r: r["Replacement"] = N.replacement_label(r)
            if "Description" in r: r["Description"] = ""
            f.records.append(r)
        f.dirty = True; self.fill_files(); self.fill_records()
        self.status.config(text=f"Added {len(new)} record(s) from {Path(folder).name}, copied from the selected record. Fill in Original archive/record and Description.")
        self.reload_index_only()
        self.select_rec(len(f.records) - len(new))

    def sfw_roots(self):
        w = Path(self.sfw_dir.get()) if self.sfw_dir.get() else None
        if not w or not w.is_dir(): return []
        return [w / n for n in ("Textures", "Sound") if (w / n).is_dir()] or [w]

    def toggle_censored(self):
        """Sprite window: Regular <-> Censored (the _Cen sprite set)."""
        self.toggle_cen_portrait(); return
        self.say("Sprite window: Censored. It shows the _Cen sprite where one exists; PNGs you drop now are saved as _Cen frames."
                 if self.censored.get() else "Sprite window: Regular.")

    def toggle_cen_portrait(self):
        """Portrait window: Regular <-> Censored (the _Cen portrait set, with its own spots, mouth and tags)."""
        self.cen_portrait.set(not self.cen_portrait.get()); self.censored.set(self.cen_portrait.get())   # one switch: portrait + sprite
        with self.busy("Censored…" if self.cen_portrait.get() else "Regular…"):
            self.save_cfg_soon(); self.rewrap_index(); self.paint_cen_btn(); self.refresh_preview()
        self._lt_vis = None
        try: self.lt_show(); self.pf_view_show()
        except Exception: pass
        try:
            if self.cur() is not None: self.load_fields(self.cur())
            else: self.view_rows()
        except Exception: pass
        self.say("Portraits: Censored. You see and edit the _Cen portraits (drops are saved as _Cen, spots/mouth/tags go to the "
                 "censored settings); Up/Down without a _Low_Cen portrait stays Upper, like in game. Click the button again for Regular."
                 if self.cen_portrait.get() else "Portraits: Regular.")

    PORTRAIT_KEYS = ("PortraitFocus", "MouthOverlay", "PortraitTags")

    def mirror_state(self, r):
        has = lambda suf: [k for k in self.PORTRAIT_KEYS if r.get(k + suf)]
        return has(""), has("Cen")

    def mirror_tip(self):
        r = self.cur()
        if r is None: return "Mirror: copy portrait settings (spots, mouth, tags) between the Regular and Censored portraits."
        reg, cen = self.mirror_state(r)
        way = ("Regular -> Censored" if reg and not cen else "Censored -> Regular" if cen and not reg else
               f"both have settings: copies the shown version ({'Censored' if self.cen_portrait.get() else 'Regular'}) "
               "to the other, after a second click" if reg else "nothing to copy yet")
        return ("Mirror portrait settings (spots/focus, mouth overlay, Down tags) between the Regular and Censored portraits of this "
                f"NPC (every record with the same Portrait ID). Now: {way}.")

    def mirror_settings(self):
        r = self.cur()
        if r is None: return self.say("Pick a record first.")
        reg, cen = self.mirror_state(r)
        if not reg and not cen: return self.say("Mirror: neither the Regular nor the Censored portrait has spots, mouth or tags yet.")
        if reg and cen:
            src = "Cen" if self.cen_portrait.get() else ""
            if getattr(self, "_mirror_armed", None) != (id(r), src) or time.time() - getattr(self, "_mirror_t", 0) > 4:
                self._mirror_armed, self._mirror_t = (id(r), src), time.time()
                return self.say(f"Both versions have settings. Click Mirror again within 4 s to copy "
                                f"{'Censored -> Regular' if src else 'Regular -> Censored'} (the shown version wins; "
                                "switch Regular/Censored to copy the other way).")
        else:
            src = "" if reg else "Cen"
        self._mirror_armed = None
        dst = "" if src else "Cen"
        peers = self.mo_peers(r)
        self.snap(fi=sorted({i for i, _ in peers}))
        for i, x in peers:
            for k in self.PORTRAIT_KEYS:
                v = r.get(k + src)
                if v: N.set_field(x, k + dst, json.loads(json.dumps(v)))
                else: x.pop(k + dst, None)
            self.files[i].dirty = True
        self.fill_files(); self.fill_records_keep(); self.refresh_preview()
        self.say(f"Mirrored {'Censored -> Regular' if src else 'Regular -> Censored'} portrait settings to {len(peers)} record(s) "
                 "with this Portrait ID (not saved yet).")

    def paint_cen_btn(self):
        b = getattr(self, "cen_btn", None)
        if b is None: return
        on = self.cen_portrait.get(); t = "Censored" if on else "Regular"
        img = btn_face(t, on, 12); b.config(image=img[0], width=img[1], height=img[2]); b._img = img

    def index_roots(self):
        """(Censored on: the censor patch first.) Weeberfall mod (only its Textures/Sound, not backups), then StreamingAssets,
        then the packer's Mods folder."""
        roots = []
        w = Path(self.weeb_dir.get()) if self.weeb_dir.get() else None
        if w and w.is_dir():
            sub = [w / n for n in ("Textures", "Sound") if (w / n).is_dir()]
            roots += sub or [w]
        sa = Path(self.streaming_dir.get()) if self.streaming_dir.get() else None
        if sa: roots += [sa / "Textures", sa / "Sound"]
        return roots + [self.app.mods.get()] + [r for _, r in getattr(self, "other_roots", [])]

    def xml_roots(self):
        """Texture XMLs (scaleX/scaleY) count only from the Weeberfall mod (the censor patch first when Censored is on)
        and loose StreamingAssets - not from other mods in the packer's Mods folder, which may carry same-named copies."""
        roots = []
        w = Path(self.weeb_dir.get()) if self.weeb_dir.get() else None
        if w and w.is_dir(): roots.append(w / "Textures" if (w / "Textures").is_dir() else w)
        sa = Path(self.streaming_dir.get()) if self.streaming_dir.get() else None
        if sa: roots.append(sa / "Textures")
        return roots

    def busy(self, text="Loading…", tasks=()):
        """In-window progress box over the editor while a slow step runs on the UI thread (no extra window, user rule).
        One bar per task: tasks named up front, or added by the first step() for a new name. step(task, done, total, detail)
        moves a bar and lets Windows repaint (at most every 60 ms), so the window never shows "Not responding". While the box
        is up it holds the mouse and keys, so nothing can be changed halfway. Nested busy() calls share the outer box."""
        ed = self

        class _Busy:
            def __enter__(self_):
                ed._busy_n = getattr(ed, "_busy_n", 0) + 1
                if ed._busy_n == 1:
                    ed._busy_rows = {}; ed._busy_t = 0.0
                    try:
                        box = tk.Frame(ed.app, bg="#000000", bd=0)
                        inner = tk.Frame(box, bg=PANEL, padx=22, pady=12); inner.pack(padx=2, pady=2)
                        ed._busy_title = olab(inner, text, size=16, solid=True); ed._busy_title.pack(anchor="w")
                        ed._busy_inner = inner
                        box.place(relx=0.5, rely=0.45, anchor="center"); box.lift()
                        ed._busy_box = box; ed.app.config(cursor="watch")
                        try: box.grab_set(); box.focus_set()
                        except Exception: pass
                    except Exception: ed._busy_box = None
                elif getattr(ed, "_busy_box", None) is not None and text:
                    try: self_._prev = ed._busy_title.cget("text"); ed._busy_title.config(text=text)
                    except Exception: pass
                for t in tasks: self_.step(t, 0, 0)
                self_.pump(force=True)
                return self_

            def row(self_, task):
                r = ed._busy_rows.get(task)
                if r is None and getattr(ed, "_busy_box", None) is not None:
                    f = tk.Frame(ed._busy_inner, bg=PANEL); f.pack(anchor="w", fill="x", pady=(6, 0))
                    lab = olab(f, task, size=12, solid=True); lab.pack(anchor="w")
                    try:
                        st = ttk.Style(); st.configure("Busy.Horizontal.TProgressbar", background="#b02020", troughcolor=BG,
                                                       bordercolor="#000000", lightcolor="#d03030", darkcolor="#801010")
                    except Exception: pass
                    bar = ttk.Progressbar(f, orient="horizontal", mode="determinate", maximum=1, length=420,
                                          style="Busy.Horizontal.TProgressbar")
                    bar.pack(anchor="w", pady=(2, 0))
                    r = ed._busy_rows[task] = dict(lab=lab, bar=bar, name=task)
                return r

            def step(self_, task, done, total, detail=""):
                """Move the bar of this task (done of total; total 0 = waiting) and repaint now and then."""
                r = self_.row(task)
                if r is not None:
                    try:
                        r["bar"].config(maximum=max(1, total), value=min(done, max(1, total)) if total else 0)
                        r["lab"].config(text=f"{task}: {done}/{total}" + (f"  {detail}" if detail else "") if total else
                                        f"{task}: waiting" if done == 0 else f"{task}: done")
                    except Exception: pass
                self_.pump(force=bool(total) and done >= total)

            def done(self_, task, detail=""):
                r = self_.row(task)
                if r is not None:
                    try: r["bar"].config(maximum=1, value=1); r["lab"].config(text=f"{task}: done" + (f"  {detail}" if detail else ""))
                    except Exception: pass
                self_.pump(force=True)

            def pump(self_, force=False):
                if getattr(ed, "_busy_box", None) is None: return
                now = time.time()
                if not force and now - ed._busy_t < 0.06: return
                ed._busy_t = now
                try: ed.app.update_idletasks(); ed.app.update()
                except Exception: pass

            def __exit__(self_, *a):
                ed._busy_n -= 1
                if ed._busy_n > 0 and getattr(self_, "_prev", None) is not None:
                    try: ed._busy_title.config(text=self_._prev)
                    except Exception: pass
                if ed._busy_n == 0:
                    try:
                        if ed._busy_box:
                            try: ed._busy_box.grab_release()
                            except Exception: pass
                            ed._busy_box.destroy()
                        ed.app.config(cursor="")
                    except Exception: pass
                    ed._busy_box = None; ed._busy_rows = {}
                return False
        return _Busy()

    def rewrap_index(self):
        """Regular/Censored switch: same files, other view; no folder rescan."""
        if getattr(self, "unc_index", None) is None: return self.reload_index_only()
        self._iss_cache = {}
        self.index = D.CensoredIndex(self.unc_index, sprites=self.censored.get(), portraits=self.cen_portrait.get())
        self.res = D.PortraitResolver(self.index, self.a2)

    def reload_index_only(self):
        with self.busy("Scanning textures…"):
            base = D.AssetIndex(self.index_roots()); self.xml_index = D.AssetIndex(self.xml_roots())
        self._iss_cache = {}
        # Censored = Weeberfall DE's own <stem>_Cen twins (the separate SFW patch is retired): the view shows what the game
        # loads with Censored on, and drops / edits go to the _Cen names
        self.unc_index = base; self.sfw_index = None; self.sfw_pbases = {}
        self.index = D.CensoredIndex(base, sprites=self.censored.get(), portraits=self.cen_portrait.get())
        self.res = D.PortraitResolver(self.index, self.a2)

    # ---------- other mods + patches
    def others_dialog(self):
        d = tk.Toplevel(self.cv, bg=PANEL, padx=10, pady=10); d.title("Other mods (for patches)"); d.transient(self.cv.winfo_toplevel())
        lab(d, "Mods to read NPCFR JSON (any FlatReplacements folder inside) and graphics (.dfmod, Textures) from.\n"
               "Their files appear in the list as [mod] name.json, read-only; use Patch to copy a record into your patch file.",
            fg=DIM, justify="left").pack(anchor="w")
        lb = tk.Listbox(d, width=80, height=8, bg=BG, fg=FG, selectbackground=ACCENT, highlightthickness=0)
        lb.pack(fill="x", pady=4)
        for o in self.others: lb.insert("end", o)
        def add(path):
            if path and path not in self.others: self.others.append(path); lb.insert("end", path)
        r = tk.Frame(d, bg=PANEL); r.pack(fill="x")
        btn(r, "Add folder…", lambda: add(filedialog.askdirectory(parent=d))).pack(side="left")
        btn(r, "Add .zip / .dfmod…", lambda: [add(p) for p in filedialog.askopenfilenames(parent=d, filetypes=[("Mod", "*.zip *.dfmod")])]).pack(side="left", padx=4)
        def rem():
            for i in reversed(lb.curselection()): self.others.pop(i); lb.delete(i)
        btn(r, "Remove", rem).pack(side="left")
        lab(d, "Patch folder (your patch FlatReplacements JSON is written here)").pack(anchor="w", pady=(8, 0))
        r2 = tk.Frame(d, bg=PANEL); r2.pack(fill="x")
        tk.Entry(r2, textvariable=self.patch_dir, width=70, bg=BG, fg=FG, insertbackground=FG, relief="sunken", bd=2).pack(side="left", fill="x", expand=True, ipady=3)
        btn(r2, "…", lambda: self.patch_dir.set(filedialog.askdirectory(parent=d) or self.patch_dir.get())).pack(side="right", padx=(4, 0))
        btn(d, "OK", lambda: (d.destroy(), self.save_cfg(), self.reload()), accent=True).pack(anchor="e", pady=(8, 0))

    def cache_dir(self):
        c = Path(os.environ.get("APPDATA", Path.home())) / "DfmodPacker" / "cache"; c.mkdir(parents=True, exist_ok=True); return c

    def load_others(self):
        """Read each other mod: FlatReplacements JSON -> read-only files tagged with the mod name; its .dfmod files are
        unpacked once into the cache so their sprites/portraits preview; loose Textures are indexed too."""
        import zipfile, dfmod_pack
        self.other_roots = []; names = ["All", "Weeberfall"]
        for o in self.others:
            p = Path(o)
            if not p.exists(): continue
            name = p.stem if p.is_file() else p.name
            root = p
            if p.suffix.lower() == ".zip":
                root = self.cache_dir() / ("zip_" + re.sub(r"[^\w.-]", "_", p.stem))
                stamp = root / ".stamp"
                if not stamp.exists() or stamp.read_text() != str(p.stat().st_mtime):
                    shutil.rmtree(root, ignore_errors=True); root.mkdir(parents=True)
                    with zipfile.ZipFile(p) as z: z.extractall(root)
                    stamp.write_text(str(p.stat().st_mtime))
            dfmods = [root] if root.suffix.lower() == ".dfmod" else (sorted(root.rglob("*.dfmod")) if root.is_dir() else [])
            for dm in dfmods:
                c = self.cache_dir() / ("dfmod_" + re.sub(r"[^\w.-]", "_", dm.stem)); stamp = c / ".stamp"
                try:
                    if not stamp.exists() or stamp.read_text() != str(dm.stat().st_mtime):
                        shutil.rmtree(c, ignore_errors=True); c.mkdir(parents=True)
                        dfmod_pack.unpack(dm, c, log=lambda *a: None); stamp.write_text(str(dm.stat().st_mtime))
                    self.other_roots.append((name, c))
                except Exception as ex:
                    self.say(f"Could not read {dm.name}: {ex}")
            if root.is_dir():
                self.other_roots.append((name, root))
                for j in sorted(q for q in root.rglob("*.json") if q.parent.name.lower() == "flatreplacements"):
                    try:
                        nf = N.NpcFile(j); nf.source = name; self.files.append(nf)
                    except Exception: pass
            if name not in names: names.append(name)
        pd = Path(self.patch_dir.get()) if self.patch_dir.get() else None
        if pd and pd.is_dir():
            for j in sorted(pd.glob("*.json")):
                nf = N.NpcFile(j); nf.source = "Patch"; self.files.append(nf)
            names.append("Patch")
        self.view_names = names
        if hasattr(self, "view_cb"): self.view_cb.config(values=names)
        if self.view.get() not in names: self.view.set("All")
        if self.other_roots: self.reload_index_only()

    def patch_record(self):
        r = self.cur()
        if r is None: return
        f = self.files[self.fi]; src = getattr(f, "source", None) or "Weeberfall"
        pf = self.patch_file(src)
        if pf is None: return
        name = pf.name
        nr = json.loads(json.dumps(r))
        if isinstance(nr.get("Priority"), int): nr["Priority"] += 1
        if "Replacement" in nr: nr["Replacement"] = N.replacement_label(nr)
        self.snap(fi=self.files.index(pf)); pf.records.append(nr); pf.dirty = True
        self.fill_files(); self.select_file(self.files.index(pf)); self.select_rec(len(pf.records) - 1)
        self.say(f"Copied into {name} with Priority {nr.get('Priority')} (wins over the original). Change it to your content, then Save file.")

    # ---------- New file: in-window form under "Category files"; the same button opens and closes it
    def npcfr_folder(self):
        npc = Path(self.npcfr_dir.get()) if self.npcfr_dir.get() else None
        if npc and npc.is_dir() and npc.name.lower() != "flatreplacements" and (npc / "FlatReplacements").is_dir():
            npc = npc / "FlatReplacements"
        return npc if npc and npc.is_dir() else None

    def archive_users(self):
        """{archive: [what uses it]} for files, records and PNGs, so a new file gets a number nobody uses."""
        use = {}
        for f in self.files:
            if f.archive is not None: use.setdefault(f.archive, []).append(f"file {f.name}")
            for r in f.records:
                a = r.get("ReplaceTextureArchive")
                if isinstance(a, int) and a >= 0 and f.archive != a: use.setdefault(a, []).append(f"records in {f.name}")
        for stem, ext in self.index.files:
            m = re.match(r"^0*(\d+)_\d+-\d+$", stem) if ext == ".png" else None
            if m: use.setdefault(int(m.group(1)), []).append("PNGs")
        return {a: list(dict.fromkeys(v)) for a, v in use.items()}

    def toggle_new_file(self):
        if self.nf_on:
            for w in self.nf_box.winfo_children():
                if w is not getattr(self.nf_box, "_glass", None): w.destroy()
            self.nf_box.pack_forget(); self.nf_on = False
            img = btn_face("New file", False, 12); self.nf_btn.config(image=img[0], width=img[1], height=img[2]); self.nf_btn._img = img
            return self.repaint()
        if self.npcfr_folder() is None: return self.say("New file: set the NPCFR folder first (Folders).")
        self.nf_on = True
        img = btn_face("New file", True, 12); self.nf_btn.config(image=img[0], width=img[1], height=img[2]); self.nf_btn._img = img
        B = self.nf_box; B.pack(fill="x", pady=(2, 0), after=self.nf_hdr)
        users = self.archive_users()
        # after the highest Weeberfall archive in use: the gaps between categories are kept for each category's "part 2"
        top_ = max([a for a in users if 69000 <= a <= 69999], default=68999)
        free = next((a for a in range(top_ + 1, 70000) if a not in users), None) or next((a for a in range(69000, 70000) if a not in users), 69999)
        arch = tk.StringVar(value=str(free)); name = tk.StringVar()
        r = tk.Frame(B, bg=PANEL); r.pack(fill="x")
        olab(r, "Archive").pack(side="left")
        ea = tk.Entry(r, textvariable=arch, width=6, bg=BG, fg=FG, insertbackground=FG, relief="sunken", bd=2); ea.pack(side="left", padx=(3, 6), ipady=1)
        Tip(ea, lambda e: "Texture archive for this file's NPCs (Weeberfall: 69000-69999). Filled with the next number after the highest one in use, so the gaps kept for each category's part 2 stay free.")
        olab(r, "Name").pack(side="left")
        en = tk.Entry(r, textvariable=name, bg=BG, fg=FG, insertbackground=FG, relief="sunken", bd=2); en.pack(side="left", padx=(3, 0), fill="x", expand=True, ipady=1)
        Tip(en, lambda e: "What the file holds, e.g. Temple of Mara. Spaces become _ in the file name.")
        info = olab(B, "", fg=DIM, wraplength=300, justify="left"); info.pack(anchor="w", fill="x")
        r2 = tk.Frame(B, bg=PANEL); r2.pack(fill="x", pady=(2, 0))
        cb = btn(r2, "Create file", lambda: create(), accent=True); cb.pack(side="left")

        def plan():
            try: a = int(arch.get().strip())
            except ValueError: return None, "Archive must be a number."
            n = re.sub(r"[^\w.-]+", "_", name.get().strip()).strip("_.")
            if not n: return None, f"Type a name. The file will be {a}_<name>.json."
            path = self.npcfr_folder() / f"{a}_{n}.json"
            if path.exists(): return None, f"{path.name} already exists."
            taken = [x for x in users.get(a, []) if x.startswith("file ")]
            if taken: return None, f"Archive {a} already has its own file ({taken[0][5:]}). Pick another number."
            msg = f"Creates {path.name} (empty) in {path.parent.name}."
            if not 69000 <= a <= 69999: msg += " Note: outside Weeberfall's 69000-69999 range."
            if users.get(a): msg += f" Note: archive {a} is already used by " + ", ".join(users[a][:2]) + "."
            return path, msg

        def show(*a_):
            path, msg = plan(); info.config(text=msg, fg=FG if path else DIM)

        def create():
            path, msg = plan()
            if not path: return self.say("New file: " + msg)
            path.write_text("[\n]\n", encoding="utf-8")
            nf = N.NpcFile(path); nf.source = None
            own = [i for i, f in enumerate(self.files) if getattr(f, "source", None) is None]
            at = next((i for i in own if self.files[i].name.lower() > path.name.lower()), (own[-1] + 1) if own else 0)
            self.files.insert(at, nf)
            self.toggle_new_file(); self.fill_files(); self.select_file(at)
            self.say(f"Made {path.name}. Click New NPC to add its first character.")

        arch.trace_add("write", show); name.trace_add("write", show)
        en.bind("<Return>", lambda e: create()); ea.bind("<Return>", lambda e: create())
        show(); en.focus_set(); self.repaint()

    # ---------- New NPC: one dialog to drop the PNGs in, pick the vanilla NPC it replaces, numbers filled automatically
    def next_free_record(self, f):
        arch = f.archive or 69000
        used = {x.get("ReplaceTextureRecord") for x in f.records if x.get("ReplaceTextureArchive") == arch}
        used |= {int(m.group(1)) for (stem, ext) in self.index.files if ext == ".png"
                 for m in [re.match(rf"^0*{arch}_(\d+)-0$", stem)] if m}
        n = 0
        while n in used: n += 1
        return arch, n

    @staticmethod
    def _same_png(a, b):
        """b already holds a's picture: the same file, or the same bytes."""
        try:
            if not Path(b).is_file(): return False
            if os.path.samefile(a, b): return True
            return Path(a).stat().st_size == Path(b).stat().st_size and Path(a).read_bytes() == Path(b).read_bytes()
        except OSError: return False

    def numbers_from_names(self, arch, sprites, portraits):
        """(record, portrait id, notes) taken from the dropped files' own names (69069_6-0.png, TFAC00I0.RCI_6906906-0.png) when
        nothing else uses them; None where the names don't give one. A frame name already in the Textures folder only counts as
        free when it is that very picture (dropped from there, or an identical copy)."""
        notes, rec, fp = [], None, None
        w = self.weeb_dir.get(); tex = None
        if w and Path(w).is_dir():
            tex = next((q for q in Path(w).iterdir() if q.is_dir() and q.name.lower() == "textures"), None) or Path(w) / "Textures"
        nums = {(int(m.group(1)), int(m.group(2))) for p in sprites for m in [re.match(r"^0*(\d+)_(\d+)-\d+$", Path(p).stem)] if m}
        if sprites and len(nums) == 1:
            a, n = next(iter(nums))
            if all(re.match(r"^0*\d+_\d+-\d+$", Path(p).stem) for p in sprites):
                taken = any(x.get("ReplaceTextureArchive") == a and x.get("ReplaceTextureRecord") == n for g in self.files for x in g.records)
                clash = tex is not None and any((tex / f"{a:03d}_{n}-{i}.png").exists() and not self._same_png(p, tex / f"{a:03d}_{n}-{i}.png")
                                                for i, p in enumerate(sprites))
                if a != arch: notes.append(f"the file name says archive {a}, this file uses {arch}")
                elif taken: notes.append(f"{a}_{n} from the file name is already a record")
                elif clash: notes.append(f"other pictures already use {a}_{n}")
                else: rec = n
        ids = {int(m.group(1)) for p in portraits for m in [re.match(r"^TFAC00I0\.RCI_(\d+)-\d+$", Path(p).stem, re.I)] if m}
        if portraits and len(ids) == 1 and all(re.match(r"^TFAC00I0\.RCI_\d+-\d+$", Path(p).stem, re.I) for p in portraits):
            i0 = next(iter(ids))
            cr = tex and (next((q for q in tex.iterdir() if q.is_dir() and q.name.lower() == "cifrci"), None) if tex.is_dir() else None)
            taken = any(x.get("FlatPortrait") == i0 for g in self.files for x in g.records)
            clash = cr is not None and any((cr / f"TFAC00I0.RCI_{i0}-{i}.png").exists() and not self._same_png(p, cr / f"TFAC00I0.RCI_{i0}-{i}.png")
                                           for i, p in enumerate(portraits))
            if taken: notes.append(f"Portrait ID {i0} from the file name is already used")
            elif clash: notes.append(f"other portraits already use {i0}")
            else: fp = i0
        return rec, fp, notes

    def new_npc_dialog(self):
        if not self.files: return messagebox.showinfo("New NPC", "Load the NPCFR folder first (Folders…).")
        d = tk.Toplevel(self.cv, bg=PANEL, padx=12, pady=10); d.title("New NPC"); d.transient(self.cv.winfo_toplevel())
        st = dict(sprite=[], portrait=[])
        names = [f.name for f in self.files]
        fvar = tk.StringVar(value=self.files[self.fi].name if self.fi is not None else names[0])
        lab(d, "Faction / category file").grid(row=0, column=0, sticky="w")
        ttk.Combobox(d, textvariable=fvar, values=names, state="readonly", width=40, style="Stone.TCombobox").grid(row=0, column=1, sticky="ew", pady=2)
        lab(d, "Replaces vanilla NPC").grid(row=1, column=0, sticky="w")
        ovar = tk.StringVar()
        ocb = ttk.Combobox(d, textvariable=ovar, width=40, style="Stone.TCombobox"); ocb.grid(row=1, column=1, sticky="ew", pady=2)
        lab(d, "Description").grid(row=2, column=0, sticky="w")
        dvar = tk.StringVar(); tk.Entry(d, textvariable=dvar, bg=BG, fg=FG, insertbackground=FG, relief="sunken", bd=2).grid(row=2, column=1, sticky="ew", pady=2)
        zones = {}
        for row, (k, text) in enumerate((("sprite", "Sprite PNGs (frames, in name order)"), ("portrait", "Portrait PNGs (neutral idle frames)")), start=3):
            z = tk.Label(d, text=f"{text}\n\ndrop files here or click to browse", bg=BG, fg=DIM, relief="sunken", bd=2, height=5, wraplength=420)
            z.grid(row=row, column=0, columnspan=2, sticky="ew", pady=4); zones[k] = z
        info = lab(d, "", fg=TEXT, wraplength=460, justify="left"); info.grid(row=5, column=0, columnspan=2, sticky="w", pady=(4, 6))
        d.columnconfigure(1, weight=1)

        def originals():
            f = self.files[names.index(fvar.get())]; seen = {}
            for x in f.records + [y for g in self.files for y in g.records]:
                ta, tr = x.get("TextureArchive"), x.get("TextureRecord")
                if isinstance(ta, int) and isinstance(tr, int) and (ta, tr) not in seen:
                    cap = self.a2.caption(ta, tr) if self.a2.ok else ""
                    seen[(ta, tr)] = f"{ta}_{tr}" + (f" - {cap}" if cap else (f" - {x.get('Description')}" if x.get("Description") else ""))
            return list(seen.values())

        def update(*a):
            f = self.files[names.index(fvar.get())]; arch, rec = self.next_free_record(f)
            ocb.config(values=originals())
            nrec, nfp, notes = self.numbers_from_names(arch, st["sprite"], st["portrait"])
            if nrec is not None: rec = nrec
            fp = nfp if nfp is not None else arch * 100 + rec
            for k, z in zones.items():
                n = len(st[k])
                z.config(fg=FG if n else DIM, text=(f"{n} file(s): " + ", ".join(Path(p).name for p in st[k][:4]) + (" ..." if n > 4 else "")) if n
                         else z.cget("text") if "drop files" in z.cget("text") else z.cget("text"))
            o = D.parse_label(ovar.get().split("_")[0]) if ovar.get() else None
            info.config(text=f"New record: {arch}_{rec} (sprite {arch}_{rec}-0.png ...{', from the file name' if nrec is not None else ''}), "
                             f"Portrait ID {fp}{' (from the file name)' if nfp is not None else ''}"
                             + (f", replaces {ovar.get().split(' - ')[0]}" if o is not None else ", pick the NPC it replaces")
                             + (f". Not from the file name: {'; '.join(notes)}." if notes else ""))
            return f, arch, rec, fp

        def add(k, paths):
            ps = []
            for p in paths:
                p = Path(p)
                if p.is_dir(): ps += [q for q in p.iterdir() if q.suffix.lower() == ".png"]
                elif p.suffix.lower() == ".png": ps.append(p)
            st[k] = sorted(ps, key=self._natural); update()

        for k, z in zones.items():
            z.bind("<Button-1>", lambda e, k=k: add(k, filedialog.askopenfilenames(parent=d, filetypes=[("PNG", "*.png")])))
            if self.dnd_ok:
                import tkinterdnd2
                z.drop_target_register(tkinterdnd2.DND_FILES)
                z.dnd_bind("<<Drop>>", lambda e, k=k: (add(k, self.app.tk.splitlist(e.data)), e.action)[1])
        fvar.trace_add("write", update); ovar.trace_add("write", update); update()

        def create():
            f, arch, rec, fp = update()
            m = re.match(r"\s*(\d+)_(\d+)", ovar.get())
            if not m: return messagebox.showinfo("New NPC", "Pick (or type, e.g. 182_24) the vanilla NPC it replaces.", parent=d)
            if not st["sprite"]: return messagebox.showinfo("New NPC", "Drop the sprite PNG(s) first.", parent=d)
            tex = self.weeb_textures()
            if not tex: return
            ta, tr = int(m.group(1)), int(m.group(2))
            tmpl = next((x for x in f.records if x.get("TextureArchive") == ta and x.get("TextureRecord") == tr), None) or \
                   next((x for x in f.records), None) or NEW_RECORD
            r = json.loads(json.dumps(tmpl))
            for k2, v in (("TextureArchive", ta), ("TextureRecord", tr), ("ReplaceTextureArchive", arch), ("ReplaceTextureRecord", rec),
                          ("FlatPortrait", fp), ("Description", dvar.get().strip()), ("FlatTextureName", "-1")):
                N.set_field(r, k2, v)
            for k2 in ("Width", "Height"): r.pop(k2, None)
            r["UseExactDimensions"] = False
            N.set_field(r, "Replacement", N.replacement_label(r))
            for i, p in enumerate(st["sprite"]):       # a frame already there with this very picture is left as it is (no copy)
                if not self._same_png(p, tex / f"{arch:03d}_{rec}-{i}.png"): shutil.copyfile(p, tex / f"{arch:03d}_{rec}-{i}.png")
            if st["portrait"]:
                cr = next((q for q in tex.iterdir() if q.is_dir() and q.name.lower() == "cifrci"), None) or tex / "CifRci"
                cr.mkdir(parents=True, exist_ok=True)
                for i, p in enumerate(st["portrait"]):
                    if not self._same_png(p, cr / f"TFAC00I0.RCI_{fp}-{i}.png"): shutil.copyfile(p, cr / f"TFAC00I0.RCI_{fp}-{i}.png")
            self.snap(fi=self.files.index(f)); f.records.append(r); f.dirty = True; d.destroy()
            self.reload_index_only(); self.select_file(self.files.index(f)); self.fill_files(); self.fill_records(); self.select_rec(len(f.records) - 1)
            self.say(f"New NPC {arch}_{rec} added to {f.name} (not saved yet). Fill in the rest on the right, then Save file.")

        b = tk.Frame(d, bg=PANEL); b.grid(row=6, column=0, columnspan=2, sticky="e")
        btn(b, "Cancel", d.destroy).pack(side="right", padx=(4, 0)); btn(b, "Create", create, accent=True).pack(side="right")

    # ---------- filter: show only records that can appear in a region / building type / faction, or contain a text
    ANY_REGION, ANY_BT, ANY_FAC = "Any region", "Any building", "Any faction"

    def build_filter(self, f):
        self.flt = dict(region=tk.StringVar(value=self.ANY_REGION), bt=tk.StringVar(value=self.ANY_BT),
                        fac=tk.StringVar(value=self.ANY_FAC), text=tk.StringVar(), exact=tk.BooleanVar(value=False),
                        report=tk.BooleanVar(value=False), src=tk.StringVar(value=self.SRC_GAME),
                        flag=tk.StringVar(value=self.FLAGS[0]))
        box = tk.Frame(f, bg=PANEL); box.pack(fill="x", pady=(6, 0))
        hl = tk.Frame(box, bg=PANEL); hl.grid(row=0, column=0, sticky="w")
        olab(hl, "Filter").pack(side="left")
        oc = OCheck(hl, "in game", self.flt["report"], command=self.toggle_report); oc.pack(side="left", padx=(6, 0))
        Tip(oc, lambda e: self.report_tip())
        OCheck(box, "exact only", self.flt["exact"], command=self.apply_filter).grid(row=0, column=1, sticky="e")
        self.flt_region = ttk.Combobox(box, textvariable=self.flt["region"], values=[self.ANY_REGION] + sorted(D.REGIONS), height=20,
                                       style="Stone.TCombobox", width=16, state="readonly")
        self.flt_bt = ttk.Combobox(box, textvariable=self.flt["bt"], values=[self.ANY_BT] + [D.label(D.BUILDING_TYPES, v) for v, _ in D.BUILDING_TYPES if v != -1],
                                   height=20, style="Stone.TCombobox", width=16, state="readonly")
        self.flt_fac = ttk.Combobox(box, textvariable=self.flt["fac"], values=[self.ANY_FAC] + [D.label(D.FACTIONS, v) for v, _ in D.FACTIONS if v != -1],
                                    height=20, style="Stone.TCombobox", width=16, state="readonly")
        self.flt_region.grid(row=1, column=0, sticky="ew", pady=1, padx=(0, 2)); self.flt_bt.grid(row=1, column=1, sticky="ew", pady=1)
        self.flt_fac.grid(row=2, column=0, sticky="ew", pady=1, padx=(0, 2))
        rowt = tk.Frame(box, bg=PANEL); rowt.grid(row=2, column=1, sticky="ew")
        ent = tk.Entry(rowt, textvariable=self.flt["text"], bg=BG, fg=FG, insertbackground=FG, relief="sunken", bd=2, width=10)
        self.flt_entry = ent
        btn(rowt, "X", self.clear_filter).pack(side="right", padx=(2, 0)); ent.pack(side="left", fill="x", expand=True, ipady=1)
        Tip(box.grid_slaves(row=0, column=1)[0], lambda e: "Leave out records that match only because they allow any region / building / faction")
        Tip(ent, lambda e: "Text search in every value of a record (description, numbers, labels...)")
        self.flt_src = ttk.Combobox(box, textvariable=self.flt["src"], values=self.src_values(), height=20,
                                    style="Stone.TCombobox", width=16, state="disabled")
        self.flt_src.grid(row=3, column=0, sticky="ew", pady=1, padx=(0, 2))
        cov = btn(box, "Patch mod", self.enter_patch_mode, accent=True); cov.grid(row=3, column=1, sticky="ew", pady=1)
        Tip(self.flt_src, lambda e: "Which interiors the game report filter uses: as loaded in your game (with interior mods), vanilla "
                                    "(no world data mods), vanilla or game (both), only buildings changed by mods, or one mod's buildings. "
                                    "Needs a report from Weeberfall Report 2.")
        Tip(cov, lambda e: "List the NPCs that the game report places in interiors (using Source + Region / Building / Faction) "
                           "which no Weeberfall record replaces there, so a patch can cover both vanilla and modded interiors.")
        self.flt_flag = ttk.Combobox(box, textvariable=self.flt["flag"], values=list(self.FLAGS), height=20,
                                     style="Stone.TCombobox", width=16, state="readonly")
        self.flt_flag.grid(row=4, column=0, columnspan=2, sticky="ew", pady=1)
        Tip(self.flt_flag, lambda e: "Only records with this property (lower portrait, portrait spots, Down tags, missing files...). "
                                     "Also filters both sprite browsers.")
        box.columnconfigure(0, weight=1); box.columnconfigure(1, weight=1)
        for k in ("region", "bt", "fac", "text", "src", "flag"): self.flt[k].trace_add("write", lambda *a: self.apply_filter_soon())

    REPORT_DEFAULT = os.path.join(os.environ.get("USERPROFILE", str(Path.home())), "AppData", "LocalLow", "Daggerfall Workshop",
                                  "Daggerfall Unity", "WeeberfallReport.json")

    def report_tip(self):
        R = getattr(self, "report", None)
        if not R:
            return ("Use a game report: install the Weeberfall Report mod (report-mod folder of the tool's repo), start DFU with your "
                    "load order, open the console and run weeb_report. Ticking this loads WeeberfallReport.json; then Region / "
                    "Building / Faction only keep records whose original NPC really appears there in your game.")
        return (f"Report {R['date']} ({R['locations']} locations, {len(R['load'])} mods: " + ", ".join(R['load'][:8])
                + (" ..." if len(R['load']) > 8 else "") + "). "
                + ("" if R.get("vanilla") else "No vanilla data in this report (old mod version). ")
                + (f"Vanilla pass failed: {R['verr']}. " if R.get("verr") else "")
                + "Run weeb_report again after changing the load order.")

    SRC_GAME, SRC_VAN, SRC_BOTH, SRC_MODDED = "Game (as loaded)", "Vanilla", "Vanilla or game", "Changed by mods"

    def narrow_dropdowns(self):
        """With the game report on, Region / Building / Faction only offer values that occur in the chosen Source's interiors
        (and fit the other two choices); without it, everything."""
        F = self.flt; R = getattr(self, "report", None)
        full_r = [self.ANY_REGION] + sorted(D.REGIONS)
        full_b = [self.ANY_BT] + [D.label(D.BUILDING_TYPES, v) for v, _ in D.BUILDING_TYPES if v != -1]
        full_f = [self.ANY_FAC] + [D.label(D.FACTIONS, v) for v, _ in D.FACTIONS if v != -1]
        if not (R and F["report"].get()):
            vals = (full_r, full_b, full_f)
        else:
            rsel = D.REGIONS.index(F["region"].get()) if F["region"].get() in D.REGIONS else None
            bsel = D.parse_label(F["bt"].get()) if F["bt"].get() != self.ANY_BT else None
            fsel = D.parse_label(F["fac"].get()) if F["fac"].get() != self.ANY_FAC else None
            key = (F["src"].get(), rsel, bsel, fsel, id(R))
            if getattr(self, "_narrow_key", None) == key: return
            self._narrow_key = key
            regs, bts, facs = set(), set(), set()
            if R.get("_places") is None:     # (region, buildingType, faction, mod, kind), deduplicated once per report
                R["_places"] = list({(row[0], row[2], row[4], row[7], row[8]) for rows in R["by"].values() for row in rows})
            src = F["src"].get()
            for g, b, f, m, kind in R["_places"]:
                if src.startswith("Mod: "):
                    if kind != "game" or m != src[5:]: continue
                elif not self.src_ok((g, 0, b, 0, f, 0, (), m, kind, None)): continue
                okr, okb, okf = rsel is None or g == rsel, bsel is None or b == bsel, fsel is None or f == fsel
                if okb and okf: regs.add(g)
                if okr and okf: bts.add(b)
                if okr and okb: facs.add(f)
            lab_f = lambda v: D.label(D.FACTIONS, v) if any(v == x for x, _ in D.FACTIONS) else ("0 - No faction" if v == 0 else f"{v} - faction {v}")
            vals = ([self.ANY_REGION] + sorted(D.REGIONS[g] for g in regs if 0 <= g < len(D.REGIONS)),
                    [self.ANY_BT] + [D.label(D.BUILDING_TYPES, b) for b in sorted(bts)],
                    [self.ANY_FAC] + [lab_f(f) for f in sorted(facs) if f not in (-1,)])
        for cb, v, var in ((self.flt_region, vals[0], F["region"]), (self.flt_bt, vals[1], F["bt"]), (self.flt_fac, vals[2], F["fac"])):
            if var.get() not in v: v = v[:1] + [var.get()] + v[1:]       # keep the current choice selectable
            cb.config(values=v)

    def src_values(self):
        R = getattr(self, "report", None)
        return [self.SRC_GAME, self.SRC_VAN, self.SRC_BOTH, self.SRC_MODDED] + [f"Mod: {m}" for m in (R["mods"] if R else [])]

    def load_report(self, path):
        d = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        by = {}; mods = set()
        for kind, key in (("game", "rows"), ("vanilla", "vanillaRows")):
            for row in d.get(key, []):
                reg, lt, bt, q, fac, a, rec, n, ex = row[:9]
                m = row[9] if len(row) > 9 else ""
                nf = row[10] if len(row) > 10 else None          # the NPC's own faction = its role (Report 3)
                if m: mods.add(m)
                by.setdefault((a, rec), []).append((reg, lt, bt, q, fac, n, ex, m, kind, nf))
        roles = {}
        for k_, v_ in (d.get("roles") or {}).items():
            try: roles[int(k_)] = v_
            except ValueError: pass
        self.report = dict(by=by, roles=roles, has_roles="roles" in d, date=d.get("date", "?"), load=d.get("loadOrder", []), locations=d.get("locations", 0), path=str(path),
                           mods=sorted(mods, key=str.lower), vanilla="vanillaRows" in d, verr=d.get("vanillaError"))
        self._iss_cache = {}
        if hasattr(self, "flt_src"):
            self.flt_src.config(values=self.src_values(), state="readonly")
            if self.flt["src"].get() not in self.src_values(): self.flt["src"].set(self.SRC_GAME)

    def src_ok(self, row):
        m, kind = row[7], row[8]; s = self.flt["src"].get()
        if s == self.SRC_VAN: return kind == "vanilla"
        if s == self.SRC_BOTH: return True
        if kind != "game": return False
        if s == self.SRC_MODDED: return bool(m)
        if s.startswith("Mod: "): return m == s[5:]
        return True

    def toggle_report(self):
        if self.flt["report"].get() and not getattr(self, "report", None):
            p = self.app.cfg.get("report") or (self.REPORT_DEFAULT if os.path.isfile(self.REPORT_DEFAULT) else "")
            if not p or not os.path.isfile(p):
                p = filedialog.askopenfilename(title="Open WeeberfallReport.json (written by weeb_report in DFU)",
                                               filetypes=[("Report", "*.json")], initialdir=os.path.dirname(self.REPORT_DEFAULT))
            try:
                self.load_report(p); self.app.cfg["report"] = p; self.app.store_cfg()
            except Exception as ex:
                self.flt["report"].set(False)
                return messagebox.showinfo("Game report", f"No report loaded.\n\n{self.report_tip() if not p else ex}")
        self.apply_filter()

    def report_rows(self, r):
        R = getattr(self, "report", None)
        if not R: return None
        return R["by"].get((r.get("TextureArchive"), r.get("TextureRecord")), [])

    def report_match(self, r):
        """Original NPC appears (per the report) where the filter asks AND where this record's own conditions allow."""
        R = getattr(self, "report", None)
        if not R: return True
        key = (r.get("TextureArchive"), r.get("TextureRecord"))
        st = self._fstate()
        wc = R.setdefault("_wanted", {})
        if wc.get("_state") != st: wc.clear(); wc["_state"] = st
        rows = wc.get(key)
        if rows is None:
            self._fs_hold = st
            try: rows = wc[key] = [row for row in R["by"].get(key, []) if self.row_wanted(row)]
            finally: self._fs_hold = None
        return any(self.row_covered(r, row) for row in rows)

    def _fstate(self):
        F = self.flt
        return (F["src"].get(), D.REGIONS.index(F["region"].get()) if F["region"].get() in D.REGIONS else None,
                D.parse_label(F["bt"].get()) if F["bt"].get() != self.ANY_BT else None,
                D.parse_label(F["fac"].get()) if F["fac"].get() != self.ANY_FAC else None)

    def row_wanted(self, row):
        """Report row passes the left filter (source, region, building type, faction)."""
        src, rg, bt, fac = self._fstate() if getattr(self, "_fs_hold", None) is None else self._fs_hold
        m, kind = row[7], row[8]
        if src == self.SRC_VAN: ok = kind == "vanilla"
        elif src == self.SRC_BOTH: ok = True
        elif kind != "game": ok = False
        elif src == self.SRC_MODDED: ok = bool(m)
        elif src.startswith("Mod: "): ok = m == src[5:]
        else: ok = True
        if not ok: return False
        if rg is not None and row[0] != rg: return False
        if bt is not None and row[2] != bt: return False
        if fac is not None and row[4] != fac: return False
        return True

    @staticmethod
    def row_covered(r, row):
        """This record's own conditions (Regions, BuildingType, Quality) allow the place in a report row."""
        g, lt, b, q = row[:4]
        regs = r.get("Regions")
        if isinstance(regs, list) and regs and -1 not in regs and g not in regs: return False
        rbt = r.get("BuildingType")
        if rbt not in (None, -1) and b != rbt: return False
        try: qmin, qmax = int(r.get("QualityMin", 1)), int(r.get("QualityMax", 20))
        except Exception: qmin, qmax = 1, 20
        return qmin <= q <= qmax

    def uncovered(self):
        """{(archive, record, buildingType): dict(n, ex, mods, regs, keys)} for NPCs that spawn where the Source/left filter
        asks but that no Weeberfall or patch record replaces there. keys = (region, locType, bldType, quality, faction)."""
        R = self.report; own = {}
        for f in self.files:
            if getattr(f, "source", None) not in (None, "Patch"): continue     # your patch records cover too
            for r in f.records:
                own.setdefault((r.get("TextureArchive"), r.get("TextureRecord")), []).append(r)
        miss = {}; self._fs_hold = self._fstate()
        try: self._uncovered(R, own, miss)
        finally: self._fs_hold = None
        return miss

    def _uncovered(self, R, own, miss):
        for (a, rec), rows in R["by"].items():
            for row in rows:
                if not self.row_wanted(row): continue
                if any(self.row_covered(r, row) for r in own.get((a, rec), [])): continue
                e = miss.setdefault((a, rec, row[2], row[9]), dict(n=0, ex=set(), mods=set(), regs=set(), keys=set(), has=(a, rec) in own))
                e["n"] += row[5]; e["ex"].update(row[6]); e["keys"].add(tuple(row[:5]))
                e["mods"].add(row[7] or ("vanilla" if row[8] == "vanilla" else "-")); e["regs"].add(row[0])
        return miss

    def suggestions(self, a, rec, keys, bt=None, nf=None):
        """-> (by_role, [(count, (archive, record))]). With a role (the NPC's own faction, Report 3): the vanilla NPCs that have
        that same role in that building type. Else: NPCs vanilla puts in the same kind of place (region, location type,
        building type, quality, faction), the ones a mod most likely swapped for this NPC."""
        cnt = {}; by_role = nf is not None and nf >= 0
        for (sa, sr), rows in self.report["by"].items():
            if (sa, sr) == (a, rec): continue
            for row in rows:
                if row[8] != "vanilla": continue
                if (row[9] == nf and row[2] == bt) if by_role else (tuple(row[:5]) in keys):
                    cnt[(sa, sr)] = cnt.get((sa, sr), 0) + row[5]
        if by_role and not cnt: return self.suggestions(a, rec, keys)
        return by_role, sorted(((n, k) for k, n in cnt.items()), reverse=True)

    def patch_file(self, label):
        """The patch JSON for a mod (created if needed) -> NpcFile, or None if no patch folder was picked."""
        pd = self.patch_dir.get()
        if not pd:
            pd = filedialog.askdirectory(title="Write your patch JSON into which folder? (it becomes a FlatReplacements folder)")
            if not pd: return None
            self.patch_dir.set(pd); self.save_cfg()
        name = f"Patch_{re.sub(r'[^\w.-]', '_', label)}.json"; path = Path(pd) / name
        pf = next((x for x in self.files if Path(x.path) == path), None)
        if pf is None:
            path.parent.mkdir(parents=True, exist_ok=True)
            if not path.exists(): path.write_text("[\n]\n", encoding="utf-8")
            pf = N.NpcFile(path); pf.source = "Patch"; self.files.append(pf)
            if "Patch" not in getattr(self, "view_names", []): self.view_names = getattr(self, "view_names", ["All"]) + ["Patch"]; self.view_cb.config(values=self.view_names)
        return pf

    # ---------- Patch a mod: every NPC the chosen Source places that no record replaces gets a proposed waifu; review, Create patch
    # ---------- sprite browsers: the left pillar flips to the original NPCs, the right pillar to the replacers
    def sprite_key(self, r, kind):
        """(archive, record) of a record's original ('orig') or replacement ('repl') sprite, ("name", FlatTextureName)
        for named replacements, None if unset."""
        ok = lambda v: isinstance(v, int) and not isinstance(v, bool) and v >= 0
        if kind == "orig":
            a, rec = r.get("TextureArchive"), r.get("TextureRecord")
            return (a, rec) if ok(a) and ok(rec) else None
        a, rec = r.get("ReplaceTextureArchive"), r.get("ReplaceTextureRecord")
        if ok(a) and ok(rec): return (a, rec)
        n = r.get("FlatTextureName")
        return ("name", str(n)) if n not in (None, "", -1, "-1") else None

    @staticmethod
    def sprite_name(key):
        return key[1] if key[0] == "name" else f"{key[0]:03d}_{key[1]}"

    def br_frame0(self, key, kind):
        """First frame of a sprite, cached per folder load."""
        if getattr(self, "_br_index", None) is not self.index or getattr(self, "_br_orig", None) != self.orig_src.get():
            self._br_pil = {}; self._br_index, self._br_orig = self.index, self.orig_src.get()
            for b in (self.bl, self.br): b.clear_cache()
        ck = (kind, key)
        if ck not in self._br_pil:
            im = None
            if key[0] == "name":
                p = self.index.frames(key[1]); im = D.open_rgba(p[0]) if p else None
            else:
                frames, _ = self.flat(key[0], key[1], kind == "repl" or self.orig_src.get() == "weeb")
                im = frames[0] if frames else None
            self._br_pil[ck] = im
        return self._br_pil[ck]

    def br_collect(self, kind, only=None):
        act = self.filter_active(); ents = {}; n = 0
        for fi in self.fmap:
            f = self.files[fi]
            for ri, r in enumerate(f.records):
                if act and not self.rec_matches(r): continue
                k = self.sprite_key(r, kind)
                if k is None or (only is not None and self.sprite_key(r, "orig") != only): continue
                n += 1
                e = ents.setdefault(k, {"key": k, "name": self.sprite_name(k), "refs": [],
                                        "desc": r.get("Description") or r.get("Category") or Path(f.name).stem})
                e["refs"].append((fi, ri))
        return sorted(ents.values(), key=lambda e: (e["key"][0] == "name", e["key"])), n

    def br_refresh_soon(self):
        if not (self.bl.on or self.br.on): return
        if getattr(self, "_br_job", None): self.cv.after_cancel(self._br_job)
        self._br_job = self.cv.after(500, self.br_refresh)

    def br_refresh(self):
        self._br_job = None
        flt = " (filtered)" if self.filter_active() else ""
        if self.bl.on:
            items, n = self.br_collect("orig")
            self.bl.set_items(items, "Original NPCs", f"{len(items)} NPCs replaced by {n} record(s){flt}. "
                                                       "Click = show it and its replacers on the right.")
        if self.br.on:
            only = self.bl.sel if (self.bl.on and self.bl.sel is not None and not self._br_all) else None
            items, n = self.br_collect("repl", only)
            head = f"Replacing {self.sprite_name(only)}" if only else "Replacers"
            self.br.set_items(items, head, f"{len(items)} sprite(s) in {n} record(s){flt}. Click = show, "
                                           "again = next record using it, double-click = edit.")
            self.br_all_btn.pack(side="left") if only else self.br_all_btn.pack_forget()
            r = self.cur(); k = self.sprite_key(r, "repl") if r else None
            if k is not None and any(it["key"] == k for it in items): self.br.mark(k)

    def br_goto(self, it, cycle):
        refs = it["refs"]; cur = (self.fi, self.ri)
        j = (refs.index(cur) + 1) % len(refs) if cycle and cur in refs else (refs.index(cur) if cur in refs else 0)
        fi, ri = refs[j]
        if fi != self.fi: self.select_file(fi)
        self.select_rec(ri)
        if len(refs) > 1: self.say(f"{it['name']}: record {j + 1} of {len(refs)} using it (click again for the next).")

    def needs_orig(self):
        """The current record has no original NPC (TextureArchive/Record), so the left browser assigns one instead of jumping."""
        r = self.cur()
        return r is not None and self.sprite_key(r, "orig") is None

    def bl_pick(self, it, cycle):
        k = it.get("key")
        if self.needs_orig() and isinstance(k, tuple) and len(k) == 2 and all(isinstance(v, int) for v in k):
            self.snap(); self._hold_snap = True
            try:
                for key, val in (("TextureArchive", k[0]), ("TextureRecord", k[1])):
                    wd = self.w[key]; wd["use"].set(True); wd["var"].set(str(val)); self.on_change(key)
            finally: self._hold_snap = False
            self.flip_left(False); self.refresh_preview()
            return self.say(f"This record now replaces {it.get('name') or f'{k[0]}_{k[1]}'} (TextureArchive {k[0]}, TextureRecord {k[1]}). Save to keep it.")
        self._br_all = False; self.br_goto(it, cycle)
        if self.br.on: self.br_refresh()

    def br_pick(self, it, cycle):
        self.br_goto(it, cycle)
        if self.bl.on:
            r = self.cur(); k = self.sprite_key(r, "orig") if r else None
            if k is not None and any(x["key"] == k for x in self.bl.items): self.bl.mark(k)

    def br_show_all(self):
        self._br_all = True; self.br_refresh()

    def br_tip(self, it, kind):
        lines = [f"{it['name']}  ({len(it['refs'])} record{'s' if len(it['refs']) != 1 else ''})"]
        for fi, ri in it["refs"][:12]:
            r = self.files[fi].records[ri]; other = self.sprite_key(r, "repl" if kind == "orig" else "orig")
            via = f" -> {self.sprite_name(other)}" if (other and kind == "orig") else (f" (replaces {self.sprite_name(other)})" if other else "")
            lines.append(f"{self.files[fi].name}: {ri + 1}. {r.get('Description') or N.replacement_label(r)}{via}")
        if len(it["refs"]) > 12: lines.append(f"... and {len(it['refs']) - 12} more")
        return "\n".join(lines)

    def flip_left(self, on=None):
        on = (not self.bl.on) if on is None else on
        if on == self.bl.on: return
        if on:
            if getattr(self, "pm", None) is not None: self.exit_patch_mode()
            self.bl.frame.pack(fill="both", expand=True, after=self.lists); self.lists.pack_forget()
        else:
            self.lists.pack(fill="both", expand=True, before=self.bl.frame); self.bl.frame.pack_forget()
        self.bl.on = on; self.pod_btn_text(); self.br_refresh(); self.repaint()
        if on: self.bl.cv.focus_set()

    def flip_right(self, on=None):
        on = (not self.br.on) if on is None else on
        if on and self.build_on: self.toggle_build(False)
        if on and self.scan_on: self.toggle_scan(False)
        if on == self.br.on: return
        if on:
            self.br.frame.pack(fill="both", expand=True, after=self.rform); self.rform.pack_forget()
        else:
            self.rform.pack(fill="both", expand=True, before=self.br.frame); self.br.frame.pack_forget()
        self.br.on = on; self.pod_btn_text(); self.br_refresh(); self.repaint()
        if on: self.br.cv.focus_set()

    # ---------- Build panel (replaces the right menu): every source / output folder + Save & build
    def build_panel(self, parent):
        cfg = self.app.cfg
        P = tk.Frame(parent, bg=PANEL)
        self.b_dfmod = tk.BooleanVar(value=cfg.get("b_dfmod", True))
        self.b_json = tk.BooleanVar(value=cfg.get("b_json", True))
        self.b_snd = tk.BooleanVar(value=cfg.get("b_snd", True))
        self.b_split = tk.BooleanVar(value=cfg.get("b_split", False))
        self.b_sub = tk.BooleanVar(value=cfg.get("b_sub", True))
        self.b_rel = tk.BooleanVar(value=cfg.get("b_rel", False))
        self.rel_out = tk.StringVar(value=cfg.get("rel_out", ""))
        self.json_out = tk.StringVar(value=cfg.get("json_out", ""))
        self.sound_out = tk.StringVar(value=cfg.get("sound_out", ""))
        def keep(*a):
            cfg.update(b_split=self.b_split.get(), b_sub=self.b_sub.get(), b_dfmod=self.b_dfmod.get(), b_json=self.b_json.get(), b_snd=self.b_snd.get(),
                       b_rel=self.b_rel.get(), rel_out=self.rel_out.get(),
                       json_out=self.json_out.get(), sound_out=self.sound_out.get(), out=self.app.out.get(),
                       targets=[k for k, v in self.app.tw.items() if v.get()] or ["win"])
            self.save_cfg_soon()
        for v in (self.b_split, self.b_sub, self.b_dfmod, self.b_json, self.b_snd, self.b_rel, self.rel_out, self.json_out, self.sound_out,
                  self.app.out, *self.app.tw.values()):
            v.trace_add("write", keep)

        def folder(parent_, text, var, tip, on_pick=None):
            olab(parent_, text).pack(anchor="w", pady=(6, 0))
            r = tk.Frame(parent_, bg=PANEL); r.pack(fill="x", pady=(2, 0))
            def pick():
                d = filedialog.askdirectory(initialdir=var.get() or None)
                if d: var.set(d); on_pick and on_pick()
            b = btn(r, "…", pick); b.pack(side="right", padx=(3, 0))
            e = tk.Entry(r, textvariable=var, bg=BG, fg=FG, insertbackground=FG, relief="sunken", bd=2)
            e.pack(side="left", fill="x", expand=True, ipady=2)
            if on_pick: e.bind("<Return>", lambda ev: on_pick())
            Tip(e, lambda ev: tip() if callable(tip) else tip); Tip(b, lambda ev: tip() if callable(tip) else tip)

        olab(P, "Build", size=16).pack(anchor="w")
        olab(P, "Sources", fg=DIM).pack(anchor="w", pady=(6, 0))
        src_tip = "Changing a source reloads the editor (Enter or …). Same as Folders."
        folder(P, "Weeberfall mod folder", self.weeb_dir, src_tip, self.reload)
        folder(P, "NPCFR JSON folder", self.npcfr_dir, src_tip, self.reload)
        folder(P, "Censor patch folder", self.sfw_dir, src_tip, self.reload)

        olab(P, "Outputs", fg=DIM).pack(anchor="w", pady=(12, 0))
        OCheck(P, "Build .dfmod", self.b_dfmod).pack(anchor="w", pady=(4, 0))
        folder(P, ".dfmod folder", self.app.out,
               lambda: "Where the .dfmod is written (same as the Projects page Output folder), e.g. your game's "
                       "StreamingAssets\\Mods folder while testing. Empty = ModBuilds next to the Unity project.")
        r = tk.Frame(P, bg=PANEL); r.pack(fill="x", pady=(4, 0))
        for k, t in (("win", "Windows"), ("osx", "macOS"), ("linux", "Linux")):
            OCheck(r, t, self.app.tw[k]).pack(side="left", padx=(0, 8))
        sb_ = OCheck(P, "Platform subfolders", self.b_sub); sb_.pack(anchor="w", pady=(4, 0))
        Tip(sb_, lambda e: "Ticked: StandaloneWindows / StandaloneOSX / StandaloneLinux64 folders inside the .dfmod folder (for "
                           "releases). Unticked: the Windows .dfmod goes straight into the .dfmod folder, replacing the old one, "
                           "so you can point it at your Mods folder while testing (macOS/Linux keep their subfolders if ticked).")
        sp = OCheck(P, "Split into Sprites + Portraits", self.b_split); sp.pack(anchor="w", pady=(4, 0))
        Tip(sp, lambda e: "Build '<mod> Sprites.dfmod' (everything except CifRci) and '<mod> Portraits.dfmod' (CifRci), each "
                          "with its own title + GUID. Needed when the textures pass Unity 2019's 4 GB per-.dfmod limit. "
                          "Players install both.")
        rl = OCheck(P, "Release builds (Windows + macOS + Linux)", self.b_rel); rl.pack(anchor="w", pady=(10, 0))
        Tip(rl, lambda e: "Also writes all three platforms into the release folder below (StandaloneWindows / StandaloneOSX / "
                          "StandaloneLinux64 subfolders, split as set above), next to your normal build. Each platform costs only "
                          "a few extra seconds. The folder is kept out of git (each .dfmod is far over GitHub's 100 MB file limit).")
        folder(P, "Release folder", self.rel_out,
               lambda: "Where the release builds go. Empty = " + str(self.rel_dest() or "Builds~ in the Weeberfall mod folder")
                       + " (Unity skips folders ending in ~)")
        cs = OCheck(P, "Also build the censor patch", self.build_sfw); cs.pack(anchor="w", pady=(4, 0))
        Tip(cs, lambda e: "Off by default every time the app starts")
        OCheck(P, "Copy NPCFR JSONs", self.b_json).pack(anchor="w", pady=(10, 0))
        folder(P, "JSON folder (FlatReplacements)", self.json_out,
               lambda: "Where the JSONs are copied (only changed ones). Empty = " + str(self.json_dest() or "StreamingAssets not set"))
        OCheck(P, "Copy sounds", self.b_snd).pack(anchor="w", pady=(10, 0))
        folder(P, "Sound folder", self.sound_out,
               lambda: "Copies the WAV/JSON files from the mod's Sound/PortraitSounds and Sound/SpriteSounds into this folder's "
                       "subfolders (only changed ones). Empty = " + str(self.sound_dest() or "StreamingAssets not set"))
        r = tk.Frame(P, bg=PANEL); r.pack(fill="x", pady=(14, 0))
        bb = btn(r, "Save & build", lambda: self.app.save_and_build(), accent=True); bb.pack(side="left")
        Tip(bb, lambda e: "Save all changed files, update the .dfmod.json file list (new/removed files), build what is ticked")
        self.bstatus = olab(P, "", fg=DIM, wraplength=300, justify="left"); self.bstatus.pack(anchor="w", fill="x", pady=(8, 0))
        st = ttk.Style(P)
        st.configure("Build.Horizontal.TProgressbar", background="#b02020", troughcolor=BG, bordercolor="#000000",
                     lightcolor="#d04040", darkcolor="#701010", thickness=14)
        self.bprog = ttk.Progressbar(P, orient="horizontal", mode="determinate", maximum=100, style="Build.Horizontal.TProgressbar")
        self.bprog.pack(fill="x", pady=(6, 0))
        self.bprog_lab = olab(P, "", fg=DIM, wraplength=300, justify="left"); self.bprog_lab.pack(anchor="w", fill="x", pady=(2, 0))
        olab(P, "Log", fg=DIM).pack(anchor="w", pady=(6, 0))
        lf = tk.Frame(P, bg=PANEL); lf.pack(fill="both", expand=True, pady=(2, 0))
        self.blog = tk.Text(lf, height=8, bg=BG, fg=FG, relief="sunken", bd=2, wrap="word", font=("Consolas", 9),
                            state="disabled", highlightthickness=0)
        sb = ttk.Scrollbar(lf, command=self.blog.yview, style="Stone.Vertical.TScrollbar"); self.blog.config(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y"); self.blog.pack(side="left", fill="both", expand=True)
        self.blog.tag_configure("err", foreground="#ff6060")
        r = tk.Frame(P, bg=PANEL); r.pack(fill="x", pady=(4, 0))
        btn(r, "Clear log", lambda: (self.blog.config(state="normal"), self.blog.delete("1.0", "end"),
                                     self.blog.config(state="disabled"))).pack(side="left")
        btn(r, "Copy log", lambda: (self.cv.clipboard_clear(), self.cv.clipboard_append(self.blog.get("1.0", "end")))).pack(side="left", padx=(3, 0))
        return P

    def build_log(self, s):
        try:
            self.blog.config(state="normal")
            for line in s.splitlines(True):
                bad = any(k in line for k in ("ERROR", "FAILED", "Traceback", "Error", "problem"))
                self.blog.insert("end", line, ("err",) if bad else ())
            self.blog.see("end"); self.blog.config(state="disabled")
        except Exception: pass

    def build_progress(self, frac, text, secs=0):
        try:
            self.bprog["value"] = max(0, min(100, frac * 100))
            self.bprog_lab.config(text=f"{frac * 100:.0f}%  {text}  ({int(secs) // 60}:{int(secs) % 60:02d})")
        except Exception: pass

    def json_dest(self):
        if self.json_out.get().strip(): return Path(self.json_out.get().strip())
        return Path(self.streaming_dir.get()) / "FlatReplacements" if self.streaming_dir.get() else None

    def git_root(self, d):
        """The git checkout a folder belongs to (the folder holding .git), or None."""
        try: p = Path(d).resolve()
        except Exception: return None
        for q in (p, *p.parents):
            if (q / ".git").exists(): return q
        return None

    def rel_dest(self):
        """Release builds folder: as set, else Builds~ in the Weeberfall git checkout (else in the mod folder)."""
        if self.rel_out.get().strip(): return Path(self.rel_out.get().strip())
        w = self.weeb_dir.get().strip()
        if not w: return None
        return (self.git_root(w) or Path(w)) / "Builds~"

    def sound_dest(self):
        if self.sound_out.get().strip(): return Path(self.sound_out.get().strip())
        return Path(self.streaming_dir.get()) / "Sound" if self.streaming_dir.get() else None

    def toggle_build(self, on=None):
        on = (not self.build_on) if on is None else on
        if on == self.build_on: return
        if on:
            if self.br.on: self.flip_right(False)
            if self.scan_on: self.toggle_scan(False)
            self.bpanel.pack(fill="both", expand=True, after=self.rform); self.rform.pack_forget()
        else:
            self.rform.pack(fill="both", expand=True, before=self.bpanel); self.bpanel.pack_forget()
        self.build_on = on; self.repaint()

    # ---------- Game link (companion mod "Weeberfall Dev Tool Link", source in game-link/): replaces the right menu
    def gl_buttons(self, parent, items, cols=2):
        """Grid of buttons (text, command, tip), cols per row, all the same width."""
        g = tk.Frame(parent, bg=PANEL); g.pack(fill="x", pady=(2, 0))
        for c in range(cols): g.columnconfigure(c, weight=1, uniform="b")
        for i, (text, cmd, tip) in enumerate(items):
            b = btn(g, text, cmd); b.grid(row=i // cols, column=i % cols, sticky="ew", padx=(0 if i % cols == 0 else 3, 0), pady=(0, 2))
            Tip(b, lambda e, t=tip: t)
        return g

    GL_PAGES = (("find", "Find"), ("live", "Live"), ("spawn", "Spawn"), ("place", "Place"),
                ("travel", "Travel"), ("clean", "Clean"))
    GL_PAGE_TIPS = {
        "find": "Find the record of an NPC you see in the game: looked-at NPC, pick key, follow aim, candidate records.",
        "live": "Send your edits to the running game: live records and images, send now, replace NPCs again.",
        "spawn": "Spawn NPCs in front of you: this exact record, its original NPC, or any service NPC.",
        "place": "Fake place: make the game believe you are in another region / building / faction / quality, and reroll replacers.",
        "travel": "Teleport into a building of a type in a town, and back outside (real teleports: save first if you care).",
        "clean": "Remove looked-at or spawned NPCs, hide and unhide the room's NPCs, forget sent edits.",
    }

    def gl_show_page(self, k):
        if k not in self._gl_pages: k = "find"
        for n, pg in self._gl_pages.items(): (pg.grid if n == k else pg.grid_remove)()
        for n, b in self._gl_tab_btns.items():
            fc = self._gl_tab_faces.get(n)
            if fc:
                img, w, h = fc[1 if n == k else 0]; b.config(image=img, width=w, height=h)
        if self.app.cfg.get("gl_page") != k: self.app.cfg["gl_page"] = k; self.save_cfg_soon()
        self.cv.after_idle(self.repaint)

    def game_panel(self, parent):
        cfg = self.app.cfg
        P = tk.Frame(parent, bg=PANEL)
        self.gl = None; self.gl_info = None; self.gl_cands = []; self.gl_hello = None
        self._gl_sent = {}; self._gl_watch = set(); self._gl_img = (None, {}); self._gl_next = 0.0
        self.gl_conn = tk.BooleanVar(value=cfg.get("gl_on", True))
        self.gl_follow = tk.BooleanVar(value=cfg.get("gl_follow", False))
        self.gl_rec = tk.BooleanVar(value=cfg.get("gl_rec", True))
        self.gl_img = tk.BooleanVar(value=cfg.get("gl_img", True))
        self.gl_port = tk.StringVar(value=str(cfg.get("gl_port", GL.DEFAULT_PORT)))
        def keep(*a):
            cfg.update(gl_on=self.gl_conn.get(), gl_follow=self.gl_follow.get(), gl_rec=self.gl_rec.get(), gl_img=self.gl_img.get(),
                       gl_port=self.gl_port.get().strip()); self.save_cfg_soon()
        for v in (self.gl_conn, self.gl_follow, self.gl_rec, self.gl_img, self.gl_port): v.trace_add("write", keep)
        self.gl_conn.trace_add("write", lambda *a: self.gl_connect())

        hd = tk.Frame(P, bg=PANEL); hd.pack(side="bottom", fill="x", pady=(4, 0))   # bottom: the toggle stays where the closed button was
        # same button, same spot as the closed bar's "Game link" (lit while open): it opens and closes the panel
        hl = btn(hd, "Game link", lambda: self.toggle_game(False), accent=True); hl.pack(side="left")
        Tip(hl, lambda e: "Close the Game link panel (click again at the same spot to open it). Needs the Weeberfall Dev Tool Link "
                          "mod in the game. Works only on this PC (127.0.0.1); nothing in the game or on disk is changed for good: "
                          "restart the game to undo everything.")
        e = tk.Entry(hd, textvariable=self.gl_port, width=6, bg=BG, fg=FG, insertbackground=FG, relief="sunken", bd=2)
        e.pack(side="right", ipady=1); e.bind("<Return>", lambda ev: self.gl_connect(restart=True))
        Tip(e, lambda ev: "Port: must match the mod's setting Link > Port (default 47630). Enter reconnects.")
        c = OCheck(hd, "Connect", self.gl_conn); c.pack(side="right", padx=(0, 6))
        Tip(c, lambda e: "Keeps trying to connect while the game is not running, so you can leave it on")
        tabs = tk.Frame(P, bg=PANEL); tabs.pack(fill="x", pady=(2, 0))
        body = tk.Frame(P, bg=PANEL); body.pack(fill="x", pady=(3, 0))
        pg = self._gl_pages = {k: tk.Frame(body, bg=PANEL) for k, _ in self.GL_PAGES}
        # status + log stay under every page: answers from the game (spawn refused, teleport done...) show there
        self.gl_state = olab(P, "Not connected.", fg=DIM, wraplength=400, justify="left"); self.gl_state.pack(anchor="w", fill="x", pady=(2, 0))
        lf = tk.Frame(P, bg=PANEL); lf.pack(fill="x", pady=(2, 0))
        self.gl_log_t = tk.Text(lf, height=2, bg=BG, fg=FG, relief="sunken", bd=2, wrap="word", font=("Consolas", 9),
                                state="disabled", highlightthickness=0)
        sb = ttk.Scrollbar(lf, command=self.gl_log_t.yview, style="Stone.Vertical.TScrollbar"); self.gl_log_t.config(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y"); self.gl_log_t.pack(side="left", fill="both", expand=True)
        Tip(self.gl_log_t, lambda e: "Log of what went to and came from the game")
        self.gl_log_t.tag_configure("err", foreground="#ff6060")


        # --- Find
        F = pg["find"]
        r = tk.Frame(F, bg=PANEL); r.pack(fill="x")
        b = btn(r, "Open looked-at NPC", lambda: self.gl_send({"t": "pick"})); b.pack(side="left")
        Tip(b, lambda e: "Open the record of the NPC you look at (or talk to) in the game. Same as the pick key in game.")
        b = btn(r, "Set pick key", self.gl_bind_key); b.pack(side="left", padx=(3, 0))
        Tip(b, lambda e: "Then press the key you want in the game (Escape cancels). The tool remembers it and sets it again "
                         "every time it connects. Default: Numpad 0 (mod setting Link > PickKey).")
        c = OCheck(r, "Follow aim", self.gl_follow); c.pack(side="right")
        Tip(c, lambda e: "Follow my aim: open the record of every NPC you look at in the game, without pressing the pick key")
        self.gl_look = olab(F, "Looking at: nothing", wraplength=400, justify="left"); self.gl_look.pack(anchor="w", fill="x", pady=(2, 0))
        self.gl_lb = tk.Listbox(F, height=3, bg=BG, fg=FG, selectbackground=ACCENT, relief="sunken", bd=2, highlightthickness=0,
                                exportselection=False, activestyle="none")
        self.gl_lb.pack(fill="x", pady=(2, 0)); self.gl_lb.bind("<<ListboxSelect>>", lambda e: self.gl_pick_cand())
        Tip(self.gl_lb, lambda e: "Records it could be: same flat, replacement and portrait as the picked NPC. Best first: the "
                                  "ones whose conditions fit where you are, your own files, highest Priority. Click one to open it.")

        # --- Live
        L = pg["live"]
        r = tk.Frame(L, bg=PANEL); r.pack(fill="x")
        c = OCheck(r, "Live records", self.gl_rec); c.pack(side="left")
        Tip(c, lambda e: "Each changed JSON file goes to the game about once a second while you edit (saved or not). The game "
                         "rebuilds NPC Flat Replacer's records and replaces the NPCs around you again.")
        c = OCheck(r, "Live images", self.gl_img); c.pack(side="left", padx=(8, 0))
        Tip(c, lambda e: "When a PNG of the shown record changes (paste, drop, your image editor), the game loads it at once. "
                         "New portrait files reach Dynamic Portraits too (reopen the conversation).")
        self.gl_buttons(L, [
            ("Send this record now", self.gl_send_now, "Send this record's file and all its images (sprite frames + every portrait) to the game now"),
            ("Replace NPCs again", lambda: self.gl_send({"t": "refresh"}), "Let NPC Flat Replacer replace the NPCs around you again")])

        self.test_room_ui(pg)

        # --- Clean up
        self.gl_buttons(pg["clean"], [
            ("Remove looked-at", lambda: self.gl_send({"t": "despawn", "what": "aim"}),
             "Remove the NPC you look at (a room's own NPC stays hidden until Unhide room NPCs or Fake place off)"),
            ("Remove spawned", lambda: self.gl_send({"t": "despawn", "what": "spawned"}), "Remove every NPC you spawned with this tool"),
            ("Hide room NPCs", lambda: self.gl_send({"t": "despawn", "what": "clear"}), "Hide the room's own NPCs"),
            ("Unhide room NPCs", lambda: self.gl_send({"t": "despawn", "what": "restore"}), "Bring the hidden or removed NPCs of the room back"),
            ("Forget sent edits", self.gl_forget, "Make the game forget every record and image sent from here (back to its own files)")])

        # tab bar (like the portrait pages): one page at a time, box sized to the biggest page
        self._gl_tab_btns = {}; self._gl_tab_faces = {}
        for k, t in self.GL_PAGES:
            b = btn(tabs, t, lambda k=k: self.gl_show_page(k)); b.pack(side="left", padx=(0, 3)); self._gl_tab_btns[k] = b
            Tip(b, lambda e, k=k: self.GL_PAGE_TIPS[k])
            try: self._gl_tab_faces[k] = (btn_face(t, False, 12), btn_face(t, True, 12))
            except Exception: self._gl_tab_faces[k] = None
        mh = 0
        for p_ in pg.values():
            p_.grid(row=0, column=0, sticky="nsew"); p_.update_idletasks(); mh = max(mh, p_.winfo_reqheight()); p_.grid_remove()
        body.columnconfigure(0, weight=1); body.rowconfigure(0, minsize=mh)
        self.gl_show_page(cfg.get("gl_page", "find"))
        self.cv.after(300, self.gl_connect); self.cv.after(400, self.gl_pump)
        return P

    # ---------- Game link: test room (fake region / building, spawn NPCs, teleport into a building)
    TEST_CITIES = [("Daggerfall", 207, 213, 17), ("Wayrest", 859, 244, 23), ("Sentinel", 397, 343, 20), ("Orsinium", 892, 146, 26)]
    REAL = "Real"
    REROLLS = [("Room: game picks", "room", "game"), ("Room: fits here", "room", "fits"), ("Room: anything", "room", "all"),
               ("Looked-at NPC: game picks", "aim", "game"), ("Looked-at NPC: fits here", "aim", "fits"), ("Looked-at NPC: anything", "aim", "all")]

    def test_room_ui(self, pg):
        cfg = self.app.cfg
        self.tr_on = tk.BooleanVar(value=False)
        self.tr_region = tk.StringVar(value=self.REAL); self.tr_btype = tk.StringVar(value=self.REAL)
        self.tr_fac = tk.StringVar(value=self.REAL); self.tr_q = tk.StringVar(value="")
        self.tr_city = tk.StringVar(value=cfg.get("tr_city", "Daggerfall"))
        self._tr_job = None; self._tr_after = None; self._tr_loading = False

        # --- Spawn
        S = pg["spawn"]
        self.gl_buttons(S, [
            ("Spawn this record", self.tr_test_record,
             "Spawn this exact record in front of you, wherever you are (inside, outside, dungeon): it ignores region, building, "
             "faction, quality and Priority, and keeps this record until you remove it. The Place fields are also set to the "
             "place its conditions ask for (for Conversation Mode and the other NPCs). Needs link 1.7.0."),
            ("Spawn original NPC", self.tr_spawn,
             "Spawn this record's ORIGINAL vanilla NPC (Original archive/record, its Social group) in front of you, indoors. "
             "NPC Flat Replacer then picks a replacer for it like for any NPC in this place, so it may not be this record.")])
        # service NPCs: the list comes from the game (link 1.5+), so it covers what this game and its mods really offer
        self.tr_svcs = []
        self.tr_sgroup = tk.StringVar(value=cfg.get("tr_sgroup", "")); self.tr_svc = tk.StringVar(value=cfg.get("tr_svc", ""))
        g = tk.Frame(S, bg=PANEL); g.pack(fill="x", pady=(2, 0)); g.columnconfigure(1, weight=1)
        olab(g, "Service place").grid(row=0, column=0, sticky="w", padx=(0, 3))
        self.tr_sgroup_cb = ttk.Combobox(g, textvariable=self.tr_sgroup, values=[], state="readonly", height=20, style="Stone.TCombobox", width=10)
        self.tr_sgroup_cb.grid(row=0, column=1, sticky="ew", pady=1)
        Tip(self.tr_sgroup_cb, lambda e: "Kind of place: a guild, a temple, a knightly order, shops, bank and tavern, witches covens, "
                                         "or services other mods added (the list comes from the connected game)")
        b = btn(g, "Spawn service NPC", self.tr_spawn_service); b.grid(row=1, column=0, sticky="w", padx=(0, 3))
        Tip(b, lambda e: "Spawn this service NPC in front of you as exactly the open record (like Spawn this record; with no record open, a "
                         "generic NPC that NPC Flat Replacer dresses), with the service's own "
                         "faction, and fake the building it needs (type + faction, Fake place on), so clicking it opens the real service window. "
                         "Outside, it teleports you into a building of that type in the Travel town first.")
        self.tr_svc_cb = ttk.Combobox(g, textvariable=self.tr_svc, values=[], state="readonly", height=20, style="Stone.TCombobox", width=10)
        self.tr_svc_cb.grid(row=1, column=1, sticky="ew", pady=1)
        # debug power-up: give the player what this service needs (membership, rank, rep, gold, training wait); untick = undo
        self.tr_boost = tk.BooleanVar(value=bool(cfg.get("tr_boost", False)))
        def boost_changed():
            cfg["tr_boost"] = self.tr_boost.get(); self.save_cfg_soon()
            if not self.tr_boost.get() and self.gl and self.gl_hello: self.gl_send({"t": "svcboost", "on": False})
        c = OCheck(g, "Boost me for it (rank, rep, gold)", self.tr_boost, command=boost_changed)
        c.grid(row=2, column=0, columnspan=2, sticky="w", pady=(1, 0))
        Tip(c, lambda e: "When ticked, Spawn service NPC also gives you what the game checks before that NPC serves you: membership "
                         "and the lowest guild/temple/order rank that opens this service, the reputation that rank needs, enough "
                         "reputation with the NPC so it never refuses to talk, the training wait cleared, and gold up to 100,000. "
                         "Untick to undo all of it (do that before you save the game if you want your character back as it was). "
                         "Needs link 1.8.3.")
        def grp_changed(*a):
            cfg["tr_sgroup"] = self.tr_sgroup.get(); self.save_cfg_soon(); self.tr_fill_services()
        self.tr_sgroup.trace_add("write", grp_changed)
        self.tr_svc.trace_add("write", lambda *a: (cfg.update(tr_svc=self.tr_svc.get()), self.save_cfg_soon()))

        # --- Place
        Q = pg["place"]
        r = tk.Frame(Q, bg=PANEL); r.pack(fill="x")
        c = OCheck(r, "Fake place on", self.tr_on, command=self.tr_send_ctx); c.pack(side="left")
        Tip(c, lambda e: "On: the game uses the values below instead of the real ones (Real = keep the game's own), so NPC Flat "
                         "Replacer picks replacers for that place. Off: everything real again, hidden NPCs come back.")
        q = tk.Entry(r, textvariable=self.tr_q, width=4, bg=BG, fg=FG, insertbackground=FG, relief="sunken", bd=2); q.pack(side="right", ipady=1)
        Tip(q, lambda e: "Building quality 1-20 (empty = real)")
        olab(r, "Quality").pack(side="right", padx=(0, 3))
        g = tk.Frame(Q, bg=PANEL); g.pack(fill="x", pady=(2, 0)); g.columnconfigure(1, weight=1)
        regs = [self.REAL] + [f"{i} {n}" for i, n in enumerate(D.REGIONS)]
        bts = [self.REAL] + [D.label(D.BUILDING_TYPES, v) for v, _ in D.BUILDING_TYPES if v >= 0]
        facs = [self.REAL] + [D.label(D.FACTIONS, v) for v, _ in D.FACTIONS if v >= 0]
        for row, (lab, var, vals) in enumerate((("Region", self.tr_region, regs), ("Building", self.tr_btype, bts), ("Faction", self.tr_fac, facs))):
            olab(g, lab).grid(row=row, column=0, sticky="w", padx=(0, 3))
            cb = ttk.Combobox(g, textvariable=var, values=vals, state="readonly", height=20, style="Stone.TCombobox", width=10)
            cb.grid(row=row, column=1, sticky="ew", pady=1)
        for v in (self.tr_region, self.tr_btype, self.tr_fac, self.tr_q): v.trace_add("write", lambda *a: self.tr_changed())
        r = tk.Frame(Q, bg=PANEL); r.pack(fill="x", pady=(2, 0))
        self.tr_reroll = tk.StringVar(value=cfg.get("tr_reroll", self.REROLLS[0][0]))
        if self.tr_reroll.get() not in [x[0] for x in self.REROLLS]: self.tr_reroll.set(self.REROLLS[0][0])
        b = btn(r, "Reroll replacers", self.tr_do_reroll); b.pack(side="left")
        Tip(b, lambda e: "Give NPCs another replacer, picked at random:\n"
                         "Game picks = only records NPC Flat Replacer itself could choose here (highest Priority, most specific).\n"
                         "Fits here = every record whose conditions fit this place, any Priority.\n"
                         "Anything = every record for that NPC's sprite, ignoring region, building, faction, quality.\n"
                         "Holds until the NPCs are replaced again (a record edit, Replace NPCs again or a Place change).")
        cb = ttk.Combobox(r, textvariable=self.tr_reroll, values=[x[0] for x in self.REROLLS], state="readonly", width=24, style="Stone.TCombobox")
        cb.pack(side="left", padx=(3, 0), fill="x", expand=True)
        self.tr_reroll.trace_add("write", lambda *a: (cfg.update(tr_reroll=self.tr_reroll.get()), self.save_cfg_soon()))

        # --- Travel
        T = pg["travel"]
        r = tk.Frame(T, bg=PANEL); r.pack(fill="x")
        olab(r, "Town").pack(side="left")
        cb = ttk.Combobox(r, textvariable=self.tr_city, values=[c[0] for c in self.TEST_CITIES], state="readonly", width=10, style="Stone.TCombobox")
        cb.pack(side="left", padx=(3, 0), fill="x", expand=True)
        self.tr_city.trace_add("write", lambda *a: (cfg.update(tr_city=self.tr_city.get()), self.save_cfg_soon()))
        self.gl_buttons(T, [
            ("Go into a building", self.tr_goto,
             "Teleport to this town and walk into a building of the Place page's Building type (Real = a tavern). "
             "This is a real teleport (like the console's): save before if you care where you stand."),
            ("Back outside", lambda: self.gl_send({"t": "back"}), "Teleport back outside where you were before the first Go into a building")])

    def tr_fill_services(self):
        groups = list(dict.fromkeys(x[1] for x in self.tr_svcs))
        self.tr_sgroup_cb.config(values=groups)
        if groups and self.tr_sgroup.get() not in groups: self.tr_sgroup.set(groups[0]); return
        labels = [x[2] for x in self.tr_svcs if x[1] == self.tr_sgroup.get()]
        self.tr_svc_cb.config(values=labels)
        if labels and self.tr_svc.get() not in labels: self.tr_svc.set(labels[0])

    def tr_spawn_service(self):
        if not (self.gl and self.gl_hello): return self.say("Spawn service NPC: the game is not connected (Game link).")
        if not self.tr_svcs: return self.say("Spawn service NPC: the game sent no service list (needs the link mod 1.5.0 or newer).")
        e = next((x for x in self.tr_svcs if x[1] == self.tr_sgroup.get() and x[2] == self.tr_svc.get()), None)
        if not e: return self.say("Pick a service first.")
        r = self.cur()
        m = (r and self.tr_spawn_msg(r)) or {"t": "spawn", "ta": 182, "tr": 0}
        m.pop("sgroup", None)
        if r is not None and r.get("TextureArchive") == m.get("ta"):
            m["force"] = json.dumps(r, ensure_ascii=False)   # exactly the open record, not whatever NPC Flat Replacer picks
            self.gl_send_now()
        c = self.tr_city_xy()
        m.update(svc=e[0], x=c[1], y=c[2])
        if self.tr_boost.get():
            v = str((self.gl_hello or {}).get("version") or "0")
            try: old = tuple(int(x) for x in v.split(".")[:3]) < (1, 8, 3)
            except ValueError: old = True
            if old:
                return self.say(f"Boost me for it needs Weeberfall Dev Tool Link 1.8.3 or newer in the game; the game runs {v}. Copy "
                                "'weeberfall dev tool link.dfmod' from the Build folder (or this app's release zip) over the one your "
                                "game loads, restart the game, then spawn again. Nothing was spawned.")
            m["boost"] = True
        self.gl_send(m)

    def tr_do_reroll(self):
        what, mode = next(((w, m) for n, w, m in self.REROLLS if n == self.tr_reroll.get()), ("room", "game"))
        self.gl_send({"t": "reroll", "what": what, "mode": mode})

    def tr_values(self):
        def num(v):
            m = re.match(r"\s*(-?\d+)", v or ""); return int(m.group(1)) if m and v != self.REAL else -1
        try: q = int(self.tr_q.get().strip()); q = max(1, min(20, q))
        except ValueError: q = -1
        return dict(region=num(self.tr_region.get()), btype=num(self.tr_btype.get()), bfaction=num(self.tr_fac.get()), quality=q)

    def tr_changed(self):
        if self._tr_loading or not self.tr_on.get(): return
        if self._tr_job: self.cv.after_cancel(self._tr_job)
        self._tr_job = self.cv.after(400, self.tr_send_ctx)

    def tr_send_ctx(self):
        self._tr_job = None
        self.gl_send(dict(t="ctx", on=bool(self.tr_on.get()), **self.tr_values()))

    def tr_spawn_msg(self, r):
        ta, tr_ = r.get("TextureArchive"), r.get("TextureRecord")
        if not isinstance(ta, int) or not isinstance(tr_, int): return None
        m = {"t": "spawn", "ta": ta, "tr": tr_}
        sg = r.get("SocialGroup")
        if isinstance(sg, int) and sg >= 0: m["sgroup"] = sg
        return m

    def tr_spawn(self):
        r = self.cur()
        m = r and self.tr_spawn_msg(r)
        if not m: return self.say("Spawn: this record has no Original archive/record.")
        self.gl_send(m)

    def tr_city_xy(self, region=-1):
        for c in self.TEST_CITIES:
            if region >= 0 and c[3] == region: return c
        return next((c for c in self.TEST_CITIES if c[0] == self.tr_city.get()), self.TEST_CITIES[0])

    def tr_goto(self, spawn=None):
        v = self.tr_values(); c = self.tr_city_xy()
        m = {"t": "goto", "x": c[1], "y": c[2], "type": v["btype"]}
        if spawn: m["spawn"] = spawn
        self.gl_send(m)

    def tr_test_record(self):
        r = self.cur()
        if r is None: return self.say("Open a record first.")
        if not (self.gl and self.gl_hello): return self.say("Spawn this record: the game is not connected (Game link).")
        spawn = self.tr_spawn_msg(r)
        if not spawn: return self.say("Spawn this record: it has no Original archive/record.")
        spawn["force"] = json.dumps(r, ensure_ascii=False)     # link 1.7+: exactly this record, wherever you stand
        self.gl_send_now()
        regs = r.get("Regions") if isinstance(r.get("Regions"), list) else []
        region = next((x for x in regs if isinstance(x, int) and 0 <= x < len(D.REGIONS)), -1)
        bt, fac = r.get("BuildingType", -1), r.get("FactionId", -1)
        qmin, qmax = r.get("QualityMin", 1), r.get("QualityMax", 20)
        q = (int(qmin) + int(qmax)) // 2 if isinstance(qmin, int) and isinstance(qmax, int) and (qmin, qmax) != (1, 20) else -1
        self._tr_loading = True
        try:
            self.tr_region.set(f"{region} {D.REGIONS[region]}" if region >= 0 else self.REAL)
            self.tr_btype.set(D.label(D.BUILDING_TYPES, bt) if isinstance(bt, int) and bt >= 0 else self.REAL)
            self.tr_fac.set(D.label(D.FACTIONS, fac) if isinstance(fac, int) and fac >= 0 and any(fac == x for x, _ in D.FACTIONS) else self.REAL)
            self.tr_q.set(str(q) if q > 0 else "")
            self.tr_on.set(True)
        finally: self._tr_loading = False
        if isinstance(fac, int) and fac >= 0 and not any(fac == x for x, _ in D.FACTIONS):
            self.gl_log(f"Faction {fac} is not in the tool's faction list; using the real building faction.", True)
        city = self.tr_city_xy(region)
        self._tr_after = (spawn, city)
        self.tr_send_ctx()
        self.gl_log(f"Testing record: region {self.tr_region.get()}, building {self.tr_btype.get()}, faction {self.tr_fac.get()}, "
                    f"quality {self.tr_q.get() or 'real'}; spawning {spawn['ta']}_{spawn['tr']}.")

    def tr_on_ctx(self, m):
        self._tr_loading = True
        try:
            self.tr_on.set(bool(m.get("on")))
            if m.get("set"):     # the game faked a building itself (service NPC): show it in the fields
                bt, fac = m.get("btype", -1), m.get("bfaction", -1)
                if isinstance(bt, int) and bt >= 0: self.tr_btype.set(D.label(D.BUILDING_TYPES, bt))
                if isinstance(fac, int) and fac >= 0:
                    self.tr_fac.set(D.label(D.FACTIONS, fac) if any(fac == x for x, _ in D.FACTIONS) else f"{fac} {m.get('bfname', '')}".strip())
        finally: self._tr_loading = False
        after, self._tr_after = self._tr_after, None
        if not after: return
        spawn, city = after
        if spawn.get("force") or m.get("loc") in ("Building", "Dungeon"):
            self.gl_send(spawn)
        else:
            v = self.tr_values()
            self.gl_send({"t": "goto", "x": city[1], "y": city[2], "type": v["btype"], "spawn": spawn})
            self.gl_log(f"Outside: teleporting into a building in {city[0]} first.")

    def toggle_game(self, on=None):
        on = (not self.game_on) if on is None else on
        if on == self.game_on: return
        if on:      # docked at the bottom of the right column, under the record form (which keeps the rest)
            self.gpanel.pack(side="bottom", fill="x", pady=(6, 0), before=self.gbar); self.gbar.pack_forget()
        else:
            self.gbar.pack(side="bottom", fill="x", pady=(6, 0), before=self.gpanel); self.gpanel.pack_forget()
        self.game_on = on; self.repaint()

    def gl_log(self, text, err=False):
        try:
            self.gl_log_t.config(state="normal")
            self.gl_log_t.insert("end", time.strftime("%H:%M:%S ") + text + "\n", ("err",) if err else ())
            self.gl_log_t.see("end"); self.gl_log_t.config(state="disabled")
        except Exception: pass

    def gl_connect(self, restart=False):
        try: port = int(self.gl_port.get().strip())
        except ValueError: port = GL.DEFAULT_PORT
        if self.gl and (restart or not self.gl_conn.get() or self.gl.port != port):
            self.gl.stop(); self.gl = None
        if self.gl_conn.get() and not self.gl:
            self.gl = GL.LinkClient(port); self.gl.start()
            self.gl_state.config(text=f"Looking for the game on port {port}…")
        elif not self.gl_conn.get():
            self.gl_state.config(text="Off.")

    def gl_bind_key(self):
        if self.gl_send({"t": "bindkey"}):
            self.gl_log("Press the key you want in the game (Escape cancels).")
            self.say("Switch to the game and press the key you want for picking NPCs.")

    def gl_send(self, obj):
        if not (self.gl and self.gl.connected and self.gl.send(obj)):
            self.say("The game is not connected: start it with the Weeberfall Dev Tool Link mod (Game panel).")
            return False
        return True

    def gl_pump(self):
        try:
            if self.gl:
                for m in self.gl.poll(): self.gl_handle(m)
                if self.gl.connected and time.time() >= self._gl_next:
                    self._gl_next = time.time() + 1.0
                    if self.gl_rec.get(): self.gl_live_records()
                    if self.gl_img.get(): self.gl_live_images()
        except Exception as ex:
            self.gl_log(f"Link error: {ex}", True)
        self.cv.after(150, self.gl_pump)

    def gl_handle(self, m):
        t = m.get("t")
        sh = getattr(self.app, "shuffle", None)       # the Interior Shuffle page shares this connection
        if sh is not None:
            try:
                if t == "shuffle": return sh.on_msg(m)
                if t == "hello": self.cv.after_idle(lambda: sh.on_hello(m))
                elif t == "_disconnected": self.cv.after_idle(sh.on_disconnect)
                elif t == "look": sh.on_look(m)
            except Exception as ex: self.gl_log(f"Interior Shuffle page: {ex}", True)
        if t == "_connected":
            self.gl_state.config(text="Connected, waiting for the game…")
        elif t == "_disconnected":
            self.gl_hello = None
            self.gl_state.config(text="Not connected. Start the game with the Weeberfall Dev Tool Link mod enabled.")
            self.gl_look.config(text="Looking at: nothing")
            self.gl_log("Game disconnected.")
        elif t == "hello":
            self.gl_hello = m
            fr = "NPC Flat Replacer OK" if m.get("npcfr") else f"NPC Flat Replacer: {m.get('npcfrWhy') or 'not ready'}"
            self.gl_state.config(text=f"Connected (link {m.get('version')}). {fr}. Harmony: {'yes' if m.get('harmony') else 'no'}. "
                                      f"Pick key in game: {m.get('key')}.")
            self.gl_log("Game connected.")
            if self.app.cfg.get("gl_key"): self.gl.send({"t": "key", "key": self.app.cfg["gl_key"]})
            self.gl.send({"t": "services"})
            if self.gl_rec.get() and self._gl_watch:     # the game started from its files: give it this session's edits again
                self._gl_sent = {}; self.gl_live_records()
        elif t == "key":
            if m.get("bound"):
                self.app.cfg["gl_key"] = m.get("key"); self.save_cfg_soon()
                self.gl_log(f"Pick key is now {m.get('key')}."); self.say(f"Game pick key: {m.get('key')}.")
            if self.gl_hello is not None:
                self.gl_hello["key"] = m.get("key")
                self.gl_state.config(text=re.sub(r"Pick key in game: .*$", f"Pick key in game: {m.get('key')}.", self.gl_state.cget("text")))
        elif t == "look":
            self.gl_look.config(text="Looking at: " + GL.describe(m))
            if self.gl_follow.get() and not m.get("none") and m.get("static"): self.gl_jump(m, quiet=True)
        elif t == "pick":
            if m.get("none"): self.gl_log("Pick: no NPC in sight."); return
            self.gl_look.config(text="Looking at: " + GL.describe(m)); self.gl_jump(m)
        elif t == "services":
            self.tr_svcs = [x for x in m.get("list", []) if isinstance(x, list) and len(x) >= 6]
            self.tr_fill_services()
            self.gl_log(f"Game: {len(self.tr_svcs)} service NPC kinds.")
        elif t == "ctx":
            msg = m.get("msg", ""); self.gl_log(msg); self.say("Game: " + msg); self.tr_on_ctx(m)
        elif t in ("applied", "texdone", "log"):
            msg = m.get("msg", ""); self.gl_log(msg, msg.startswith(("Error", "Could not", "NPC Flat Replacer not")))
            self.say("Game: " + msg)

    def gl_jump(self, info, quiet=False):
        cands = GL.find_records(self.files, info)
        if quiet and self.gl_cands and cands and cands[0][:2] == self.gl_cands[0][:2] and self.gl_info \
                and self.gl_info.get("object") == info.get("object"): return
        self.gl_info = info; self.gl_cands = cands
        self.gl_lb.delete(0, "end")
        for fi, ri, fits, why in cands:
            r = self.files[fi].records[ri]
            self.gl_lb.insert("end", f"{self.files[fi].name}: {self.rec_label(ri, r)}" + ("" if fits else f"  (not here: {', '.join(why)})"))
            if not fits: self.gl_lb.itemconfig("end", fg=DIM)
        who = GL.describe(info)
        if not info.get("static"):
            return self.gl_log(f"{who}") if not quiet else None
        if not cands:
            msg = f"No record in the loaded files for {who}."
            if not quiet: self.gl_log(msg); self.say(msg)
            return
        self.gl_lb.selection_set(0); self.gl_open(0)
        msg = f"Opened {self.files[cands[0][0]].name} record {cands[0][1] + 1} for {who}" + \
              ("" if info.get("npcfr") else ". In game this NPC is NOT replaced (no record fits there, or it is a quest NPC)") + \
              (f". {len(cands)} records could be it, see the Game panel." if len(cands) > 1 else ".")
        if not quiet: self.gl_log(msg)
        self.say(msg)

    def gl_pick_cand(self):
        s = self.gl_lb.curselection()
        if s: self.gl_open(s[0])

    def gl_open(self, i):
        if not 0 <= i < len(self.gl_cands): return
        fi, ri = self.gl_cands[i][:2]
        if getattr(self, "pm", None) is not None: return self.say("Leave Patch mod mode to open game picks.")
        self.select_file(fi); self.select_rec(ri)

    def gl_own_files(self):
        return [f for f in self.files if getattr(f, "source", None) in (None, "Patch")]

    def gl_live_records(self, force=()):
        out = {}
        for f in self.gl_own_files():
            k = str(f.path)
            if f.dirty: self._gl_watch.add(k)
            if k not in self._gl_watch and k not in force: continue
            try: text = f.live_text()
            except Exception as ex:
                self.gl_log(f"{f.name}: could not write it ({ex})", True); continue
            h = hash(text)
            if self._gl_sent.get(k) == h and k not in force: continue
            self._gl_sent[k] = h; out[f.name] = text
        if out and self.gl_send({"t": "records", "files": out}):
            self.gl_log("Sent " + ", ".join(out) + ".")

    def gl_rec_images(self, r):
        if not r: return []
        out = []
        ra, rr = r.get("ReplaceTextureArchive"), r.get("ReplaceTextureRecord")
        if isinstance(ra, int) and isinstance(rr, int) and ra > 0: out += self.index.flat_frames(ra, rr)
        fp = r.get("FlatPortrait")
        if isinstance(fp, int) and fp >= 0:
            heads = [f"{c.lower()}_{fp}" for c in D.CIF_CANDIDATES]
            for (stem, ext), p in self.index.files.items():
                if ext == ".png" and any(stem.startswith(h) and stem[len(h):len(h) + 1] in ("_", "-") for h in heads): out.append(p)
        return out

    def gl_live_images(self):
        r = self.cur()
        key = (self.fi, self.ri, r.get("ReplaceTextureArchive") if r else None, r.get("ReplaceTextureRecord") if r else None,
               r.get("FlatPortrait") if r else None)
        snap = {}
        for p in self.gl_rec_images(r):
            try: snap[str(p)] = Path(p).stat().st_mtime
            except OSError: pass
        old_key, old = self._gl_img
        self._gl_img = (key, snap)
        if old_key != key: return
        changed = [p for p, m in snap.items() if old.get(p) != m]
        if changed: self.gl_send_images(changed)

    def gl_send_images(self, paths):
        items = [{"name": Path(p).stem, "path": str(Path(p).resolve())} for p in paths]
        if items and self.gl_send({"t": "tex", "items": items}):
            self.gl_log(f"Sent {len(items)} image(s): " + ", ".join(i["name"] for i in items[:4]) + (" …" if len(items) > 4 else ""))

    def gl_send_now(self):
        if not (self.gl and self.gl.connected):
            return self.say("The game is not connected: start it with the Weeberfall Dev Tool Link mod.")
        if self.fi is not None:
            f = self.files[self.fi]
            if getattr(f, "source", None) in (None, "Patch"):
                self._gl_watch.add(str(f.path)); self.gl_live_records(force=(str(f.path),))
        imgs = self.gl_rec_images(self.cur())
        if imgs: self.gl_send_images(imgs)

    def gl_forget(self):
        if self.gl_send({"t": "forget"}):
            self._gl_sent = {}; self._gl_watch = set()
            self.gl_log("Asked the game to forget the live changes (images it already shows stay until you restart it or send them again).")

    def build_say(self, text):
        self.say(text)
        try: self.bstatus.config(text=text)
        except Exception: pass

    def pod_btn_text(self):
        for k, t in (("orig", "Show files" if self.bl.on else ("Pick NPC to replace" if self.needs_orig() else "Browse NPCs")), ("repl", "Edit record" if self.br.on else "Browse replacers")):
            b = self.pod_btns[k][0]; seen = self.__dict__.setdefault("_pod_txt", {})
            if seen.get(k) == t: continue
            seen[k] = t
            try:
                img, w, h = btn_face(t, accent=True, size=16); b.config(image=img, width=w, height=h)
            except Exception: b.config(text=t)

    # ---------- player height marker (DFU PlayerHeightChanger: standing capsule 1.8 units, eyes 0.09 below its top)
    PLAYER_H, PLAYER_EYE = 1.8, 1.71

    def draw_player_marker(self, ppu):
        """Arrows (src/PlayerArrow.png) at the left and right edge of the scene at the player's height (DFU PlayerHeightChanger:
        1.8 units standing, same for every race). Same baseline (the sprites' feet) and the same pixels-per-unit as
        the sprites, so it follows the zoom. Hover: the value."""
        g = getattr(self, "geo", None)
        on = bool(ppu) and g is not None and self.show_player.get() and \
            self.cv.itemcget(self.views["repl"]["flat"].item, "state") != "hidden"
        for it in self.pmark.values(): self.cv.itemconfig(it, state="normal" if on else "hidden")
        if not on: return
        foot = self.views["orig"]["flat"].box[1]
        y = foot - self.PLAYER_H * ppu; self._player_y = y
        for k, it in self.pmark.items():       # the arrow's tip (its pointy middle) sits exactly on the player's height
            if k == "orig": self.cv.coords(it, g["lx"] + 4, y); self.cv.itemconfig(it, anchor="w")
            else: self.cv.coords(it, g["rx"] - 4, y); self.cv.itemconfig(it, anchor="e")
            self.cv.tag_raise(it)

    def player_tip(self, e, show):
        t = self.ptip
        if not show: self.cv.itemconfig(t.it, state="hidden"); return
        t.config(text=f"Player Height: {self.PLAYER_H:g} Units")
        g = self.geo; x = e.x + 14 if e.x < (g["lx"] + g["rx"]) / 2 else e.x - 14
        t.place(x, e.y - 8, "sw" if e.x < (g["lx"] + g["rx"]) / 2 else "se", 300)
        self.cv.itemconfig(t.it, state="normal"); self.cv.tag_raise(t.it)

    # ---------- enlarged portrait: an overlay over the scene (nothing opens in a new window)
    def portrait_popup(self, k):
        if getattr(self, "_bigk", None) == k: return self.close_big()
        self._bigk = k; src = self.views[k]["portrait"]; P = self.bigP
        P.frames, P.ft, P.t0, P.override, P.empty_text = src.frames, src.ft, src.t0, src.override, src.empty_text
        g = self.geo; W = g["rx"] - g["lx"]; Hh = g["ttop"]
        cx = (g["lx"] + g["rx"]) / 2
        # the tray's top edge is drawn again in front of the portrait, so the portrait stands on the scroll without a gap
        lip_h, sink = 22, 8; self._big_lipimg = None
        tray = self.art().get("tray")
        if tray is not None:
            T = self._tray; full = self.nine(tray, int(W) + 40, T["th"], 22, 21, 21, 21)
            lip = full.crop((20, 0, 20 + int(W), lip_h)); a = lip.getchannel("A")
            col = [a.getpixel((int(W) // 2, y)) for y in range(lip_h)]
            sink = next((y for y, v in enumerate(col) if v > 200), 0) + 4          # sit just below the scroll's visible edge
            self._big_lipimg = ImageTk.PhotoImage(lip)
        self.cv.coords(self.big_lip, g["lx"], Hh); self.cv.itemconfig(self.big_lip, image=self._big_lipimg or "")
        side = max(64, min(W, Hh + sink) - 40)
        self.cv.coords(self.big_bg, g["lx"], 0); self._big_bgimg = None
        bg = getattr(self.app, "bg_pil", None)
        if bg is not None:          # the tavern, zoomed in 1.6x towards the side of the NPC whose portrait this is
            z = 1.6; cw_, ch_ = W / z, Hh / z
            fx = (getattr(self, "_cxz", None) or g["cx"])[k]; fy = self.views[k]["flat"].box[1] - self.views[k]["flat"].box[3] / 2
            x0 = min(max(fx - cw_ / 2, g["lx"]), g["rx"] - cw_); y0 = min(max(fy - ch_ / 2, 0), Hh - ch_)
            box = (int(x0), int(y0), int(x0 + cw_), int(y0 + ch_))
            self._big_bgimg = ImageTk.PhotoImage(bg.crop(box).resize((int(W), int(Hh)), Image.BICUBIC))
        self.cv.itemconfig(self.big_bg, image=self._big_bgimg or "")
        self.big_title.config(text=("Original" if k == "orig" else "Replacement") + " portrait  -  wheel zoom, drag to pan, "
                               "right-click for menu, click or Esc to close")
        self.big_title.place(cx, 8, "n", W - 20)
        for x in self._big_items(): self.cv.itemconfig(x, state="normal"); self.cv.tag_raise(x)
        for b in self.pod_btns.values(): self.cv.itemconfig(b[1], state="hidden")
        P.zrect = None; P.clip = (g["lx"], 0, g["rx"], Hh + sink)
        P._cache = {}; P._comp = {}; P._last = None; P.set_box(cx, Hh + sink, side, side)
        self.cv.tag_raise(self.big_lip)

    def _big_items(self):
        return [self.big_bg, self.bigP.item, self.bigP.text.it, self.big_title.it, self.big_lip]

    def big_zoom(self, e, d):
        P = self.bigP; base = P.fit_rect()
        if base is None: return
        cur = P.zrect or base; mx, my = self.cv.canvasx(e.x), self.cv.canvasy(e.y)
        z = cur[2] / base[2] * (1.2 if d > 0 else 1 / 1.2)
        if z <= 1.0 + 1e-6: P.zrect = None
        else:
            z = min(z, 24.0); f = z * base[2] / cur[2]
            P.zrect = (mx - (mx - cur[0]) * f, my - (my - cur[1]) * f, base[2] * z, base[3] * z)
            self.big_clamp()
        P._cache = {}; P._last = None; P.draw(force=True); self._mo_last = None
        self.say(f"Portrait zoom {(P.zrect[2] / base[2]) if P.zrect else 1:.1f}x. Wheel to zoom, drag to pan, right-click to fit.")

    def big_clamp(self):
        """Keep the zoomed portrait covering the view where it can (no panning it out of sight)."""
        P = self.bigP; l, t, w, h = P.zrect; c0, c1, c2, c3 = P.clip
        l = min(max(l, c2 - w - (c2 - c0) * 0.25), c0 + (c2 - c0) * 0.25) if w > (c2 - c0) * 0.5 else l
        t = min(max(t, c3 - h - (c3 - c1) * 0.25), c1 + (c3 - c1) * 0.25) if h > (c3 - c1) * 0.5 else t
        P.zrect = (l, t, w, h)

    def big_press(self, e):
        self._bpan = dict(x=e.x, y=e.y, r=self.bigP.zrect, moved=False)

    def big_motion(self, e):
        p = getattr(self, "_bpan", None)
        if not p or p["r"] is None: return
        if not p["moved"] and abs(e.x - p["x"]) < 3 and abs(e.y - p["y"]) < 3: return
        p["moved"] = True; self.cv.config(cursor="fleur")
        l, t, w, h = p["r"]; self.bigP.zrect = (l + e.x - p["x"], t + e.y - p["y"], w, h); self.big_clamp()
        P = self.bigP; P._cache = {}; P._last = None; P.draw(force=True); self._mo_last = None

    def big_release(self, e, close=True):
        p = getattr(self, "_bpan", None); self._bpan = None
        if p and p["moved"]: self.cv.config(cursor=""); return
        if close: self.close_big()

    def big_fit(self):
        P = self.bigP
        if P.zrect is None: return
        P.zrect = None; P._cache = {}; P._last = None; P.draw(force=True); self._mo_last = None
        self.cv.coords(P.item, P.box[0], P.box[1]); self.say("Portrait zoom 1x.")

    def close_big(self):
        self._bigk = None; self.bigP.zrect = None
        for x in self._big_items(): self.cv.itemconfig(x, state="hidden")
        if self.cv.itemcget(self.views["repl"]["flat"].item, "state") != "hidden":
            for b in self.pod_btns.values(): self.cv.itemconfig(b[1], state="normal")

    def big_tick(self):
        k = getattr(self, "_bigk", None)
        if k is None: return
        src, P = self.views[k]["portrait"], self.bigP
        if P.frames is not src.frames or P.override is not src.override:
            P.frames, P.ft, P.t0, P.override, P.empty_text = src.frames, src.ft, src.t0, src.override, src.empty_text
            P._cache = {}; P._comp = {}; P._last = None; P.draw(force=True)
        else: P.draw()

    def build_patch_mode(self, parent):
        P = self.pmf = tk.Frame(parent, bg=PANEL)
        self.pm_head = OText(P, "", fg=TEXT, wraplength=300); self.pm_head.pack(fill="x", pady=(6, 0))
        olab(P, "NPCs to cover (click = show it)").pack(anchor="w", pady=(4, 0))
        self.pm_lb = self._listbox(P, 8); self.pm_lb.bind("<<ListboxSelect>>", lambda e: self.pm_pick())
        self.pm_lb.bind("<Double-Button-1>", lambda e: self.pm_toggle()); self.pm_lb.bind("<space>", lambda e: self.pm_toggle())
        Tip(self.pm_lb, lambda e: "[x] = goes into the patch, [ ] = skipped (double-click or Skip to switch). "
                                  "The waifu after the arrow is the proposal; change it in the list below.")
        olab(P, "Waifu to use (click to change)").pack(anchor="w", pady=(6, 0))
        self.pm_cl = self._listbox(P, 6); self.pm_cl.bind("<<ListboxSelect>>", lambda e: self.pm_choose())
        Tip(self.pm_cl, lambda e: "Your records for the NPCs vanilla puts in that kind of building, best match first "
                                  "(same faction, same building type). The chosen one is copied with the mod's NPC as original.")
        r1 = tk.Frame(P, bg=PANEL); r1.pack(side="bottom", fill="x", pady=(4, 0))
        self.pm_make = btn(r1, "Create patch", self.pm_create, accent=True); self.pm_make.pack(side="right")
        btn(r1, "Back", self.exit_patch_mode).pack(side="left")
        btn(r1, "Skip", self.pm_toggle).pack(side="left", padx=(3, 0))
        Tip(self.pm_make, lambda e: "Write the ticked NPCs into the patch file (created if needed) and save it")

    def pm_label(self):
        s = self.flt["src"].get()
        return s[5:] if s.startswith("Mod: ") else ("Vanilla" if s == self.SRC_VAN else "Mods")

    def enter_patch_mode(self):
        self.flip_left(False)
        R = getattr(self, "report", None)
        if not R:
            self.flt["report"].set(True); self.toggle_report(); R = getattr(self, "report", None)
            if not R: return
        if self.flt["src"].get() in (self.SRC_VAN, self.SRC_BOTH) and not R["vanilla"]:
            return messagebox.showinfo("Patch mod", "This report has no vanilla data. Install the new Weeberfall Report mod and run weeb_report again.")
        if self.flt["src"].get() == self.SRC_GAME and not messagebox.askyesno(
                "Patch mod", "Source is 'Game (as loaded)': this patches every interior in your load order at once.\n\n"
                             "Pick one mod in the Source box to patch just that mod. Continue anyway?"):
            return
        miss = self.uncovered(); items = []
        have = {}
        for fi, f in enumerate(self.files):
            if getattr(f, "source", None) not in (None, "Patch"): continue
            for ri, x in enumerate(f.records): have.setdefault((x.get("TextureArchive"), x.get("TextureRecord")), []).append((fi, ri))
        for k in sorted(miss, key=lambda k: (-miss[k]["n"], str(k))):
            a, rec, b, nf = k; m = miss[k]
            by_role, sug = self.suggestions(a, rec, m["keys"], b, nf)
            nby = dict((s_, n) for n, s_ in sug); facs = {key_[4] for key_ in m["keys"]}
            found = []
            for s_ in [(a, rec)] + list(nby):
                for fi, ri in have.get(s_, []):
                    x = self.files[fi].records[ri]
                    score = (s_ == (a, rec), x.get("FactionId") in facs, x.get("BuildingType") == b,
                             x.get("ReplaceTextureArchive") != x.get("TextureArchive"), nby.get(s_, 0))
                    found.append((score, fi, ri))
            cands = [(fi, ri) for _, fi, ri in sorted(found, key=lambda t: t[0], reverse=True)]
            it = dict(key=k, m=m, cands=cands, pick=0 if cands else None, on=bool(cands) and by_role, edited=False, by_role=by_role, nby=nby)
            it["draft"] = self.make_draft(self.files[cands[0][0]].records[cands[0][1]], k, m) if cands else None
            items.append(it)
        if not items: return messagebox.showinfo("Patch mod", f"Nothing to do: every NPC that {self.flt['src'].get()} places is already replaced.")
        self.pm = dict(items=items, sel=None, label=self.pm_label())
        self.pmf.pack(fill="both", expand=True, after=self.lists); self.lists.pack_forget()
        for w in self._rows: w.pack_forget()
        self.pm_fill_items(); self.pm_lb.selection_set(0); self.pm_pick(); self.repaint()

    def exit_patch_mode(self):
        self.pm = None
        self.lists.pack(fill="both", expand=True, before=self.pmf); self.pmf.pack_forget()
        row, row2 = self._rows
        row2.pack(side="bottom", fill="x", pady=(4, 0), after=self.status); row.pack(side="bottom", fill="x", pady=(4, 0), after=row2)
        self.apply_filter()
        if self.cur() is not None: self.load_fields(self.cur())
        self.repaint()

    def pm_line(self, it):
        a, rec, b, nf = it["key"]; m = it["m"]
        bld = self.role_name(nf) or D.label(D.BUILDING_TYPES, b).split(" - ", 1)[-1]
        ex = sorted(m["ex"])[0] if m["ex"] else "?"
        d = it["draft"]
        to = (d.get("Description") or f"{d.get('ReplaceTextureArchive')}_{d.get('ReplaceTextureRecord')}") if d else "no waifu found"
        return f"{'[x]' if it['on'] else '[ ]'} {a}_{rec} {bld}, {ex} -> {to}{' *' if it['edited'] else ''}"

    def pm_fill_items(self):
        pm = self.pm; lb = self.pm_lb; sel = pm["sel"]
        lb.delete(0, "end")
        for it in pm["items"]:
            lb.insert("end", self.pm_line(it))
            if not it["on"]: lb.itemconfig("end", fg=DIM)
        if sel is not None: lb.selection_set(sel); lb.see(sel)
        n = sum(1 for it in pm["items"] if it["on"])
        self.pm_head.config(text=f"Patching {pm['label']}: {len(pm['items'])} NPC(s) no record replaces. Check each proposal on the "
                                 f"podiums, change the waifu below if you like, then Create patch ({n} ticked).")

    def pm_pick(self):
        s = self.pm_lb.curselection()
        if not s: return
        pm = self.pm; pm["sel"] = s[0]; it = pm["items"][s[0]]
        cl = self.pm_cl; cl.delete(0, "end")
        b = it["key"][2]
        for fi, ri in it["cands"]:
            x = self.files[fi].records[ri]; s_ = (x.get("TextureArchive"), x.get("TextureRecord"))
            ro = self.npc_roles(*s_, kind="vanilla", bt=b)
            role = self.role_name(max(ro, key=ro.get)) if ro else ""
            cl.insert("end", f"{x.get('Description') or x.get('Replacement') or '?'}" + (f" [{role}]" if role else "")
                             + f"  ({self.files[fi].name.rsplit('.', 1)[0]})")
        a, rec, _, nf = it["key"]
        why = (f"{a}_{rec} is a {self.role_name(nf)} here. Below: your waifus for NPCs with that same role in vanilla"
               if it["by_role"] else f"{a}_{rec}: {'role unknown, ' if nf is None else ''}below: your waifus for NPCs vanilla puts in that kind of building")
        if it["pick"] is not None and it["cands"]: cl.selection_set(it["pick"]); cl.see(it["pick"])
        if it["draft"] is not None: self.load_fields(it["draft"]); self.say(why + ". Pick the one that fits, or Skip it and make a new one.")
        else: self.say("No record of yours replaces a vanilla NPC from that kind of building; skip it or make one with New NPC.")

    def pm_choose(self):
        s = self.pm_cl.curselection(); pm = self.pm
        if not s or pm["sel"] is None: return
        it = pm["items"][pm["sel"]]
        if it["pick"] == s[0] and it["draft"] is not None: return
        fi, ri = it["cands"][s[0]]
        it["pick"] = s[0]; it["draft"] = self.make_draft(self.files[fi].records[ri], it["key"], it["m"]); it["on"] = True; it["edited"] = False
        self.pm_fill_items(); self.load_fields(it["draft"])

    def pm_toggle(self):
        pm = self.pm
        if pm is None or pm["sel"] is None: return
        it = pm["items"][pm["sel"]]
        if it["draft"] is None: return
        it["on"] = not it["on"]; self.pm_fill_items()

    def pm_create(self):
        pm = self.pm; todo = [it for it in pm["items"] if it["on"] and it["draft"] is not None]
        if not todo: return messagebox.showinfo("Patch mod", "Nothing ticked.")
        pf = self.patch_file(pm["label"])
        if pf is None: return
        fi = self.files.index(pf); self.snap(fi=fi)
        for it in todo: pf.records.append(json.loads(json.dumps(it["draft"])))
        pf.dirty = True
        probs = pf.save()
        self.exit_patch_mode(); self._iss_cache = {}; self.fill_files(); self.select_file(fi); self.select_rec(len(pf.records) - 1)
        if probs:
            return messagebox.showerror("Patch mod", f"Added {len(todo)} record(s) to {pf.name}, but it was not saved:\n\n"
                                        + "\n".join(m for _, m in probs[:20]))
        self.say(f"Patch done: {len(todo)} record(s) added to {pf.name} and saved ({pf.path}). Ctrl+Z undoes (then save again).")

    def make_draft(self, r, k, m):
        """Copy of record r that replaces NPC k=(archive, record, buildingType) where the report found it: same sprite and
        portrait, BuildingType / Regions / quality widened to the spots it spawns in."""
        a, rec, b = k[:3]
        nr = json.loads(json.dumps(r))
        nr["TextureArchive"], nr["TextureRecord"] = a, rec
        if nr.get("BuildingType") not in (None, -1) and nr.get("BuildingType") != b: nr["BuildingType"] = b
        regs = nr.get("Regions")
        if isinstance(regs, list) and regs and -1 not in regs:
            nr["Regions"] = sorted(set(regs) | set(m["regs"]))
        try: qmin, qmax = int(nr.get("QualityMin", 1)), int(nr.get("QualityMax", 20))
        except Exception: qmin, qmax = 1, 20
        qs = [key[3] for key in m["keys"]]
        if qs and (min(qs) < qmin or max(qs) > qmax):
            nr["QualityMin"], nr["QualityMax"] = min(qmin, min(qs)), max(qmax, max(qs))
        if "Replacement" in nr: nr["Replacement"] = N.replacement_label(nr)
        return nr

    FLAGS = ("Any record", "Has lower portrait", "No lower portrait", "Has portrait spots", "No portrait spots",
             "Has Down tags", "Lower portrait, no tags", "Has mouth overlay", "No mouth overlay", "Mouth differs per portrait", "Missing portrait files", "Missing sprite files", "Unsaved file",
             "Khajiit: Ohmes", "Khajiit: Cathay / no form", "Khajiit name bank, no form",
             "Has censored version", "No censored version", "Hidden when censored")

    def cen_have(self):
        """(sprite keys {(archive, record)}, portrait ids {id}) that have any _Cen file; cached per file index."""
        ix = getattr(self, "unc_index", None)
        if ix is None: return set(), set()
        c = getattr(self, "_cen_have", None)
        if c and c[0] is ix and c[1] == len(ix.files): return c[2], c[3]
        spr, por = set(), set()
        for stem, ext in ix.files:
            if ext != ".png" or "_cen-" not in stem: continue
            m = re.match(r"^(\d+)_(\d+)_cen-\d+$", stem)
            if m: spr.add((int(m.group(1)), int(m.group(2)))); continue
            m = re.match(r"^[a-z0-9]+\.(?:rci|cif)_(\d+)", stem)
            if m: por.add(int(m.group(1)))
        self._cen_have = (ix, len(ix.files), spr, por)
        return spr, por

    def has_cen(self, r):
        spr, por = self.cen_have()
        return (r.get("ReplaceTextureArchive"), r.get("ReplaceTextureRecord")) in spr or r.get("FlatPortrait") in por

    def flag_match(self, r, flag, fi=None):
        if flag == self.FLAGS[0]: return True
        if flag in ("Has censored version", "No censored version"): return self.has_cen(r) == (flag == "Has censored version")
        if flag == "Hidden when censored": return bool(r.get("CensoredHide"))
        fp = r.get("FlatPortrait")
        if flag in ("Has lower portrait", "No lower portrait"):
            return self.has_low(fp) == (flag == "Has lower portrait")
        if flag in ("Has portrait spots", "No portrait spots"):
            return isinstance(r.get("PortraitFocus"), dict) == (flag == "Has portrait spots")
        if flag == "Has Down tags": return bool(r.get("PortraitTags"))
        if flag == "Lower portrait, no tags": return self.has_low(fp) and not r.get("PortraitTags")
        if flag == "Mouth differs per portrait":
            fpv = r.get("FlatPortrait")
            if not isinstance(fpv, int) or fpv < 0: return False
            mine = json.dumps(r.get("MouthOverlay"), sort_keys=True)
            return any(json.dumps(x.get("MouthOverlay"), sort_keys=True) != mine for f in self.files
                       if getattr(f, "source", None) in (None, "Patch") for x in f.records if x.get("FlatPortrait") == fpv)
        if flag in ("Has mouth overlay", "No mouth overlay"):
            return bool(r.get("MouthOverlay")) == (flag == "Has mouth overlay")
        if flag == "Missing portrait files":
            if not isinstance(fp, int) or fp < 0: return False
            try: return not any(self.res.ix.frames(f"{cif}_{fp}") for cif in D.CIF_CANDIDATES)
            except Exception: return False
        if flag == "Missing sprite files":
            k = self.sprite_key(r, "repl")
            return isinstance(k, tuple) and isinstance(k[0], int) and not self.index.flat_frames(*k)
        if flag.startswith("Khajiit"):
            form = self.khajiit_form(r)
            if flag == "Khajiit: Ohmes": return form == "Ohmes"
            if flag == "Khajiit: Cathay / no form": return form in (None, "", "Cathay") and r.get("NameBank") == 6
            return r.get("NameBank") == 6 and not form
        if flag == "Unsaved file": return fi is not None and bool(getattr(self.files[fi], "dirty", False))
        return True

    def filter_active(self):
        F = getattr(self, "flt", None)
        return bool(F) and (F["region"].get() != self.ANY_REGION or F["bt"].get() != self.ANY_BT
                            or F["fac"].get() != self.ANY_FAC or F["text"].get().strip() != ""
                            or F["flag"].get() != self.FLAGS[0]
                            or (F["report"].get() and bool(getattr(self, "report", None))))

    def rec_matches(self, r):
        F = self.flt; exact = F["exact"].get()
        reg = F["region"].get()
        if reg != self.ANY_REGION and reg in D.REGIONS:
            rid = D.REGIONS.index(reg); regs = r.get("Regions")
            wild = not isinstance(regs, list) or not regs or -1 in regs
            if (wild and exact) or (not wild and rid not in regs): return False
        for key, var, anyv in (("BuildingType", F["bt"], self.ANY_BT), ("FactionId", F["fac"], self.ANY_FAC)):
            if var.get() == anyv: continue
            want = D.parse_label(var.get()); v = r.get(key)
            wild = v is None or v == -1
            if (wild and exact) or (not wild and v != want): return False
        t = F["text"].get().strip().lower()
        if t and t not in json.dumps(r, ensure_ascii=False).lower(): return False
        if F["flag"].get() != self.FLAGS[0] and not self.flag_match(r, F["flag"].get(), self._rm_fi(r)): return False
        if F["report"].get() and getattr(self, "report", None) and not self.report_match(r): return False
        return True

    def _rm_fi(self, r):
        if self.flt["flag"].get() != "Unsaved file": return None
        return next((i for i, f in enumerate(self.files) if any(x is r for x in f.records)), None)

    def apply_filter_soon(self):
        if getattr(self, "_flt_job", None): self.cv.after_cancel(self._flt_job)
        self._flt_job = self.cv.after(250, self.apply_filter)

    def apply_filter(self):
        self._flt_job = None
        try: self.narrow_dropdowns()
        except Exception: pass
        if not self.files: return
        self.fill_files()
        if self.fi in self.fmap: self.flb.see(self.fmap.index(self.fi))
        if self.fi not in self.fmap:
            self.fi = self.fmap[0] if self.fmap else None
            if self.fi is not None: self.flb.selection_set(0)
        self.fill_records(); self.br_refresh()
        if self.ri in self.rmap: self.rlb.selection_set(self.rmap.index(self.ri))
        elif self.rmap: self.rlb.selection_set(0); self.pick_record()
        if self.filter_active():
            n = sum(1 for i in self.fmap for r in self.files[i].records if self.rec_matches(r))
            self.say(f"Filter: {n} record(s) in {len(self.fmap)} file(s).")

    def clear_filter(self):
        F = self.flt; F["region"].set(self.ANY_REGION); F["bt"].set(self.ANY_BT); F["fac"].set(self.ANY_FAC); F["text"].set("")
        F["flag"].set(self.FLAGS[0])

    def select_file(self, i):
        if i not in self.fmap:
            if self.view.get() != "All": self.view.set("All")
            self.clear_filter(); self.apply_filter()
        if i not in self.fmap: return
        row = self.fmap.index(i); self.flb.selection_clear(0, "end"); self.flb.selection_set(row); self.flb.see(row); self.pick_file()

    def select_rec(self, i):
        if i not in self.rmap:
            self.clear_filter(); self.apply_filter()
        if i not in self.rmap: return
        row = self.rmap.index(i); self.rlb.selection_clear(0, "end"); self.rlb.selection_set(row); self.rlb.see(row); self.pick_record()

    # ---------- leftover texture XMLs (scaleX/scaleY from before NPCFR had Width/Height) -> Width/Height
    def repl_xmls(self, r, index=None):
        index = index or self.xml_index
        ra, rr = r.get("ReplaceTextureArchive"), r.get("ReplaceTextureRecord")
        if not (isinstance(ra, int) and isinstance(rr, int)) or index is None: return []
        out = []
        for i in range(max(1, len(index.flat_frames(ra, rr)))):
            p = index.get(f"{ra:03d}_{rr}-{i}", ".xml") or index.get(f"{ra}_{rr}-{i}", ".xml")
            if p and p not in out: out.append(p)
        return out

    def xml_issues(self, r):
        xs = self.repl_xmls(r)
        if not xs: return []
        sc = D.read_xml_scale(xs[0])
        return [("warn", "Width", f"The replacement PNG still ships {len(xs)} XML file(s) ({xs[0].name}"
                 + (f", scale {sc[0]:g}/{sc[1]:g}" if sc else "") + "), left over from before Width/Height: "
                 "click XML next to Width to move that size into Width/Height.")]

    def xml_tip(self):
        r = self.cur(); xs = self.repl_xmls(r) if r else []
        if not xs: return "Import a leftover texture XML (scaleX/scaleY) into Width/Height. This record's replacement has no XML."
        return (f"Move the size from {', '.join(p.name for p in xs)} into Width/Height (same in-game size as now), "
                "then optionally move the XML(s) out of the mod (to the Recycle Bin, removed from the .dfmod.json manifest).")

    def import_xml(self):
        r = self.cur()
        if r is None: return
        xs = self.repl_xmls(r)
        if not xs: return messagebox.showinfo("XML", "This record's replacement PNG has no XML file.")
        P = self.views["repl"]["flat"]
        if not P.world: return messagebox.showinfo("XML", "No preview size for this record (replacement PNG missing?).")
        w, h = P.world                                              # in-game size now, XML included
        sx, sy = getattr(self, "_xml_scale", {}).get("repl", (1.0, 1.0))
        ra, rr, ta, tr = (r.get(k) for k in ("ReplaceTextureArchive", "ReplaceTextureRecord", "TextureArchive", "TextureRecord"))
        others = [f"{f.name} #{i + 1}" for f in self.files for i, x in enumerate(f.records)
                  if x is not r and x.get("ReplaceTextureArchive") == ra and x.get("ReplaceTextureRecord") == rr]
        sfw = self.repl_xmls(r, self.sfw_index) if self.sfw_index else []
        move = messagebox.askyesnocancel("XML", (
            f"In game now: {w:.3f} x {h:.3f} (XML scale {sx:g}/{sy:g}).\n\n"
            f"Yes = write Width/Height for that size and move the XML file(s) out of the mod ({len(xs)}"
            + (f" + {len(sfw)} in the censor patch" if sfw else "") + ", to the Recycle Bin, removed from the .dfmod.json manifest). "
            "Recommended: NPCFR multiplies the XML scale on top of Width/Height.\n\n"
            "No = write Width/Height but keep the XML (values are divided by its scale so the size stays the same).\n\n"
            + (f"Note: {len(others)} other record(s) use the same PNG ({', '.join(others[:3])}); moving the XML changes them too.\n\n" if others else "")
            + "Remember to Save."))
        if move is None: return
        if move:
            nsc = None
            if (ta, tr) != (ra, rr) and isinstance(ta, int) and isinstance(tr, int):    # without its own XML the original's scale stays
                xp = self.xml_index.get(f"{ta}_{tr}-0", ".xml") or self.xml_index.get(f"{ta:03d}_{tr}-0", ".xml")
                nsc = D.read_xml_scale(xp) if xp else None
            nsx, nsy = nsc or (1.0, 1.0)
        else:
            nsx, nsy = sx, sy
        W, H = round(w / (nsx or 1), 3), round(h / (nsy or 1), 3)
        self.snap(fi=self.live_files(r)); self._hold_snap = True
        try:
            for key, val in (("Width", W), ("Height", H)):
                wd = self.w[key]; wd["use"].set(True); wd["var"].set(f"{val:g}"); self.on_change(key)
        finally: self._hold_snap = False
        msg = f"Width/Height set to {W:g} x {H:g} from the XML"
        if move:
            moved, mani = self.move_xmls(xs + sfw)
            msg += f"; {moved} XML file(s) to the Recycle Bin" + (f", removed from {', '.join(mani)}" if mani else "")
            self._iss_cache = {}; self.refresh_preview(); self.fill_files(); self.fill_records()
        self.say(msg + " (not saved yet).")

    def move_xmls(self, paths):
        names = {Path(p).name.lower() for p in paths}; moved = 0
        for p in paths:
            p = Path(p)
            try:
                D.trash(p); moved += 1
                for idx in (self.index, self.sfw_index, getattr(self, "xml_index", None)):
                    if idx is not None and idx.files.get((p.stem.lower(), ".xml")) == p: idx.files.pop((p.stem.lower(), ".xml"), None)
            except Exception as ex:
                self.say(f"Could not move {p}: {ex}")
        # drop them from mod manifests (else the packer reports them missing)
        mani = []
        roots = {Path(x) for x in (self.weeb_dir.get(), getattr(self, "sfw_dir", None) and self.sfw_dir.get()) if x}
        for root in roots:
            if not root.is_dir(): continue
            for mf in list(root.glob("*.dfmod.json")) + list(root.parent.glob("*.dfmod.json")):
                try:
                    d = json.loads(mf.read_text(encoding="utf-8-sig")); fl = d.get("Files") or []
                    keep = [x for x in fl if Path(str(x).replace("\\", "/")).name.lower() not in names]
                    if len(keep) != len(fl):
                        d["Files"] = keep
                        mf.write_text(json.dumps(d, indent=4, ensure_ascii=False), encoding="utf-8"); mani.append(mf.name)
                except Exception as ex:
                    self.say(f"Could not update {mf.name}: {ex}")
        return moved, mani

    # ---------- Sprite Sound Framework (MasterRoshiHehe/SpriteSoundFramework): loose files in
    # StreamingAssets/Sound/SpriteSounds: {key}.wav (looped / one-shot), {key}-{name}.wav (random variants, musician
    # tracks), {key}.json config (JsonUtility: loop, volume, minDistance, maxDistance, rolloff, frameSounds[{frame,
    # soundKey}], isMusician, randomize). Key = texture name minus trailing -N/_N: the replacement PNG's
    # {archive:03}_{record}, NPCFR FlatTextureName, or vanilla {archive}_{record}.
    SS_DEFAULT = dict(loop=True, volume=1.0, minDistance=1.0, maxDistance=12.0, rolloff="logarithmic", frameSounds=[],
                      isMusician=False, randomize=False)

    def ss_key(self, r):
        if r is None: return None
        ft = r.get("FlatTextureName")
        if isinstance(ft, str) and ft.strip() not in ("", "-1"):
            return re.sub(r"[-_]\d*$", "", Path(ft.strip()).name)
        ra, rr = r.get("ReplaceTextureArchive"), r.get("ReplaceTextureRecord")
        if isinstance(ra, int) and isinstance(rr, int) and ra >= 0: return f"{ra:03d}_{rr}"
        ta, tr = r.get("TextureArchive"), r.get("TextureRecord")
        return f"{ta}_{tr}" if isinstance(ta, int) and isinstance(tr, int) else None

    def ss_dirs(self):
        """Folders that can hold SpriteSounds: the game's StreamingAssets (what the mod reads) first, then the
        Weeberfall workspace's Sound folder."""
        out = []
        for base in (self.streaming_dir.get(), self.weeb_dir.get()):
            if not base or not Path(base).is_dir(): continue
            snd = next((q for q in Path(base).iterdir() if q.is_dir() and q.name.lower() == "sound"), None)
            if snd is None: continue
            ss = next((q for q in snd.iterdir() if q.is_dir() and q.name.lower() == "spritesounds"), None)
            if ss is not None: out.append(ss)
        return out

    def ss_write_dir(self):
        d = self.ss_dirs()
        if d: return d[0]
        base = self.streaming_dir.get() or self.weeb_dir.get()
        return Path(base) / "Sound" / "SpriteSounds" if base else None

    def ss_files(self):
        """{name lower: path} of every wav/json in the SpriteSounds folders (first folder wins), cached briefly."""
        c = getattr(self, "_ss_cache", None)
        if c and time.time() - c[0] < 3: return c[1]
        files = {}
        for d in self.ss_dirs():
            for q in d.iterdir():
                if q.suffix.lower() in (".wav", ".json"): files.setdefault(q.name.lower(), q)
        self._ss_cache = (time.time(), files); return files

    def ss_info(self, key):
        files = self.ss_files(); k = (key or "").lower()
        base = files.get(k + ".wav")
        variants = sorted((q for n, q in files.items() if n.endswith(".wav") and n.startswith(k + "-")), key=lambda q: q.name.lower())
        cfgp = files.get(k + ".json"); cfg, err = dict(self.SS_DEFAULT), None
        if cfgp:
            try:
                d = json.loads(cfgp.read_text(encoding="utf-8-sig")); assert isinstance(d, dict); cfg.update(d)
            except Exception as ex:
                err = str(ex)
        return dict(key=key, base=base, variants=variants, cfg_path=cfgp, cfg=cfg, err=err,
                    active=bool(base or cfgp))

    def ss_sound(self, key):
        """Like PickRandomVariant: a random {key}-*.wav, else {key}.wav."""
        import random
        info = self.ss_info(key)
        if info["variants"]: return random.choice(info["variants"])
        return info["base"]

    def ss_issues(self, r):
        key = self.ss_key(r)
        if not key or not self.ss_dirs(): return []
        info = self.ss_info(key); out = []
        if info["err"]: out.append(("error", None, f"Sprite sound config {info['cfg_path'].name} is not valid JSON: {info['err']}"))
        for t in info["cfg"].get("frameSounds") or []:
            sk = t.get("soundKey") if isinstance(t, dict) else None
            if sk and not self.ss_sound(sk):
                out.append(("warn", None, f"Sprite sound trigger at frame {t.get('frame')}: no {sk}.wav (or {sk}-*.wav) in SpriteSounds."))
        if info["cfg_path"] and not info["base"] and not info["variants"] and not info["cfg"].get("frameSounds"):
            out.append(("warn", None, f"Sprite sound config {key}.json has no {key}.wav, variants or frame triggers."))
        return out

    def ss_tip(self):
        r = self.cur(); key = self.ss_key(r)
        if not key: return "Sprite Sound Framework: pick a record."
        if not self.ss_dirs():
            return (f"Sprite Sound Framework reads loose files from StreamingAssets/Sound/SpriteSounds. Set the StreamingAssets "
                    f"folder under Folders…, or drop a WAV on the replacement sprite to start ({key}.wav).")
        i = self.ss_info(key)
        if not i["active"]: return f"No sprite sound for key {key}. Drop WAVs on the replacement sprite or open Sprite sound… to add one."
        c = i["cfg"]
        return (f"Sprite sound {key}: " + ", ".join(x for x in [f"{key}.wav" if i["base"] else "", f"{len(i['variants'])} variant(s)" if i["variants"] else "",
                f"config ({'loop' if c.get('loop') else 'one-shot'}, vol {c.get('volume')}, {len(c.get('frameSounds') or [])} trigger(s)"
                + (", musician" if c.get("isMusician") else "") + (", random" if c.get("randomize") else "") + ")" if i["cfg_path"] else "no config (defaults: loop)"] if x)
                + ". Play sprite sound plays it with the preview (one sound at a time).")

    def ss_toggle(self):
        self._ss_last_frame = None
        if not self.ss_on.get(): play_wav(None); return
        r = self.cur(); key = self.ss_key(r)
        i = self.ss_info(key) if key else None
        if not i or not i["active"]:
            self.ss_on.set(False); return self.say(f"No sprite sound for {key}. Open Sprite sound… or drop a WAV on the replacement sprite.")
        snd = (self.ss_sound(key) if (i["cfg"].get("randomize") or i["cfg"].get("isMusician")) else i["base"]) or self.ss_sound(key)
        if snd:
            play_wav(snd, loop=bool(i["cfg"].get("loop")) and not i["cfg"].get("frameSounds"))
            self.say(f"Playing {snd.name}" + (" (loop)" if i["cfg"].get("loop") else "") + ". Untick to stop.")
        elif i["cfg"].get("frameSounds"):
            self.say(f"Frame triggers of {key} play as the sprite animates. Untick to stop.")

    def ss_frame_tick(self):
        r = self.cur(); key = self.ss_key(r)
        if not key: return
        trig = self.ss_info(key)["cfg"].get("frameSounds") or []
        if not trig: return
        P = self.views["repl"]["flat"]
        if not P.frames: return
        i = int((time.perf_counter() - P.t0) / P.ft) % len(P.frames)
        if i == getattr(self, "_ss_last_frame", None): return
        self._ss_last_frame = i
        for t in trig:
            if isinstance(t, dict) and t.get("frame") == i and t.get("soundKey"):
                snd = self.ss_sound(t["soundKey"])
                if snd: play_wav(snd)

    def ss_add_wavs(self, wavs, key=None):
        if not wavs: return
        key = key or self.ss_key(self.cur())
        if not key: return self.say("Pick a record first.")
        dest = self.ss_write_dir()
        if dest is None: return messagebox.showinfo("Sprite sound", "Set the StreamingAssets folder (or the Weeberfall folder) under Folders… first.")
        info = self.ss_info(key); names = []
        if len(wavs) == 1 and not info["base"] and not messagebox.askyesno(
                "Sprite sound", f"Add {wavs[0].name} as\n\nYes = {key}.wav (the sprite's sound)\nNo = {key}-{wavs[0].stem}.wav (a random variant / musician track)"):
            names = [f"{key}-{wavs[0].stem}.wav"]
        elif len(wavs) == 1 and not info["base"]:
            names = [f"{key}.wav"]
        else:
            names = [f"{key}-{w.stem}.wav" for w in wavs]
        dest.mkdir(parents=True, exist_ok=True)
        for w, n in zip(wavs, names):
            t = dest / n
            if t.exists(): D.trash(t)
            shutil.copyfile(w, t)
        self._ss_cache = None; self._iss_cache = {}; self.show_msgs()
        self.say(f"Added {', '.join(names)} to {dest}.")
        if getattr(self, "_ss_dlg", None) and self._ss_dlg.winfo_exists(): self._ss_dlg_fill()

    def ss_dialog(self):
        r = self.cur(); key = self.ss_key(r)
        if not key: return self.say("Pick a record first.")
        if getattr(self, "_ss_dlg", None) and self._ss_dlg.winfo_exists(): self._ss_dlg.destroy()
        d = tk.Toplevel(self.cv, bg=PANEL, padx=10, pady=8); d.title(f"Sprite sound {key}"); d.transient(self.cv.winfo_toplevel())
        self._ss_dlg = d; self._ss_dlg_key = key
        self._ss_head = tk.Label(d, bg=PANEL, fg=FG, justify="left", anchor="w", wraplength=520); self._ss_head.pack(fill="x")
        fl = tk.Frame(d, bg=PANEL); fl.pack(fill="x", pady=4)
        self._ss_lb = tk.Listbox(fl, height=5, width=40, bg=BG, fg=FG, selectbackground=ACCENT, highlightthickness=0, exportselection=False)
        self._ss_lb.pack(side="left", fill="x", expand=True)
        bb = tk.Frame(fl, bg=PANEL); bb.pack(side="left", padx=(6, 0))
        btn(bb, "Add WAV…", lambda: self.ss_add_wavs([Path(p) for p in filedialog.askopenfilenames(
            title="WAV for this sprite", filetypes=[("WAV", "*.wav")])] or [], key) if True else None).pack(fill="x")
        btn(bb, "Play", self._ss_play_sel).pack(fill="x", pady=2)
        btn(bb, "Stop", lambda: play_wav(None)).pack(fill="x")
        self._ss_lb.bind("<Double-Button-1>", lambda e: self._ss_play_sel())
        form = tk.Frame(d, bg=PANEL); form.pack(fill="x", pady=(6, 0))
        self._ss_v = dict(loop=tk.BooleanVar(), isMusician=tk.BooleanVar(), randomize=tk.BooleanVar(), volume=tk.StringVar(),
                          minDistance=tk.StringVar(), maxDistance=tk.StringVar(), rolloff=tk.StringVar())
        tips = dict(loop="Keep playing (a playlist of variants when random/musician is on). Off = triggers / one-shot only.",
                    isMusician="Musicians share one song: every musician with this key plays the same {key}-<song>.wav, in sync.",
                    randomize="Pick a random {key}-*.wav each time.", volume="0..1", minDistance="Full volume inside this distance (world units).",
                    maxDistance="Silent beyond this distance.", rolloff="logarithmic (natural) or linear (even fade).")
        row = 0
        for k in ("loop", "isMusician", "randomize"):
            c = OCheck(form, {"loop": "Loop", "isMusician": "Musician (synced song)", "randomize": "Random variant"}[k], self._ss_v[k])
            c.grid(row=0, column=row, sticky="w", padx=(0, 10)); Tip(c, lambda e, t=tips[k]: t); row += 1
        for i_, (k, lab) in enumerate((("volume", "Volume"), ("minDistance", "Min distance"), ("maxDistance", "Max distance"))):
            olab(form, lab).grid(row=1 + i_, column=0, sticky="w")
            en = tk.Entry(form, textvariable=self._ss_v[k], bg=BG, fg=FG, insertbackground=FG, width=8); en.grid(row=1 + i_, column=1, sticky="w", pady=1)
            Tip(en, lambda e, t=tips[k]: t)
        olab(form, "Rolloff").grid(row=4, column=0, sticky="w")
        cb = ttk.Combobox(form, textvariable=self._ss_v["rolloff"], values=["logarithmic", "linear"], state="readonly", width=12, style="Stone.TCombobox")
        cb.grid(row=4, column=1, sticky="w", pady=1)
        tl = olab(d, "Frame triggers: one per line, frame soundKey"); tl.pack(anchor="w", pady=(6, 0))
        Tip(tl, lambda e: "e.g. 2 BroomSweep plays BroomSweep.wav (or a random BroomSweep-*.wav) when the sprite shows frame 2. Frames count from 0.")
        self._ss_trig = tk.Text(d, height=5, bg=BG, fg=FG, insertbackground=FG, width=40); self._ss_trig.pack(fill="x")
        b2 = tk.Frame(d, bg=PANEL); b2.pack(fill="x", pady=(6, 0))
        btn(b2, "Save config", self._ss_save, accent=True).pack(side="right")
        btn(b2, "Close", d.destroy).pack(side="right", padx=4)
        self._ss_dlg_fill()

    def _ss_dlg_fill(self):
        key = self._ss_dlg_key; i = self.ss_info(key); c = i["cfg"]
        dirs = self.ss_dirs()
        self._ss_head.config(text=f"Key: {key}   (texture name of the replacement; the mod plays {key}.wav, picks {key}-*.wav for random/musician)\n"
                             f"Folder: {dirs[0] if dirs else (self.ss_write_dir() or 'set StreamingAssets under Folders…')}"
                             + (f"\nConfig error: {i['err']}" if i["err"] else ""))
        self._ss_lb.delete(0, "end"); self._ss_paths = []
        for q in ([i["base"]] if i["base"] else []) + i["variants"]:
            self._ss_lb.insert("end", q.name); self._ss_paths.append(q)
        if not self._ss_paths: self._ss_lb.insert("end", "(no WAV yet: Add WAV… or drop one on the replacement sprite)")
        for k in ("loop", "isMusician", "randomize"): self._ss_v[k].set(bool(c.get(k)))
        for k in ("volume", "minDistance", "maxDistance"): self._ss_v[k].set(f"{c.get(k)}")
        self._ss_v["rolloff"].set(str(c.get("rolloff") or "logarithmic"))
        self._ss_trig.delete("1.0", "end")
        self._ss_trig.insert("1.0", "\n".join(f"{t.get('frame')} {t.get('soundKey')}" for t in (c.get("frameSounds") or []) if isinstance(t, dict)))

    def _ss_play_sel(self):
        s = self._ss_lb.curselection()
        if s and s[0] < len(self._ss_paths): play_wav(self._ss_paths[s[0]])

    def _ss_save(self):
        key = self._ss_dlg_key; i = self.ss_info(key)
        cfg = dict(i["cfg"]) if not i["err"] else dict(self.SS_DEFAULT)
        try:
            for k in ("volume", "minDistance", "maxDistance"): cfg[k] = float(self._ss_v[k].get())
        except ValueError:
            return messagebox.showerror("Sprite sound", "Volume and distances must be numbers.")
        for k in ("loop", "isMusician", "randomize"): cfg[k] = bool(self._ss_v[k].get())
        cfg["rolloff"] = self._ss_v["rolloff"].get() or "logarithmic"
        trig = []
        for n, line in enumerate(self._ss_trig.get("1.0", "end").splitlines(), 1):
            if not line.strip(): continue
            parts = line.split(None, 1)
            if len(parts) != 2 or not parts[0].lstrip("-").isdigit():
                return messagebox.showerror("Sprite sound", f"Trigger line {n} should be: frame soundKey")
            trig.append(dict(frame=int(parts[0]), soundKey=parts[1].strip().removesuffix(".wav")))
        cfg["frameSounds"] = trig
        dest = (i["cfg_path"].parent if i["cfg_path"] else self.ss_write_dir())
        if dest is None: return messagebox.showinfo("Sprite sound", "Set the StreamingAssets folder under Folders… first.")
        dest.mkdir(parents=True, exist_ok=True); p = i["cfg_path"] or dest / f"{key}.json"
        p.write_text(json.dumps(cfg, indent=4), encoding="utf-8")
        self._ss_cache = None; self._iss_cache = {}; self.show_msgs(); self._ss_dlg_fill()
        self.say(f"Saved {p}.")

    # ---------- copy Width/Height to the other records with the same replacement PNG for the same vanilla NPC
    SIZE_KEYS = ("Width", "Height", "UseExactDimensions")

    def twins(self, r):
        key = tuple(r.get(k) for k in ("TextureArchive", "TextureRecord", "ReplaceTextureArchive", "ReplaceTextureRecord"))
        if None in key: return []
        return [(fi, i) for fi, f in enumerate(self.files) if getattr(f, "source", None) in (None, "Patch")
                for i, x in enumerate(f.records)
                if x is not r and tuple(x.get(k) for k in ("TextureArchive", "TextureRecord", "ReplaceTextureArchive", "ReplaceTextureRecord")) == key]

    def copy_sources(self):
        """[(source record, its twins)] for the selection: one source per original NPC + replacement PNG group
        (the shown record wins inside its group, else the first selected), so selected twins never overwrite each other."""
        if self.fi is None: return []
        recs = self.files[self.fi].records; sel = [i for i in self.selected_records() if 0 <= i < len(recs)]
        cur = self.cur(); groups = {}
        for i in sel:
            r = recs[i]
            key = tuple(r.get(k) for k in ("TextureArchive", "TextureRecord", "ReplaceTextureArchive", "ReplaceTextureRecord"))
            if None in key: continue
            if key not in groups or r is cur: groups[key] = r
        return [(r, self.twins(r)) for r in groups.values()]

    def twins_tip(self):
        srcs = [(r, tw) for r, tw in self.copy_sources() if tw]
        nsel = len(self.selected_records())
        if not srcs:
            return ("Copy Width / Height / Exact dimensions to every other record with the same original NPC and the same replacement PNG. "
                    + ("None for the selected records." if nsel > 1 else "None for this record."))
        if nsel > 1:
            n = sum(len(tw) for _, tw in srcs)
            return (f"{nsel} records selected: each copies its own Width / Height / Exact dimensions to its own duplicates "
                    f"(same original NPC + same replacement PNG). {len(srcs)} have duplicates, {n} record(s) would be set. "
                    "Records with a different replacement sprite are never touched.")
        r, tw = srcs[0]
        diff = sum(1 for fi, i in tw if any(self.files[fi].records[i].get(k) != r.get(k) for k in self.SIZE_KEYS))
        names = sorted({f"{self.files[fi].name} #{i + 1}" for fi, i in tw})
        return (f"Copy Width / Height / Exact dimensions to the {len(tw)} other record(s) with the same original NPC and replacement PNG"
                f" ({diff} differ now): " + ", ".join(names[:8]) + (" ..." if len(names) > 8 else "")
                + ". Shift/Ctrl-click several records to copy each one's size to its own duplicates.")

    def sprite_twins(self, r):
        """Every other record (your files) that shows the same replacement PNG, whatever NPC it replaces."""
        ra, rr = r.get("ReplaceTextureArchive"), r.get("ReplaceTextureRecord")
        if not isinstance(ra, int) or not isinstance(rr, int) or ra <= 0: return []
        return [(fi, i) for fi, f in enumerate(self.files) if getattr(f, "source", None) in (None, "Patch")
                for i, x in enumerate(f.records)
                if x is not r and (x.get("ReplaceTextureArchive"), x.get("ReplaceTextureRecord")) == (ra, rr)]

    def xml_scale_of(self, x):
        """The XML scale the game multiplies this record's Width/Height by: the replacement's XML, else (when the
        replacement has none) the replaced original NPC's."""
        def xml(a_, r_):
            if not isinstance(a_, int) or not isinstance(r_, int): return None
            xp = self.xml_index.get(f"{a_}_{r_}-0", ".xml") or self.xml_index.get(f"{a_:03d}_{r_}-0", ".xml")
            return D.read_xml_scale(xp) if xp else None
        ra, rr, ta, tr = (x.get(k) for k in ("ReplaceTextureArchive", "ReplaceTextureRecord", "TextureArchive", "TextureRecord"))
        sc = xml(ra, rr)
        if not sc and (ta, tr) != (ra, rr): sc = xml(ta, tr)
        return sc or (1.0, 1.0)

    def copy_size_menu(self, w):
        r = self.cur()
        if r is None: return
        m = tk.Menu(self.cv, tearoff=0, bg=BG, fg=FG, activebackground=ACCENT, activeforeground="#ffffff")
        same = [(r, tw) for r, tw in self.copy_sources() if tw]
        m.add_command(label=f"Same original NPC + same sprite ({sum(len(t) for _, t in same)})", command=self.copy_size_to_twins,
                      state="normal" if same else "disabled")
        sp = self.sprite_twins(r)
        m.add_command(label=f"Every record with this sprite, same size in game ({len(sp)})",
                      command=lambda: self.copy_size_visual(sp), state="normal" if sp else "disabled")
        groups = {}
        for fi, i in sp:
            x = self.files[fi].records[i]; groups.setdefault((x.get("TextureArchive"), x.get("TextureRecord")), []).append((fi, i))
        if len(groups) > 1:
            m.add_separator()
            for (ta, tr), tw in sorted(groups.items(), key=lambda kv: str(kv[0])):
                m.add_command(label=f"Only where it replaces {ta}_{tr} ({len(tw)})", command=lambda tw=tw: self.copy_size_visual(tw))
        try: m.tk_popup(w.winfo_rootx(), w.winfo_rooty() + w.winfo_height())
        finally: m.grab_release()

    def copy_size_visual(self, targets):
        """Give the target records the same in-game size as the shown record: Width/Height are world units in game,
        divided by each target's own XML scale (that can come from the NPC it replaces), so they look the same."""
        r = self.cur()
        if r is None or not targets: return
        world = getattr(self.views["repl"]["flat"], "world", None)
        if not world: return self.say("This record's in-game size is unknown (no replacement PNG found).")
        w, h = world
        fis = sorted({self.fi} | {fi for fi, _ in targets}); self.snap(fi=fis)
        changed = 0
        for fi, i in targets:
            x = self.files[fi].records[i]; sx, sy = self.xml_scale_of(x)
            nw, nh = round(w / sx, 3), round(h / sy, 3)
            if (x.get("Width"), x.get("Height")) != (nw, nh):
                N.set_field(x, "Width", nw); N.set_field(x, "Height", nh); self.files[fi].dirty = True; changed += 1
        rows = self.rlb.curselection(); ytop = self.rlb.yview()[0]
        self._iss_cache = {}; self.fill_files(); self.fill_records()
        for row in rows: self.rlb.selection_set(row)
        self.rlb.yview_moveto(ytop)
        self.say(f"In-game size {w:.2f}x{h:.2f} copied to {changed} of {len(targets)} record(s) in {len(fis)} file(s) "
                 "(Width/Height adjusted for each one's XML scale; not saved yet, Ctrl+Z undoes).")

    @staticmethod
    def khajiit_form(r):
        return group_tag(r, "Khajiit form")

    def group_on_selection(self, group):
        """Give every selected record (Shift/Ctrl-click in Records) the shown record's tag of this group; other tags are kept."""
        r = self.cur()
        if r is None or self.fi is None: return
        rows = self.selected_records()
        if len(rows) < 2: return self.say("Select several records first (Shift/Ctrl-click in Records), then click Selected.")
        form = group_tag(r, group); key = "NpcTags"
        recs = self.files[self.fi].records; self.snap(fi=[self.fi]); n = skipped = 0
        for i in rows:
            x = recs[i]
            if x is r: continue
            test = TAG_GROUP_SHOW.get(group)
            if form and test and not test(x): skipped += 1; continue
            before = json.dumps(x.get(key))
            set_group_tag(x, group, form)
            if json.dumps(x.get(key)) != before: n += 1
        if n: self.files[self.fi].dirty = True
        sel = self.rlb.curselection(); ytop = self.rlb.yview()[0]
        self.fill_files(); self.fill_records()
        for row in sel: self.rlb.selection_set(row)
        self.rlb.yview_moveto(ytop)
        self.say(f"{group}: {form or 'none'} set on {n} of {len(rows) - 1} other selected record(s)"
                 + (f", {skipped} skipped (not this name bank)" if skipped else "") + " (not saved yet; Ctrl+Z undoes).")

    def npc_twins(self, r):
        """(file index, record) of every other editable record of the same replacement NPC: same replacement sprite
        (ReplaceTextureArchive/Record) and, when set, same FlatPortrait."""
        ra, rr, fp = r.get("ReplaceTextureArchive"), r.get("ReplaceTextureRecord"), r.get("FlatPortrait")
        if not isinstance(ra, int) or not isinstance(rr, int) or ra <= 0: return []
        hasfp = isinstance(fp, int) and fp >= 0
        return [(i, x) for i, f in enumerate(self.files) if getattr(f, "source", None) in (None, "Patch") for x in f.records
                if x is not r and x.get("ReplaceTextureArchive") == ra and x.get("ReplaceTextureRecord") == rr
                and (not hasfp or x.get("FlatPortrait") == fp)]

    def tag_to_twins(self, r, group, value):
        """The NPC's tag of this group follows it into every file where the same replacement NPC appears."""
        tw = [(i, x) for i, x in self.npc_twins(r) if group_tag(x, group) != value]
        if not tw: return
        others = sorted({i for i, _ in tw} - {self.fi})
        if others: self.snap(fi=others)
        for i, x in tw:
            set_group_tag(x, group, value); self.files[i].dirty = True
        self.fill_files()
        nf = len({i for i, _ in tw})
        self.say(f"{group}: {value or 'none'} also set on {len(tw)} other record(s) of this NPC in {nf} file(s) (not saved yet).")

    def flag_to_twins(self, r, key, on):
        """A censor flag (Hide when censored) follows the NPC into every record of the same replacement NPC."""
        tw = [(i, x) for i, x in self.npc_twins(r) if bool(x.get(key)) != on]
        if not tw: return
        others = sorted({i for i, _ in tw} - {self.fi})
        if others: self.snap(fi=others)
        for i, x in tw:
            if on: N.set_field(x, key, True)
            else: x.pop(key, None)
            self.files[i].dirty = True
        self.fill_files()
        self.say(f"Hide when censored: {'on' if on else 'off'} also on {len(tw)} other record(s) of this NPC in "
                 f"{len({i for i, _ in tw})} file(s) (not saved yet).")

    # ---------- Live sync: edits follow the replacement NPC into its other records
    LIVE_SKIP = {"TextureArchive", "TextureRecord", "ReplaceTextureArchive", "ReplaceTextureRecord", "FlatPortrait", "Regions",
                 "FactionId", "BuildingType", "QualityMin", "QualityMax", "LocationTypes", "SocialGroup", "Priority", "Look", "CenLowerFrom"}

    def live_files(self, r):
        """File indexes one edit of r touches: its own file, plus with Live sync the files of its twins."""
        if self.fi is None: return None
        if not (getattr(self, "live_on", None) and self.live_on.get()) or r is None: return self.fi
        return sorted({self.fi} | {i for i, _ in self.npc_twins(r)})

    def vanilla_h(self, x):
        ta, tr = x.get("TextureArchive"), x.get("TextureRecord")
        try: b = self.a2.flat_size(ta, tr) if isinstance(ta, int) and isinstance(tr, int) else None
        except Exception: b = None
        return b[1] if b and b[1] else None

    def live_push(self, r, key):
        if not (getattr(self, "live_on", None) and self.live_on.get()) or key in self.LIVE_SKIP: return
        tw = self.npc_twins(r)
        if not tw: return
        if key == "__extra__":
            keys = [k for k in set(r) | {k for _, x in tw for k in x} if k not in SPEC_KEYS and k not in self.LIVE_SKIP]
        elif key.startswith("NpcTag:"):
            keys = ["NpcTags"]
        else:
            keys = [key]
        h0 = self.vanilla_h(r) if any(k in ("Width", "Height") for k in keys) else None
        n = 0; unscaled = 0
        for i, x in tw:
            before = json.dumps(x, sort_keys=True)
            for k in keys:
                if k == "NpcTags":
                    for g, _, _ in TAG_GROUPS: set_group_tag(x, g, group_tag(r, g))
                    continue
                if k not in r: x.pop(k, None); continue
                v = json.loads(json.dumps(r[k]))
                if k in ("Width", "Height") and isinstance(v, (int, float)) and not isinstance(v, bool) and v:
                    h1 = self.vanilla_h(x)
                    if h0 and h1: v = round(v * h1 / h0, 3)
                    elif h0 != h1: unscaled += 1
                N.set_field(x, k, v)
            if json.dumps(x, sort_keys=True) != before: self.files[i].dirty = True; n += 1
        if n:
            self.fill_files()
            nf = len({i for i, x in tw})
            self.say(f"Live sync: {key.replace('__extra__', 'extra JSON').replace('NpcTag:', '')} also changed on {n} other record(s) in "
                     f"{nf} file(s)" + (f" ({unscaled} not scaled: vanilla size unknown, set arena2)" if unscaled else "") + ".")

    # ---------- Sync across replacements (in-window panel)
    SYNC_FIRST = ["NpcTag:Age", "NpcTag:Creature race", "NpcTag:Khajiit form", "MouthOverlay", "PortraitFocus", "PortraitTags",
                  "MouthOverlayCen", "PortraitFocusCen", "PortraitTagsCen", "CensoredHide", "BodyMask", "BodyMaskCen", "Outfit", "OutfitCen", "Activity", "ActivityCen", "SecondPerson", "SecondPersonCen"]
    SYNC_NEVER = {"TextureArchive", "TextureRecord", "ReplaceTextureArchive", "ReplaceTextureRecord", "FlatPortrait", "NpcTags"}

    def sync_fields(self):
        keys = set()
        for f in self.files:
            if getattr(f, "source", None) not in (None, "Patch"): continue
            for x in f.records: keys |= set(x)
        rest = sorted(k for k in keys - self.SYNC_NEVER if k not in self.SYNC_FIRST)
        return self.SYNC_FIRST + [g for g in ("NpcTag:" + g for g, _, _ in TAG_GROUPS) if g not in self.SYNC_FIRST] + rest

    @staticmethod
    def sync_get(x, field):
        if field.startswith("NpcTag:"): return group_tag(x, field.split(":", 1)[1])
        v = x.get(field)
        return None if v is None else json.dumps(v, sort_keys=True)

    @staticmethod
    def sync_put(x, field, v):
        if field.startswith("NpcTag:"): set_group_tag(x, field.split(":", 1)[1], v)
        else: N.set_field(x, field, json.loads(v))

    def sync_groups(self, only=None):
        """[(source record or None, [(file index, record), ...])]: one group per replacement NPC with records in 2+ places."""
        if only is not None:
            tw = self.npc_twins(only)
            return [(only, [(self.fi, only)] + tw)] if tw else []
        groups = {}
        for i, f in enumerate(self.files):
            if getattr(f, "source", None) not in (None, "Patch"): continue
            for x in f.records:
                ra, rr = x.get("ReplaceTextureArchive"), x.get("ReplaceTextureRecord")
                if not isinstance(ra, int) or not isinstance(rr, int) or ra <= 0: continue
                groups.setdefault((ra, rr, x.get("FlatPortrait")), []).append((i, x))
        return [(None, g) for g in groups.values() if len(g) > 1]

    def sync_plan(self, fields, only=None):
        """-> (changes [(file index, record, field, new value)], conflicts [text], groups looked at)."""
        changes, conflicts = [], []
        groups = self.sync_groups(only)
        for src, recs in groups:
            for field in fields:
                if src is not None:
                    val = self.sync_get(src, field)
                    if val is None: continue          # the shown record has none: nothing is erased elsewhere
                else:
                    vals = {self.sync_get(x, field) for _, x in recs} - {None}
                    if len(vals) != 1:
                        if len(vals) > 1:
                            x0 = recs[0][1]
                            conflicts.append(f"{x0.get('Replacement') or str(x0.get('ReplaceTextureArchive')) + '_' + str(x0.get('ReplaceTextureRecord'))}: "
                                             f"{field.replace('NpcTag:', '')} differs between its records")
                        continue
                    val = vals.pop()
                for i, x in recs:
                    if x is not src and self.sync_get(x, field) != val: changes.append((i, x, field, val))
        return changes, conflicts, len(groups)

    def sync_panel(self):
        top = self.cv.winfo_toplevel()
        if getattr(self, "_syncbox", None) is not None: return self._syncbox.lift()
        dark = "#1a1612"
        box = tk.Frame(top, bg=dark, highlightthickness=2, highlightbackground=TEXT, padx=14, pady=10); self._syncbox = box
        ck = dict(CHK); ck.update(bg=dark, activebackground=dark)
        lab(box, "Sync across replacements", bg=dark, font=("Georgia", 12, "bold")).pack(anchor="w")
        lab(box, "Copies the ticked JSON entries to every other record of the same replacement NPC (same replacement "
                 "sprite and portrait) in your other files. Nothing is saved until you save; Ctrl+Z undoes it.",
            bg=dark, fg=FG, wraplength=620, justify="left").pack(anchor="w", pady=(2, 6))
        r = self.cur()
        scope = tk.StringVar(value="one" if r is not None else "all")
        sr = tk.Frame(box, bg=dark); sr.pack(anchor="w")
        tk.Radiobutton(sr, text="This NPC: the shown record wins", variable=scope, value="one", state="normal" if r is not None else "disabled",
                       **ck).pack(side="left")
        tk.Radiobutton(sr, text="All NPCs: copy a value where only one is set", variable=scope, value="all", **ck).pack(side="left", padx=(10, 0))
        lab(box, "Entries", bg=dark).pack(anchor="w", pady=(8, 0))
        fr = tk.Frame(box, bg=dark); fr.pack(anchor="w", fill="x")
        saved = set(self.app.cfg.get("sync_fields", ["NpcTag:Age"]))
        if "NpcTag:Vampire" in saved: saved.add("NpcTag:Creature race")      # Vampire moved into the creature list (0.7.8)
        vars_ = {}
        for n, field in enumerate(self.sync_fields()):
            v = tk.BooleanVar(value=field in saved); vars_[field] = v
            tk.Checkbutton(fr, text=field.replace("NpcTag:", ""), variable=v, **ck).grid(row=n // 4, column=n % 4, sticky="w", padx=(0, 10))
        out = tk.Text(box, height=9, width=80, bg=BG, fg=FG, relief="sunken", bd=2, wrap="word", font=("Consolas", 9), highlightthickness=0)
        out.pack(fill="x", pady=(8, 0))
        plan = {"changes": []}

        def chosen():
            fs = [f for f, v in vars_.items() if v.get()]
            self.app.cfg["sync_fields"] = fs; self.save_cfg_soon()
            return fs

        def preview(*a):
            fs = chosen()
            only = self.cur() if scope.get() == "one" else None
            if scope.get() == "one" and only is None: scope.set("all"); return
            ch, conf, ng = self.sync_plan(fs, only)
            plan["changes"] = ch
            out.config(state="normal"); out.delete("1.0", "end")
            if not fs: out.insert("end", "Tick at least one entry.")
            else:
                nrec = len({id(x) for _, x, _, _ in ch}); nfile = len({i for i, _, _, _ in ch})
                out.insert("end", f"{ng} replacement NPC(s) with records in 2+ places looked at. Would change {len(ch)} entr(ies) on "
                                  f"{nrec} record(s) in {nfile} file(s).\n")
                per = {}
                for _, _, fld, _ in ch: per[fld] = per.get(fld, 0) + 1
                for fld, c in per.items(): out.insert("end", f"  {fld.replace('NpcTag:', '')}: {c}\n")
                for i, x, fld, val in ch[:40]:
                    shown = val if fld.startswith("NpcTag:") else (val if len(val) < 60 else val[:57] + "...")
                    out.insert("end", f"  {self.files[i].name}: {x.get('Replacement') or x.get('ReplaceTextureRecord')} "
                                      f"{fld.replace('NpcTag:', '')} -> {shown}\n")
                if len(ch) > 40: out.insert("end", f"  ... and {len(ch) - 40} more\n")
                if conf:
                    out.insert("end", f"Skipped, the records disagree ({len(conf)}): open one and use This NPC\n")
                    for c in conf[:20]: out.insert("end", "  " + c + "\n")
            out.config(state="disabled")

        def apply():
            preview(); ch = plan["changes"]
            if not ch: return self.say("Sync: nothing to change.")
            fis = sorted({i for i, _, _, _ in ch}); self.snap(fi=fis)
            for i, x, fld, val in ch:
                self.sync_put(x, fld, val); self.files[i].dirty = True
            self.fill_files()
            if self.cur() is not None: self.load_fields(self.cur())
            self.say(f"Synced {len(ch)} entr(ies) on {len({id(x) for _, x, _, _ in ch})} record(s) in {len(fis)} file(s) (not saved yet; Ctrl+Z undoes).")
            close()

        def close():
            self._syncbox = None; box.destroy()

        scope.trace_add("write", preview)
        for v in vars_.values(): v.trace_add("write", preview)
        row = tk.Frame(box, bg=dark); row.pack(anchor="e", pady=(8, 0))
        btn(row, "Apply", apply, accent=True).pack(side="left", padx=(6, 0))
        btn(row, "Close", close).pack(side="left", padx=(6, 0))
        box.place(relx=0.5, rely=0.45, anchor="center"); box.lift()
        top.bind("<Escape>", lambda e: close() if getattr(self, "_syncbox", None) is not None else None, add="+")
        preview()

    def copy_size_to_twins(self):
        srcs = [(r, tw) for r, tw in self.copy_sources() if tw]
        if not srcs: return self.say("No other record uses the same replacement PNG for the same original NPC.")
        fis = sorted({self.fi} | {fi for _, tw in srcs for fi, _ in tw})
        self.snap(fi=fis)
        changed = total = 0
        for r, tw in srcs:
            for fi, i in tw:
                x = self.files[fi].records[i]; total += 1; before = {k: x.get(k) for k in self.SIZE_KEYS}
                for k in self.SIZE_KEYS:
                    if k in r: N.set_field(x, k, r[k])
                    else: x.pop(k, None)
                if before != {k: x.get(k) for k in self.SIZE_KEYS}: changed += 1; self.files[fi].dirty = True
        rows = self.rlb.curselection(); ytop = self.rlb.yview()[0]
        self._iss_cache = {}; self.fill_files(); self.fill_records()
        for row in rows: self.rlb.selection_set(row)
        self.rlb.yview_moveto(ytop)
        self.say(f"Width/Height copied from {len(srcs)} record(s) to {changed} of {total} matching record(s) in "
                 f"{len(fis)} file(s) (not saved yet; Ctrl+Z undoes).")

    def fit_dimensions(self):
        """Width/Height so the sprite keeps its PNG aspect ratio and 320 px = the replaced vanilla NPC's in-game height."""
        r = self.cur()
        if r is None: return
        ra, rr, ta, tr = (r.get(k) for k in ("ReplaceTextureArchive", "ReplaceTextureRecord", "TextureArchive", "TextureRecord"))
        paths = self.index.flat_frames(ra, rr) if isinstance(ra, int) and isinstance(rr, int) else []
        if not paths: return messagebox.showinfo("Fit", "No replacement PNG found for this record.")
        with Image.open(paths[0]) as im: pw, ph = im.size
        base = self.a2.flat_size(ta, tr) if isinstance(ta, int) and isinstance(tr, int) else None
        base_h = base[1] * 0.025 if base else 1.9
        # same XML scale the preview and the game use: the replacement's XML, else the replaced original's (DFU keeps
        # the old transform scale when the replacement has no XML)
        def xml(a_, r_):
            if not (isinstance(a_, int) and isinstance(r_, int)): return None
            p_ = self.xml_index.get(f"{a_}_{r_}-0", ".xml") or self.xml_index.get(f"{a_:03d}_{r_}-0", ".xml")
            return (D.read_xml_scale(p_), p_) if p_ else None
        got = xml(ra, rr) or ((ta, tr) != (ra, rr) and xml(ta, tr)) or None
        xp = got[1] if got and got[0] else None
        sx, sy = (got[0] if got and got[0] else None) or (1.0, 1.0)
        h = base_h * ph / 320; w = h * pw / ph
        H, W = round(h / (sy or 1), 3), round(w / (sx or 1), 3)
        self.snap(); self._hold_snap = True
        try:
            for key, val in (("Width", W), ("Height", H)):
                wd = self.w[key]; wd["use"].set(True); wd["var"].set(f"{val:g}"); self.on_change(key)
        finally: self._hold_snap = False
        self.say(f"Width/Height set to {W:g} x {H:g} ({pw}x{ph}px, 320 px = {base_h:.2f} units"
                 + ("" if base else ", guessed: set arena2 for the vanilla height") + (f", XML {sx:g}/{sy:g}" if xp else "") + ").")

    # ---------- export: one zip laid out like DFU's StreamingAssets (FlatReplacements + Mods/*.dfmod + PortraitSounds)
    def export_zip(self):
        import zipfile
        if not self.files: return messagebox.showinfo("Export zip", "Load the NPCFR folder first (Folders…).")
        own = [f for f in self.files if getattr(f, "source", None) is None]
        patch = [f for f in self.files if getattr(f, "source", None) == "Patch"]
        files = own + patch
        if patch and messagebox.askyesno("Export zip", f"Export only your patch ({len(patch)} file(s))?\n\nNo = Weeberfall's files and the patch."):
            files = patch
        dirty = [f.name for f in files if f.dirty]
        if dirty and not messagebox.askyesno("Export zip", f"{len(dirty)} file(s) have unsaved edits ({', '.join(dirty[:4])}...).\n\n"
                                             "Export them as they are in the editor (strict JSON)? Your files on disk are not changed."):
            return
        bad = []
        for f in files:
            try: json.loads(f.to_text())
            except Exception as ex: bad.append(f"{f.name}: {ex}")
        if bad: return messagebox.showerror("Export zip", "These files would not be valid JSON:\n\n" + "\n".join(bad[:10]))
        dfmod = filedialog.askopenfilename(title="Add which .dfmod? (Cancel = no .dfmod)", filetypes=[("DFU mod", "*.dfmod")],
                                           initialdir=self.app.mods.get() or self.weeb_dir.get() or None)
        sounds = []
        for root in [Path(self.weeb_dir.get()) / "Sound" if self.weeb_dir.get() else None,
                     Path(self.streaming_dir.get()) / "Sound" if self.streaming_dir.get() else None]:
            if root and root.is_dir():
                ps = next((q for q in root.iterdir() if q.is_dir() and q.name.lower() == "portraitsounds"), None)
                if ps: sounds = sorted(q for q in ps.iterdir() if q.suffix.lower() == ".wav"); src = ps; break
        if sounds and not messagebox.askyesno("Export zip", f"Add {len(sounds)} portrait sound(s) from\n{src}?"): sounds = []
        ssf = sorted({q for q in self.ss_files().values()}, key=lambda q: q.name.lower())
        if ssf and not messagebox.askyesno("Export zip", f"Add {len(ssf)} sprite sound file(s) (WAV + config) from SpriteSounds?"): ssf = []
        out = filedialog.asksaveasfilename(title="Save zip as", defaultextension=".zip", filetypes=[("Zip", "*.zip")],
                                           initialfile=f"Weeberfall-{time.strftime('%Y%m%d')}.zip")
        if not out: return
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for f in files: z.writestr(f"StreamingAssets/FlatReplacements/{f.name}", f.live_text().encode("utf-8"))
            if dfmod: z.write(dfmod, f"StreamingAssets/Mods/{Path(dfmod).name}")
            for q in sounds: z.write(q, f"StreamingAssets/Sound/PortraitSounds/{q.name}")
            for q in ssf: z.write(q, f"StreamingAssets/Sound/SpriteSounds/{q.name}")
        self.say(f"Exported {len(files)} NPCFR file(s)" + (f", {Path(dfmod).name}" if dfmod else "") +
                 (f", {len(sounds)} sound(s)" if sounds else "") + f" to {out}")

    # ---------- drag & drop PNGs from Explorer onto the replacement's portrait / variant boxes / sprite
    def setup_dnd(self):
        self.dnd_ok = False
        try:
            import tkinterdnd2
            from tkinterdnd2 import TkinterDnD
            TkinterDnD._require(self.app)
            self.cv.drop_target_register(tkinterdnd2.DND_FILES)
            self.cv.dnd_bind("<<Drop>>", self.on_drop)
            self.dnd_ok = True
        except Exception as e:
            self._dnd_err = str(e)

    def drop_target(self, x, y):
        """Canvas point -> ("variant", low, mood) | ("portrait",) | ("sprite",) | ("orig",) | None."""
        for v in self.variants["repl"]:
            x0, y0, x1, y1 = self.cv.coords(v["bg"])
            if x0 - 3 <= x <= x1 + 3 and y0 - 3 <= y <= y1 + 3: return ("variant", v["low"], v["mood"])
        fs = getattr(self, "_pf_size", 150) or 150
        for k in ("orig", "repl"):
            px, py, _, _ = self.views[k]["portrait"].box
            if abs(x - px) <= fs / 2 and abs(y - py) <= fs / 2: return ("portrait",) if k == "repl" else ("orig",)
            fx, foot, fw, fh = self.views[k]["flat"].box
            if abs(x - fx) <= fw / 2 and foot - fh <= y <= foot + 30: return ("sprite",) if k == "repl" else ("orig",)
        return None

    @staticmethod
    def _natural(p):
        return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", Path(p).name)]

    def on_drop(self, e):
        paths = []
        for p in self.app.tk.splitlist(e.data):
            p = Path(p)
            if p.is_dir(): paths += [q for q in p.iterdir() if q.suffix.lower() == ".png"]
            elif p.suffix.lower() in (".png", ".wav"): paths.append(p)
        paths.sort(key=self._natural)
        x, y = e.x_root - self.cv.winfo_rootx(), e.y_root - self.cv.winfo_rooty()
        t = self.drop_target(x, y)
        wavs = [p for p in paths if p.suffix.lower() == ".wav"]; paths = [p for p in paths if p.suffix.lower() == ".png"]
        try:
            if wavs:
                if t and t[0] == "sprite": self.ss_add_wavs(wavs)
                else: self.say("Drop WAVs on the replacement sprite to add them as its sprite sound.")
                if not paths: return getattr(e, "action", "copy")
            if not paths: self.say("Only PNG files (or a folder of PNGs) can be dropped here.")
            elif t is None: self.say("Drop PNGs on the replacement's portrait, one of the variant boxes, or its sprite.")
            elif t[0] == "orig": self.say("The original NPC is read-only here: drop on the Replacement side.")
            elif t[0] == "sprite": self.drop_sprite(paths)
            elif t[0] == "portrait": self.drop_portrait(paths, self.low.get(), self.mood.get())
            else: self.drop_portrait(paths, t[1], t[2])
        except Exception as ex:
            messagebox.showerror("Drop", f"Could not copy the files:\n{ex}")
        return getattr(e, "action", "copy")

    def say(self, text):
        self.status.config(text=text)

    def weeb_textures(self):
        w = self.weeb_dir.get()
        if not w or not Path(w).is_dir():
            messagebox.showinfo("Drop", "Set the Weeberfall mod folder under Folders… first; dropped files are copied into its Textures folder.")
            return None
        t = next((q for q in Path(w).iterdir() if q.is_dir() and q.name.lower() == "textures"), None) or Path(w) / "Textures"
        t.mkdir(parents=True, exist_ok=True); return t

    def write_frames(self, dest, base, pngs, what, confirm=True):
        """Copy pngs as base-0.png, base-1.png ... into dest. Existing frames of base go to the Recycle Bin."""
        for p in pngs: Image.open(p).verify()
        old = sorted((q for q in dest.iterdir() if q.is_file() and re.fullmatch(re.escape(base.lower()) + r"-\d+\.png", q.name.lower())),
                     key=self._natural)
        if old and confirm and not messagebox.askyesno("Replace frames", f"{what} already has {len(old)} frame(s) ({base}-0.png ...).\n\n"
                                           f"Replace them with the {len(pngs)} dropped PNG(s)? The old files go to the Recycle Bin."):
            return False
        with self.busy(f"Saving {len(pngs)} frame(s)…"):
            if old: D.trash_many(old)
            new = []
            for i, p in enumerate(pngs): shutil.copyfile(p, dest / f"{base}-{i}.png"); self.note_new_png(dest / f"{base}-{i}.png"); new.append(dest / f"{base}-{i}.png")
            # update the file index in place (a full rescan of every mod folder took seconds)
            if getattr(self, "unc_index", None) is not None:
                self.unc_index.removed([q for q in old if q not in new]); self.unc_index.added(new); self.rewrap_index()
            else: self.reload_index_only()
            self.refresh_preview(); self.show_msgs(); self.fill_files(); self.fill_records_keep()
        self.say(f"{what}: copied {len(pngs)} PNG(s) as {base}-0..{len(pngs) - 1}.png into {dest}" + " It is already on disk; to get it into the game click Build > Save & build (adds it to the .dfmod).")
        return True

    def fill_records_keep(self):
        ri = self.ri; self.fill_records()
        if ri in self.rmap: self.rlb.selection_set(self.rmap.index(ri))

    def var_click(self, low, mood):
        """Click a variant box: show it and select it for Ctrl+C / Ctrl+V."""
        self._var_sel = (low, mood); self._var_click = True; self.cv.focus_set()
        if not getattr(self, "_var_keys", False):
            self._var_keys = True
            for k in ("<Control-c>", "<Control-C>"): self.cv.bind(k, lambda e: self.var_copy() if self._var_sel else None, add="+")
            for k in ("<Control-v>", "<Control-V>"): self.cv.bind(k, lambda e: self.var_paste() if self._var_sel else None, add="+")
        self.pick_variant(low, mood)

    def var_copy(self, sel=None):
        low, mood = sel or self._var_sel; paths = self.ctx_paths_variant(low, mood)
        if not paths: return self.say("This portrait box has no PNG of its own to copy.")
        self.ctx_run("Copy image", lambda: self.copy_image(paths[0]))
        return "break"

    def var_paste(self, sel=None):
        """Paste the clipboard into this portrait box: an image (from any program) or copied PNG files from Explorer.
        Several files = all frames (in name order). One image onto an animated portrait replaces only frame 0.
        Replaced files go to the Recycle Bin."""
        low, mood = sel or self._var_sel
        try:
            from PIL import ImageGrab
            clip = ImageGrab.grabclipboard()
        except Exception as ex:
            return self.say(f"Could not read the clipboard: {ex}")
        tmp = None
        if isinstance(clip, list):
            pngs = sorted((Path(x) for x in clip if str(x).lower().endswith(".png") and Path(x).is_file()), key=self._natural)
            if not pngs: return self.say("The clipboard has files, but no PNGs.")
        elif isinstance(clip, Image.Image):
            tmp = Path(tempfile.gettempdir()) / "weeb_paste.png"; clip.convert("RGBA").save(tmp); pngs = [tmp]
        else:
            return self.say("The clipboard has no image or PNG files.")
        r = self.cur(); fp = r.get("FlatPortrait") if r else None
        if not isinstance(fp, int) or fp <= 502:
            return self.say("This record's Portrait ID is not a custom one (above 502). Set it (or click Auto) first.")
        old = self.ctx_paths_variant(low, mood)
        cen = D.CEN if self.cen_portrait.get() else ""     # Censored: only the _Cen set is ever replaced
        own = [p for p in old if re.search(r"_\d+" + ("_Low" if low else "") + re.escape(mood) + cen + r"-\d+$", Path(p).stem, re.I)]
        state = ("Down" if low else "Up") + " " + {"": "Neutral", "_Hap": "Happy", "_Ang": "Angry"}.get(mood, mood)
        try:
            if len(pngs) == 1 and len(own) > 1:
                Image.open(pngs[0]).verify(); dst = Path(own[0]); D.trash(dst); shutil.copyfile(pngs[0], dst); self.note_new_png(dst)
                self.reload_index_only(); self.refresh_preview(); self.pick_variant(low, mood)
                self.say(f"Portrait {fp} ({state}): pasted over frame 0 ({dst.name}); the old one is in the Recycle Bin. It is already on disk; to get it into the game click Build > Save & build (adds it to the .dfmod).")
            else:
                tex = self.weeb_textures()
                if not tex: return
                cr = Path(own[0]).parent if own else (next((q for q in tex.iterdir() if q.is_dir() and q.name.lower() == "cifrci"), None) or tex / "CifRci")
                cr.mkdir(parents=True, exist_ok=True)
                cif = self.res.determine_cif(fp) or "TFAC00I0.RCI"
                if self.write_frames(cr, f"{cif}_{fp}{'_Low' if low else ''}{mood}{cen}", pngs, f"Portrait {fp} ({state})", confirm=False):
                    self.pick_variant(low, mood)
                    if own: self.say(f"Portrait {fp} ({state}): pasted {len(pngs)} frame(s); the old {len(own)} are in the Recycle Bin. It is already on disk; to get it into the game click Build > Save & build (adds it to the .dfmod).")
        except Exception as ex:
            self.say(f"Paste failed: {ex}")
        finally:
            if tmp:
                try: tmp.unlink()
                except OSError: pass
        return "break"

    def drop_portrait(self, pngs, low, mood):
        r = self.cur()
        if r is None: return self.say("Pick a record first.")
        fp = r.get("FlatPortrait")
        if not isinstance(fp, int) or fp <= 502:
            return messagebox.showinfo("Drop", "This record's Portrait ID is not a custom one (above 502). Set it (or click Auto) first.")
        tex = self.weeb_textures()
        if not tex: return
        cr = next((q for q in tex.iterdir() if q.is_dir() and q.name.lower() == "cifrci"), None) or tex / "CifRci"
        cr.mkdir(parents=True, exist_ok=True)
        cif = self.res.determine_cif(fp) or "TFAC00I0.RCI"
        state = ("Down" if low else "Up") + " " + {"": "Neutral", "_Hap": "Happy", "_Ang": "Angry"}.get(mood, mood)
        cen = D.CEN if self.cen_portrait.get() else ""
        if self.write_frames(cr, f"{cif}_{fp}{'_Low' if low else ''}{mood}{cen}", pngs, f"{'Censored portrait' if cen else 'Portrait'} {fp} ({state})"):
            self.pick_variant(low, mood)

    def add_frames(self, kind, multi, low=None, mood=None):
        """Right-click 'Add frame…' / 'Add frames…': pick PNGs in Explorer; they become frames -0, -1, ... in the order of
        their file names (natural order: 2 before 10), exactly like dropping them. Censored on = saved as _Cen frames."""
        what = "sprite" if kind == "sprite" else "portrait"
        ft = [("PNG images", "*.png"), ("All files", "*.*")]
        if multi: picked = filedialog.askopenfilenames(title=f"Add {what} frames (pick them all; file-name order = frame order)", filetypes=ft)
        else:
            one = filedialog.askopenfilename(title=f"Add one {what} frame", filetypes=ft); picked = [one] if one else []
        pngs = sorted((p for p in picked if p), key=self._natural)
        if not pngs: return
        if kind == "sprite": self.drop_sprite(pngs)
        else: self.drop_portrait(pngs, self.low.get() if low is None else low, self.mood.get() if mood is None else mood)

    def drop_sprite(self, pngs):
        r = self.cur()
        if r is None: return self.say("Pick a record first.")
        ra, rr = r.get("ReplaceTextureArchive"), r.get("ReplaceTextureRecord")
        if not isinstance(ra, int) or not isinstance(rr, int) or ra < 0 or rr < 0:
            return messagebox.showinfo("Drop", "Set Replace archive and Replace record first.")
        tex = self.weeb_textures()
        cen = D.CEN if self.censored.get() else ""
        if not tex: return
        base = f"{ra:03d}_{rr}{cen}"
        self.write_frames(tex, base, pngs, f"{'CENSORED sprite' if cen else 'REGULAR sprite'} {ra}_{rr}")

    # ---------- double-click a sprite/portrait: open the shown frame in the default image editor, reload when saved
    def bind_edit(self):
        for k in ("orig", "repl"):
            for part in ("flat", "portrait"):
                self.cv.tag_bind(self.views[k][part].item, "<Double-Button-1>", lambda e, k=k, p=part: self.edit_image(k, p))
        # zoom: wheel over either sprite; right-click a sprite = back to fit
        self.cv.bind("<MouseWheel>", lambda e: self.wheel_zoom(e, 1 if e.delta > 0 else -1), add="+")
        self.cv.bind("<Control-MouseWheel>", lambda e: self.bm_wheel(e, 1 if e.delta > 0 else -1))
        self.cv.bind("<Control-Button-4>", lambda e: self.bm_wheel(e, 1)); self.cv.bind("<Control-Button-5>", lambda e: self.bm_wheel(e, -1))
        top = self.cv.winfo_toplevel()
        for k_, w_ in (("e", "eraser"), ("E", "eraser"), ("b", "brush"), ("B", "brush")):
            top.bind(f"<KeyPress-{k_}>", lambda e, w_=w_: self.bm_hotkey(e, w_), add="+")
        self.cv.bind("<Button-4>", lambda e: self.wheel_zoom(e, 1), add="+")
        self.cv.bind("<Button-5>", lambda e: self.wheel_zoom(e, -1), add="+")
        self.bind_ctx()
        self.pan_bind()
        # drag the replacement sprite up/down to resize it (keeps its width:height); writes Width/Height on release
        it = self.views["repl"]["flat"].item
        self.cv.tag_bind(it, "<ButtonPress-1>", self.drag_start)
        self.cv.tag_bind(it, "<B1-Motion>", self.drag_move)
        self.cv.tag_bind(it, "<ButtonRelease-1>", self.drag_end)
        self.cv.tag_bind(it, "<Enter>", lambda e: self.cv.config(cursor="fleur" if self.pf_on.get() else "sb_v_double_arrow"))
        self.cv.tag_bind(it, "<Leave>", lambda e: self.cv.config(cursor=""))
        self._watch = {}; self._watch_until = 0

    def shown_paths(self, k, part):
        v = self.views[k]
        if part == "flat":
            a, rec, modded = v.get("flat_src", (None, None, False))
            return self.index.flat_frames(a, rec) if (a is not None and rec is not None and modded) else []
        rec = v.get("rec")
        if rec is None: return []
        low, mood = self.low.get(), self.mood.get()
        for suffix in (["_Low" + mood, "_Low", mood, ""] if low else [mood, ""]):
            for cif in D.CIF_CANDIDATES:
                paths = self.index.frames(f"{cif}_{rec}{suffix}")
                if paths: return paths
        return []

    # ---------- right-click menus on images and JSON files (Windows shell actions + editor shortcuts)
    HL_BG = "#4a3a10"     # highlighted JSON files / records

    def ctx_paths_variant(self, low, mood):
        rec = self.views["repl"].get("rec")
        if rec is None: return []
        for cif in D.CIF_CANDIDATES:
            p = self.index.frames(f"{cif}_{rec}{'_Low' if low else ''}{mood}")
            if p: return p
        return []

    def ctx_paths_browser(self, key):
        if key is None: return []
        if key[0] == "name": return self.index.frames(key[1])
        return self.index.flat_frames(key[0], key[1]) if isinstance(key[0], int) else []

    def ctx_frame(self, P, paths):
        """The frame on screen right now (animated), else the first."""
        if not paths: return None
        try: i = int((time.perf_counter() - P.t0) / P.ft) % len(paths) if P is not None and P.frames and P.ft else 0
        except Exception: i = 0
        return Path(paths[min(i, len(paths) - 1)])

    def json_users(self, path):
        """(file index, record index) of every record that uses this image (sprite or portrait), from its file name."""
        stem = Path(path).stem.rsplit("-", 1)[0]; out = []
        m = re.match(r"^(?:chld00i0\.rci|faces\.cif|tfac00i0\.rci)_(\d+)", stem, re.I)
        m2 = re.match(r"^(\d+)_(\d+)$", stem)
        for fi, f in enumerate(self.files):
            for ri, r in enumerate(f.records):
                if m: hit = r.get("FlatPortrait") == int(m.group(1))
                elif m2:
                    a, b = int(m2.group(1)), int(m2.group(2))
                    hit = (r.get("ReplaceTextureArchive"), r.get("ReplaceTextureRecord")) == (a, b) or \
                          (r.get("TextureArchive"), r.get("TextureRecord")) == (a, b)
                else: hit = str(r.get("FlatTextureName")) == stem
                if hit: out.append((fi, ri))
        return out

    def highlight_users(self, path):
        hits = self.json_users(path)
        self._hl = {"files": {fi for fi, _ in hits}, "recs": set(hits)}
        if not hits:
            self.fill_files(); self.fill_records(); return self.say(f"No JSON record uses {Path(path).name}.")
        fi, ri = hits[0]
        if self.filter_active() and fi not in self.fmap: self.clear_filter(); self.apply_filter()
        self.fill_files()
        if fi in self.fmap:
            row = self.fmap.index(fi); self.flb.selection_clear(0, "end"); self.flb.selection_set(row); self.flb.see(row)
            self.fi = fi; self.fill_records(); self.select_rec(ri)
        nf = len(self._hl["files"])
        self.say(f"{Path(path).name} is used by {len(hits)} record(s) in {nf} file(s), highlighted in the lists"
                 + (": " + ", ".join(sorted(self.files[i].name for i in self._hl["files"])[:6]) if nf else "")
                 + ". Right-click > Clear highlight to remove.")

    def clear_highlight(self):
        self._hl = None; self.fill_files(); self.fill_records()

    @staticmethod
    def _shell(path, verb=None):
        path = str(path)
        if os.name == "nt": os.startfile(path, verb) if verb else os.startfile(path)
        else:
            import subprocess; subprocess.Popen(["xdg-open", path])

    def ctx_run(self, what, fn):
        try: fn()
        except Exception as ex: self.say(f"{what} failed: {ex}")

    def open_with(self, path):
        import subprocess
        if os.name == "nt": subprocess.Popen(["rundll32.exe", "shell32.dll,OpenAs_RunDLL", str(path)])
        else: self._shell(path)

    def show_in_explorer(self, path):
        import subprocess
        if os.name == "nt": subprocess.Popen(f'explorer /select,"{Path(path)}"')
        else: self._shell(Path(path).parent)

    def file_properties(self, path):
        if os.name != "nt": return
        import ctypes
        from ctypes import wintypes

        class SEI(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("fMask", ctypes.c_ulong), ("hwnd", wintypes.HWND),
                        ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR),
                        ("lpDirectory", wintypes.LPCWSTR), ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE),
                        ("lpIDList", ctypes.c_void_p), ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY),
                        ("dwHotKey", wintypes.DWORD), ("hIcon", wintypes.HANDLE), ("hProcess", wintypes.HANDLE)]
        s = SEI(); s.cbSize = ctypes.sizeof(SEI); s.fMask = 0x0000000C; s.lpVerb = "properties"; s.lpFile = str(path); s.nShow = 1
        if not ctypes.windll.shell32.ShellExecuteExW(ctypes.byref(s)): raise OSError("Windows refused to show the properties")

    def copy_text(self, t, msg):
        self.cv.clipboard_clear(); self.cv.clipboard_append(t); self.say(msg)

    def copy_image(self, path):
        """Puts the PNG on the clipboard: as PNG (keeps transparency, for paint programs that read it) and as a plain
        bitmap on white (for everything else)."""
        im = Image.open(path).convert("RGBA")
        if os.name != "nt": raise OSError("only on Windows")
        import ctypes, io
        from ctypes import wintypes
        flat = Image.new("RGB", im.size, (255, 255, 255)); flat.paste(im, mask=im.getchannel("A"))
        b = io.BytesIO(); flat.save(b, "BMP"); dib = b.getvalue()[14:]
        b = io.BytesIO(); im.save(b, "PNG"); png = b.getvalue()
        u, k = ctypes.windll.user32, ctypes.windll.kernel32
        k.GlobalAlloc.restype = wintypes.HGLOBAL; k.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
        k.GlobalLock.restype = ctypes.c_void_p; k.GlobalLock.argtypes = [wintypes.HGLOBAL]
        k.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
        u.SetClipboardData.restype = wintypes.HANDLE; u.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
        u.RegisterClipboardFormatW.restype = wintypes.UINT; u.OpenClipboard.argtypes = [wintypes.HWND]

        def put(fmt, data):
            h = k.GlobalAlloc(0x0002, len(data)); p = k.GlobalLock(h); ctypes.memmove(p, data, len(data)); k.GlobalUnlock(h)
            u.SetClipboardData(fmt, h)
        if not u.OpenClipboard(None): raise OSError("clipboard is busy")
        try:
            u.EmptyClipboard(); put(8, dib); put(u.RegisterClipboardFormatW("PNG"), png)
        finally: u.CloseClipboard()
        self.say(f"Copied {Path(path).name} to the clipboard.")

    def duplicate_file(self, path):
        p = Path(path); n = 1
        while True:
            q = p.with_name(f"{p.stem} copy{'' if n == 1 else ' ' + str(n)}{p.suffix}")
            if not q.exists(): break
            n += 1
        shutil.copy2(p, q); self.reload_index_only(); self.say(f"Made {q.name} next to it.")

    def trash_image(self, paths):
        for p in paths: D.trash(p)
        self.reload_index_only(); self.refresh_preview()
        self.say(f"Moved {len(paths)} file(s) to the Recycle Bin (restore them from there).")

    def trash_json(self, fi):
        f = self.files[fi]; D.trash(f.path)
        self.files.pop(fi); self.fi = None; self.ri = None
        self.fill_files(); self.rlb.delete(0, "end")
        self.say(f"Moved {f.name} to the Recycle Bin (restore it from there). Its records are gone from the editor.")

    def _menu(self):
        return tk.Menu(self.cv, tearoff=0, bg=BG, fg=FG, activebackground=ACCENT, activeforeground=TEXT, bd=1, relief="solid")

    def ctx_image(self, e, paths, P=None, top=(), part=None):
        """Right-click menu for a picture. paths = all frames of what was clicked; the frame on screen is the target."""
        m = self._menu()
        for lbl, cmd in top: m.add_command(label=lbl, command=cmd)
        if top: m.add_separator()
        cur = self.ctx_frame(P, paths)
        if cur is None:
            m.add_command(label="No loose PNG (vanilla art from arena2)", state="disabled")
        else:
            nm = cur.name; R = lambda t, f: (lambda: self.ctx_run(t, f))
            m.add_command(label=f"Open  ({nm})", command=R("Open", lambda: (self._shell(cur), self.ctx_watch(paths))))
            m.add_command(label="Edit (Paint or your image editor)", command=R("Edit", lambda: (self._shell(cur, "edit"), self.ctx_watch(paths))))
            m.add_command(label="Open with…", command=R("Open with", lambda: (self.open_with(cur), self.ctx_watch(paths))))
            m.add_separator()
            if self.bs_parse(cur)["kind"] != "other":
                m.add_command(label="Scan body areas (this image)", command=R("Scan body areas", lambda: self.bs_scan_paths([cur], False)))
                if len(paths) > 1:
                    m.add_command(label=f"Scan body areas (all {len(paths)} frames)",
                                  command=R("Scan body areas", lambda: self.bs_scan_paths(list(paths), True)))
                m.add_separator()
            m.add_command(label="Highlight JSONs using it", command=R("Highlight", lambda: self.highlight_users(cur)))
            if getattr(self, "_hl", None): m.add_command(label="Clear highlight", command=self.clear_highlight)
            m.add_separator()
            m.add_command(label="Show in Explorer", command=R("Show in Explorer", lambda: self.show_in_explorer(cur)))
            m.add_command(label="Copy image", command=R("Copy image", lambda: self.copy_image(cur)))
            m.add_command(label="Copy full path", command=lambda: self.copy_text(str(cur), f"Copied the path of {nm}."))
            m.add_command(label="Copy file name", command=lambda: self.copy_text(nm, f"Copied {nm}."))
            if len(paths) > 1:
                m.add_command(label=f"Copy all {len(paths)} frame paths",
                              command=lambda: self.copy_text("\n".join(str(p) for p in paths), f"Copied {len(paths)} paths."))
            m.add_separator()
            m.add_command(label="Duplicate", command=R("Duplicate", lambda: self.duplicate_file(cur)))
            d = self._menu()
            d.add_command(label=f"Yes, move {nm} to the Recycle Bin", command=R("Delete", lambda: self.trash_image([cur])))
            if len(paths) > 1:
                d.add_command(label=f"Yes, move all {len(paths)} frames to the Recycle Bin", command=R("Delete", lambda: self.trash_image(paths)))
            m.add_cascade(label="Delete…", menu=d)
            m.add_command(label="Properties", command=R("Properties", lambda: self.file_properties(cur)))
        self._ctx = m
        try: m.tk_popup(e.x_root, e.y_root)
        finally: m.grab_release()
        return "break"

    def ctx_watch(self, paths):
        """Reload the preview when an opened image is saved (like double-click)."""
        for p in paths:
            try: self._watch[str(p)] = Path(p).stat().st_mtime
            except OSError: pass
        start = not self._watch_until or time.time() > self._watch_until
        self._watch_until = time.time() + 1800
        if start: self.cv.after(1000, self.check_watch)

    def ctx_record(self, e):
        """Right-click a record (or several selected): scan body areas, open its Interior Shuffle rules."""
        row = self.rlb.nearest(e.y); bb = self.rlb.bbox(row)
        if bb is None or not (bb[1] <= e.y <= bb[1] + bb[3]) or row >= len(self.rmap): return
        if row not in self.rlb.curselection(): self.rlb.selection_clear(0, "end"); self.rlb.selection_set(row); self.pick_record()
        r = self.cur(); sh = getattr(self.app, "shuffle", None)
        if r is None: return
        fi = self.fi; ris = [self.rmap[i] for i in self.rlb.curselection() if i < len(self.rmap)] or [self.ri]
        m = self._menu()
        m.add_command(label="Scan body areas" + (f" ({len(ris)} records)" if len(ris) > 1 else " (this record)"),
                      command=lambda: self.ctx_run("Scan body areas", lambda: self.bs_scan_record_ids(fi, ris)))
        if sh is not None:
            m.add_separator()
            m.add_command(label="Open in Shuffle editor", command=lambda: self.ctx_run("Open in Shuffle editor", lambda: sh.open_rule_for_record(r)))
        self._ctx = m
        try: m.tk_popup(e.x_root, e.y_root)
        finally: m.grab_release()
        return "break"

    def open_npcfr(self, file_name=None, key=None):
        """Show the NPC Editor with the NPCFR file of this name, or the record whose texture key is key (69169_22 / 69169/22)."""
        self.app.show("edit")
        if key:
            m = re.fullmatch(r"0*(\d+)[_/](\d+)", str(key).strip())
            if m:
                a, n = int(m.group(1)), int(m.group(2))
                for fi, f in sorted(enumerate(self.files), key=lambda x: getattr(x[1], "source", None) is not None):
                    for ri, x in enumerate(f.records):
                        if x.get("ReplaceTextureArchive") == a and x.get("ReplaceTextureRecord") == n:
                            self.select_file(fi); self.select_rec(ri)
                            return self.say(f"{f.name}: {x.get('Description') or key}")
            return self.say(f"No NPC Flat Replacer record uses the texture {key} (loaded files only).")
        fi = next((i for i, f in enumerate(self.files) if f.name.lower() == str(file_name or "").lower()), None)
        if fi is None: return self.say(f"No NPC Flat Replacer file named {file_name} is loaded.")
        self.select_file(fi)

    def ctx_json(self, e):
        i = self.flb.nearest(e.y); bb = self.flb.bbox(i)
        if bb is None or not (bb[1] <= e.y <= bb[1] + bb[3]) or i >= len(self.fmap): return
        fi = self.fmap[i]; f = self.files[fi]; p = Path(f.path); R = lambda t, fn: (lambda: self.ctx_run(t, fn))
        if i not in self.flb.curselection(): self.flb.selection_clear(0, "end"); self.flb.selection_set(i); self.pick_file()
        sel = [self.fmap[k] for k in self.flb.curselection() if k < len(self.fmap)] or [fi]
        m = self._menu()
        m.add_command(label="Scan body areas" + (f" ({len(sel)} files)" if len(sel) > 1 else ""),
                      command=R("Scan body areas", lambda: self.bs_scan_files(sel)))
        m.add_separator()
        sh = getattr(self.app, "shuffle", None)
        if sh is not None:
            m.add_command(label="Open in Shuffle editor", command=R("Open in Shuffle editor", lambda: sh.open_rules_file(p.name)))
            m.add_separator()
        m.add_command(label=f"Open  ({p.name})", command=R("Open", lambda: self._shell(p)))
        m.add_command(label="Open in Notepad", command=R("Notepad", lambda: __import__("subprocess").Popen(["notepad.exe", str(p)])))
        m.add_command(label="Open with…", command=R("Open with", lambda: self.open_with(p)))
        m.add_separator()
        m.add_command(label="Show in Explorer", command=R("Show in Explorer", lambda: self.show_in_explorer(p)))
        m.add_command(label="Copy full path", command=lambda: self.copy_text(str(p), f"Copied the path of {p.name}."))
        m.add_command(label="Copy file name", command=lambda: self.copy_text(p.name, f"Copied {p.name}."))
        if getattr(self, "_hl", None): m.add_command(label="Clear highlight", command=self.clear_highlight)
        m.add_separator()
        if getattr(f, "source", None) is None:
            d = self._menu()
            d.add_command(label=f"Yes, move {p.name} to the Recycle Bin" + (" (unsaved changes are lost)" if f.dirty else ""),
                          command=R("Delete", lambda: self.trash_json(fi)))
            m.add_cascade(label="Delete…", menu=d)
        m.add_command(label="Properties", command=R("Properties", lambda: self.file_properties(p)))
        self._ctx = m
        try: m.tk_popup(e.x_root, e.y_root)
        finally: m.grab_release()
        return "break"

    def bind_ctx(self):
        cv = self.cv
        for k in ("orig", "repl"):
            fl = self.views[k]["flat"]
            add_s = [("Add frame…", lambda: self.add_frames("sprite", False)),
                     ("Add frames…", lambda: self.add_frames("sprite", True))] if k == "repl" else []
            cv.tag_bind(fl.item, "<Button-3>", lambda e, k=k, add_s=add_s: self.ctx_image(
                e, self.shown_paths(k, "flat"), self.views[k]["flat"],
                top=[("Fit zoom", lambda: (setattr(self, "zoom_dy", 0.0), setattr(self, "zoom_dx", 0.0), self.set_zoom(1.0)))] + add_s))
            po = self.views[k]["portrait"]
            add_p = [("Add frame…", lambda: self.add_frames("portrait", False)),
                     ("Add frames…", lambda: self.add_frames("portrait", True))] if k == "repl" else []
            cv.tag_bind(po.item, "<Button-3>", lambda e, k=k, add_p=add_p: self.ctx_image(
                e, self.shown_paths(k, "portrait"), self.views[k]["portrait"], top=[("Enlarge", lambda k=k: self.portrait_popup(k))] + add_p))
        cv.tag_bind(self.bigP.item, "<Button-3>", lambda e: self.ctx_image(
            e, self.shown_paths(self._bigk, "portrait") if self._bigk else [], self.bigP,
            top=[("Fit (zoom 1x)", self.big_fit), ("Close", self.close_big)]))
        for v in self.variants["repl"]:
            for it in (v["bg"], v["im"]):
                cv.tag_bind(it, "<Button-3>", lambda e, v=v: self.ctx_image(e, self.ctx_paths_variant(v["low"], v["mood"]), None,
                            top=[("Show this portrait", lambda: self.var_click(v["low"], v["mood"])),
                                 ("Add frame…", lambda: self.add_frames("portrait", False, v["low"], v["mood"])),
                                 ("Add frames…", lambda: self.add_frames("portrait", True, v["low"], v["mood"])),
                                 ("Paste from clipboard (Ctrl+V)", lambda: self.var_paste((v["low"], v["mood"]))),
                                 ("Copy (Ctrl+C)", lambda: self.var_copy((v["low"], v["mood"])))]))
        self.flb.bind("<Button-3>", self.ctx_json)
        for b in (self.bl, self.br):
            b.cv.bind("<Button-3>", lambda e, b=b: (lambda i: self.ctx_image(e, self.ctx_paths_browser(b.items[i]["key"]), None)
                                                     if i is not None else None)(b.index_at(e)))

    def edit_image(self, k, part):
        paths = self.shown_paths(k, part)
        if not paths:
            return self.say("No loose PNG for that one (vanilla graphics from arena2 can't be edited here).")
        P = self.views[k][part]
        i = int((time.perf_counter() - P.t0) / P.ft) % len(paths) if P.frames and P.ft else 0
        path = paths[min(i, len(paths) - 1)]
        try:
            if hasattr(os, "startfile"): os.startfile(str(path))
            else:
                import subprocess; subprocess.Popen(["xdg-open", str(path)])
        except Exception as ex:
            return messagebox.showerror("Open image", f"Could not open {path}:\n{ex}")
        for p in paths:
            try: self._watch[str(p)] = Path(p).stat().st_mtime
            except OSError: pass
        start = not self._watch_until or time.time() > self._watch_until
        self._watch_until = time.time() + 1800
        self.say(f"Opened {Path(path).name} (frame {i}). The preview reloads when you save it.")
        if start: self.cv.after(1000, self.check_watch)

    def check_watch(self):
        changed = False
        for p, m in list(self._watch.items()):
            try: n = Path(p).stat().st_mtime
            except OSError: continue
            if n != m: self._watch[p] = n; changed = True
        if changed:
            self.refresh_preview(); self.say("Reloaded the edited image.")
        if time.time() < self._watch_until: self.cv.after(1000, self.check_watch)
        else: self._watch = {}; self._watch_until = 0

    # ---------- zoom + drag-resize in the previews
    def over_sprites(self, x, y):
        g = getattr(self, "geo", None)     # anywhere in the scene between the menus, above the tray
        if g and g["lx"] <= x <= g["rx"] and 0 <= y <= g["ttop"]: return True
        for k in ("orig", "repl"):
            fx, foot, fw, fh = self.views[k]["flat"].box
            if abs(x - fx) <= fw / 2 and 0 <= y <= foot + 30: return True
        return False

    def pan_bind(self):
        """Drag the scene in any direction (left button on the background or the original NPC, middle button anywhere):
        moves both NPCs and their podiums, so a deep zoom can show any height. Right-click a sprite = fit again."""
        c = self.cv
        def press(e, any_item):
            x, y = c.canvasx(e.x), c.canvasy(e.y)
            if not self.over_sprites(x, y) or c.itemcget(self.views["repl"]["flat"].item, "state") == "hidden": return
            if getattr(self, "_bigk", None) is not None: return
            if not any_item:
                cur = c.find_withtag("current"); tags = c.gettags(cur[0]) if cur else ()
                if cur and ((cur[0] == self.views["repl"]["flat"].item and not self.pf_on.get()) or "pfocus" in tags or "bigbtn" in tags
                            or "var" in tags or "pmark" in tags or "bodymask" in tags): return
            self._pan = dict(x=e.x, y=e.y, dx=getattr(self, "zoom_dx", 0.0), dy=getattr(self, "zoom_dy", 0.0), moved=False)
        def move(e):
            p = getattr(self, "_pan", None)
            if not p: return
            if not p["moved"] and abs(e.y - p["y"]) < 3 and abs(e.x - p["x"]) < 3: return
            p["moved"] = True; c.config(cursor="fleur")
            P = self.views["orig"]["flat"]; hmax = max(P.world[1] if P.world else 2.0, 2.0) * (P.ppu or 100)
            g = getattr(self, "geo", None); wmax = ((g["rx"] - g["lx"]) if g else 800) + hmax
            self.zoom_dy = min(max(p["dy"] + (e.y - p["y"]), -hmax * 0.5), hmax * 1.2)
            self.zoom_dx = min(max(p["dx"] + (e.x - p["x"]), -wmax), wmax); self.fit_world()
        def release(e):
            if getattr(self, "_pan", None) and self._pan["moved"]: c.config(cursor="")
            self._pan = None
        c.bind("<ButtonPress-1>", lambda e: press(e, False), add="+"); c.bind("<B1-Motion>", move, add="+")
        c.bind("<ButtonRelease-1>", release, add="+")
        c.bind("<ButtonPress-2>", lambda e: press(e, True), add="+"); c.bind("<B2-Motion>", move, add="+")
        c.bind("<ButtonRelease-2>", release, add="+")

    def wheel_zoom(self, e, d):
        if getattr(self, "_bigk", None) is not None: return self.big_zoom(e, d)
        if self.cv.itemcget(self.views["repl"]["flat"].item, "state") == "hidden": return
        if not self.over_sprites(self.cv.canvasx(e.x), self.cv.canvasy(e.y)): return
        P = self.views["orig"]["flat"]; g = getattr(self, "geo", None); my = self.cv.canvasy(e.y)
        old_ppu = P.ppu; foot = P.box[1]
        z = getattr(self, "zoom", 1.0) * (1.15 if d > 0 else 1 / 1.15)
        self.set_zoom(z, keep=None)
        if g and old_ppu and P.ppu and self.zoom > 1.0 + 1e-6:
            wy = (foot - my) / old_ppu                       # world height under the mouse before the zoom
            self.zoom_dy = max(0.0, my + wy * P.ppu - g["foot"])
            self.fit_world()

    def set_zoom(self, z, keep=None):
        self.zoom = z
        if z <= 1.0 + 1e-6: self.zoom_dy = 0.0; self.zoom_dx = 0.0
        self.fit_world()
        zm = getattr(self, "_zmax", 1.0)
        self.say(f"Zoom {self.zoom:.2f}x" + (" (original NPC fills the box)" if self.zoom >= zm - 1e-6 and zm > 1 else "")
                 + ". Wheel over a sprite to zoom, right-click a sprite to fit.")

    def drag_start(self, e):
        if self.pf_on.get(): self._drag = None; return      # portrait spots mode: the sprite's size is locked
        P = self.views["repl"]["flat"]
        self._drag = dict(y=e.y, world=P.world, moved=False) if P.world and P.ppu and self.cur() is not None else None

    def drag_move(self, e):
        d = getattr(self, "_drag", None)
        if not d: return
        P = self.views["repl"]["flat"]; w0, h0 = d["world"]
        dy = d["y"] - e.y
        if not d["moved"] and abs(dy) < 3: return
        d["moved"] = True
        h = max(0.05, h0 + dy / P.ppu); f = h / h0
        P.world = (w0 * f, h); P._cache = {}; P._last = None; P.draw(force=True)
        sx, sy = getattr(self, "_xml_scale", {}).get("repl", (1.0, 1.0))
        self.say(f"In game {w0 * f:.2f} x {h:.2f} -> Width {w0 * f / (sx or 1):.3g}, Height {h / (sy or 1):.3g} (release to set)")

    def drag_end(self, e):
        d = getattr(self, "_drag", None); self._drag = None
        if not d or not d["moved"]: return
        P = self.views["repl"]["flat"]; w, h = P.world
        sx, sy = getattr(self, "_xml_scale", {}).get("repl", (1.0, 1.0))
        self.snap(); self._hold_snap = True
        try:
            for key, val in (("Width", round(w / (sx or 1), 3)), ("Height", round(h / (sy or 1), 3))):
                wd = self.w[key]; wd["use"].set(True); wd["var"].set(f"{val:g}"); self.on_change(key)
        finally: self._hold_snap = False
        self.say(f"Width/Height set to {self.w['Width']['var'].get()} x {self.w['Height']['var'].get()} (not saved yet).")

    # ---------- previews
    def flat(self, archive, record, modded):
        if modded:
            paths = self.index.flat_frames(archive, record)
            if paths: return [D.open_rgba(p) for p in paths], f"{archive:03d}_{record} ({len(paths)} PNG)"
        v = self.a2.flat_frames(archive, record)
        if v: return v, f"vanilla TEXTURE.{archive:03d} #{record}"
        if not modded:
            paths = self.index.flat_frames(archive, record)
            if paths: return [D.open_rgba(p) for p in paths], f"{archive:03d}_{record} ({len(paths)} PNG)"
        return [], "not found" + ("" if self.a2.ok else " (set the arena2 folder for vanilla flats)")

    def refresh_preview(self):
        self._prev_job = None; r = self.cur()
        if r is None: return
        self.save_cfg_soon()
        low, mood = self.low.get(), self.mood.get()

        def gi(k):
            v = r.get(k); return v if isinstance(v, int) and not isinstance(v, bool) else None
        ta, tr, ra, rr, fp = gi("TextureArchive"), gi("TextureRecord"), gi("ReplaceTextureArchive"), gi("ReplaceTextureRecord"), gi("FlatPortrait")
        weeb = self.orig_src.get() == "weeb"
        for k, (a, rec, modded) in (("orig", (ta, tr, weeb)), ("repl", (ra, rr, True))):
            v = self.views[k]; v["flat_src"] = (a, rec, modded)
            if a is None or rec is None:
                v["flat"].set([], 1, "no archive/record"); v["finfo"].config(text=""); continue
            frames, src = self.flat(a, rec, modded); fps = D.flat_fps(a, rec)
            size = f"{frames[0].width}x{frames[0].height}px, " if frames else ""
            cap = self.a2.caption(a, rec) if k == "orig" and self.a2.ok else ""
            world, how = self.world_size(r, k, a, rec, ta, tr, frames)
            v["flat"].world = world; v["world_how"] = how
            v["flat"].set(frames, 1 / fps, f"{a}_{rec}: {src}")
            v["finfo"].config(text=f"{src}, {size}{fps} fps\nin game: {how}" + (f"\nFLATS.CFG: {cap}" if cap else ""))
        self.fit_world()
        face = self.original_portrait(ta, tr, weeb)
        for k, rec in (("orig", face), ("repl", fp)):
            v = self.views[k]; v["rec"] = rec
            if rec is None:
                v["portrait"].set([], 1, "no portrait for the original NPC" if k == "orig" else "no portrait ID"); v["pinfo"].config(text=""); continue
            frames, src, _ = self.res.idle(rec, low, mood)
            v["portrait"].set(frames, D.PORTRAIT_FRAME_TIME, f"portrait {rec}: {src}")
            tail = src.split(f"_{rec}", 1)[1].split(" (")[0] if f"_{rec}" in src else ""
            v["pinfo"].config(text=f"ID {rec}{tail}\n{len(frames)} fr" + ("" if tail or f"_{rec}" in src else f" ({src})"))
        self.draw_variants()

    def world_size(self, r, k, a, rec, ta, tr, frames):
        """In-game size in world units, following NPC Flat Replacer (numidium/dfu-mods ReplacementBillboard.SetMaterial)
        for records that use ReplaceTextureArchive/Record:
          1. Width or Height not 0  -> exactly Width x Height (UseExactDimensions ignored)
          2. UseExactDimensions off -> the replaced vanilla NPC's billboard size (TextureArchive/Record)
          3. UseExactDimensions on  -> the PNG's pixel size x 0.025
        then times the replacement's XML scaleX/scaleY (DFU sets transform.localScale; when the replacement has no XML
        the original's scale stays). The PNG is stretched to that box, like in game."""
        if not frames: return None, "-"
        pw, ph = frames[0].size
        def xml(a_, r_):
            if a_ is None or r_ is None: return None
            xp = self.xml_index.get(f"{a_}_{r_}-0", ".xml") or self.xml_index.get(f"{a_:03d}_{r_}-0", ".xml")
            return D.read_xml_scale(xp) if xp else None
        sc, note = xml(a, rec), ""
        if k == "repl" and not sc and (ta, tr) != (a, rec):
            sc = xml(ta, tr); note = " of original" if sc else ""
        sx, sy = sc or (1.0, 1.0)
        self._xml_scale = getattr(self, "_xml_scale", {}); self._xml_scale[k] = (sx, sy)
        xs = f" x XML{note} {sx:g}/{sy:g}" if sc else ""
        num = lambda v: float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.0
        if k == "repl":
            W, H = num(r.get("Width")), num(r.get("Height"))
            if W > 0 or H > 0:
                w, h = max(W, 0.01) * sx, max(H, 0.01) * sy
                warn = "  ! Width or Height is 0" if W <= 0 or H <= 0 else ""
                return (w, h), f"{w:.2f}x{h:.2f} (Width/Height {W:g}x{H:g}{xs}){warn}"
            if r.get("UseExactDimensions") is True:
                w, h = pw * 0.025 * sx, ph * 0.025 * sy
                return (w, h), f"{w:.2f}x{h:.2f} (exact: PNG {pw}x{ph}px{xs})"
        base = self.a2.flat_size(ta, tr) if (ta is not None and tr is not None) else None
        if base:
            w, h = base[0] * 0.025 * sx, base[1] * 0.025 * sy
            what = "size of vanilla" if k == "repl" else "vanilla"
            return (w, h), f"{w:.2f}x{h:.2f} ({what} {ta}_{tr} {base[0]}x{base[1]}px{xs})"
        h = 1.9 * sy; w = 1.9 * pw / ph * sx       # no arena2: vanilla size unknown, a typical human is ~1.9 units tall
        return (w, h), f"{w:.2f}x{h:.2f} (guess, set arena2 for the vanilla size{xs})"

    ZOOM_PAST = 5.0      # wheel zoom goes this far past "the original NPC fills its box"
    VIEW_UNITS = 2.6     # world units shown in the sprite box height (a vanilla human is about 1.9)

    def fit_world(self):
        """One fixed pixels-per-unit for every record, so sizes compare between records too. Only if a sprite would not
        fit under the window top (very tall ones) does the scale shrink."""
        boxes = [(self.views[k]["flat"]) for k in ("orig", "repl")]
        ppu = None; self._ppu_norm = min(p.box[3] / self.VIEW_UNITS for p in boxes)
        g0 = getattr(self, "geo", None)
        for p in boxes:
            _, foot, bw, bh = p.box; q = bh / self.VIEW_UNITS
            if g0: foot = g0["foot"]
            if p.world: q = min(q, (foot - 4) / p.world[1], bw / p.world[0])
            ppu = q if ppu is None else min(ppu, q)
        # zoom (mouse wheel over a sprite): 1 = fit everything; the most zoom makes the original NPC fill its box
        o = self.views["orig"]["flat"]
        zmax = max(1.0, (o.box[3] / o.world[1]) / ppu) if (o.world and ppu) else 1.0
        self.zoom = min(max(1.0, getattr(self, "zoom", 1.0)), zmax * self.ZOOM_PAST); self._zmax = zmax
        ppu *= self.zoom
        # past "fills the box" the feet move down (zoom_dy, set by the wheel) so the part under the mouse stays put
        g = getattr(self, "geo", None); dy = getattr(self, "zoom_dy", 0.0)
        if g:
            for p in boxes:
                if abs(p.box[1] - (g["foot"] + dy)) > 0.5:
                    p.box = (p.box[0], g["foot"] + dy) + tuple(p.box[2:]); self.cv.coords(p.item, p.box[0], p.box[1])
        self.place_podiums(ppu)
        for p in boxes:
            p.clip_y = (g["ttop"] + 6) if g else None
            p.ppu = ppu; p._cache = {}; p._last = None; p.draw(force=True)
        self.draw_player_marker(ppu)
        self.draw_pfocus()

    # ---------- portrait spots (PortraitFocus): where the upper / lower portrait sits on the replacement sprite
    PF_PARTS = (("Upper", "#f1e52d", (0.5, 0.18, 0.30)), ("Lower", "#40d0ff", (0.5, 0.55, 0.30)))

    def pf_rect(self):
        """Canvas rect (x0, y0, W, H) of the replacement billboard as drawn (bottom-centre anchored, world x ppu)."""
        P = self.views["repl"]["flat"]
        if not (P.world and P.ppu): return None
        W, H = max(1, int(P.world[0] * P.ppu)), max(1, int(P.world[1] * P.ppu))
        return P.box[0] - W / 2, P.box[1] - H, W, H

    def pf_get(self, r, part):
        tmp = getattr(self, "_pf_tmp", {}).get(part)
        if tmp: return tmp
        d = (r.get(self.K_PF) or {}) if isinstance(r.get(self.K_PF), dict) else {}
        v = d.get(part)
        num = lambda q: isinstance(q, (int, float)) and not isinstance(q, bool)
        if isinstance(v, dict) and all(num(v.get(k)) for k in ("X", "Y", "Size")): return v["X"], v["Y"], v["Size"]
        return dict((p, dv) for p, _, dv in self.PF_PARTS)[part]

    def pf_items(self):
        """One portrait image + corner handle + label, created once and moved in place (a drag keeps its item)."""
        if getattr(self, "_pf_it", None): return self._pf_it
        it = self.cv.create_image(0, 0, anchor="nw", tags=("pfocus", "edview"))
        hs = {c: self.cv.create_rectangle(0, 0, 1, 1, outline="black", tags=("pfocus", "edview")) for c in self.PF_CORNERS}
        t = self.cv.create_text(0, 0, text="", anchor="sw", font=("TkDefaultFont", 9, "bold"), tags=("pfocus", "edview"))
        curs = {(-1, -1): "top_left_corner", (1, -1): "top_right_corner", (-1, 1): "bottom_left_corner", (1, 1): "bottom_right_corner"}
        for item, mode in [(it, "move"), (t, "move")] + [(h, c) for c, h in hs.items()]:
            self.cv.tag_bind(item, "<ButtonPress-1>", lambda e, m=mode: self.pf_press(e, self.pf_part(), m))
            self.cv.tag_bind(item, "<B1-Motion>", self.pf_motion)
            self.cv.tag_bind(item, "<ButtonRelease-1>", self.pf_release)
            self.cv.tag_bind(item, "<Enter>", lambda e, m=mode: self.cv.config(cursor="fleur" if m == "move" else curs[m]))
            self.cv.tag_bind(item, "<Leave>", lambda e: self.cv.config(cursor=""))
        self._pf_it = dict(img=it, handles=hs, text=t); return self._pf_it

    PF_CORNERS = ((-1, -1), (1, -1), (-1, 1), (1, 1))

    def pf_part(self):
        """Only the portrait picked in the Up/Down selector is shown: Up = Upper, Down = Lower (DynamicPortraits _Low)."""
        return "Lower" if self.low.get() else "Upper"

    def draw_pfocus(self):
        I = self.pf_items(); r = self.cur(); R = self.pf_rect()
        self.pf_slide_show(r); self.lt_show()
        if self.mo_on.get() and (r is None or (id(r), self.low.get(), self.mood.get()) != getattr(self, "_mo_ctx", None)):
            self._mo_ctx = (id(r), self.low.get(), self.mood.get()) if r is not None else None
            self.mo_unfreeze(); self.mo_sync()
        self.pf_angle_show(); self.pf_anchor_show(); self.pf_view_show()
        if not self.pf_on.get() or r is None or R is None:
            self.cv.itemconfig("pfocus", state="hidden"); return
        x0, y0, W, H = R; fp = r.get("FlatPortrait"); part = self.pf_part()
        if part == "Lower" and not self.has_low(fp):
            self.cv.itemconfig("pfocus", state="hidden"); return
        col = dict((p, c) for p, c, _ in self.PF_PARTS)[part]
        X, Y, S = self.pf_get(r, part)
        side = max(8, int(S * H)); px, py = x0 + X * W, y0 + Y * H
        key = (fp, part, side, self.mood.get(), self.censored.get(), self.cen_portrait.get())
        if key != getattr(self, "_pf_key", None):
            self._pf_key = key; im = None
            if isinstance(fp, int):
                try:
                    fr = self.res.idle(fp, part == "Lower", self.mood.get())[0]
                    if fr: im = fr[0].convert("RGBA").resize((side, side), Image.NEAREST)
                except Exception: im = None
            if im is None: im = Image.new("RGBA", (side, side), (60, 60, 60, 255))
            im.putalpha(im.getchannel("A").point(lambda v: int(v * 0.55)))
            ImageDraw.Draw(im).rectangle((0, 0, side - 1, side - 1), outline=col, width=2)
            self._pf_full = im
        # nothing below the tray line (like the sprites): crop the overlay and hide handles that fall under it
        g = getattr(self, "geo", None); clip = (g["ttop"] + 6) if g else None
        im = self._pf_full; top = py - side / 2
        ck = (key, None if clip is None else int(clip - top))
        if ck != getattr(self, "_pf_ck", None):
            self._pf_ck = ck; vis = im if clip is None else im.crop((0, 0, side, max(1, min(side, int(clip - top)))))
            self._pf_img = ImageTk.PhotoImage(vis); self.cv.itemconfig(I["img"], image=self._pf_img, anchor="nw")
        hidden_img = clip is not None and top >= clip
        hs = 6; self.cv.coords(I["img"], px - side / 2, top)
        for (cx_, cy_), h in I["handles"].items():
            hx, hy = px + cx_ * side / 2, py + cy_ * side / 2
            self.cv.coords(h, hx - hs, hy - hs, hx + hs, hy + hs)
            self.cv.itemconfig(h, fill=col, outline="white" if getattr(self, "_pf_sel", False) else "black",
                               width=2 if getattr(self, "_pf_sel", False) else 1)
        self.cv.coords(I["text"], px - side / 2 + 3, py - side / 2 - 2)
        self.cv.itemconfig(I["text"], text=part + ("  (arrows / + -)" if getattr(self, "_pf_sel", False) else ""), fill=col)
        self.cv.itemconfig("pfocus", state="normal"); self.cv.tag_raise("pfocus")
        if clip is not None:
            for it_ in [I["img"], I["text"]] + list(I["handles"].values()):
                bb = self.cv.bbox(it_)
                if bb and bb[1] >= clip or (it_ == I["img"] and hidden_img): self.cv.itemconfig(it_, state="hidden")
            for (cx_, cy_), h in I["handles"].items():
                if py + cy_ * side / 2 > clip: self.cv.itemconfig(h, state="hidden")

    def pf_press(self, e, part, mode):
        r = self.cur(); R = self.pf_rect()
        if r is None or R is None: return
        self._pf_click = True; self._pf_sel = True; self.cv.focus_set()
        if not getattr(self, "_pf_keys", False): self._pf_keys = True; self.pf_bind_keys()
        self._pf_drag = dict(part=part, mode=mode, x=e.x, y=e.y, v=self.pf_get(r, part), R=R)

    def pf_motion(self, e):
        d = getattr(self, "_pf_drag", None)
        if not d: return
        X, Y, S = d["v"]; x0, y0, W, H = d["R"]; dx, dy = e.x - d["x"], e.y - d["y"]
        if d["mode"] == "move":
            X, Y = X + dx / W, Y + dy / H
        else:                                   # the opposite corner stays, the square grows/shrinks with the handle
            sx, sy = d["mode"]; side0 = S * H; side = max(8.0, side0 + max(sx * dx, sy * dy))
            X, Y, S = X + sx * (side - side0) / 2 / W, Y + sy * (side - side0) / 2 / H, side / H
        X, Y, S = min(max(X, -2.0), 3.0), min(max(Y, -2.0), 3.0), min(max(S, 0.02), 3.0)
        self._pf_tmp = {d["part"]: (X, Y, S)}; self.draw_pfocus()
        self.say(f"{d['part']} portrait: X {X:.3f}, Y {Y:.3f}, Size {S:.3f} (release to set)")

    def pf_release(self, e):
        d = getattr(self, "_pf_drag", None); self._pf_drag = None
        if not d or not getattr(self, "_pf_tmp", {}): self._pf_tmp = {}; return
        self.pf_commit(d["part"])

    def pf_commit(self, part, tag=None):
        """Write the shown spots (incl. a pending drag/nudge) into the record and into every record with the same sprite
        (ReplaceTextureArchive/Record) and FlatPortrait, in own files and the patch (not other mods)."""
        r = self.cur()
        if r is None: self._pf_tmp = {}; return
        parts = [p for p, _, _ in self.PF_PARTS if p == "Upper" or self.has_low(r.get("FlatPortrait"))]
        new = {p: dict(zip(("X", "Y", "Size"), (round(v, 4) for v in self.pf_get(r, p)))) for p in parts}
        for p in parts:
            a = self.pf_angle(r, p)
            if a != "None": new[p]["Angle"] = a
            an = self.pf_anchor(r, p)
            if an != "None": new[p]["Anchor"] = an
            vw = self.pf_view(r, p)
            if vw != "Front": new[p]["Viewpoint"] = vw
            if vw in ("Left", "Right"):
                va = self.pf_vangle(r, p)
                if va != 90: new[p]["ViewAngle"] = va
            on, dl = getattr(self, "_pf_slide_tmp", {}).get(p) or self.pf_slide_of(r, p)
            if on:
                new[p]["SlideIn"] = True
                if dl > 0: new[p]["SlideDelay"] = dl
        self._pf_tmp = {}
        if r.get(self.K_PF) == new: return
        sig = (r.get("ReplaceTextureArchive"), r.get("ReplaceTextureRecord"), r.get("FlatPortrait"))
        hits = [(i, x) for i, f in enumerate(self.files) if getattr(f, "source", None) in (None, "Patch") for x in f.records
                if (x.get("ReplaceTextureArchive"), x.get("ReplaceTextureRecord"), x.get("FlatPortrait")) == sig]
        if not any(x is r for _, x in hits): hits.append((self.fi, r))
        fis = sorted({i for i, _ in hits}); self.snap(tag=tag, fi=fis)
        for i, x in hits:
            N.set_field(x, self.K_PF, json.loads(json.dumps(new))); self.files[i].dirty = True
        self.fill_files(); others = len(hits) - 1
        try:
            extra = {k: v for k, v in r.items() if k not in SPEC_KEYS}
            self.extra.delete("1.0", "end"); self.extra.insert("1.0", json.dumps(extra, ensure_ascii=False) if extra else "")
        except Exception: pass
        self.draw_pfocus()
        X, Y, S = (new[part][k] for k in ("X", "Y", "Size"))
        self.say(f"{part} spot X {X:.3f}, Y {Y:.3f}, Size {S:.3f}" + (f" (also on {others} other record(s) with the same sprite + portrait)" if others else "")
                 + ". Arrow keys nudge it (Shift = 10 px), +/- resize. Save to keep it.")

    def pf_key(self, e, dx=0, dy=0, ds=0):
        """Arrow keys / + - on the selected spot (click it first). Returns "break" so record stepping does not also run."""
        if getattr(self, "_mo_sel", False) and self.mo_on.get(): return self.mo_key_press(e, dx, dy, ds)
        if not (getattr(self, "_pf_sel", False) and self.pf_on.get()): return None
        r = self.cur(); R = self.pf_rect()
        if r is None or R is None: return None
        step = 10 if (e.state & 0x1) else 1; part = self.pf_part()
        X, Y, S = self.pf_get(r, part); _, _, W, H = R
        X += dx * step / W; Y += dy * step / H; S += ds * step * 2 / H
        X, Y, S = min(max(X, -2.0), 3.0), min(max(Y, -2.0), 3.0), min(max(S, 0.02), 3.0)
        self._pf_tmp = {part: (X, Y, S)}; self.pf_commit(part, tag="pfnudge")
        return "break"

    def pf_bind_keys(self):
        c = self.cv
        for k, dx, dy in (("Left", -1, 0), ("Right", 1, 0), ("Up", 0, -1), ("Down", 0, 1)):
            for mod in ("", "Shift-"):
                c.bind(f"<{mod}{k}>", lambda e, dx=dx, dy=dy: self.pf_key(e, dx, dy), add="+")
        for k, ds in (("plus", 1), ("KP_Add", 1), ("equal", 1), ("minus", -1), ("KP_Subtract", -1)):
            for mod in ("", "Shift-"):
                c.bind(f"<{mod}{k}>", lambda e, ds=ds: self.pf_key(e, ds=ds), add="+")
        # a click anywhere else on the scene deselects the spot (item bindings run first and mark their own click)
        for k, dr in (("bracketleft", -1), ("bracketright", 1)):
            for mod in ("", "Shift-"):
                c.bind(f"<{mod}{k}>", lambda e, dr=dr: self.mo_key_press(e, dr=dr), add="+")
        def click(e):
            if getattr(self, "_var_click", False): self._var_click = False
            else: self._var_sel = None
            if getattr(self, "_pf_click", False): self._pf_click = False; return
            if getattr(self, "_mo_sel", False): self._mo_sel = False; self._mo_last = None
            if getattr(self, "_pf_sel", False): self._pf_sel = False; self.draw_pfocus()
        c.bind("<Button-1>", click, add="+")

    def place_podiums(self, ppu=None):
        """Podiums scale with the sprites (same pixels per world unit), around the sprites' feet: a very tall sprite
        shrinks both NPCs and their podiums (further away), the wheel zoom brings them closer. Podiums stop growing
        before they would leave their half of the scene; past that only the sprites grow."""
        g = getattr(self, "geo", None); plat = self.art().get("Platform")
        if not g or plat is None: return
        mw = g["rx"] - g["lx"]; norm = getattr(self, "_ppu_norm", None)
        s = (ppu / norm) if (ppu and norm) else 1.0
        s = max(0.15, min(s, mw / 2 * 0.98 / g["pwid"]))
        w, h = int(g["pwid"] * s), int(g["ph"] * s); foot = g["foot0"] + getattr(self, "zoom_dy", 0.0)
        top = foot - (g["foot0"] - g["ptop"]) * s               # the feet stay where they are, the podium grows around them
        cut = int(min(h, g["ttop"] + 6 - top))
        mid = (g["lx"] + g["rx"]) / 2; half = mw / 4
        dx = getattr(self, "zoom_dx", 0.0)                       # sideways pan (drag the scene)
        cxz = {"orig": mid - half + dx, "repl": mid + half + dx}; self._cxz = cxz
        for k in ("orig", "repl"):
            P = self.views[k]["flat"]
            if abs(P.box[0] - cxz[k]) > 0.5:
                P.box = (cxz[k],) + tuple(P.box[1:]); self.cv.coords(P.item, cxz[k], P.box[1])
                fi_ = self.views[k]["finfo"]; fi_.place(cxz[k], self.cv.coords(fi_.it)[1], "n")
        key = (w, h, cut, round(top), round(half))
        if key != getattr(self, "_plat_key", None):
            self._plat_key = key
            im = plat.resize((max(1, w), max(1, h)), Image.NEAREST)
            if cut > 0: im = im.crop((0, 0, im.width, cut))
            ph_ = ImageTk.PhotoImage(im) if cut > 0 else None
            for k, it in self.plat_items.items():
                self._plat_imgs[k] = ph_
                self.cv.itemconfig(it, image=ph_ or ""); self.cv.coords(it, cxz[k] - w / 2, top)

    def original_portrait(self, ta, tr, weeb):
        """Weeberfall: FlatPortrait of the record that replaces this vanilla NPC with itself (e.g. 197_0 -> 6919700),
        else the naming rule 69{archive}{record:02}. Vanilla: FLATS.CFG face index (TFAC00I0.RCI)."""
        if ta is None or tr is None: return None
        if weeb:
            for f in self.files:
                for x in f.records:
                    if x.get("ReplaceTextureArchive") == ta and x.get("ReplaceTextureRecord") == tr and isinstance(x.get("FlatPortrait"), int):
                        return x["FlatPortrait"]
            guess = 6900000 + ta * 100 + tr
            if self.res.determine_cif(guess): return guess
        return self.a2.face_index(ta, tr)

    def save_cfg_soon(self):
        if getattr(self, "_cfg_job", None): self.cv.after_cancel(self._cfg_job)
        self._cfg_job = self.cv.after(2000, self.save_cfg)

    def trigger(self, result):
        """Plays Greeting / Win / Lose on the replacement portrait the way DynamicPortraits does (orig too, if it has files)."""
        low, mood = self.low.get(), self.mood.get(); sound_done = False
        for k in ("repl", "orig"):
            v = self.views[k]; rec = v["rec"]
            if rec is None: continue
            if result == "_Grt": fr, ov, snd, src = self.res.greeting(rec, low, mood)
            else: fr, ov, snd, src = self.res.reaction(rec, low, mood, result)
            alen = D.wav_seconds(snd) if snd else 0.0; vis = len(fr) * D.PORTRAIT_FRAME_TIME
            dur = max(alen, vis) if (result == "_Grt" and snd) else max(D.FEEDBACK_DURATION, alen, vis)
            if not fr and not ov and not snd:
                v["pinfo"].config(text=f"no {result[1:]} files\n(idle keeps playing)")
                continue
            v["portrait"].play(fr, ov, dur)
            v["pinfo"].config(text=f"{result[1:]}: {len(fr)} fr" + (f", ovl {len(ov)}" if ov else "") + (", sound" if snd else "") + f", {dur:.1f}s")
            if snd and self.sound.get() and not sound_done: play_wav(snd); sound_done = True

    def coverage_dialog(self):
        rec = self.views["repl"]["rec"]
        if rec is None: return
        d = tk.Toplevel(self.cv, bg=PANEL, padx=8, pady=8); d.title(f"DynamicPortraits files for portrait {rec}"); d.geometry("640x620")
        cif = self.res.determine_cif(rec)
        lab(d, f"Portrait file set: {cif or 'none yet (CHLD00I0.RCI / FACES.CIF / TFAC00I0.RCI)'}. Missing states fall back like in the game.").pack(anchor="w")
        tree = ttk.Treeview(d, columns=("name", "frames", "wav"), show="headings", style="Stone.Treeview")
        for c, t, wd in (("name", "File name (…-N.png / .wav)", 380), ("frames", "PNG frames", 90), ("wav", "Sound", 70)):
            tree.heading(c, text=t); tree.column(c, width=wd)
        for n, fr, wv in self.res.coverage(rec):
            tree.insert("", "end", values=(n, fr or "–", "yes" if wv else "–"))
        tree.pack(fill="both", expand=True, pady=4)
        lab(d, "Overlays: add _Ovl before _Win/_Los/_Grt (generic: Ovl_Win / Ovl_Los).  Loop order: <name>-0.json with "
               '{"loopFrames":[...]} (loose StreamingAssets/Textures/CifRci only).  Sounds go in Sound/PortraitSounds.',
            fg=DIM, wraplength=600, justify="left").pack(anchor="w")

    def tick(self):
        try: self.big_tick()
        except Exception: pass
        try:
            if self.cv.itemcget(self.views["repl"]["flat"].item, "state") != "hidden":
                for v in self.views.values(): v["flat"].draw(); v["portrait"].draw()
                if self.ss_on.get(): self.ss_frame_tick()
                self.mo_tick()
                self.bm_tick()
        except Exception:
            pass
        self.cv.after(20, self.tick)


FIELDS_BY = {f[0]: f for f in FIELDS}
