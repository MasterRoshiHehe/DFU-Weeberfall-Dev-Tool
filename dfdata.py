# dfdata.py - Daggerfall data for the Weeberfall editor: dropdown lists (from DFU source),
# game animation rates, vanilla file readers (TEXTURE.###, FACES.CIF/TFAC00I0.RCI, FLATS.CFG),
# a loose-file index, and the DynamicPortraits lookup rules.
import os
import re, struct
from pathlib import Path
from PIL import Image

# ---- rates (DFU 1.1.1 source) ----
STATIC_FLAT_FPS = 5          # DaggerfallBillboard.framesPerSecond default
MOBILE_IDLE_FPS = 1          # MobilePersonBillboard.IdleAnimSpeed (records 5, 15)
MOBILE_MOVE_FPS = 4          # MobilePersonBillboard.MoveAnimSpeed (records 0-4)
MOBILE_ARCHIVES = set(range(381, 400)) | set(range(451, 457))
PORTRAIT_FRAME_TIME = 0.20   # DynamicPortraits FrameTime
PORTRAIT_MAX_FRAMES = 100
FEEDBACK_DURATION = 1.5      # DynamicPortraits FeedbackDuration
ANGRY_REP, HAPPY_REP = -10, 40
CIF_CANDIDATES = ["CHLD00I0.RCI", "FACES.CIF", "TFAC00I0.RCI"]


def flat_fps(archive, record):
    if archive in MOBILE_ARCHIVES:
        return MOBILE_IDLE_FPS if record in (5, 15) else MOBILE_MOVE_FPS
    return STATIC_FLAT_FPS


BUILDING_TYPES = [(-1, "Any"), (0, "Alchemist"), (1, "House for sale"), (2, "Armorer"), (3, "Bank"), (4, "Town4"),
                  (5, "Bookseller"), (6, "Clothing store"), (7, "Furniture store"), (8, "Gem store"), (9, "General store"),
                  (10, "Library"), (11, "Guild hall"), (12, "Pawn shop"), (13, "Weapon smith"), (14, "Temple"),
                  (15, "Tavern"), (16, "Palace"), (17, "House1"), (18, "House2"), (19, "House3"), (20, "House4"),
                  (21, "House5"), (22, "House6"), (23, "Town23"), (24, "Ship")]
SOCIAL_GROUPS = [(-1, "None"), (0, "Commoners"), (1, "Merchants"), (2, "Scholars"), (3, "Nobility"), (4, "Underworld"),
                 (5, "SGroup5"), (6, "Supernatural beings"), (7, "Guild members")]
NAME_BANKS = [(0, "Breton"), (1, "Redguard"), (2, "Nord"), (3, "Dark Elf"), (4, "High Elf"), (5, "Wood Elf"),
              (6, "Khajiit"), (7, "Imperial"), (8, "Monster1"), (9, "Monster2"), (10, "Monster3")]
GENDERS = [(0, "Male"), (1, "Female")]
LOCATION_TYPES = [(-1, "Any"), (0, "0"), (1, "1")]   # NPCFR meaning not documented; values used in the repo
PRIORITIES = [10, 20, 69, 100, 101, 1000, 10000]
REGIONS = ["Alik'r Desert", "Dragontail Mountains", "Glenpoint Foothills", "Daggerfall Bluffs", "Yeorth Burrowland", "Dwynnen", "Ravennian Forest", "Devilrock", "Malekna Forest", "Isle of Balfiera", "Bantha", "Dak'fron", "Islands in the Western Iliac Bay", "Tamarilyn Point", "Lainlyn Cliffs", "Bjoulsae River", "Wrothgarian Mountains", "Daggerfall", "Glenpoint", "Betony", "Sentinel", "Anticlere", "Lainlyn", "Wayrest", "Gen Tem High Rock village", "Gen Rai Hammerfell village", "Orsinium Area", "Skeffington Wood", "Hammerfell bay coast", "Hammerfell sea coast", "High Rock bay coast", "High Rock sea coast", "Northmoor", "Menevia", "Alcaire", "Koegria", "Bhoriane", "Kambria", "Phrygias", "Urvaius", "Ykalon", "Daenia", "Shalgora", "Abibon-Gora", "Kairou", "Pothago", "Myrkwasa", "Ayasofya", "Tigonus", "Kozanset", "Satakalaam", "Totambu", "Mournoth", "Ephesus", "Santaki", "Antiphyllos", "Bergama", "Gavaudon", "Tulune", "Glenumbra Moors", "Ilessan Hills", "Cybiades"]

