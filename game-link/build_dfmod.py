#!/usr/bin/env python3
"""Pack the Weeberfall Dev Tool Link mod into a .dfmod without Unity.
Usage: python build_dfmod.py [--out <folder>] [--compile]
--compile rebuilds prebuilt/WeeberfallDevLink.dll.bytes with mcs first (needs DFU's Managed DLLs in --managed).
Otherwise the committed prebuilt DLL is packed (DFU's own runtime compiler can fail on mods, so ship it precompiled)."""
import argparse, json, shutil, subprocess, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent
ap = argparse.ArgumentParser()
ap.add_argument("--out", default=str(ROOT / "dist")); ap.add_argument("--compile", action="store_true")
ap.add_argument("--managed", default=r"E:\SteamLibrary\steamapps\common\The Elder Scrolls Daggerfall Unity\DaggerfallUnity_Data\Managed")
a = ap.parse_args()
if a.compile:
    refs = ["mscorlib", "System", "System.Core", "netstandard", "Assembly-CSharp", "Assembly-CSharp-firstpass", "FullSerializer - Unity",
            "UnityEngine", "UnityEngine.CoreModule", "UnityEngine.InputLegacyModule", "UnityEngine.ImageConversionModule",
            "UnityEngine.PhysicsModule", "UnityEngine.IMGUIModule", "UnityEngine.AssetBundleModule"]
    subprocess.run(["mcs", "-target:library", "-nostdlib", "-out:" + str(ROOT / "prebuilt/WeeberfallDevLink.dll.bytes")]
                   + ["-r:" + str(Path(a.managed) / (r + ".dll")) for r in refs] + [str(ROOT / "WeeberfallDevLink.cs")], check=True)
manifest = json.loads((ROOT / "WeeberfallDevLink.dfmod.json").read_text(encoding="utf-8"))
stage = ROOT / "stage"; modroot = stage / "Assets/Game/Mods/WeeberfallDevLink"
shutil.rmtree(stage, ignore_errors=True); modroot.mkdir(parents=True)
for entry in manifest["Files"]:
    name = entry.rsplit("/", 1)[1]
    src = ROOT / "prebuilt" / name if name.endswith(".dll.bytes") else ROOT / name
    if not src.exists(): sys.exit("missing " + str(src))
    shutil.copyfile(src, modroot / name)
out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
subprocess.run([sys.executable, str(ROOT.parent / "dfmod_pack.py"), str(modroot / "WeeberfallDevLink.dfmod.json"), "--out", str(out),
                "--targets", "win"], check=True)
shutil.rmtree(stage, ignore_errors=True)
