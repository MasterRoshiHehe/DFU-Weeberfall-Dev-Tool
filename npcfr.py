# npcfr.py - load / validate / save Weeberfall NPC Flat Replacer JSON files (one JSON array per category file).
import copy, json, re
from pathlib import Path
import npc_sidecar as SC          # the sidecar format's reference code (Builder 2, md5 7103aeb5): keys, identity, reader merge, verify

# ---- sidecar files (censor step 2, format research/npc-sidecar-format.md): CM/DP/censor keys live in
# <NPCFR folder>/../ConversationMode/<same file name>; the editor shows them merged into the records like before.
CM_KEYS = list(SC.KEYS)
SIDE_FOLDER = "ConversationMode"
_MISSING = object()


def side_path(npcfr_path):
    p = Path(npcfr_path)
    return p.parent.parent / SIDE_FOLDER / p.name


def side_dump(side):
    """Sidecar text, written like the reference tool (2-space JSON, CRLF)."""
    return json.dumps(side, indent=2, ensure_ascii=False).replace("\n", "\r\n") + "\r\n"


def ident_entry(r):
    e = {"ReplaceTextureArchive": r.get("ReplaceTextureArchive", -1), "ReplaceTextureRecord": r.get("ReplaceTextureRecord", -1),
         "FlatPortrait": r.get("FlatPortrait", -1)}
    n = r.get("FlatTextureName")
    if isinstance(n, str) and n.strip() not in ("", "-1"): e["FlatTextureName"] = n
    return e


def reader_view(r, default, nulls=()):
    """CM keys of an in-memory record as the game's readers will see them (its own keys, else the file Default)."""
    out = {}
    for k in CM_KEYS:
        if k in r: out[k] = r[k]
        elif k in (default or {}) and default[k] is not None and k not in nulls: out[k] = default[k]
    return out


def split_records(records, old_side, nulls, strict=False):
    """In-memory records -> (NPCFR records without the CM keys, sidecar dict, notes, errors).
    One sidecar record per replacer identity. A key the records of one identity don't share (different values, or some
    have it and some not) cannot go in the sidecar: strict (Migrate) refuses, otherwise it stays in those NPCFR records
    (readers fall back to it, so nothing changes in game). Sidecar data for identities not in this file is kept."""
    old_side = old_side if isinstance(old_side, dict) else {}
    default = old_side.get("Default") if isinstance(old_side.get("Default"), dict) else {}
    old_by = {SC.identity(x): x for x in old_side.get("Records") or [] if isinstance(x, dict)}
    groups, order = {}, []
    for r in records:
        i = SC.identity(r)
        if i not in groups: groups[i] = []; order.append(i)
        groups[i].append(r)
    keep, side_recs, notes, errors = {}, [], [], []
    for i in order:
        grp = groups[i]; e = ident_entry(grp[0]); base = len(e)
        old = old_by.get(i)
        if old:
            for k, v in old.items():
                if k not in CM_KEYS and k not in SC.IDENT: e[k] = v
            base = len(e)
        for k in CM_KEYS:
            vals = [r.get(k, _MISSING) for r in grp]
            if all(v is _MISSING for v in vals):
                if k in nulls.get(i, ()): e[k] = None
                continue
            if all(v is not _MISSING for v in vals) and all(v == vals[0] for v in vals):
                e[k] = copy.deepcopy(vals[0]); continue
            msg = f"replacer {i}: {len(grp)} records differ in {k}"
            if strict: errors.append(msg); continue
            notes.append(msg + " (kept in the NPC Flat Replacer records)")
            for r in grp:
                if k in r: keep.setdefault(id(r), set()).add(k)
        if any(k in e for k in CM_KEYS) or (old is not None and len(e) > len(ident_entry(grp[0]))): side_recs.append(e)
    side_recs += [copy.deepcopy(x) for i, x in old_by.items() if i not in groups]
    side = {k: v for k, v in old_side.items() if k not in ("Version", "Default", "Records")}
    side = {"Version": old_side.get("Version", 1), "Default": copy.deepcopy(default), "Records": side_recs, **side}
    npcfr = [{k: copy.deepcopy(v) for k, v in r.items() if k not in CM_KEYS or k in keep.get(id(r), ())} for r in records]
    return npcfr, side, notes, errors