FACTIONS = [
    (1, 'Clavicus Vile'),
    (2, 'Mehrunes Dagon'),
    (3, 'Molag Bal'),
    (4, 'Hircine'),
    (5, 'Sanguine'),
    (6, 'Peryite'),
    (7, 'Malacath'),
    (8, 'Hermaeus Mora'),
    (9, 'Sheogorath'),
    (10, 'Boethiah'),
    (11, 'Namira'),
    (12, 'Meridia'),
    (13, 'Vaernima'),
    (14, 'Nocturnal'),
    (15, 'Mephala'),
    (16, 'Azura'),
    (17, 'Oblivion'),
    (21, 'Arkay'),
    (22, 'Zen'),
    (24, 'Mara'),
    (25, 'Ebonarm'),
    (26, 'Akatosh'),
    (27, 'Julianos'),
    (29, 'Dibella'),
    (33, 'Stendarr'),
    (35, 'Kynareth'),
    (36, 'The Temple of Kynareth'),
    (37, 'The Kynaran Order'),
    (40, 'The Mages Guild'),
    (41, 'The Fighters Guild'),
    (42, 'The Thieves Guild'),
    (60, 'The Academics'),
    (61, 'The Patricians'),
    (62, 'The Travelers League'),
    (63, 'The Mercenary Mages'),
    (64, 'The Isolationists'),
    (65, 'The Utility Mages'),
    (66, 'The Cabal'),
    (67, 'The Order of the Lamp'),
    (68, 'The Archmagister'),
    (69, 'The Guildmagister'),
    (70, 'The Master of Academia'),
    (71, 'The Master of Incunabula'),
    (72, 'The Master at Arms'),
    (73, 'The Palatinus'),
    (74, 'The Master of the Scry'),
    (76, 'The Master of Initiates'),
    (77, 'The Guildmaster'),
    (82, 'The Order of Arkay'),
    (83, 'The Knights of the Circle'),
    (84, 'The Resolution of Zen'),
    (85, 'The Knights of Iron'),
    (88, 'The Benevolence of Mara'),
    (89, 'The Maran Knights'),
    (90, 'The Citadel of Ebonarm'),
    (91, 'The Battlelords'),
    (92, 'The Akatosh Chantry'),
    (93, 'The Order of the Hour'),
    (94, 'The Schools of Julianos'),
    (95, 'The Knights Mentor'),
    (98, 'The House of Dibella'),
    (99, 'The Order of the Lily'),
    (106, 'The Temple of Stendarr'),
    (107, 'The Crusaders'),
    (108, 'The Dark Brotherhood'),
    (129, 'The Blades'),
    (150, 'The Vraseth'),
    (151, 'The Haarvenu'),
    (152, 'The Thrafey'),
    (153, 'The Lyrezi'),
    (154, 'The Montalion'),
    (155, 'The Khulari'),
    (156, 'The Garlythi'),
    (157, 'The Anthotis'),
    (158, 'The Selenu'),
    (194, 'People of Glenumbra Moors'),
    (195, 'Court of Glenumbra Moors'),
    (196, 'Glenumbra Moors'),
    (198, 'People of Balfiera'),
    (199, 'Isle of Balfiera'),
    (200, 'Dwynnen'),
    (201, 'Daggerfall'),
    (202, 'Glenpoint'),
    (203, 'Betony'),
    (204, 'Sentinel'),
    (205, 'Anticlere'),
    (206, 'Lainlyn'),
    (207, 'Wayrest'),
    (208, 'Northmoor'),
    (209, 'Menevia'),
    (210, 'Alcaire'),
    (211, 'Koegria'),
    (212, 'Bhoriane'),
    (213, 'Kambria'),
    (214, 'Phrygia'),
    (215, 'Urvaius'),
    (216, 'Ykalon'),
    (217, 'Daenia'),
    (218, 'Shalgora'),
    (219, 'Abibon Gora'),
    (220, 'Kairou'),
    (221, 'Pothago'),
    (222, 'Myrkwasa'),
    (223, 'Ayasofya'),
    (224, 'Tigonus'),
    (225, 'Kozanset'),
    (226, 'Satakalaam'),
    (227, 'Totambu'),
    (228, 'Mournoth'),
    (229, 'Ephesus'),
    (230, 'Santaki'),
    (231, 'Antiphyllos'),
    (232, 'Bergama'),
    (233, 'Gavaudon'),
    (234, 'Tulune'),
    (235, 'Ilessan Hills'),
    (236, 'Cybiades'),
    (240, 'Temple Missionaries'),
    (241, 'Teachers of Arkay'),
    (242, 'Random Noble'),
    (243, 'Teachers of Zen'),
    (244, 'Court of Balfiera'),
    (245, 'Teachers of Mara'),
    (246, 'Court of Lainlyn'),
    (247, 'Teachers of Akatosh'),
    (249, 'Teachers of Julianos'),
    (250, 'Teachers of Dibella'),
    (252, 'Teachers of Stendarr'),
    (254, 'Teachers of Kynareth'),
    (301, 'The Oracle'),
    (302, 'The Acolyte'),
    (303, 'Nulfaga'),
    (304, 'Skakmat'),
    (305, 'King of Worms'),
    (306, 'The Necromancers'),
    (350, 'The Septim Empire'),
    (351, 'The Great Knight'),
    (352, 'Lady Brisienna'),
    (353, 'The Underking'),
    (354, 'Agents of The Underking'),
    (355, 'Lord Harth'),
    (356, 'The Night Mother'),
    (357, 'Gortwog'),
    (358, 'Orsinium'),
    (359, 'Lord Plessington'),
    (360, 'Lord Kilbar'),
    (361, 'Chulmore Quill'),
    (362, 'The Quill Circus'),
    (363, 'Medora'),
    (364, 'King Gothryd'),
    (365, 'Queen Aubki'),
    (366, 'Mynisera'),
    (367, 'Lord Bridwell'),
    (368, 'The Knights of the Dragon'),
    (369, 'Popudax'),
    (370, 'Lord Coulder'),
    (371, 'Mobar'),
    (372, 'The Royal Guard'),
    (373, 'The Crow'),
    (374, 'Thyr Topfield'),
    (375, 'Lord Bertram Spode'),
    (376, 'Baltham Greyman'),
    (377, 'Lady Bridwell'),
    (378, 'Sylch Greenwood'),
    (379, 'Baron Shrike'),
    (380, 'Queen Akorithi'),
    (381, 'Prince Greklith'),
    (382, 'Prince Lhotun'),
    (383, 'Lord Vhosek'),
    (384, 'The Royal Guards'),
    (385, 'Charvek si'),
    (386, 'Lord Kavar'),
    (387, 'Lord Provlith'),
    (388, 'Thaik'),
    (389, 'Whitka'),
    (390, 'King Eadwyre'),
    (391, 'Queen Barenziah'),
    (392, 'Princess Elysana'),
    (393, 'Prince Helseth'),
    (394, 'Princess Morgiah'),
    (395, 'Lord Castellian'),
    (396, 'Karethys'),
    (397, 'Lord Darkworth'),
    (398, 'Lord Woodborne'),
    (399, 'The Squid'),
    (400, 'Lady Doryanna Flyte'),
    (401, 'Lord Auberon Flyte'),
    (402, 'Lord Quistley'),
    (403, 'Farrington'),
    (404, 'Lord Perwright'),
    (405, 'Baroness Dhemka'),
    (406, 'Lord Khane'),
    (407, 'Britsa'),
    (408, 'The Order of the Candle'),
    (409, 'The Knights of the Rose'),
    (410, 'The Knights of the Flame'),
    (411, 'The Host of the Horn'),
    (412, 'The Host of the True Horn'),
    (413, 'The Knights of the Owl'),
    (414, 'The Order of the Raven'),
    (415, 'The Knights of the Wheel'),
    (416, 'The Order of the Scarab'),
    (417, 'The Knights of the Hawk'),
    (418, 'The Order of the Cup'),
    (419, 'The Glenmoril Witches'),
    (420, 'The Dust Witches'),
    (421, 'The Witches of Devilrock'),
    (422, 'The Tamarilyn Witches'),
    (423, 'The Sisters of the Bluff'),
    (424, 'The Daughters of Wroth'),
    (425, 'The Skeffington Witches'),
    (426, 'The Witches of the Marsh'),
    (427, 'The Mountain Witches'),
    (428, 'The Daggerfall Witches'),
    (429, 'The Beldama'),
    (430, 'The Sisters of Kykos'),
    (431, 'The Tide Witches'),
    (432, 'The Witches of Alcaire'),
    (450, 'Generic Temple'),
    (453, 'Apothecaries of Arkay'),
    (454, 'Mixers of Arkay'),
    (455, 'Binders of Arkay'),
    (456, 'Summoners of Arkay'),
    (462, 'Apothecaries of Zen'),
    (463, 'Mixers of Zen'),
    (464, 'Summonists of Zen'),
    (468, 'Apothecaries of Mara'),
    (469, 'Mixers of Mara'),
    (470, 'Summoners of Mara'),
    (473, 'Apothecaries of Akatosh'),
    (474, 'Mixers of Akatosh'),
    (475, 'Summoners of Akatosh'),
    (480, 'Crafters of Julianos'),
    (481, 'Smiths of Julianos'),
    (482, 'Summoners of Julianos'),
    (485, 'Apothecaries of Dibella'),
    (487, 'Mixers of Dibella'),
    (488, 'Summoners of Dibella'),
    (490, 'Apothecaries of Stendarr'),
    (491, 'Mixers of Stendarr'),
    (492, 'Summoners of Stendarr'),
    (496, 'Enchanters of Kynareth'),
    (497, 'Spellsmiths of Kynareth'),
    (498, 'Summoners of Kynareth'),
    (499, 'Court of Wayrest'),
    (500, 'Cyndassa'),
    (501, 'Lady Northbridge'),
    (502, 'Wrothgaria'),
    (503, 'Court of Wrothgaria'),
    (504, 'People of Wrothgaria'),
    (505, 'Dragontail'),
    (506, 'Court of Dragontail'),
    (507, 'People of Dragontail'),
    (508, 'Alikra'),
    (509, 'Court of Alikra'),
    (510, 'The Merchants'),
    (511, 'The Bards'),
    (512, 'The Prostitutes'),
    (513, 'The Fey'),
    (514, 'Children'),
    (515, 'Dancers'),
    (516, 'Court of Dwynnen'),
    (517, 'People of Dwynnen'),
    (518, 'People of Daggerfall'),
    (519, 'Court of Betony'),
    (520, 'People of Betony'),
    (521, 'Court of Glenpoint'),
    (522, 'People of Glenpoint'),
    (523, 'People of Sentinel'),
    (524, 'People of Anticlere'),
    (525, 'People of Lainlyn'),
    (526, 'People of Wayrest'),
    (527, 'Court of Northmoor'),
    (528, 'People of Northmoor'),
    (529, 'Court of Menevia'),
    (530, 'People of Menevia'),
    (531, 'Court of Alcaire'),
    (532, 'People of Alcaire'),
    (533, 'Court of Koegria'),
    (534, 'People of Koegria'),
    (535, 'Court of Bhoriane'),
    (536, 'People of Bhoriane'),
    (537, 'Court of Kambria'),
    (538, 'People of Kambria'),
    (539, 'Court of Phrygia'),
    (540, 'People of Phrygia'),
    (541, 'Court of Urvaius'),
    (542, 'People of Urvaius'),
    (543, 'Court of Ykalon'),
    (544, 'People of Ykalon'),
    (545, 'Court of Daenia'),
    (546, 'People of Daenia'),
    (547, 'Court of Shalgora'),
    (548, 'People of Shalgora'),
    (549, 'Court of Abibon Gora'),
    (550, 'People of Abibon Gora'),
    (551, 'Court of Kairou'),
    (552, 'People of Kairou'),
    (553, 'Court of Pothago'),
    (554, 'People of Pothago'),
    (555, 'Court of Myrkwasa'),
    (556, 'People of Myrkwasa'),
    (557, 'Court of Ayasofya'),
    (558, 'People of Ayasofya'),
    (559, 'Court of Tigonus'),
    (560, 'People of Tigonus'),
    (561, 'Court of Kozanset'),
    (562, 'People of Kozanset'),
    (563, 'Court of Satakalaam'),
    (564, 'People of Satakalaam'),
    (565, 'Court of Totambu'),
    (566, 'People of Totambu'),
    (567, 'Court of Mournoth'),
    (568, 'People of Mournoth'),
    (569, 'Court of Ephesus'),
    (570, 'People of Ephesus'),
    (571, 'Court of Santaki'),
    (572, 'People of Santaki'),
    (573, 'Court of Antiphyllos'),
    (574, 'People of Antiphyllos'),
    (575, 'Court of Bergama'),
    (576, 'People of Bergama'),
    (577, 'Court of Gavaudon'),
    (578, 'People of Gavaudon'),
    (579, 'Court of Tulune'),
    (580, 'People of Tulune'),
    (581, 'Court of Ilessen Hills'),
    (582, 'People of Ilessen Hills'),
    (583, 'Court of Cybiades'),
    (584, 'People of Cybiades'),
    (590, 'People of Alikra'),
    (591, 'Dakfron'),
    (592, 'Court of Dakfron'),
    (593, 'People of Dakfron'),
    (595, 'Court of Daggerfall'),
    (596, 'Court of Sentinel'),
    (597, 'Court of Anticlere'),
    (598, 'Court of Orsinium'),
    (599, 'People of Orsinium'),
    (801, 'The Odylic Mages'),
    (802, 'The Crafters'),
    (803, 'The Shadow Trainers'),
    (804, 'The Shadow Schemers'),
    (805, 'The Shadow Appraisers'),
    (806, 'The Shadow Spies'),
    (807, 'Dark Slayers'),
    (810, 'Temple Treasurers'),
    (811, 'Temple Blessers'),
    (813, 'Temple Healers'),
    (839, 'Dark Trainers'),
    (840, 'Dark Mixers'),
    (841, 'Venom Masters'),
    (842, 'Dark Plotters'),
    (843, 'Dark Binders'),
    (844, 'Generic Knightly Order'),
    (845, 'Smiths'),
    (846, 'Questers'),
    (847, 'Healers'),
    (848, 'Seneschal'),
    (849, 'Fighter Trainers'),
    (850, 'Fighter Equippers'),
    (851, 'Fighter Questers'),
    (852, 'Random Ruler'),
    (853, 'Random Knight'),
    (977, 'Secret of Oblivion'),
]


