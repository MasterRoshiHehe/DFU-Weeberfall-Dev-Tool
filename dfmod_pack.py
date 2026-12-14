#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["UnityPy>=1.20", "numpy", "pillow"]
# ///
"""
dfmod_pack.py - build a Daggerfall Unity .dfmod (Unity 2019.4 AssetBundle) WITHOUT Unity.

Reads a <Mod>.dfmod.json (same file Mod Builder uses) and writes
  <out>/StandaloneWindows/<name>.dfmod   (and OSX / Linux64 if asked)

Supported files in "Files":  .png (-> Texture2D, RGBA32, like the 2dSpriteDefault preset)
                             .wav (-> AudioClip, uncompressed PCM in an FMOD FSB5 container, peak-normalized like Unity's default)
                             .txt .json .xml .bytes .csv .html .htm .yaml .fnt (-> TextAsset)
                             .cs  (-> <name>.cs.txt TextAsset, compiled by DFU at runtime, like Mod Builder)
Not supported (use Unity Mod Builder): .ogg/.mp3, prefabs, models, materials, .asset, precompiled dll build.

Usage:
  pip install UnityPy numpy pillow
  python dfmod_pack.py "D:\\...\\Assets\\Game\\Mods\\MyMod\\MyMod.dfmod.json" [--out DIR] [--targets win,osx,linux]
  python dfmod_pack.py --all "D:\\...\\Assets\\Game\\Mods"           # every *.dfmod.json below
  python dfmod_pack.py --write-metas "D:\\...\\Assets\\Game\\Mods\\MyMod"  # 2dSpriteDefault .meta for PNGs lacking one
"""
import argparse, copy, hashlib, json, struct, sys, uuid
from pathlib import Path

import numpy as np
import UnityPy
from UnityPy.streams import EndianBinaryReader
from PIL import Image

HERE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))  # PyInstaller unpack dir when frozen
TEMPLATE = HERE / "template.unity3d"          # stripped Unity 2019.4.40f1 bundle (type trees only)
META_TEMPLATE = HERE / "png.meta.template"    # 2dSpriteDefault TextureImporter .meta
TEXT_EXT = {".txt", ".json", ".xml", ".bytes", ".csv", ".html", ".htm", ".yaml", ".fnt"}
TARGETS = {"win": ("StandaloneWindows", 5), "osx": ("StandaloneOSX", 2), "linux": ("StandaloneLinux64", 24)}


def path_id(key: str) -> int:
    v = int.from_bytes(hashlib.md5(key.encode()).digest()[:8], "little", signed=True)
    return v if v not in (0, 1) else v + 2


def dilate(rgba: np.ndarray) -> np.ndarray:
    """Fill RGB of fully transparent pixels from nearby visible ones (like Unity's 'Alpha Is Transparency')."""
    a = rgba[..., 3] > 0
    if a.all() or not a.any():
        return rgba
    # pull-push pyramid
    levels = [(rgba[..., :3].astype(np.float64) * a[..., None], a.astype(np.float64))]
    while min(levels[-1][1].shape) > 1:
        c, w = levels[-1]
        h2, w2 = (c.shape[0] + 1) // 2, (c.shape[1] + 1) // 2
        cp = np.zeros((h2 * 2, w2 * 2, 3)); cp[:c.shape[0], :c.shape[1]] = c
        wp = np.zeros((h2 * 2, w2 * 2)); wp[:w.shape[0], :w.shape[1]] = w
        levels.append((cp.reshape(h2, 2, w2, 2, 3).sum((1, 3)), wp.reshape(h2, 2, w2, 2).sum((1, 3))))
    col = levels[-1][0] / np.maximum(levels[-1][1], 1e-9)[..., None]
    for c, w in reversed(levels[:-1]):
        up = col.repeat(2, 0).repeat(2, 1)[:c.shape[0], :c.shape[1]]
        own = c / np.maximum(w, 1e-9)[..., None]
        col = np.where((w > 0)[..., None], own, up)
    out = rgba.copy()
    out[~a, :3] = np.clip(np.rint(col[~a]), 0, 255).astype(np.uint8)
    return out