def _views_equal(before_n, before_s, after_n, after_s):
    """Problems between two (NPCFR list, sidecar) pairs read from files: every record must keep its NPCFR keys (same
    order, same values) and give every reader the same CM keys."""
    out = []
    if not isinstance(before_n, list) or not isinstance(after_n, list):
        return [] if before_n == after_n else ["not an NPCFR list"]
    if len(before_n) != len(after_n): return [f"{len(before_n)} records before, {len(after_n)} after"]
    for n, (a, b) in enumerate(zip(before_n, after_n), 1):
        if not isinstance(a, dict) or not isinstance(b, dict):
            if a != b: out.append(f"record {n} changed")
            continue
        ka = [k for k in a if k not in CM_KEYS]; kb = [k for k in b if k not in CM_KEYS]
        if ka != kb or any(a[k] != b[k] for k in ka): out.append(f"record {n}: NPC Flat Replacer keys changed")
        va, vb = SC.merged(a, before_s), SC.merged(b, after_s)
        if va != vb: out.append(f"record {n} ({SC.identity(a)}): {sorted(k for k in set(va) | set(vb) if va.get(k) != vb.get(k))} changed")
    return out


def needs_migrate(npcfr_dir):
    """True while some NPCFR file still carries a CM key and has no sidecar of its own in ConversationMode yet (the
    Migrate button shows only then; after the move every save keeps the keys in the sidecars)."""
    d = Path(npcfr_dir) if npcfr_dir else None
    if not d or not d.is_dir(): return False
    sd = d.parent / SIDE_FOLDER
    for name in SC.json_files(str(d)):
        if (sd / name).is_file(): continue
        try: data = json.loads((d / name).read_bytes().decode("utf-8-sig"))
        except Exception: continue
        if isinstance(data, list) and any(isinstance(r, dict) and any(k in r for k in CM_KEYS) for r in data): return True
    return False


