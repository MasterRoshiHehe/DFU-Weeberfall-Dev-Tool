#!/usr/bin/env python3
"""NPC sidecar tool (censor step 2, format: research/npc-sidecar-format.md).

  migrate <npcfr_dir> <out_npcfr_dir> <out_sidecar_dir>
      Reference one-click migration. Reads every NPCFR json in <npcfr_dir>, writes
      - <out_npcfr_dir>/<name>   the same records with the CM keys taken out (everything else untouched, same order)
      - <out_sidecar_dir>/<name> {"Version": 1, "Default": {}, "Records": [...]}: one record per replacer identity
        holding that replacer's CM keys.
      Never writes into <npcfr_dir>. Stops with an error (writes nothing) if two records with the same identity carry
      different CM data, because the sidecar could not tell them apart.

  verify <orig_dir> <npcfr_dir> <sidecar_dir>
      Proves a migration lost nothing. For every original record it applies the readers' merge rule (sidecar record,
      then the NPCFR record's own key, then the sidecar Default; null in the sidecar removes the key) to the migrated
      record and compares every CM key with the original, value by value. It also checks that the NPCFR side kept
      every other key and value, the record count and order, and that every file is there. Exit 0 = identical.

The merge rule here is the same as NpcSidecar.Merge in CM, DP and WeeberfallCensor.
"""
import json, os, sys

KEYS = ["PortraitFocus", "PortraitFocusCen", "PortraitTags", "PortraitTagsCen", "MouthOverlay", "MouthOverlayCen",
        "NpcTags", "CensoredHide", "Look", "LookCen", "CenLowerFrom", "BodyMask", "BodyMaskCen", "Outfit", "OutfitCen", "Activity", "ActivityCen", "SecondPerson", "SecondPersonCen"]
IDENT = ["ReplaceTextureArchive", "ReplaceTextureRecord", "FlatPortrait", "FlatTextureName"]


def load(path):
    with open(path, 'rb') as f:
        raw = f.read()
    return json.loads(raw.decode('utf-8-sig')), raw.startswith(b'\xef\xbb\xbf')


def as_int(v, fallback=-1):
    if isinstance(v, bool) or v is None:
        return fallback
    if isinstance(v, (int, float)):
        return int(v)
    if isinstance(v, str):
        try:
            return int(v)
        except ValueError:
            return fallback
    return fallback


def identity(d):
    i = "%d|%d|%d" % (as_int(d.get("ReplaceTextureArchive")), as_int(d.get("ReplaceTextureRecord")), as_int(d.get("FlatPortrait")))
    n = d.get("FlatTextureName")
    if isinstance(n, str) and n.strip() not in ("", "-1"):
        i += "|" + n.strip()
    return i


def merged(rec, side):
    """The record as the readers see it (CM keys only)."""
    by = {}
    default = {}
    if side is not None:
        default = side.get("Default") or {}
        for r in side.get("Records") or []:
            if isinstance(r, dict):
                by[identity(r)] = r
    s = by.get(identity(rec))
    out = {}
    for k in KEYS:
        if s is not None and k in s:
            if s[k] is not None:
                out[k] = s[k]
        elif k in rec:
            out[k] = rec[k]
        elif k in default and default[k] is not None:
            out[k] = default[k]
    return out


def json_files(d):
    return sorted(f for f in os.listdir(d) if f.lower().endswith('.json') and os.path.isfile(os.path.join(d, f)))


def write(path, data, bom):
    text = json.dumps(data, indent=2, ensure_ascii=False).replace('\n', '\r\n') + '\r\n'
    with open(path, 'wb') as f:
        f.write((b'\xef\xbb\xbf' if bom else b'') + text.encode('utf-8'))