def png_to_texture_bytes(png: Path):
    img = Image.open(png).convert("RGBA")
    arr = dilate(np.asarray(img, dtype=np.uint8))
    arr = arr[::-1]  # Unity stores rows bottom-up
    return img.width, img.height, arr.tobytes()


FSB_RATES = {8000: 1, 11000: 2, 11025: 3, 16000: 4, 22050: 5, 24000: 6, 32000: 7, 44100: 8, 48000: 9, 96000: 10}


def read_wav(path: Path, normalize=True):
    """-> (channels, rate, int16 interleaved ndarray). Handles PCM 8/16/24/32-bit and float32/64 WAVs."""
    b = path.read_bytes()
    if b[:4] != b"RIFF" or b[8:12] != b"WAVE":
        raise ValueError(f"{path}: not a RIFF/WAVE file")
    pos, fmt, data = 12, None, None
    while pos + 8 <= len(b):
        cid, size = b[pos:pos + 4], struct.unpack("<I", b[pos + 4:pos + 8])[0]
        body = b[pos + 8:pos + 8 + size]
        if cid == b"fmt ": fmt = body
        elif cid == b"data": data = body
        pos += 8 + size + (size & 1)
    if fmt is None or data is None:
        raise ValueError(f"{path}: missing fmt/data chunk")
    tag, ch, rate, _, _, bits = struct.unpack("<HHIIHH", fmt[:16])
    if tag == 0xFFFE and len(fmt) >= 26:  # WAVE_FORMAT_EXTENSIBLE -> real tag is first 2 bytes of SubFormat GUID
        tag = struct.unpack("<H", fmt[24:26])[0]
    width = bits // 8
    data = data[: len(data) - len(data) % (width * ch)]
    if tag == 3:
        x = np.frombuffer(data, "<f4" if width == 4 else "<f8").astype(np.float64)
    elif tag == 1 and width == 1:
        x = (np.frombuffer(data, np.uint8).astype(np.float64) - 128) / 128
    elif tag == 1 and width == 2:
        x = np.frombuffer(data, "<i2").astype(np.float64) / 32768
    elif tag == 1 and width == 3:
        a = np.frombuffer(data, np.uint8).reshape(-1, 3).astype(np.int32)
        x = (((a[:, 0] | (a[:, 1] << 8) | (a[:, 2] << 16)) << 8) >> 8) / 8388608
    elif tag == 1 and width == 4:
        x = np.frombuffer(data, "<i4").astype(np.float64) / 2147483648
    else:
        raise ValueError(f"{path}: unsupported WAV format tag {tag}, {bits}-bit")
    if normalize and len(x) and np.abs(x).max() > 0:
        x = x / np.abs(x).max()
    return ch, rate, np.clip(np.rint(x * 32767), -32768, 32767).astype("<i2")


def make_fsb5_pcm16(ch: int, rate: int, pcm: np.ndarray) -> bytes:
    """Single-sample FMOD FSB5 (version 1), codec PCM16 - same container Unity puts in .resource."""
    samples = len(pcm) // ch
    data = pcm.tobytes()
    data += b"\0" * (-len(data) % 32)
    chunks = b""
    if rate in FSB_RATES:
        rate_idx = FSB_RATES[rate]
    else:  # FREQUENCY chunk (type 2)
        rate_idx = 0
        chunks = struct.pack("<I", (4 << 1) | (2 << 25)) + struct.pack("<I", rate)
    if ch > 2:
        raise ValueError("more than 2 channels not supported")
    hdr = (1 if chunks else 0) | (rate_idx << 1) | ((1 if ch == 2 else 0) << 5) | (0 << 6) | (samples << 34)
    sample_header = struct.pack("<Q", hdr) + chunks
    head = b"FSB5" + struct.pack("<6I", 1, 1, len(sample_header), 0, len(data), 2)  # mode 2 = PCM16
    head += struct.pack("<I", 1) + b"\0" * 8 + b"\0" * 16 + b"\0" * 4  # flags, zero, hash, zero -> 60 bytes
    return head + sample_header + data


def load_manifest(p: Path) -> dict:
    with open(p, encoding="utf-8-sig") as f:
        return json.load(f)