def label(pairs, value):
    for v, n in pairs:
        if v == value: return f"{v} - {n}"
    return str(value)


def parse_label(text):
    """'11 - Guild hall' -> 11 ; '1300' -> 1300 ; '' -> None"""
    m = re.match(r"\s*(-?\d+)", str(text))
    return int(m.group(1)) if m else None


# ---- vanilla readers ----
class Arena2:
    """Reads vanilla images from a DAGGERFALL/arena2 folder. Missing folder -> every call returns None/[]."""

    def __init__(self, path):
        self.path = Path(path) if path else None
        self._names = {}
        if self.path and self.path.is_dir():
            self._names = {p.name.upper(): p for p in self.path.iterdir() if p.is_file()}
        self._pal = None; self._tex = {}; self._rci = {}; self._flats = None

    @property
    def ok(self): return bool(self._names)

    def file(self, name): return self._names.get(name.upper())

    def palette(self):
        if self._pal is None:
            p = self.file("ART_PAL.COL")
            if not p: return None
            b = p.read_bytes(); b = b[8:776] if len(b) == 776 else b[:768]
            self._pal = list(b) + [0] * (768 - len(b))
        return self._pal

    def _img(self, w, h, data, transparent0):
        im = Image.frombytes("P", (w, h), bytes(data)); im.putpalette(self.palette())
        im = im.convert("RGBA")
        if transparent0:
            a = Image.frombytes("L", (w, h), bytes(0 if v == 0 else 255 for v in data)); im.putalpha(a)
        return im

    def _texfile(self, archive):
        if archive in self._tex: return self._tex[archive]
        res = None; p = self.file(f"TEXTURE.{archive:03d}")
        if p and archive > 1 and self.palette():
            b = p.read_bytes(); n = struct.unpack_from("<h", b, 0)[0]; recs = []
            for r in range(n):
                rp = struct.unpack_from("<i", b, 26 + r * 20 + 2)[0]
                ox, oy, w, h, comp, size, doff, normal, fc, unk, sx, sy = struct.unpack_from("<hhhhHIIhHhhh", b, rp)
                recs.append(dict(pos=rp, w=w, h=h, comp=comp, doff=doff, frames=fc, sx=sx, sy=sy))
            res = (b, recs)
        self._tex[archive] = res
        return res

    def flat_frames(self, archive, record):
        """-> list of RGBA frames (vanilla), [] if unavailable."""
        t = self._texfile(archive)
        if not t: return []
        b, recs = t
        if record < 0 or record >= len(recs): return []
        r = recs[record]; out = []
        for f in range(r["frames"]):
            try: out.append(self._img(r["w"], r["h"], self._decode(b, r, f), True))
            except Exception: break
        return out

    def flat_size(self, archive, record):
        """In-game billboard size of a vanilla flat (TEXTURE header size + scale, like MeshReader.GetBillboardMesh), or None."""
        t = self._texfile(archive)
        if not t or record < 0 or record >= len(t[1]): return None
        r = t[1][record]; w, h = r["w"], r["h"]
        return w + int(w * (r["sx"] / 256)), h + int(h * (r["sy"] / 256))

    def flat_scale(self, archive, record):
        t = self._texfile(archive)
        if not t or record >= len(t[1]): return (0, 0)
        return t[1][record]["sx"], t[1][record]["sy"]

    @staticmethod
    def _decode(b, r, frame):
        w, h = r["w"], r["h"]; data = bytearray(w * h); pos = r["pos"] + r["doff"]
        if r["comp"] in (0x1108, 0x0108):                       # RecordRle / ImageRle
            hp = pos + h * frame * 4; dst = 0
            for i in range(h):
                off, enc = struct.unpack_from("<hH", b, hp + i * 4); p = r["pos"] + off
                if enc == 0x8000:
                    width = struct.unpack_from("<H", b, p)[0]; p += 2; x = 0
                    while x < width:
                        probe = struct.unpack_from("<h", b, p)[0]; p += 2
                        if probe < 0:
                            data[dst:dst - probe] = bytes([b[p]]) * -probe; p += 1; dst -= probe; x -= probe
                        elif probe > 0:
                            data[dst:dst + probe] = b[p:p + probe]; p += probe; dst += probe; x += probe
                else:
                    data[dst:dst + w] = b[p:p + w]; dst += w
        elif r["frames"] == 1:                                   # uncompressed, rows of 256
            for y in range(h): data[y * w:(y + 1) * w] = b[pos + y * 256: pos + y * 256 + w]
        else:                                                    # uncompressed multi-frame (skip/copy runs)
            fo = struct.unpack_from("<i", b, pos + frame * 4)[0]; p = pos + fo
            cx, cy = struct.unpack_from("<hh", b, p); p += 4; dst = 0
            for y in range(cy):
                x = 0
                while x < cx:
                    skip = b[p]; p += 1; dst += skip; x += skip
                    run = b[p]; p += 1; data[dst:dst + run] = b[p:p + run]; p += run; dst += run; x += run
        return bytes(data[:w * h])

    def portrait(self, cif, record):
        """Vanilla 64x64 face from FACES.CIF / TFAC00I0.RCI / CHLD00I0.RCI, or None."""
        if cif not in self._rci:
            p = self.file(cif); self._rci[cif] = p.read_bytes() if p else None
        b = self._rci[cif]
        if not b or not self.palette() or record < 0 or (record + 1) * 4096 > len(b): return None
        return self._img(64, 64, b[record * 4096:(record + 1) * 4096], False)

    def face_index(self, archive, record):
        """FLATS.CFG faceIndex (record in TFAC00I0.RCI) for a flat, or None."""
        if self._flats is None:
            self._flats = {}; p = self.file("FLATS.CFG")
            if p:
                for block in re.split(r"\r?\n\s*\r?\n", p.read_text("latin-1")):
                    ls = [l.strip() for l in block.strip().splitlines()]
                    try:
                        a, r = (int(x) for x in ls[0].split()[:2]); self._flats[(a, r)] = (ls[1], int(re.match(r"-?\d+", ls[5]).group()), ls[2])
                    except Exception: pass
        v = self._flats.get((archive, record))
        return v[1] if v else None

    def caption(self, archive, record):
        self.face_index(0, 0); v = self._flats.get((archive, record)); return v[0] if v else ""

    def flat_gender(self, archive, record):
        """FLATS.CFG gender of a vanilla flat: 0 male, 1 female (GENDERS), None if unknown ("1"/"2", "?" = ChildGard censored)."""
        self.face_index(0, 0); v = self._flats.get((archive, record))
        g = v[2].strip().lstrip("?").strip() if v and len(v) > 2 else ""
        return {"1": 0, "2": 1}.get(g[:1])


