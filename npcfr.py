# npcfr.py - load / validate / save Weeberfall NPC Flat Replacer JSON files (one JSON array per category file).
import json, re
from pathlib import Path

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


    def to_text(self):
        """Records that did not change keep their text exactly as written in the file; changed/new records are written
        with the file's indentation, nested values (PortraitFocus, PortraitTags...) spread over indented lines."""
        parts = []; hits = []; unit = self.key_indent[len(self.obj_indent):] if self.key_indent.startswith(self.obj_indent) else "\t"
        unit = unit or "\t"; used = set()
        for r in self.records:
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
        text = self.to_text(); json.loads(text)          # strict round-trip check
        tmp = self.path.with_suffix(".tmp"); tmp.write_bytes(text.encode("utf-8")); tmp.replace(self.path)
        self.error = None; self.fixes = []; self.dirty = False; self.orig = _record_spans(text)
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