def project_root_of(json_path: Path) -> Path:
    parts = json_path.resolve().parts
    lowered = [x.lower() for x in parts]
    if "assets" not in lowered:
        sys.exit(f"{json_path}: not inside a Unity 'Assets' folder; can't resolve Files paths")
    i = len(lowered) - 1 - lowered[::-1].index("assets")
    return Path(*parts[:i])


SYNC_EXTS = {".png", ".xml", ".json", ".txt", ".wav", ".bytes", ".cs"}
SYNC_SKIP = ("_replaced", "backups", "modbuilds")


def sync_manifest(json_path: Path, write=True):
    """Make the manifest's Files list match the mod folder: add every asset file under the folder of the
    .dfmod.json that isn't listed (png/xml/json/txt/wav/bytes/cs; not .meta, backups or build output) and drop entries
    whose file no longer exists. -> (added, removed) lists of asset paths."""
    json_path = Path(json_path).resolve(); root = project_root_of(json_path); mod = json_path.parent
    info = load_manifest(json_path); files = [str(x).replace("\\", "/") for x in (info.get("Files") or [])]
    have = {x.lower() for x in files}; added = []
    for f in sorted(mod.rglob("*")):
        if not f.is_file() or f.suffix.lower() not in SYNC_EXTS or f == json_path or f.name.lower().endswith(".dfmod.json"): continue
        if any(x.lower() in SYNC_SKIP or x.lower().startswith("backup-") for x in f.relative_to(mod).parts[:-1]): continue
        a = f.relative_to(root).as_posix()
        if a.lower() not in have: added.append(a); have.add(a.lower())
    removed = [x for x in files if not (root / x).is_file()]
    if write and (added or removed):
        info["Files"] = [x for x in files if x not in removed] + added
        json_path.write_text(json.dumps(info, indent=4, ensure_ascii=False), encoding="utf-8")
    return added, removed


def is_portrait(asset):
    """Files that go into the Portraits .dfmod when a mod is split: everything under a CifRci folder."""
    return "/cifrci/" in ("/" + asset.replace("\\", "/").lower())


def build_split(json_path: Path, out_dir: Path, targets, progress=None):
    """Build a mod as two .dfmods, '<title> Sprites' and '<title> Portraits' (CifRci files), each with its own manifest
    (own title + GUID), so a mod over Unity 2019's 4 GB bundle limit can still be built. DFU loads replacement
    textures from every installed mod, so both just have to be installed."""
    json_path = json_path.resolve()
    root = project_root_of(json_path)
    info = load_manifest(json_path)
    title = info.get("ModTitle") or json_path.name.split(".")[0]
    me = json_path.relative_to(root).as_posix()
    files = [f for f in (info.get("Files") or []) if f != me]
    ok = True
    for i, (part, pick) in enumerate((("Sprites", lambda f: not is_portrait(f)), ("Portraits", is_portrait))):
        sub = [f for f in files if pick(f)]
        t2 = f"{title} {part}"
        inf = dict(info, ModTitle=t2, Files=None)
        base = info.get("GUID") or title
        inf["GUID"] = str(uuid.uuid5(uuid.NAMESPACE_URL, f"dfmod_pack:{base}:{part}"))
        if part == "Portraits": inf["Dependencies"] = []
        mpath = f"{Path(me).parent.as_posix()}/{t2}.dfmod.json"
        inf["Files"] = sub + [mpath]
        print(f"  {t2}: {len(sub)} files")
        pr = (lambda d, n, t, i=i: progress((i * n + d) / 2, n, f"{part}: {t}")) if progress else None
        ok = build(json_path, out_dir, targets, name_override=t2, progress=pr,
                   files_override=sub, virtual={mpath: json.dumps(inf, indent=4)}, title_override=t2) and ok
    return ok


