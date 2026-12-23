"""Body scan: anime detectors find breasts / butt / crotch boxes (-> body mask), a booru tagger gives breast / butt size
(-> NpcTags "Breasts:<Size>" / "Butt:<Size>"). Models and settings from tools/body-scan/MODELS.md (tested 2026-12-23).
The models are downloaded on first use into a models folder next to the exe (never bundled: booru_yolo has no licence
for redistribution) and checked by size + sha256. onnxruntime runs them on the CPU.
"""
import csv, hashlib, os, urllib.request
from pathlib import Path
from PIL import Image

HF = "https://huggingface.co/"
MODELS = {
    "parts": dict(url=HF + "deepghs/booru_yolo/resolve/main/yolov8m_as03/model.onnx", size=103500523,
                  sha="de7b43b1ce1156c1b1ca41dceb2af8615f24c93bd6fca5e90fbead31e60fa1f4", file="booru_yolo_yolov8m_as03.onnx"),
    "crotch": dict(url=HF + "deepghs/anime_censor_detection/resolve/main/censor_detect_v1.0_s/model.onnx", size=44586353,
                   sha="2c2524824d7d320c5619a0a73702a2e2186f619067c823d211e94f7cfe489cba", file="censor_detect_v1.0_s.onnx"),
    "tagger": dict(url=HF + "SmilingWolf/wd-vit-tagger-v3/resolve/main/model.onnx", size=378536310,
                   sha="35f23693620b668f4d53fd3c62bf65e40af739bc52c7eb0fbc49258b58d065b6", file="wd-vit-tagger-v3.onnx"),
    "tags": dict(url=HF + "SmilingWolf/wd-vit-tagger-v3/resolve/main/selected_tags.csv", size=308468,
                 sha="298633d94d0031d2081c0893f29c82eab7f0df00b08483ba8f29d1e979441217", file="wd-vit-tagger-v3-selected_tags.csv"),
}
LABELS = {
    "parts": ["head", "bust", "boob", "shld", "sideb", "belly", "nopan", "butt", "ass", "split", "sprd", "vsplt", "vsprd", "hip",
              "wing", "feral", "hdrago", "hpony", "hfox", "hrabb", "hcat", "hbear", "jacko", "jackx", "hhorse", "hbird"],
    "crotch": ["nipple_f", "penis", "pussy"],
}
MAP = {"bust": "Breasts", "boob": "Breasts", "sideb": "Breasts", "butt": "Butt", "ass": "Butt",
       "nopan": "Crotch", "split": "Crotch", "sprd": "Crotch", "vsplt": "Crotch", "vsprd": "Crotch",
       "pussy": "Crotch", "penis": "Crotch"}
THRESH = {"parts": {"Breasts": 0.2, "Butt": 0.2, "Crotch": 0.2}, "crotch": {"Crotch": 0.5}}
PAD = 0.30          # white border on every side, as a share of the width (close-up Lowers need it: 45 vs 35 of 55)
# User 12-23: few, simple tag words (CM dialogue keys on them): Small / Medium / Large / Huge; Normal / Big.
BREASTS = [("flat_chest", "Small"), ("small_breasts", "Small"), ("medium_breasts", "Medium"), ("large_breasts", "Large"),
           ("huge_breasts", "Huge"), ("gigantic_breasts", "Huge")]
SIZE_TAGS = [t for t, _ in BREASTS] + ["huge_ass", "wide_hips", "thick_thighs", "1boy", "1girl"]
# Clothing per part (tools/body-scan/cloth.py, tested on 55 images 12-23; provisional, threshold 0.35) -> the editor's
# PortraitTags states. "Bare" there is the editor's "Not clothed". Skimpy is the weak spot (bikini/bra often read Clothed).
CLOTH_T = 0.35
CLOTH_TAGS = ["nipples", "underwear", "panties", "bikini", "nude", "open_clothes", "pussy", "bra", "completely_nude",
              "see-through", "sideboob", "underboob", "no_panties", "bottomless", "topless", "breasts_out", "lingerie",
              "revealing_clothes", "covering_privates", "areola_slip", "covering_breasts", "pasties", "nipple_slip",
              "covering_crotch", "panty_peek", "pussy_peek", "naked_cloak", "ass", "thong"]