def migrate_folder(npcfr_dir, trash_many=None):
    """One-click migration of every NPCFR json in npcfr_dir: the CM keys move into ConversationMode/<same name>.
    Rules (format doc section 7): everything is built in memory first; it refuses (writes nothing) when one replacer's
    records carry different CM data or a file is not valid JSON; it checks the result twice before writing (own check
    + the reference verify) and once more on disk afterwards, and puts the old files back if that fails. Replaced files
    go to the Recycle Bin (trash_many); a temporary copy in the system temp folder only serves the automatic restore.
    -> (ok, lines)."""
    import io, os, shutil, tempfile, contextlib
    d = Path(npcfr_dir); sd = d.parent / SIDE_FOLDER
    if not d.is_dir(): return False, [f"No NPC Flat Replacer folder: {d}"]
    names = SC.json_files(str(d))
    prior = sorted(x for x in (SC.json_files(str(sd)) if sd.is_dir() else []))
    plan, errors, notes = [], [], []
    for name in names:
        try: f = NpcFile(d / name)
        except Exception as e: errors.append(f"{name}: could not be read ({e})"); continue
        if f.error: errors.append(f"{name}: not valid JSON ({f.error}); open and save it in the editor first"); continue
        if f.side_error: errors.append(f"sidecar {f.side_error}"); continue
        raw = (d / name).read_bytes()
        try: data = json.loads(raw.decode("utf-8-sig"))
        except Exception as e:
            errors.append(f"{name}: the editor had to fix it while reading ({e}); open it, save it, then Migrate"); continue
        if not isinstance(data, list): errors.append(f"{name}: not an NPC Flat Replacer list"); continue
        if len(f.records) != len(data):
            errors.append(f"{name}: has entries that are not records; fix it first"); continue
        npcfr, side, nt, err = split_records(f.records, f.side, f.side_nulls, strict=True)
        errors += [f"{name}: {e}" for e in err]; notes += [f"{name}: {x}" for x in nt]
        ntext = f.to_text(npcfr)
        sp = sd / name
        stext = side_dump(side) if (side["Records"] or side["Default"] or sp.exists()) else None
        plan.append(dict(name=name, raw=raw, data=data, side_raw=f.side_raw, side_old=f.side, ntext=ntext, stext=stext))
    if errors: return False, ["Nothing was changed. Fix these first:"] + errors[:40]
    # check 1: from the texts to write, against the files as they are
    bad = []
    for p in plan:
        try:
            an = json.loads(p["ntext"]); as_ = json.loads(p["stext"]) if p["stext"] else None
        except Exception as e: bad.append(f"{p['name']}: would not be valid JSON ({e})"); continue
        bad += [f"{p['name']}: {x}" for x in _views_equal(p["data"], p["side_old"], an, as_)]
    if bad: return False, ["Nothing was changed: the check before writing failed:"] + bad[:40]
    tmp = Path(tempfile.mkdtemp(prefix="npc-sidecar-"))
    try:
        o, n, s = tmp / "orig", tmp / "new", tmp / "side"; o.mkdir(); n.mkdir(); s.mkdir(); (tmp / "oldside").mkdir()
        for p in plan:
            (o / p["name"]).write_bytes(p["raw"]); (n / p["name"]).write_bytes(p["ntext"].encode("utf-8"))
            if p["stext"]: (s / p["name"]).write_bytes(p["stext"].encode("utf-8"))
            if p["side_raw"] is not None: (tmp / "oldside" / p["name"]).write_bytes(p["side_raw"])
        # check 2: the reference verifier (when there were no sidecars before: it compares with the NPCFR keys alone)
        ref = "skipped (sidecars existed before; check 1 covers them)"
        if not prior:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf): rc = SC.verify(str(o), str(n), str(s))
            if rc != 0: return False, ["Nothing was changed: the reference verify failed:"] + buf.getvalue().splitlines()[-30:]
            ref = buf.getvalue().strip().splitlines()[-1]
        changed = [p for p in plan if p["ntext"].encode("utf-8") != p["raw"]]
        side_changed = [p for p in plan if p["stext"] is not None and p["stext"].encode("utf-8") != (p["side_raw"] or b"")]
        if not changed and not side_changed: return True, ["Nothing to move: no CM keys left in the NPC Flat Replacer files."]
        # write: old files to the Recycle Bin, then the new ones
        olds = [d / p["name"] for p in changed] + [sd / p["name"] for p in side_changed if p["side_raw"] is not None]
        try:
            if trash_many is not None: trash_many(olds)
        except Exception as e:
            for p in changed:
                if not (d / p["name"]).exists(): (d / p["name"]).write_bytes(p["raw"])
            for p in side_changed:
                if p["side_raw"] is not None and not (sd / p["name"]).exists(): (sd / p["name"]).write_bytes(p["side_raw"])
            return False, [f"Nothing was changed: could not move the old files to the Recycle Bin ({e})."]
        sd.mkdir(parents=True, exist_ok=True)
        try:
            for p in side_changed: (sd / p["name"]).write_bytes(p["stext"].encode("utf-8"))
            for p in changed: (d / p["name"]).write_bytes(p["ntext"].encode("utf-8"))
            # check 3: on disk
            bad = []
            for p in plan:
                an = json.loads((d / p["name"]).read_bytes().decode("utf-8-sig"))
                as_ = json.loads((sd / p["name"]).read_bytes().decode("utf-8-sig")) if (sd / p["name"]).exists() else None
                bad += [f"{p['name']}: {x}" for x in _views_equal(p["data"], p["side_old"], an, as_)]
            if not prior:
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf): rc = SC.verify(str(o), str(d), str(sd))
                if rc != 0: bad += buf.getvalue().splitlines()[-20:]
            if bad: raise IOError("; ".join(bad[:10]))
        except Exception as e:
            for p in changed: (d / p["name"]).write_bytes(p["raw"])
            for p in side_changed:
                q = sd / p["name"]
                if p["side_raw"] is not None: q.write_bytes(p["side_raw"])
                elif q.exists(): q.unlink()
            if not prior and sd.is_dir() and not any(sd.iterdir()): sd.rmdir()
            return False, [f"The check on disk failed, so the old files were put back ({e}). The Recycle Bin also has them."]
        nrec = sum(len(p["data"]) for p in plan)
        return True, [f"Moved the CM keys of {len(changed)} file(s) into {len(side_changed)} sidecar file(s) in {sd}.",
                      f"Checked {len(plan)} file(s) / {nrec} record(s) three times: every reader sees exactly what it saw before.",
                      f"Reference verify: {ref}", "The old files are in the Recycle Bin."] + notes[:10]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def check_split(records, npcfr, side, nulls):
    """Problems if the split files would not give every reader exactly the in-memory records."""
    out = []
    if len(records) != len(npcfr): return [f"{len(records)} records in the editor, {len(npcfr)} to write"]
    default = side.get("Default") or {}
    for n, (r, w) in enumerate(zip(records, npcfr), 1):
        if [k for k in r if k not in CM_KEYS] != [k for k in w if k not in CM_KEYS] or \
                any(r[k] != w[k] for k in r if k not in CM_KEYS):
            out.append(f"record {n}: NPC Flat Replacer keys would change")
        want = reader_view(r, default, nulls.get(SC.identity(r), ()))
        got = SC.merged(w, side)
        if want != got:
            out.append(f"record {n} ({SC.identity(r)}): {sorted(k for k in set(want) | set(got) if want.get(k) != got.get(k))} would change")
    return out