# ---- loose / mod files ----
def read_xml_scale(path):
    """scaleX/scaleY from a DFU texture-replacement XML (TextureReplacement.SetBillboardScale). -> (sx, sy) or None."""
    try:
        import xml.etree.ElementTree as ET
        root = ET.parse(str(path)).getroot()
        def num(tag):
            e = root.find(tag)
            return float(e.text.strip()) if e is not None and e.text and e.text.strip() else None
        sx, sy = num("scaleX"), num("scaleY")
        if sx is None and sy is None: return None
        return (sx if sx is not None else 1.0, sy if sy is not None else 1.0)
    except Exception:
        return None


class AssetIndex:
    """Finds loose PNG/WAV/JSON by name (case-insensitive, no extension). Earlier roots win (StreamingAssets first,
    like DynamicPortraits' loose-file priority)."""

    EXTS = (".png", ".wav", ".json", ".xml")
    SKIP_DIRS = {"_replaced", "backups", ".git", "graphify-out", "builds~", "modbuilds", "__pycache__"}

    def __init__(self, roots):
        self.files = {}
        self.roots = []
        for root in roots:
            root = Path(root) if root else None
            if not root or not root.is_dir(): continue
            self.roots.append(root)
            # os.scandir keeps each entry's type from the directory listing (no extra stat per file: much faster on
            # Windows than Path.rglob + is_file for tens of thousands of files)
            stack = [str(root)]
            while stack:
                d = stack.pop()
                try: it = os.scandir(d)
                except OSError: continue
                with it:
                    for e in it:
                        try:
                            if e.is_dir(follow_symlinks=False):
                                if e.name.lower() not in self.SKIP_DIRS: stack.append(e.path)
                                continue
                            stem, dot, ext = e.name.rpartition(".")
                            ext = "." + ext.lower() if dot else ""
                            if ext in self.EXTS and stem: self.files.setdefault((stem.lower(), ext), Path(e.path))
                        except OSError: pass

    def get(self, name, ext=".png"): return self.files.get((name.lower(), ext))

    def added(self, paths):
        """Files just written into the FIRST root (the Weeberfall mod): they win, like after a rescan."""
        for p in paths:
            p = Path(p); self.files[(p.stem.lower(), p.suffix.lower())] = p

    def removed(self, paths):
        """Files just deleted: drop them; a same-named file in a later root shows again (looked up in those roots)."""
        for p in paths:
            p = Path(p); key = (p.stem.lower(), p.suffix.lower())
            if self.files.get(key) and Path(self.files[key]) == p:
                del self.files[key]
                for r in self.roots:
                    hit = next(iter(r.rglob(p.name)), None) if r != p.parent else None
                    if hit and hit.is_file() and hit != p: self.files[key] = hit; break

    def frames(self, name):
        """name-0, name-1, ... until a gap (max 100) -> list of paths."""
        out = []
        for f in range(PORTRAIT_MAX_FRAMES):
            p = self.get(f"{name}-{f}")
            if not p: break
            out.append(p)
        return out

    def flat_frames(self, archive, record):
        return self.frames(f"{archive:03d}_{record}")