# Outfit look tags (editor record panel "Outfit"), guessed from the sprite + Up portraits of one NPC version
ARMOUR_TAGS = ["armor", "plate_armor", "breastplate", "bikini_armor", "armored_dress", "pauldrons", "shoulder_armor", "gauntlets",
               "japanese_armor"]
OUTFIT_TAGS = ARMOUR_TAGS + ["leather", "dress", "robe", "tunic", "skirt", "shirt", "pants", "loincloth", "bikini", "harem_outfit",
                             "revealing_clothes", "cleavage", "midriff", "underboob", "sideboob", "pelvic_curtain", "torn_clothes",
                             "one_breast_out", "breasts_out", "topless", "bottomless", "nude", "completely_nude"]
SCORE_TAGS = list(dict.fromkeys(SIZE_TAGS + CLOTH_TAGS + OUTFIT_TAGS))
OUTFIT_T = 0.35
BARE = "Not clothed"


# Models we may share (Apache-2.0: the tagger) also sit on this repo's "models-1" GitHub release (made once by CI, with the
# licence), tried before huggingface.co; that release's DfmodPacker-models.zip unpacked next to the exe (its models folder) works too.
# booru_yolo has no licence, so it (and the crotch detector, licence unchecked) only ever comes from huggingface.co.
GH_MODELS = "https://github.com/MasterRoshiHehe/DFU-Weeberfall-Dev-Tool/releases/download/models-1/"
SHARED = ("tagger", "tags")


def urls(key):
    m = MODELS[key]
    return ([GH_MODELS + m["file"]] if key in SHARED else []) + [m["url"]]


def host(key):
    return "GitHub" if key in SHARED else "huggingface.co"


def model_dir():
    """The models folder next to the exe (or next to the source files when run from source). User 12-23: never AppData."""
    import sys
    base = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
    return base / "models"


def find(key):
    m = MODELS[key]; p = model_dir() / m["file"]
    try:
        if p.is_file() and p.stat().st_size == m["size"]: return p
    except OSError: pass
    return None


def model_path(key):
    return find(key) or model_dir() / MODELS[key]["file"]


def have(key):
    return find(key) is not None


def missing(keys):
    return [k for k in keys if not have(k)]