FIELD_ORDER = ["Replacement", "Category", "Description", "Original", "Regions", "Locations", "Location", "FactionId",
               "BuildingType", "LocationTypes", "QualityMin", "QualityMax", "NameBank", "Gender", "SocialGroup",
               "TextureArchive", "TextureRecord", "ReplaceTextureArchive", "ReplaceTextureRecord", "FlatTextureName",
               "UseExactDimensions", "Width", "Height", "FlatPortrait", "Priority", "NpcTags"]
REQUIRED = ["Regions", "FactionId", "BuildingType", "QualityMin", "QualityMax", "TextureArchive", "TextureRecord",
            "ReplaceTextureArchive", "ReplaceTextureRecord", "FlatTextureName", "UseExactDimensions", "FlatPortrait", "Priority"]
INT_FIELDS = ["FactionId", "BuildingType", "LocationTypes", "QualityMin", "QualityMax", "NameBank", "Gender", "SocialGroup",
              "TextureArchive", "TextureRecord", "ReplaceTextureArchive", "ReplaceTextureRecord", "FlatPortrait", "Priority"]


def file_archive(path):
    m = re.match(r"(\d+)", Path(path).name)
    return int(m.group(1)) if m else None


def lenient_parse(text):
    """Best-effort parse of hand-edited JSON: missing commas, trailing commas, blank values (-> None).
    Returns (records, list of fixes made)."""
    fixes = []
    t = text
    t2 = re.sub(r'(:\s*)(?=,|\r?\n\s*["}])', r"\1null", t)
    if t2 != t: fixes.append("blank value(s) read as empty"); t = t2
    t2 = re.sub(r"(?<![\w.\"])0+(\d)", r"\1", t)
    if t2 != t: fixes.append("number(s) with leading zeros"); t = t2
    t2 = re.sub(r",(\s*[\]}])", r"\1", t)
    if t2 != t: fixes.append("trailing comma(s)"); t = t2
    t2 = re.sub(r'(["\d\]}]|true|false|null)(\s*\r?\n\s*)(?=["{])', r"\1,\2", t)
    if t2 != t: fixes.append("missing comma(s)"); t = t2
    return json.loads(t), fixes