CEN = "_Cen"        # censored twin of a texture: <stem>_Cen-<frame>.png next to <stem>-<frame>.png (Weeberfall DE, exact case)
_PORTRAIT_PREFIXES = ("chld00i0.rci_", "faces.cif_", "tfac00i0.rci_")


def is_portrait_name(stem):
    return stem.lower().startswith(_PORTRAIT_PREFIXES)


class CensoredIndex:
    """AssetIndex view that shows what Weeberfall DE loads with Censored on (sprites and/or portraits):
    <stem>_Cen-0 exists -> only the _Cen chain (frame N missing = chain ends, never the uncensored frame);
    no _Cen-0 -> the normal file. _Low portraits: only <stem>_Low.._Cen counts; without it the Lower part is missing,
    so the portrait stays Upper. Other portrait variants (_Ang, _Hap, _Win, _Grt ...) without their own _Cen are missing
    when the base portrait <cif>_<id>_Cen exists (rule agreed with Weeberfall DE's WeeberfallCensor script). Sounds are shared."""

    def __init__(self, base, sprites=False, portraits=False):
        self.base, self.sprites, self.portraits = base, sprites, portraits
        self.files = base.files

    def on_for(self, stem):
        return self.portraits if is_portrait_name(stem) else self.sprites

    def get(self, name, ext=".png"):
        if ext not in (".png", ".json") or CEN.lower() in name.lower():
            return self.base.get(name, ext)
        stem, sep, frame = name.rpartition("-")
        if not sep or not frame.isdigit() or not self.on_for(stem):
            return self.base.get(name, ext)
        if self.base.get(f"{stem}{CEN}-0"):
            return self.base.get(f"{stem}{CEN}-{frame}", ext)
        if is_portrait_name(stem):
            if "_low" in stem.lower(): return None                  # _Low is strict: no _Low_Cen = no Lower
            m = re.match(r"^(.+?\.(?:rci|cif)_\d+)(.+)$", stem, re.I)
            if m and self.base.get(f"{m.group(1)}{CEN}-0"): return None   # censored NPC: no uncensored mood/reaction frames
        return self.base.get(name, ext)

    def frames(self, name):
        out = []
        for f in range(PORTRAIT_MAX_FRAMES):
            p = self.get(f"{name}-{f}")
            if not p: break
            out.append(p)
        return out

    def flat_frames(self, archive, record):
        return self.frames(f"{archive:03d}_{record}")