def download(key, progress=None, cancel=None):
    """Fetch one model file (GitHub release first for the shareable ones, then huggingface.co) into a .part file, then
    size + sha256 check and rename. progress(done_bytes, total_bytes); cancel() -> True stops it. Raises on failure."""
    m = MODELS[key]; dst = model_dir() / m["file"]; dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_name(dst.name + ".part"); err = None
    for url in urls(key):
        h = hashlib.sha256(); done = 0
        req = urllib.request.Request(url, headers={"User-Agent": "DfmodPacker"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r, open(part, "wb") as f:
                while True:
                    if cancel and cancel(): raise InterruptedError("stopped")
                    b = r.read(1 << 20)
                    if not b: break
                    f.write(b); h.update(b); done += len(b)
                    if progress: progress(done, m["size"])
            if done != m["size"]: raise IOError(f"{m['file']}: got {done} bytes, expected {m['size']}")
            if h.hexdigest() != m["sha"]: raise IOError(f"{m['file']}: checksum does not match (download damaged?)")
            part.replace(dst)
            return dst
        except InterruptedError:
            raise
        except Exception as ex:
            err = ex                     # try the next source
        finally:
            if part.exists():
                try: part.unlink()
                except OSError: pass
    raise err or IOError(f"{m['file']}: no download source")


class Scanner:
    """Lazy ONNX sessions. detect(rgba) -> [(part, score, (x0, y0, x1, y1))]; sizes(rgba) -> (breast size or None,
    butt size or None, scores)."""

    def __init__(self, thresh=None, pad=True):
        """thresh: {"Breasts": 0.2, "Butt": 0.2, "Crotch": 0.5} overrides (Crotch is the censor model's threshold);
        pad: the 30% white border trick (on = more hits on close-ups)."""
        import onnxruntime as ort   # in the exe; a clear error if missing
        self.ort = ort; self._s = {}; self._tags = None; self.pad = pad
        self.th = {"parts": dict(THRESH["parts"]), "crotch": dict(THRESH["crotch"])}
        for k, v in (thresh or {}).items():
            if k == "Crotch": self.th["crotch"]["Crotch"] = float(v)
            elif k in self.th["parts"]: self.th["parts"][k] = float(v)

    def sess(self, key):
        if key not in self._s:
            o = self.ort.SessionOptions(); o.log_severity_level = 3
            self._s[key] = self.ort.InferenceSession(str(model_path(key)), o, providers=["CPUExecutionProvider"])
        return self._s[key]

    @staticmethod
    def on_white(im):
        bg = Image.new("RGB", im.size, (255, 255, 255)); bg.paste(im, mask=im.getchannel("A")); return bg

    def _yolo(self, key, rgb):
        import numpy as np
        s = self.sess(key); lab = LABELS[key]; th = self.th[key]
        w, h = rgb.size; r = 640 / max(w, h); nw, nh = max(1, int(w * r)), max(1, int(h * r))
        lb = Image.new("RGB", (640, 640), (114, 114, 114)); ox, oy = (640 - nw) // 2, (640 - nh) // 2
        lb.paste(rgb.resize((nw, nh), Image.BILINEAR), (ox, oy))
        x = np.asarray(lb, dtype=np.float32).transpose(2, 0, 1)[None] / 255.0
        p = s.run(None, {s.get_inputs()[0].name: x})[0][0].T
        sc = p[:, 4:]; cl = sc.argmax(1); cf = sc.max(1); out = []
        for i in np.argsort(-cf)[:300]:
            part = MAP.get(lab[cl[i]]) if cl[i] < len(lab) else None
            if not part or part not in th or cf[i] < th[part]: continue
            cx, cy, bw, bh = (float(v) for v in p[i, :4])
            b = ((cx - bw / 2 - ox) / r, (cy - bh / 2 - oy) / r, (cx + bw / 2 - ox) / r, (cy + bh / 2 - oy) / r)
            if any(o[0] == part and iou(o[2], b) > 0.5 for o in out): continue
            out.append((part, float(cf[i]), b))
        return out

    def detect(self, im):
        """Boxes in the image's own pixels (padding removed, clipped to the image)."""
        im = im.convert("RGBA"); w, h = im.size; P = int(round(w * PAD)) if self.pad else 0
        pad = Image.new("RGB", (w + 2 * P, h + 2 * P), (255, 255, 255)); pad.paste(self.on_white(im), (P, P))
        out = []
        for key in ("parts", "crotch"):
            for part, s, (x0, y0, x1, y1) in self._yolo(key, pad):
                b = (max(0, x0 - P), max(0, y0 - P), min(w, x1 - P), min(h, y1 - P))
                if b[2] - b[0] >= 1 and b[3] - b[1] >= 1 and not any(o[0] == part and iou(o[2], b) > 0.5 for o in out):
                    out.append((part, s, b))
        return out

    def tags(self):
        if self._tags is None:
            with open(model_path("tags"), encoding="utf-8") as f:
                self._tags = [row["name"] for row in csv.DictReader(f)]
        return self._tags

    def scores(self, im):
        import numpy as np
        s = self.sess("tagger"); im = im.convert("RGBA"); w, h = im.size; S = max(w, h)
        bg = Image.new("RGB", (S, S), (255, 255, 255)); bg.paste(self.on_white(im), ((S - w) // 2, (S - h) // 2))
        x = np.asarray(bg.resize((448, 448), Image.BICUBIC), dtype=np.float32)[:, :, ::-1][None]
        p = s.run(None, {s.get_inputs()[0].name: np.ascontiguousarray(x)})[0][0]
        names = self.tags()
        return {t: float(p[names.index(t)]) for t in SCORE_TAGS if t in names}


def sizes_from(scores_list):
    """Highest-scoring sizes over several images of one NPC -> (breast size or None (male), butt size)."""
    if not scores_list: return None, None
    best = {t: max(s.get(t, 0.0) for s in scores_list) for t in SIZE_TAGS}
    male = best.get("1boy", 0) > 0.5 and max(best.get(t, 0) for t, _ in BREASTS[1:]) < 0.3
    if male: return None, None
    tag, name = max(BREASTS, key=lambda b: best.get(b[0], 0))
    butt = "Big" if best.get("huge_ass", 0) > 0.3 or best.get("wide_hips", 0) > 0.35 or best.get("thick_thighs", 0) > 0.5 else "Normal"
    return name, butt


def _g(v, *ks):
    return max(v.get(k, 0.0) for k in ks)


def outfit_from(scores_list):
    """Best tagger scores over the sprite + Up portraits of one NPC version -> Outfit look tags (only the keys it can tell):
    {"Type": Armour|Leather|Clothing|None, "Exposure": Full|Partial|Bikini, "Quality": "Ragged", "Garment": ..., "Exposed": [...]}.
    Rough: armour/nude/bikini are the reliable reads; Fine/Common quality can't be told."""
    if not scores_list: return {}
    v = {t: max(s.get(t, 0.0) for s in scores_list) for t in OUTFIT_TAGS}
    T = OUTFIT_T; g = lambda *ts: max(v.get(t, 0.0) for t in ts)
    out = {}
    if g("completely_nude") > 0.5 or g("nude") > 0.6: out["Type"] = "None"
    elif g(*ARMOUR_TAGS) > T: out["Type"] = "Leather" if g("leather") > T and g("plate_armor", "breastplate", "armor") < 0.5 else "Armour"
    else: out["Type"] = "Clothing"
    if out["Type"] != "None":
        if g("bikini_armor", "bikini", "harem_outfit") > T: out["Exposure"] = "Bikini"
        elif g("revealing_clothes", "underboob", "sideboob", "pelvic_curtain", "midriff") > T or g("cleavage") > 0.6: out["Exposure"] = "Partial"
        else: out["Exposure"] = "Full"
        if g("torn_clothes") > T: out["Quality"] = "Ragged"
    if out["Type"] == "Clothing":
        best = max((("Dress", g("dress")), ("Robe", g("robe")), ("Tunic", g("tunic")), ("Skirt", g("skirt")),
                    ("Shirt+Trousers", min(g("shirt"), g("pants"))), ("Wrap", g("loincloth"))), key=lambda t: t[1])
        if best[1] > T: out["Garment"] = best[0]
    bare = []
    if out["Type"] != "None":
        if g("one_breast_out") > T: bare.append("Breasts:One")
        elif g("breasts_out", "topless") > T: bare.append("Breasts:Both")
        if g("bottomless") > T: bare.append("Crotch")
    if bare: out["Exposed"] = bare
    return out


def cloth_from(v):
    """Tagger scores of one image -> {"Breasts": state, "Butt": state, "Crotch": state} (Clothed / Skimpy / Exposed /
    Not clothed / Covering)."""
    T = CLOTH_T
    if _g(v, "covering_breasts", "covering_privates") > T: br = "Covering"
    elif _g(v, "breasts_out", "naked_cloak") > T or (_g(v, "open_clothes") > T and _g(v, "nipples") > T): br = "Exposed"
    elif _g(v, "topless", "nude", "completely_nude") > T or _g(v, "nipples") > 0.5: br = BARE
    elif _g(v, "areola_slip", "nipple_slip", "underboob", "sideboob", "pasties", "see-through", "revealing_clothes", "bikini",
            "lingerie", "bra") > T: br = "Skimpy"
    else: br = "Clothed"
    if _g(v, "covering_crotch") > T: cr = "Covering"
    elif _g(v, "pussy_peek") > T: cr = "Exposed"
    elif _g(v, "pussy", "bottomless", "completely_nude", "no_panties") > T: cr = BARE
    elif _g(v, "panties", "underwear", "lingerie", "thong", "panty_peek", "bikini") > T: cr = "Skimpy"
    else: cr = "Clothed"
    if _g(v, "bottomless", "nude", "completely_nude", "no_panties") > T: bu = BARE
    elif _g(v, "thong", "panties", "bikini", "underwear") > T: bu = "Skimpy"
    else: bu = "Clothed"
    return {"Breasts": br, "Butt": bu, "Crotch": cr}


def iou(a, b):
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0])); iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1])); i = ix * iy
    return i / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - i + 1e-9)