class NpcFile:
    def __init__(self, path):
        self.path = Path(path); self.records = []; self.error = None; self.fixes = []; self.dirty = False
        self.crlf = False; self.obj_indent, self.key_indent = "", "\t"; self.archive = file_archive(path)
        self.side = None; self.side_raw = None; self.side_error = None; self.side_nulls = {}
        self.load()

    @property
    def name(self): return self.path.name

    def load(self):
        raw = self.path.read_bytes(); text = raw.decode("utf-8-sig", errors="replace"); self.crlf = b"\r\n" in raw
        m = re.search(r"\n([ \t]*)\{\s*\n([ \t]*)\"", text)
        self.obj_indent, self.key_indent = (m.group(1), m.group(2)) if m else ("", "\t")
        self.error = None; self.fixes = []
        try:
            data = json.loads(text)
        except json.JSONDecodeError as e:
            self.error = f"line {e.lineno}, col {e.colno}: {e.msg}"
            try: data, self.fixes = lenient_parse(text)
            except Exception: data = []
        self.records = [r for r in data if isinstance(r, dict)] if isinstance(data, list) else []
        self.orig = _record_spans(text)     # [(record, its text as written)] for unchanged records
        self.load_side()

    @property
    def side_file(self): return side_path(self.path)

    def side_mode(self):
        """Saving puts the CM keys in the sidecar once the sidecar folder exists (made by Migrate)."""
        return self.side is not None or self.side_file.parent.is_dir()

    def load_side(self):
        """Read the sidecar and merge it into the records the way the game's readers do (sidecar key, else the NPCFR
        record's own key; null removes it). The file Default is kept apart (self.side["Default"])."""
        self.side = None; self.side_raw = None; self.side_error = None; self.side_nulls = {}
        sp = self.side_file
        if not sp.is_file(): return
        try:
            self.side_raw = sp.read_bytes(); side = json.loads(self.side_raw.decode("utf-8-sig"))
        except Exception as e:
            self.side_error = f"{sp.name}: {e}"; return
        if not isinstance(side, dict): self.side_error = f"{sp.name}: not a JSON object"; return
        self.side = side
        by = {SC.identity(x): x for x in side.get("Records") or [] if isinstance(x, dict)}
        for r in self.records:
            s = by.get(SC.identity(r))
            if s is None: continue
            for k in CM_KEYS:
                if k not in s: continue
                if s[k] is None:
                    r.pop(k, None); self.side_nulls.setdefault(SC.identity(r), set()).add(k)
                else: r[k] = copy.deepcopy(s[k])

    @property
    def side_default(self):
        if self.side is None: self.side = {"Version": 1, "Default": {}, "Records": []}
        if not isinstance(self.side.get("Default"), dict): self.side["Default"] = {}
        return self.side["Default"]


    def live_text(self):
        """The records as one self-contained NPCFR text, the file Default of the sidecar filled in where the game's
        readers would use it (for the game link's live reload and the export zip, which have no sidecar beside them)."""
        d = (self.side or {}).get("Default") if isinstance(self.side, dict) else None
        if not isinstance(d, dict) or not d: return self.to_text()
        recs = []
        for r in self.records:
            nl = (self.side_nulls or {}).get(SC.identity(r), ())
            add = {k: copy.deepcopy(v) for k, v in d.items() if k in CM_KEYS and k not in r and v is not None and k not in nl}
            recs.append(dict(r, **add) if add else r)
        return self.to_text(recs)

    def to_text(self, records=None):
        """Records that did not change keep their text exactly as written in the file; changed/new records are written
        with the file's indentation, nested values (PortraitFocus, PortraitTags...) spread over indented lines.
        Without records: the records as the editor holds them (CM keys merged in, as the game's readers see them)."""
        parts = []; hits = []; unit = self.key_indent[len(self.obj_indent):] if self.key_indent.startswith(self.obj_indent) else "\t"
        unit = unit or "\t"; used = set()
        for r in (self.records if records is None else records):
            hit = next((i for i, (o, _, _) in enumerate(getattr(self, "orig", [])) if i not in used and o is not None and o == r), None)
            if hit is not None and _flat_meta(self.orig[hit][1]): hit = None   # old one-line PortraitFocus/Tags: tidy it
            hits.append(hit)
            if hit is not None:
                used.add(hit); parts.append(self.orig[hit][1]); continue
            body = ",\n".join(f'{self.key_indent}"{k}": {pretty(v, self.key_indent, unit)}' for k, v in r.items())
            parts.append(f"{self.obj_indent}{{\n" + body + f"\n{self.obj_indent}}}")
        h_ = hits[0] if hits else None
        text = "[" + (self.orig[0][2] if h_ == 0 and self.orig[0][2] is not None else "\n")
        for n, p in enumerate(parts):
            if n:
                h0, h1 = hits[n - 1], hits[n]
                sep = self.orig[h1][2] if h0 is not None and h1 is not None and h1 == h0 + 1 else None
                text += sep if sep is not None else ",\n"
            text += p
        text = text + "\n]\n" if parts else "[\n]\n"
        return text.replace("\n", "\r\n") if self.crlf else text

    def save(self):
        problems = [p for p in validate_record_list(self.records, self.archive) if p[0] == "error"]
        if problems: return problems
        if self.side_mode(): return self.save_split()
        text = self.to_text(); json.loads(text)          # strict round-trip check
        tmp = self.path.with_suffix(".tmp"); tmp.write_bytes(text.encode("utf-8")); tmp.replace(self.path)
        self.error = None; self.fixes = []; self.dirty = False; self.orig = _record_spans(text)
        return []

    def save_split(self):
        """NPCFR file without the CM keys + its sidecar with them; both checked against the editor's records before
        and after writing (the old files come back if the check on disk fails)."""
        if self.side_error: return [("error", f"sidecar {self.side_error}: fix or remove it first; nothing was saved")]
        npcfr, side, notes, _ = split_records(self.records, self.side, self.side_nulls)
        bad = check_split(self.records, npcfr, side, self.side_nulls)
        if bad: return [("error", "sidecar check: " + b) for b in bad[:8]]
        text = self.to_text(npcfr); json.loads(text)
        sp = self.side_file
        side_text = side_dump(side) if (side["Records"] or side["Default"] or sp.exists()) else None
        old_n = self.path.read_bytes() if self.path.exists() else None
        old_s = sp.read_bytes() if sp.exists() else None
        try:
            if side_text is not None:
                sp.parent.mkdir(parents=True, exist_ok=True)
                t2 = sp.with_suffix(".tmp"); t2.write_bytes(side_text.encode("utf-8")); t2.replace(sp)
            tmp = self.path.with_suffix(".tmp"); tmp.write_bytes(text.encode("utf-8")); tmp.replace(self.path)
            n2 = json.loads(self.path.read_bytes().decode("utf-8-sig"))
            s2 = json.loads(sp.read_bytes().decode("utf-8-sig")) if sp.exists() else None
            bad = check_split(self.records, n2, s2 or {"Default": {}, "Records": []}, self.side_nulls) if isinstance(n2, list) else ["NPCFR file unreadable"]
            if bad: raise IOError("; ".join(bad[:4]))
        except Exception as e:
            if old_n is not None: self.path.write_bytes(old_n)
            if old_s is not None: sp.write_bytes(old_s)
            elif sp.exists() and side_text is not None: sp.unlink()
            return [("error", f"saving with the sidecar failed, old files put back: {e}")]
        self.side = side; self.side_raw = side_text.encode("utf-8") if side_text else None
        self.error = None; self.fixes = []; self.dirty = False; self.orig = _record_spans(text)
        self.notes = notes
        return []