def trash_many(paths):
    """Several files to the Recycle Bin in one Windows call (one SHFileOperation instead of one per file)."""
    paths = [Path(p) for p in paths if Path(p).exists()]
    if not paths: return
    if os.name != "nt" or len(paths) == 1:
        for p in paths: trash(p)
        return
    import ctypes
    from ctypes import wintypes

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR),
                    ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_uint16), ("fAnyOperationsAborted", wintypes.BOOL),
                    ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]
    op = SHFILEOPSTRUCTW(None, 3, "\0".join(str(p.resolve()) for p in paths) + "\0\0", None, 0x0040 | 0x0010 | 0x0004 | 0x0400, False, None, None)
    r = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    left = [p for p in paths if p.exists()]
    if r != 0 or left: raise OSError(f"Could not move {len(left) or len(paths)} file(s) to the Recycle Bin (code {r})")


def trash(path):
    """Send a file or folder to the Windows Recycle Bin (undo with Restore there); elsewhere delete it.
    The tool makes no backup copies of its own."""
    path = Path(path)
    if not path.exists(): return
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        class SHFILEOPSTRUCTW(ctypes.Structure):
            _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR),
                        ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_uint16), ("fAnyOperationsAborted", wintypes.BOOL),
                        ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]
        op = SHFILEOPSTRUCTW(None, 3, str(path.resolve()) + "\0\0", None, 0x0040 | 0x0010 | 0x0004 | 0x0400, False, None, None)
        r = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))   # FO_DELETE, ALLOWUNDO|NOCONFIRMATION|SILENT|NOERRORUI
        if r != 0 or path.exists(): raise OSError(f"Could not move {path.name} to the Recycle Bin (code {r})")
        return
    import shutil
    shutil.rmtree(path) if path.is_dir() else path.unlink()