def build(json_path: Path, out_dir: Path, targets, name_override=None, progress=None, files_override=None, virtual=None,
          title_override=None):
    """progress(done, total, text) is called while packing (optional). files_override/virtual ({asset path: text},
    packed as TextAssets) are used by build_split."""
    json_path = json_path.resolve()
    root = project_root_of(json_path)
    info = load_manifest(json_path)
    title = title_override or info.get("ModTitle") or json_path.name
    manifest_asset = json_path.relative_to(root).as_posix()
    virtual = virtual or {}

    if files_override is not None: files = list(dict.fromkeys(list(files_override) + list(virtual)))
    else: files = list(dict.fromkeys((info.get("Files") or []) + [manifest_asset]))
    # Mod Builder's save dialog defaults to "<ModTitle>.dfmod"; DFU dependencies refer to mods by this name
    bundle_name = (name_override or title).lower()
    if not bundle_name.endswith(".dfmod"): bundle_name += ".dfmod"

    env = UnityPy.load(str(TEMPLATE))
    bundle = next(iter(env.files.values()))
    cab_old, sf = next(iter(bundle.files.items()))
    refs = {o.type.name: o for o in sf.objects.values()}
    tex_tpl = refs["Texture2D"].read_typetree()
    aud_tpl = refs["AudioClip"].read_typetree()
    cab = "CAB-" + hashlib.md5(("dfmod_pack:" + bundle_name).encode()).hexdigest()
    resource = bytearray()
    txt_tpl = refs["TextAsset"].read_typetree()
    ab_obj = refs["AssetBundle"]
    ab = ab_obj.read_typetree()

    def new_obj(kind, pid, tree):
        o = copy.copy(refs[kind])
        o.path_id = pid
        o.save_typetree(tree)
        sf.objects[pid] = o

    for pid in [p for p in sf.objects if p != ab_obj.path_id]:
        del sf.objects[pid]

    entries = []  # (container path, path_id)
    problems = []
    def _pack_one(asset, src):
        nonlocal resource
        ext = src.suffix.lower()
        cpath = asset.lower()
        if ext == ".png":
            w, h, data = png_to_texture_bytes(src)
            t = copy.deepcopy(tex_tpl)
            t.update(m_Name=src.stem, m_Width=w, m_Height=h, m_CompleteImageSize=len(data), m_TextureFormat=4,
                     m_ForcedFallbackFormat=4, m_MipCount=1, m_IsReadable=True, m_ImageCount=1, m_TextureDimension=2,
                     m_StreamData={"offset": 0, "size": 0, "path": ""})
            t["image data"] = data
            t["m_TextureSettings"].update(m_FilterMode=0, m_Aniso=1, m_MipBias=0.0, m_WrapU=1, m_WrapV=1, m_WrapW=0)
            pid = path_id(cpath + "|tex")
            new_obj("Texture2D", pid, t)
        elif ext == ".wav":
            ch, rate, pcm = read_wav(src)
            fsb = make_fsb5_pcm16(ch, rate, pcm)
            resource += b"\0" * (-len(resource) % 32)
            t = copy.deepcopy(aud_tpl)
            t.update(m_Name=src.stem, m_LoadType=0, m_Channels=ch, m_Frequency=rate, m_BitsPerSample=16,
                     m_Length=(len(pcm) // ch) / rate, m_IsTrackerFormat=False, m_Ambisonic=False, m_SubsoundIndex=0,
                     m_PreloadAudioData=True, m_LoadInBackground=False, m_Legacy3D=True, m_CompressionFormat=0,
                     m_Resource={"m_Source": f"archive:/{cab}/{cab}.resource", "m_Offset": len(resource), "m_Size": len(fsb)})
            resource += fsb
            pid = path_id(cpath + "|audio")
            new_obj("AudioClip", pid, t)
        elif ext in TEXT_EXT or ext == ".cs":
            raw = src.read_bytes()
            name = src.stem if ext != ".cs" else src.name  # Unity drops the last extension
            if ext == ".cs":
                cpath = f"assets/untracked/modbuilder/{title}/{src.name}.txt".lower()
            t = copy.deepcopy(txt_tpl)
            t.update(m_Name=name, m_Script=raw.decode("utf-8", "surrogateescape"))
            pid = path_id(cpath + "|txt")
            new_obj("TextAsset", pid, t)
        else:
            problems.append(f"unsupported type (build this mod in Unity): {asset}"); return False
        entries.append((cpath, pid))
        return True

    n_files = len(files)
    for i_, asset in enumerate(files):
        if progress and (i_ % 25 == 0 or i_ == n_files - 1): progress(i_, n_files, f"packing {i_}/{n_files}: {Path(asset).name}")
        src = root / asset
        if asset in virtual:
            t = copy.deepcopy(txt_tpl); t.update(m_Name=Path(asset).stem, m_Script=virtual[asset])
            pid = path_id(asset.lower() + "|txt"); new_obj("TextAsset", pid, t); entries.append((asset.lower(), pid)); continue
        if not src.is_file():
            problems.append(f"missing: {asset}"); print("  ERROR missing:", asset); continue
        try:
            ok_ = _pack_one(asset, src)
        except Exception as ex:
            problems.append(f"{asset}: {ex}"); print(f"  ERROR {asset}: {ex}"); continue
        if not ok_: print("  ERROR unsupported type:", asset)


    if problems:
        print(f"  {len(problems)} problem(s) above, so nothing was written.")
        return False

    entries.sort()
    ab["m_PreloadTable"] = [{"m_FileID": 0, "m_PathID": pid} for _, pid in entries]
    ab["m_Container"] = [(c, {"preloadIndex": i, "preloadSize": 1, "asset": {"m_FileID": 0, "m_PathID": pid}})
                         for i, (c, pid) in enumerate(entries)]
    ab["m_Name"] = ab["m_AssetBundleName"] = bundle_name
    ab["m_Dependencies"] = []
    ab_obj.save_typetree(ab)

    bundle.files = {cab: sf}
    if resource:
        res = EndianBinaryReader(bytes(resource))
        res.flags = 0
        bundle.files[cab + ".resource"] = res
    sf.name = cab
    sf.mark_changed()

    for key in targets:
        folder, plat = TARGETS[key]
        if progress: progress(n_files, n_files, f"writing the {folder} bundle ({len(entries)} assets)...")
        sf._m_target_platform = plat
        d = out_dir / folder
        d.mkdir(parents=True, exist_ok=True)
        (d / bundle_name).write_bytes(bundle.save(packer="original"))
        print(f"  wrote {d / bundle_name}  ({len(entries)} assets)")
    return True



def unpack(dfmod, workspace, log=print):
    """Extract a .dfmod (AssetBundle) into workspace/<original asset paths> so it can be edited and packed again with
    build(). Textures -> PNG, TextAssets -> their bytes (json/xml/txt/cs/dll.bytes), AudioClips -> WAV (manifest entry
    renamed). Returns (manifest_path, written, skipped[(asset path, type, reason)])."""
    dfmod, workspace = Path(dfmod), Path(workspace)
    env = UnityPy.load(str(dfmod))
    objs = {o.path_id: o for o in env.objects}
    ab = next((o for o in env.objects if o.type.name == "AssetBundle"), None)
    if ab is None: raise ValueError(f"{dfmod.name}: no AssetBundle inside (not a .dfmod?)")
    cont = ab.read_typetree()["m_Container"]

    def text_bytes(o):
        d = o.read(); sc = d.m_Script
        return sc.encode("utf-8", "surrogateescape") if isinstance(sc, str) else bytes(sc)

    manifest, man_key = None, next((k for k, _ in cont if k.endswith(".dfmod.json")), None)
    case = {}
    if man_key:
        o = objs.get(dict(cont)[man_key]["asset"]["m_PathID"])
        try:
            manifest = json.loads(text_bytes(o).decode("utf-8-sig"))
            for f in (manifest.get("Files") or []): case[f.lower()] = f
        except Exception as e:
            log(f"  manifest unreadable ({e}); rebuilding one")
    by_base = {Path(v).name.lower(): v for v in case.values()}
    written, skipped, renamed, done = [], [], {}, set()
    for key, info in cont:
        o = objs.get(info["asset"]["m_PathID"])
        if o is None or o.type.name == "Sprite" or (key == man_key and manifest is not None): continue
        t = o.type.name
        rel = case.get(key)
        if rel is None and key.startswith("assets/untracked/modbuilder/"):      # Mod Builder copies .cs as .cs.txt here
            rel = by_base.get(Path(key).name.lower()) or by_base.get(Path(key).name.lower()[:-4])
        if rel is None: rel = key
        if rel.lower() in done: continue
        out = workspace / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        try:
            if t == "Texture2D":
                o.read().image.save(out.with_suffix(".png") if out.suffix.lower() != ".png" else out)
            elif t == "TextAsset":
                out.write_bytes(text_bytes(o))
            elif t == "AudioClip":
                samples = o.read().samples
                if not samples: raise ValueError("no samples decoded")
                wav = out.with_suffix(".wav"); wav.write_bytes(next(iter(samples.values())))
                if wav != out: renamed[rel] = str(Path(rel).with_suffix(".wav").as_posix()); out = wav
            else:
                skipped.append((rel, t, "type not supported")); continue
            written.append(out); done.add(rel.lower())
        except Exception as e:
            skipped.append((rel, t, str(e)))
    title = (manifest or {}).get("ModTitle") or dfmod.stem
    if manifest is None:
        mod = "".join(ch for ch in title if ch.isalnum()) or "Mod"
        man_rel = f"Assets/Game/Mods/{mod}/{mod}.dfmod.json"
        manifest = {"ModTitle": title, "ModVersion": "1.0", "ModAuthor": "", "ContactInfo": "", "DFUnity_Version": "1.1.1",
                    "ModDescription": "", "GUID": "", "Files": [], "Dependencies": []}
        manifest["Files"] = [p.relative_to(workspace).as_posix() for p in written]
    else:
        man_rel = case.get(man_key) or man_key
        if man_rel == man_key:      # keep the folder's case from a Files entry in the same folder
            par = Path(man_key).parent.as_posix()
            src = next((f for f in case.values() if f.lower().startswith(par + "/")), None)
            if src: man_rel = f"{src[:len(par)]}/{Path(man_key).name}"
        if renamed: manifest["Files"] = [renamed.get(f, f) for f in manifest.get("Files") or []]
    man_path = workspace / man_rel; man_path.parent.mkdir(parents=True, exist_ok=True)
    man_path.write_text(json.dumps(manifest, indent=4, ensure_ascii=False), encoding="utf-8")
    log(f"  {len(written)} file(s) written, {len(skipped)} skipped" + (f", {len(renamed)} audio file(s) saved as .wav" if renamed else ""))
    for rel, t, why in skipped[:20]: log(f"    skipped {rel} ({t}): {why}")
    return man_path, written, skipped


def write_metas(folder: Path):
    tpl = META_TEMPLATE.read_text(encoding="utf-8")
    n = 0
    for png in folder.rglob("*"):
        if png.suffix.lower() != ".png": continue
        meta = png.with_name(png.name + ".meta")
        if meta.exists(): continue
        text = tpl.replace("{GUID}", uuid.uuid4().hex).replace("{SPRITEID}", uuid.uuid4().hex)
        meta.write_text(text, encoding="utf-8", newline="\n")
        n += 1
    print(f"wrote {n} .meta files under {folder}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("path", help=".dfmod.json file, or a folder with --all / --write-metas")
    ap.add_argument("--out", help="output folder (default: <project>/ModBuilds)")
    ap.add_argument("--targets", default="win", help="comma list of win,osx,linux (default win)")
    ap.add_argument("--name", help="output file name (default: ModTitle, like Mod Builder)")
    ap.add_argument("--all", action="store_true", help="build every *.dfmod.json under the folder")
    ap.add_argument("--write-metas", action="store_true", help="write 2dSpriteDefault .meta for PNGs that have none")
    a = ap.parse_args()
    p = Path(a.path)
    if a.write_metas:
        return write_metas(p)
    targets = [t.strip().lower() for t in a.targets.split(",") if t.strip()]
    jsons = sorted(p.rglob("*.dfmod.json")) if a.all else [p]
    ok = True
    for j in jsons:
        out = Path(a.out) if a.out else project_root_of(j) / "ModBuilds"
        print(f"{j.name}:")
        ok &= build(j, out, targets, a.name if not a.all else None)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