def pretty(v, ind, unit):
    """JSON for a value inside a record: scalars and lists of scalars on one line (like "Regions": [-1]), small
    flat objects on one line, anything bigger over indented lines."""
    d = lambda x: json.dumps(x, ensure_ascii=False)
    flat = lambda x: not isinstance(x, (dict, list))
    if isinstance(v, dict) and v:
        if all(flat(x) for x in v.values()):
            one = "{ " + ", ".join(f"{d(k)}: {d(x)}" for k, x in v.items()) + " }"
            if len(one) <= 72: return one
        inner = ind + unit
        return "{\n" + ",\n".join(f"{inner}{d(k)}: {pretty(x, inner, unit)}" for k, x in v.items()) + f"\n{ind}}}"
    if isinstance(v, list) and v and not all(flat(x) for x in v):
        inner = ind + unit
        return "[\n" + ",\n".join(f"{inner}{pretty(x, inner, unit)}" for x in v) + f"\n{ind}]"
    return d(v)


def _flat_meta(rec_text):
    """True when an editor-written nested key (PortraitFocus / PortraitTags) sits on one long line (older tool versions)."""
    return any(len(l) > 100 and ('"PortraitFocus"' in l or '"PortraitTags"' in l) for l in rec_text.split("\n"))


def _record_spans(text):
    """Each top-level record of the array with its exact text (leading indentation of its line included), found by
    brace matching so it also works for files with other JSON errors; records whose own text is not valid JSON are
    left out (they get rewritten on save)."""
    out = []; t = text.replace("\r\n", "\n")
    i = t.find("[")
    if i < 0: return out
    depth, start, ins, esc, prev_end = 0, None, False, False, None
    for k in range(i + 1, len(t)):
        c = t[k]
        if ins:
            if esc: esc = False
            elif c == "\\": esc = True
            elif c == '"': ins = False
            continue
        if c == '"': ins = True
        elif c == "{":
            if depth == 0: start = k
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0 and start is not None:
                seg = t[start:k + 1]
                try: obj = json.loads(seg)
                except ValueError: obj = None
                ls = t.rfind("\n", 0, start) + 1
                pre = t[ls:start] if t[ls:start].strip() == "" else ""
                if prev_end is None:                          # text between "[" and the first record
                    sep = t[i + 1:ls if pre else start]
                    if sep.strip(): sep = None
                else:
                    sep = t[prev_end:ls if pre else start]
                    if sep.count(",") != 1 or sep.replace(",", "").strip(): sep = None
                out.append((obj if isinstance(obj, dict) else None, pre + seg, sep))
                start = None; prev_end = k + 1
        elif c == "]" and depth == 0: break
    return out