def migrate(src, out_npcfr, out_side):
    plan = []
    errors = []
    for name in json_files(src):
        data, bom = load(os.path.join(src, name))
        if not isinstance(data, list):
            errors.append(name + ": not an NPCFR list")
            continue
        side_recs = {}
        order = []
        new = []
        for i, rec in enumerate(data):
            if not isinstance(rec, dict):
                new.append(rec)
                continue
            cm = {k: rec[k] for k in KEYS if k in rec}
            new.append({k: v for k, v in rec.items() if k not in KEYS})
            if not cm:
                continue
            ident = identity(rec)
            if ident in side_recs:
                if side_recs[ident][1] != cm:
                    errors.append("%s record %d: identity %s already has different CM data (record %d)" % (name, i, ident, side_recs[ident][0]))
                continue
            side_recs[ident] = (i, cm)
            order.append(ident)
        # a record with NO CM keys whose identity matches one WITH keys would gain them: refuse
        for i, rec in enumerate(data):
            if isinstance(rec, dict) and not any(k in rec for k in KEYS) and identity(rec) in side_recs:
                errors.append("%s record %d: identity %s has no CM keys but record %d with the same identity has; the sidecar would give them to it" % (name, i, identity(rec), side_recs[identity(rec)][0]))
        records = []
        for ident in order:
            i, cm = side_recs[ident]
            rec = data[i]
            r = {"ReplaceTextureArchive": rec.get("ReplaceTextureArchive", -1), "ReplaceTextureRecord": rec.get("ReplaceTextureRecord", -1),
                 "FlatPortrait": rec.get("FlatPortrait", -1)}
            n = rec.get("FlatTextureName")
            if isinstance(n, str) and n.strip() not in ("", "-1"):
                r["FlatTextureName"] = n
            r.update(cm)
            records.append(r)
        plan.append((name, new, bom, {"Version": 1, "Default": {}, "Records": records}))
    # 2026-12-23: never overwrite a file already in the sidecar folder (it may be another CM file, or an earlier sidecar)
    for name, new, bom, side in plan:
        if side["Records"] and os.path.exists(os.path.join(out_side, name)):
            errors.append("%s already exists in the sidecar folder %s" % (name, out_side))
    if errors:
        print("MIGRATION REFUSED, nothing written:")
        for e in errors:
            print("  " + e)
        return 1
    os.makedirs(out_npcfr, exist_ok=True)
    os.makedirs(out_side, exist_ok=True)
    nside = 0
    for name, new, bom, side in plan:
        write(os.path.join(out_npcfr, name), new, bom)
        if side["Records"]:
            write(os.path.join(out_side, name), side, False)
            nside += 1
    print("migrated %d file(s); %d sidecar file(s)" % (len(plan), nside))
    return 0


def verify(orig, npcfr, sided):
    bad = []
    names = json_files(orig)
    if json_files(npcfr) != names:
        bad.append("NPCFR file list differs: missing %s, extra %s" % (sorted(set(names) - set(json_files(npcfr))), sorted(set(json_files(npcfr)) - set(names))))
    if os.path.isdir(sided):
        # 2026-12-23: the sidecar folder is StreamingAssets/ConversationMode (user), which may hold other CM files.
        # Readers only open <NPCFR file name>.json there, so other names are ignored: listed, never a failure.
        extra = sorted(set(json_files(sided)) - set(names))
        if extra:
            print("note: %d other json file(s) in the sidecar folder, not read as sidecars: %s" % (len(extra), extra))
    records = compared = 0
    for name in names:
        o, _ = load(os.path.join(orig, name))
        p = os.path.join(npcfr, name)
        if not os.path.exists(p):
            continue
        n, _ = load(p)
        sp = os.path.join(sided, name)
        side = load(sp)[0] if os.path.exists(sp) else None
        if side is not None and not isinstance(side, dict):
            bad.append(name + ": sidecar is not a JSON object")
            side = None
        if not isinstance(o, list) or not isinstance(n, list):
            if o != n:
                bad.append(name + ": not a list and changed")
            continue
        if len(o) != len(n):
            bad.append("%s: %d records before, %d after" % (name, len(o), len(n)))
            continue
        for i, (a, b) in enumerate(zip(o, n)):
            records += 1
            if not isinstance(a, dict) or not isinstance(b, dict):
                if a != b:
                    bad.append("%s record %d changed" % (name, i))
                continue
            # NPCFR side: every non-CM key identical, same order
            ka = [k for k in a if k not in KEYS]
            kb = [k for k in b if k not in KEYS]
            if ka != kb:
                bad.append("%s record %d: NPCFR keys differ: %s -> %s" % (name, i, ka, kb))
            for k in ka:
                if k in b and a[k] != b[k]:
                    bad.append("%s record %d: %s changed" % (name, i, k))
            # CM side: what the readers see equals the original
            want = {k: a[k] for k in KEYS if k in a}
            got = merged(b, side)
            compared += 1
            if want != got:
                diff = sorted(k for k in set(want) | set(got) if want.get(k) != got.get(k))
                bad.append("%s record %d (%s): CM keys differ: %s" % (name, i, identity(a), diff))
    print("verify: %d file(s), %d record(s), %d compared" % (len(names), records, compared))
    if bad:
        print("FAILED (%d problem(s)):" % len(bad))
        for b in bad[:200]:
            print("  " + b)
        return 1
    print("OK: identical for every reader")
    return 0


if __name__ == '__main__':
    a = sys.argv[1:]
    if len(a) == 4 and a[0] == 'migrate':
        sys.exit(migrate(a[1], a[2], a[3]))
    if len(a) == 4 and a[0] == 'verify':
        sys.exit(verify(a[1], a[2], a[3]))
    print(__doc__)
    sys.exit(2)