def open_rgba(p):
    try:
        with Image.open(p) as im: return im.convert("RGBA")
    except Exception: return None


# ---- DynamicPortraits rules ----
def dp_name(cif, rec, low="", mood="", ovl="", result=""):
    return f"{cif}_{rec}{low}{mood}{ovl}{result}"


def target_mood(mood, result):
    if result == "_Win": return "" if mood == "_Ang" else "_Hap"
    return "" if mood == "_Hap" else "_Ang"


class PortraitResolver:
    """Mirrors DynamicPortraitsMain.cs: idle strategies, reactions, greeting, overlays, sounds, loopFrames."""

    def __init__(self, index, arena2):
        self.ix, self.a2 = index, arena2

    def determine_cif(self, rec):
        for cif in CIF_CANDIDATES:
            if self.ix.get(f"{cif}_{rec}-0"): return cif
        return None

    def idle(self, rec, low, mood, vanilla_cif="TFAC00I0.RCI"):
        """-> (frames[list of PIL], source text, cif)"""
        strategies = ["_Low" + mood, "_Low", mood, ""] if low else [mood, ""]
        seen = []
        for suffix in strategies:
            if suffix in seen: continue
            seen.append(suffix)
            for cif in CIF_CANDIDATES:
                paths = self.ix.frames(f"{cif}_{rec}{suffix}")
                if paths:
                    frames = [open_rgba(p) for p in paths]
                    cfg = self.ix.get(f"{cif}_{rec}{suffix}-0", ".json")
                    note = ""
                    if cfg:
                        try:
                            import json
                            lf = json.loads(cfg.read_text("utf-8-sig")).get("loopFrames") or []
                            sel = [frames[i] for i in lf if 0 <= i < len(frames)]
                            if sel: frames, note = sel, f", loopFrames {lf}"
                        except Exception: note = ", loopFrames json unreadable"
                    cen = "_Cen" if "_cen-" in Path(paths[0]).name.lower() else ""
                    return frames, f"{cif}_{rec}{suffix}{cen} ({len(paths)} fr{note})", cif
        v = self.a2.portrait(vanilla_cif, rec) if rec is not None and rec < 1000 else None
        if v: return [v], f"vanilla {vanilla_cif} #{rec}", None
        return [], "no portrait found", None

    def reaction(self, rec, low, mood, result):
        """result '_Win' / '_Los' -> (frames, overlay frames, sound path, duration, text)"""
        cif = self.determine_cif(rec) or "TFAC00I0.RCI"; mode = "_Low" if low else ""; tm = target_mood(mood, result)
        n1 = dp_name(cif, rec, mode, mood, "", result); paths = self.ix.frames(n1); src = n1
        if not paths:
            n2 = dp_name(cif, rec, mode, tm, "", ""); src = n2
            paths = self.ix.frames(n2)
        ovl = self.ix.frames(dp_name(cif, rec, mode, mood, "_Ovl", result)) or self.ix.frames("Ovl_Win" if result == "_Win" else "Ovl_Los")
        snd = None
        for n in ([dp_name(cif, rec, "_Low", mood, "", result)] if low else []) + [dp_name(cif, rec, "", mood, "", result)] + \
                 ([dp_name(cif, rec, "_Low", tm)] if low else []) + [dp_name(cif, rec, "", tm), "Ovl_Win" if result == "_Win" else "Ovl_Los"]:
            snd = self.ix.get(n, ".wav")
            if snd: break
        return [open_rgba(p) for p in paths], [open_rgba(p) for p in ovl], snd, src

    def greeting(self, rec, low, mood):
        cif = self.determine_cif(rec) or "TFAC00I0.RCI"
        cands = ([dp_name(cif, rec, "_Low", mood, "", "_Grt"), dp_name(cif, rec, "_Low", "", "", "_Grt")] if low else []) + \
                [dp_name(cif, rec, "", mood, "", "_Grt"), dp_name(cif, rec, "", "", "", "_Grt")] + \
                ([dp_name(cif, rec, "_Low", mood), dp_name(cif, rec, "_Low")] if low else []) + [dp_name(cif, rec, "", mood), dp_name(cif, rec)]
        snd, played = None, ""
        for n in cands:
            snd = self.ix.get(n, ".wav")
            if snd: played = n; break
        ideal = dp_name(cif, rec, "_Low" if low else "", mood, "", "_Grt"); paths = self.ix.frames(ideal); vis = ideal
        if not paths and played:
            if not ((low and "_Low" not in played) or (mood and mood not in played)):
                vis = played if played.endswith("_Grt") else played + "_Grt"; paths = self.ix.frames(vis)
        ovl = []
        if paths:
            base = vis[:vis.rfind("_Grt")]; ovl = self.ix.frames(base + "_Ovl_Grt")
        return [open_rgba(p) for p in paths], [open_rgba(p) for p in ovl], snd, vis if paths else "(no greeting frames)"

    def coverage(self, rec):
        """Which of the DynamicPortraits files exist for this portrait id -> list of (name, kind, found)."""
        cif = self.determine_cif(rec) or "TFAC00I0.RCI"; out = []
        for low in ("", "_Low"):
            for mood in ("", "_Hap", "_Ang"):
                for res in ("", "_Grt", "_Win", "_Los"):
                    n = dp_name(cif, rec, low, mood, "", res)
                    out.append((n, len(self.ix.frames(n)), bool(self.ix.get(n, ".wav"))))
        return out


def wav_seconds(p):
    try:
        import dfmod_pack
        ch, rate, pcm = dfmod_pack.read_wav(Path(p), normalize=False); return len(pcm) / ch / rate
    except Exception: return 0.0