def set_field(r, key, value):
    """Set r[key] in place; a new key goes to its usual position (FIELD_ORDER), existing order is kept."""
    if key in r or key not in FIELD_ORDER:
        r[key] = value; return
    pos = FIELD_ORDER.index(key); items = list(r.items()); at = len(items)
    for i, (k, _) in enumerate(items):
        if k in FIELD_ORDER and FIELD_ORDER.index(k) > pos: at = i; break
    items.insert(at, (key, value)); r.clear(); r.update(items)


def replacement_label(r):
    return f'{r.get("TextureArchive")}_{r.get("TextureRecord")}-0 - {r.get("ReplaceTextureArchive")}_{r.get("ReplaceTextureRecord")}-0'


def auto_portrait(r):
    return int(r.get("ReplaceTextureArchive", 0)) * 100 + int(r.get("ReplaceTextureRecord", 0))


def record_issues(r, archive=None, index=None, resolver=None):
    """-> list of (level, field key or None, message). Level: error | warn."""
    out = []
    for k, v in r.items():
        if v is None or (isinstance(v, str) and v.strip() == "" and k not in ("Description",)):
            out.append(("error", k, f"{k} is blank"))
    for k in REQUIRED:
        if k not in r: out.append(("error", k, f"{k} missing"))
    for k in INT_FIELDS:
        if k in r and r[k] is not None and not (isinstance(r[k], int) and not isinstance(r[k], bool)):
            out.append(("error", k, f"{k} must be a whole number"))
    if not isinstance(r.get("Regions", []), list): out.append(("error", "Regions", "Regions must be a list"))
    try:
        if int(r["QualityMin"]) > int(r["QualityMax"]):
            out.append(("warn", "QualityMin", "QualityMin > QualityMax")); out.append(("warn", "QualityMax", "QualityMin > QualityMax"))
    except Exception: pass
    if archive and archive >= 69000 and isinstance(r.get("ReplaceTextureArchive"), int) and r["ReplaceTextureArchive"] not in (archive, archive + 1):
        out.append(("warn", "ReplaceTextureArchive", f"ReplaceTextureArchive {r['ReplaceTextureArchive']} is outside this file's archive {archive}"))
    if "Replacement" in r and r["Replacement"] and r["Replacement"] != replacement_label(r):
        out.append(("warn", "Replacement", f"Replacement label is stale (Auto gives {replacement_label(r)})"))
    ra, rr = r.get("ReplaceTextureArchive"), r.get("ReplaceTextureRecord")
    if index is not None and isinstance(ra, int) and isinstance(rr, int) and ra >= 512 and not index.flat_frames(ra, rr):
        out.append(("warn", "ReplaceTextureRecord", f"no sprite PNG found for {ra:03d}_{rr}-0"))
    fp = r.get("FlatPortrait")
    if resolver is not None and isinstance(fp, int) and fp >= 1000 and not resolver.determine_cif(fp):
        msg = f"no portrait PNG for Portrait ID {fp}"
        if isinstance(ra, int) and isinstance(rr, int):
            a = auto_portrait(r)
            if a != fp and resolver.determine_cif(a): msg += f" (portraits exist for {a}: click Auto)"
        out.append(("warn", "FlatPortrait", msg))
    return out


def validate_record(r, archive=None):
    return [(l, m) for l, _, m in record_issues(r, archive)]


def validate_record_list(records, archive=None):
    out = []
    for i, r in enumerate(records):
        for lvl, msg in validate_record(r, archive): out.append((lvl, f"record {i + 1}: {msg}"))
    return out


def _overlap(a, b):
    def anyeq(x, y): return x is None or y is None or x == -1 or y == -1 or x == y
    ra, rb = a.get("Regions") or [-1], b.get("Regions") or [-1]
    if not (-1 in ra or -1 in rb or set(ra) & set(rb)): return False
    for k in ("FactionId", "BuildingType", "LocationTypes", "SocialGroup"):
        if not anyeq(a.get(k), b.get(k)): return False
    try:
        if int(a["QualityMax"]) < int(b["QualityMin"]) or int(b["QualityMax"]) < int(a["QualityMin"]): return False
    except Exception: pass
    return True


def check_all(files, index=None, resolver=None):
    """-> list of (level, file name, record no or '', message)."""
    out = []; labels = {}; by_tex = {}
    for f in files:
        if f.error: out.append(("error", f.name, "", f"invalid JSON ({f.error}); editor read it with fixes: {', '.join(f.fixes) or 'none possible'}"))
        for i, r in enumerate(f.records):
            for lvl, msg in validate_record(r, f.archive): out.append((lvl, f.name, i + 1, msg))
            lab = r.get("Replacement")
            if lab: labels.setdefault(lab, []).append((f.name, i + 1))
            by_tex.setdefault((r.get("TextureArchive"), r.get("TextureRecord")), []).append((f, i, r))
            if index is not None and isinstance(r.get("ReplaceTextureArchive"), int) and isinstance(r.get("ReplaceTextureRecord"), int):
                if not index.flat_frames(r["ReplaceTextureArchive"], r["ReplaceTextureRecord"]) and r["ReplaceTextureArchive"] >= 512:
                    out.append(("warn", f.name, i + 1, f'no PNG found for replacement {r["ReplaceTextureArchive"]:03d}_{r["ReplaceTextureRecord"]}-0'))
            if resolver is not None and isinstance(r.get("FlatPortrait"), int) and r["FlatPortrait"] >= 1000:
                if not resolver.determine_cif(r["FlatPortrait"]):
                    out.append(("warn", f.name, i + 1, f'no portrait PNG for FlatPortrait {r["FlatPortrait"]}'))
    for lab, where in labels.items():
        if len(where) > 1: out.append(("warn", where[0][0], where[0][1], f'Replacement "{lab}" used {len(where)}x: ' + ", ".join(f"{n} #{i}" for n, i in where)))
    for (ta, tr), lst in by_tex.items():
        seen = set()
        for x in range(len(lst)):
            fa, ia, a = lst[x]
            rivals = [(fb, ib) for (fb, ib, b) in lst if b is not a and b.get("Priority") == a.get("Priority") and _overlap(a, b)]
            dup = [(fb, ib) for (fb, ib, b) in lst if b is not a and b.get("ReplaceTextureArchive") == a.get("ReplaceTextureArchive")
                   and b.get("ReplaceTextureRecord") == a.get("ReplaceTextureRecord") and b.get("NameBank") == a.get("NameBank")
                   and b.get("Gender") == a.get("Gender") and _overlap(a, b)]
            if dup and id(a) not in seen:
                out.append(("conflict", fa.name, ia + 1, "duplicate: same replacement, name bank and gender for NPC "
                            f"{ta}_{tr} with overlapping conditions: also " + ", ".join(f"{fb.name} #{ib + 1}" for fb, ib in dup)))
                seen.add(id(a)); seen.update(id(fb.records[ib]) for fb, ib in dup)
            if rivals:
                out.append(("overlap", fa.name, ia + 1, f"competes with {len(rivals)} other record(s) for NPC {ta}_{tr} at priority {a.get('Priority')}: "
                            + ", ".join(f"{fb.name} #{ib + 1}" for fb, ib in rivals[:6]) + (" ..." if len(rivals) > 6 else "")))
    order = {"error": 0, "conflict": 1, "warn": 2, "overlap": 3}
    return sorted(out, key=lambda t: (order.get(t[0], 9), t[1], str(t[2])))
