"""Interior Shuffle page: edit the Interior Shuffle mod's rule files (StreamingAssets/InteriorShuffle/*.json) and pose files
(StreamingAssets/NpcPoses/*.json) in the NPC Editor's layout, and use the game link to look at an NPC in game, see why it
moved or stayed, and make a "stays here" rule for its replacer in one click.
File format and link API: research/interior-shuffle-rules-contract.md (Interior Shuffle 1.1.0+)."""
import json, os, random, re, tkinter as tk
from pathlib import Path
from tkinter import ttk, filedialog
from PIL import Image, ImageTk

import weeberfall_editor as E
import dfdata as D
from weeberfall_editor import PANEL, BG, FG, TEXT, DIM, BAD, btn, btn_face, olab, OCheck, Tip, CText, Glass

RULES_FORMAT = "InteriorShuffle rules v1"
POSES_FORMAT = "NpcPoses v1"
DEFAULT_FILE = "DevTool.json"
# DFLocation.BuildingTypes names (the mod compares them by name, any case)
BTYPES = ["Alchemist", "HouseForSale", "Armorer", "Bank", "Bookseller", "ClothingStore", "FurnitureStore", "GemStore",
          "GeneralStore", "Library", "GuildHall", "PawnShop", "WeaponSmith", "Temple", "Tavern", "Palace",
          "House1", "House2", "House3", "House4", "House5", "House6", "Ship", "Special1", "Special2", "Special3", "Special4"]
ANY = "Any"
POSES = ["Stand", "Sit", "Fixed"]
STAY_VALUES = ["Stays put", "May move", "Not set"]
KINDS = ["NPC rule", "Quest spot rule"]
SCOPES = ["This spot only", "Anywhere in buildings like this", "This building type", "Everywhere"]
INT_KEYS = ("MapID", "BuildingKey", "Spot")


def solid(parent):
    f = tk.Frame(parent, bg=BG, highlightthickness=1, highlightbackground="#000000", padx=6, pady=4); f._solid = True
    return f


def plain(parent, text, fg=FG):
    """Readable label on a dark box (no outline art), wraps long paths."""
    return tk.Label(parent, text=text, bg=BG, fg=fg, font=("Segoe UI", 9), justify="left", anchor="w", padx=4, pady=2)


def tail(p, n=3):
    if p is None: return "(not set)"
    parts = Path(p).parts
    return str(p) if len(parts) <= n + 1 else "…\\" + "\\".join(parts[-n:])


class SFile:
    def __init__(self, kind, path, data):
        self.kind, self.path, self.data, self.dirty = kind, Path(path), data, False

    @property
    def name(self): return f"{'Rules' if self.kind == 'rules' else 'Poses'}/{self.path.name}"

    def entries(self):
        if self.kind == "rules": return self.data.setdefault("Rules", [])
        out = []
        for sec in ("Replacement", "Vanilla"):
            for k, v in (self.data.get(sec) or {}).items(): out.append((sec, k, v))
        return out


def rule_text(r):
    """One list line: the NPC's Description (from its NPC Flat Replacer record, else the texture name), then a short state."""
    if isinstance(r.get("QuestSpot"), list):
        q = ",".join(f"{x:g}" if isinstance(x, (int, float)) else "?" for x in r["QuestSpot"])
        return (r.get("Description") or f"Quest spot ({q})") + (": NPCs may use it" if r.get("Use", True) else ": not for NPCs")
    who = r.get("Description") or r.get("Replacement") or (r.get("ReplacedBy") and f"replacer {r['ReplacedBy']}") \
        or (r.get("Vanilla") and f"vanilla {r['Vanilla']}") or "anyone"
    n = len(r["AlsoAt"]) if isinstance(r.get("AlsoAt"), list) else 0
    st = ["Stays put"] if r.get("Stay") is True else ["May move"] if r.get("Stay") is False else []
    if n: st.append(f"{n} extra spot{'s' if n != 1 else ''}")
    if not st: st = ["(not set)"]
    if not (isinstance(r.get("Spot"), int) or isinstance(r.get("BuildingKey"), int) or r.get("Layout")):
        st.append("in every " + str(r["BuildingType"]) if r.get("BuildingType") else "everywhere")
    return f"{who}: {', '.join(st)}"


def rule_where(r):
    """Second line (tooltip): what the rule matches and where."""
    p = []
    for k, t in (("Replacement", "replacer"), ("ReplacedBy", "replacer"), ("Vanilla", "original")):
        if r.get(k): p.append(f"{t} {r[k]}")
    if r.get("Layout"): p.append(f"every building with layout {r['Layout']}")
    if isinstance(r.get("MapID"), int): p.append(f"map {r['MapID']}")
    if isinstance(r.get("BuildingKey"), int): p.append(f"building {r['BuildingKey']}")
    if r.get("BuildingType"): p.append(str(r["BuildingType"]))
    if isinstance(r.get("Spot"), int): p.append(f"spot {r['Spot']}")
    if isinstance(r.get("QuestSpot"), list): p.append("quest spot (" + ", ".join(f"{x:g}" for x in r["QuestSpot"] if isinstance(x, (int, float))) + ")")
    if isinstance(r.get("AlsoAt"), list) and r["AlsoAt"]:
        p.append("extra spots " + "; ".join("(" + ", ".join(f"{x:g}" for x in q) + ")" for q in r["AlsoAt"]))
    if r.get("Note"): p.append(f"note: {r['Note']}")
    return ", ".join(p) or "matches everyone everywhere"


IDENT = ("Replacement", "ReplacedBy", "Vanilla", "Layout", "MapID", "BuildingKey", "BuildingType", "Spot")
QUEST_FILE = "QuestSpots.json"
OTHER_FILE = "Other.json"


def with_description(desc, r):
    """The rule with Description as its first key (like the NPC Flat Replacer records)."""
    out = {"Description": desc} if desc else {}
    out.update((k, v) for k, v in r.items() if k != "Description")
    return out


class ShuffleEditor:
    def __init__(self, app, canvas, editor):
        self.app, self.cv, self.ed = app, canvas, editor
        cfg = app.cfg
        # where the rule / pose files live: set in Folders (here or in the NPC Editor's Folders), else <StreamingAssets>/InteriorShuffle
        # and <StreamingAssets>/NpcPoses. The game reads only those two folders of its own StreamingAssets.
        self.rules_dir = tk.StringVar(value=cfg.get("shuffle_rules", "")); self.poses_dir = tk.StringVar(value=cfg.get("shuffle_poses", ""))
        editor.shuffle_dirs = (self.rules_dir, self.poses_dir)
        self.files = []; self.fi = None; self.ei = None; self._loading = False
        self.info = None; self.qspots = []; self.link_on = bool(cfg.get("sh_link", True))
        self.follow = tk.BooleanVar(value=cfg.get("sh_follow", True))
        self.scope = tk.StringVar(value=cfg.get("sh_scope", SCOPES[0]) if cfg.get("sh_scope") in SCOPES else SCOPES[0])
        self.pose_pick = tk.StringVar(value="Stand")
        self._last = {}; self._last_aim = None; self._sprite_key = None; self._imgs = {}
        self.build_mid(); self.build_left(); self.build_right()
        self.panels = [self.left, self.right]
        top = self.cv.winfo_toplevel()
        for seq in ("<Control-s>", "<Control-S>"):
            top.bind(seq, lambda e: (self.save_all(), "break")[1] if getattr(self.app, "mode", "") == "shuffle" else None, add="+")
        self.follow.trace_add("write", lambda *a: self.keep_cfg())
        self.scope.trace_add("write", lambda *a: self.keep_cfg())
        self.cv.after(500, self.reload)

    def keep_cfg(self):
        self.app.cfg.update(shuffle_rules=self.rules_dir.get().strip(), shuffle_poses=self.poses_dir.get().strip(), sh_follow=self.follow.get(), sh_scope=self.scope.get(), sh_link=self.link_on)
        self.ed.save_cfg_soon()

    # ------------------------------------------------------------------ left: files + entries
    def build_left(self):
        self.left = tk.Frame(self.cv, bg=PANEL); f = E.skin(self.left, seed=1); f.config(padx=6, pady=6)
        top = tk.Frame(f, bg=PANEL); top.pack(fill="x")
        self.fd_btn = b = btn(top, "Folders", self.toggle_folders); b.pack(side="left")
        Tip(b, lambda e: "Set the rules folder and the poses folder (click again to close). Empty = the InteriorShuffle and NpcPoses "
                         "folders of the NPC Editor's StreamingAssets folder (or the one the connected game reports); made on first save.")
        b = btn(top, "Reload", self.reload); b.pack(side="left", padx=4)
        Tip(b, lambda e: "Read the rule and pose files again from disk (unsaved changes are lost)")
        b = btn(top, "Open folder", self.open_folder); b.pack(side="left")
        # solid dark boxes (not see-through): long paths stay readable over the pillar art
        self.fd_box = solid(f); self.fd_on = False; self.fd_top = top
        self.folder_lab = plain(f, "", fg=DIM); self.folder_lab.pack(anchor="w", fill="x", pady=(2, 0))
        self.folder_lab.bind("<Configure>", lambda e: self.folder_lab.config(wraplength=max(100, e.width - 8)))
        Tip(self.folder_lab, lambda e: f"Rules: {self.folder('rules') or '(not set)'}\nPoses: {self.folder('poses') or '(not set)'}"
                                       + (f"\nThe connected game reads: {self.game_sa()}" if self.game_sa() else ""))
        self.gf_btn = btn(f, "Use the game's folders", self.use_game_folders, accent=True)
        Tip(self.gf_btn, lambda e: "Switch to the InteriorShuffle and NpcPoses folders of the StreamingAssets folder the connected game "
                                   f"really reads ({self.game_sa()}), and copy your rule and pose files there (the old copies stay).")
        hdr = tk.Frame(f, bg=PANEL); hdr.pack(fill="x", pady=(6, 0))
        olab(hdr, "Files").pack(side="left")
        self.nf_btn = btn(hdr, "New file", self.toggle_new_file); self.nf_btn.pack(side="left", padx=(6, 0))
        Tip(self.nf_btn, lambda e: "Make a new rule or pose file (click again to close)")
        self.nf_hdr = hdr; self.nf_box = tk.Frame(f, bg=PANEL); self.nf_on = False
        self.flb = self._listbox(f, 5); self.flb.bind("<<ListboxSelect>>", lambda e: self.pick_file())
        self.flb.bind("<Button-3>", self.ctx_file); self.flb.bind("<F2>", lambda e: self.rename_file())
        Tip(self.flb, lambda e: "Rule files are read in name order after the mod's own Rules.json; the LAST matching rule wins, so later "
                                "files win. Pose files work the same way (later files win). * = unsaved.")
        self.elab = olab(f, "Rules"); self.elab.pack(anchor="w", pady=(6, 0))
        self.elb = self._listbox(f, 8); self.elb.bind("<<ListboxSelect>>", lambda e: self.pick_entry())
        self.elb.bind("<Button-3>", self.ctx_entry)
        Tip(self.elb, lambda e: self.entry_tip(e) or "Rules of this file, checked top to bottom: the last one that matches an NPC wins.")
        self.status = olab(f, "", fg=DIM, wraplength=310, justify="left")
        row = tk.Frame(f, bg=PANEL); row2 = tk.Frame(f, bg=PANEL)
        for t, c, tip in (("New", self.new_entry, "Add a rule (or a pose line) under the selected one"),
                          ("Copy", self.copy_entry, "Copy the selected rule"),
                          ("Delete", self.del_entry, "Delete the selected rule or pose line")):
            b = btn(row, t, c); b.pack(side="left", padx=(0, 3)); Tip(b, lambda e, t=tip: t)
        for t, c in (("▼", lambda: self.move(1)), ("▲", lambda: self.move(-1))):
            btn(row, t, c).pack(side="right", padx=(3, 0))
        self.save_btn = btn(row2, "Save", self.save_all, accent=True); self.save_btn.pack(side="right")
        Tip(self.save_btn, lambda e: "Save every changed rule/pose file (Ctrl+S). While you are inside a building the game picks the "
                                     "change up within 2 seconds (at once with the game link). Nobody moves until you press Shuffle again or "
                                     "Another day (Shuffle page) or enter the building again.")
        self.status.pack(side="bottom", fill="x", pady=(4, 0))
        row2.pack(side="bottom", fill="x", pady=(4, 0), before=self.status)
        row.pack(side="bottom", fill="x", pady=(4, 0), before=row2)

    def _listbox(self, parent, h):
        fr = tk.Frame(parent, bg=PANEL); fr.pack(fill="both", expand=True, pady=(2, 0))
        lb = tk.Listbox(fr, height=h, exportselection=False, bg=BG, fg=FG, relief="sunken", bd=2, selectbackground=E.ACCENT,
                        selectforeground="white", highlightthickness=0, activestyle="none")
        sb = ttk.Scrollbar(fr, command=lb.yview, style="Stone.Vertical.TScrollbar"); lb.config(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y"); lb.pack(side="left", fill="both", expand=True)
        return lb

    def say(self, text):
        self.status.config(text=text)
        sm = getattr(self, "s_msg", None)      # the Spots page shows its results right under its buttons too
        if sm is not None and self.app.cfg.get("sh_page") == "spots": sm.config(text=text); self.repaint()

    # ------------------------------------------------------------------ folders / files
    def game_sa(self):
        """The StreamingAssets folder the connected game really reads (link hello), else None."""
        h = getattr(self.ed, "gl_hello", None) or {}
        s = (h.get("sa") or "").strip()
        return Path(s) if s else None

    def sa(self):
        """For empty folder settings: the connected game's StreamingAssets first (that is what it reads), else the NPC
        Editor's StreamingAssets folder; remembered, so it also works while the game is closed."""
        g = self.game_sa()
        if g:
            if self.app.cfg.get("shuffle_game_sa") != str(g): self.app.cfg["shuffle_game_sa"] = str(g); self.ed.save_cfg_soon()
            return g
        s = self.app.cfg.get("shuffle_game_sa") or self.ed.streaming_dir.get().strip()
        return Path(s) if s else None

    def game_mismatch(self):
        """[(kind, our folder, the game's folder)] where the game would not read our files."""
        g = self.game_sa()
        if not g: return []
        out = []
        for kind, sub in (("rules", "InteriorShuffle"), ("poses", "NpcPoses")):
            ours, theirs = self.folder(kind), g / sub
            if ours is not None and ours.name.lower() == sub.lower() and self.is_mo2(ours): continue     # MO2 maps it there
            if ours is None or os.path.normcase(os.path.normpath(str(ours))) != os.path.normcase(os.path.normpath(str(theirs))):
                out.append((kind, ours, theirs))
        return out

    def use_game_folders(self):
        """Follow the game's own folders; copy the files from the old folders there (the old copies stay)."""
        mm = self.game_mismatch()
        if not mm: return self.say("The folders already are the game's.")
        import shutil
        copied, skipped = [], []
        for kind, ours, theirs in mm:
            if ours and ours.is_dir():
                for fp in sorted(ours.glob("*.json")):
                    dst = theirs / fp.name
                    if dst.exists(): skipped.append(fp.name); continue
                    theirs.mkdir(parents=True, exist_ok=True); shutil.copy2(fp, dst); copied.append(fp.name)
            (self.rules_dir if kind == "rules" else self.poses_dir).set("")
        self.keep_cfg(); self.reload(force=True)
        sent = self.link_send({"t": "shuffle", "do": "reload"}, quiet=True)
        self.say("Now using the game's folders (" + tail(self.game_sa(), 2) + ")."
                 + (f" Copied {len(copied)} file(s) there: {', '.join(copied[:6])}." if copied else "")
                 + (f" Already there, not copied: {', '.join(skipped[:6])}." if skipped else "")
                 + (" The game reloads the rules (nobody moves until you shuffle)." if sent else ""))

    def folder(self, kind):
        """Rules or poses folder: as set, else <StreamingAssets>/InteriorShuffle or NpcPoses (None if nothing is known)."""
        v = (self.rules_dir if kind == "rules" else self.poses_dir).get().strip()
        if v: return Path(v)
        p = self.sa()
        return p / ("InteriorShuffle" if kind == "rules" else "NpcPoses") if p else None

    @staticmethod
    def is_mo2(path):
        """<MO2 mod>/InteriorShuffle: MO2 maps a mod folder's contents onto the game's StreamingAssets (its mods hold
        Mods/<name>.dfmod), so this folder is StreamingAssets/InteriorShuffle for a game started from MO2."""
        try: return path is not None and (path.parent / "meta.ini").is_file()
        except Exception: return False

    @classmethod
    def folder_warning(cls, path, sub):
        if path is None: return ""
        if path.name.lower() == sub.lower() and cls.is_mo2(path): return ""
        if path.name.lower() != sub.lower() or path.parent.name.lower() != "streamingassets":
            return f"Not a ...\\StreamingAssets\\{sub} folder: the game will not read these files there."
        return ""

    def toggle_folders(self):
        if self.fd_on:
            for w in self.fd_box.winfo_children():
                if w is not getattr(self.fd_box, "_glass", None): w.destroy()
            self.fd_box.pack_forget(); self.fd_on = False
            self.folder_lab.pack(anchor="w", fill="x", pady=(2, 0), after=self.fd_top)
            img = btn_face("Folders", False, 12); self.fd_btn.config(image=img[0], width=img[1], height=img[2]); self.fd_btn._img = img
            self.keep_cfg(); self.reload(); return self.repaint()
        self.fd_on = True
        img = btn_face("Folders", True, 12); self.fd_btn.config(image=img[0], width=img[1], height=img[2]); self.fd_btn._img = img
        B = self.fd_box; B.pack(fill="x", pady=(2, 0), after=self.fd_top); self.folder_lab.pack_forget()
        for kind, var, sub, text in (("rules", self.rules_dir, "InteriorShuffle", "Rules folder"), ("poses", self.poses_dir, "NpcPoses", "Poses folder")):
            plain(B, text, fg=TEXT).pack(anchor="w", pady=(2, 0))
            r = tk.Frame(B, bg=BG); r.pack(fill="x")
            e = tk.Entry(r, textvariable=var, bg=BG, fg=FG, insertbackground=FG, relief="sunken", bd=2)
            e.pack(side="left", fill="x", expand=True, ipady=1)
            Tip(e, lambda ev, k=kind, s=sub: f"Empty = {self.folder(k) or '<StreamingAssets>/' + s} (the NPC Editor's StreamingAssets "
                                             f"folder). The game reads only <its StreamingAssets>/{s}.")
            btn(r, "…", lambda v=var, k=kind: v.set(filedialog.askdirectory(initialdir=str(self.folder(k) or "") or None) or v.get())
                ).pack(side="right", padx=(4, 0))
            w = plain(B, "", fg=E.WARN); w.pack(anchor="w", fill="x")
            w.bind("<Configure>", lambda e, w=w: w.config(wraplength=max(100, e.width - 8)))
            def upd(*a, k=kind, s=sub, w=w): w.config(text=self.folder_warning(self.folder(k), s))
            var.trace_add("write", upd); upd()
        self.repaint()

    def open_folder(self):
        d = self.folder("rules")
        if not d: return self.say("Set the rules folder first (Folders).")
        if not d.is_dir(): d = d.parent
        try:
            import os; os.startfile(str(d))
        except Exception as ex: self.say(f"Could not open {d}: {ex}")

    def dirty_files(self): return [f for f in self.files if f.dirty]

    def reload(self, force=False):
        if self.dirty_files() and not force and not getattr(self, "_rl_warned", False):
            self._rl_warned = True
            return self.say("Unsaved changes: Save first, or click Reload again to drop them.")
        self._rl_warned = False
        self.files = []; self.fi = None; self.ei = None
        rd, pd = self.folder("rules"), self.folder("poses")
        mm = self.game_mismatch()
        mo2 = [k for k, d in (("rules", rd), ("poses", pd)) if self.is_mo2(d)]
        if mm:      # the connected game reads another folder: the rules saved here would never reach it
            warn = ("THE GAME DOES NOT READ THIS FOLDER. It reads " + " and ".join(str(t) for _, _, t in mm)
                    + ". Click Use the game's folders.")
        else:
            warn = " ".join(x for x in (self.folder_warning(rd, "InteriorShuffle"), self.folder_warning(pd, "NpcPoses")) if x)
        if mm:
            at = self.folder_lab if self.folder_lab.winfo_manager() else (self.fd_box if self.fd_on else self.fd_top)
            self.gf_btn.pack(anchor="w", pady=(2, 0), after=at)
        else: self.gf_btn.pack_forget()
        if mo2 and not warn:
            warn = ""
            note = ("MO2 mod folder: the game sees it as StreamingAssets when you start it from MO2. MO2 may only see NEW files "
                    "made while the game runs after a restart, so after making a new file, restart the game from MO2 once (edits to existing files "
                    "reach it while it runs).")
        else: note = ""
        self.folder_lab.config(text=(f"Rules: {tail(rd)}\nPoses: {tail(pd)}" if rd or pd else "Folders not set (Folders).")
                               + (f"\n{warn}" if warn else "") + (f"\n{note}" if note else ""),
                               fg=E.WARN if warn else DIM)
        for kind, d in (("rules", rd), ("poses", pd)):
                sub = d.name if d else ""
                if not d or not d.is_dir(): continue
                for fp in sorted(d.glob("*.json"), key=lambda x: x.name.lower()):
                    try: data = json.loads(fp.read_text(encoding="utf-8-sig"))
                    except Exception as ex:
                        self.say(f"{sub}/{fp.name}: not valid JSON ({ex}), skipped."); continue
                    if not isinstance(data, dict): continue
                    self.files.append(SFile(kind, fp, data))
        self.fill_files()
        if self.files and self.fi is None: self.select_file(0)
        elif not self.files: self.fill_entries()
        self.say(f"{sum(f.kind == 'rules' for f in self.files)} rule file(s), {sum(f.kind == 'poses' for f in self.files)} pose file(s).")

    def fill_files(self):
        sel = self.fi
        self.flb.delete(0, "end")
        for f in self.files: self.flb.insert("end", ("* " if f.dirty else "  ") + f.name)
        if sel is not None and sel < len(self.files): self.flb.selection_set(sel)
        else: self.fi = None

    def select_file(self, i):
        self.flb.selection_clear(0, "end"); self.flb.selection_set(i); self.flb.see(i); self.pick_file()

    def pick_file(self):
        s = self.flb.curselection()
        self.fi = s[0] if s else None; self.ei = None
        f = self.cur_file()
        if f: self._last[f.kind] = f.path
        self.fill_entries()

    def cur_file(self): return self.files[self.fi] if self.fi is not None and self.fi < len(self.files) else None

    def ctx_entry(self, e):
        """Right-click a rule: open its NPC in the NPC Editor."""
        f = self.cur_file()
        if not f or f.kind != "rules" or not self.elb.size(): return
        i = self.elb.nearest(e.y); bb = self.elb.bbox(i)
        if bb is None or not (bb[1] <= e.y <= bb[1] + bb[3]) or i >= len(f.entries()): return
        if i != self.ei: self.elb.selection_clear(0, "end"); self.elb.selection_set(i); self.pick_entry()
        r = f.entries()[i]; key = r.get("Replacement") or r.get("ReplacedBy")
        m = self.ed._menu()
        m.add_command(label="Open in NPC Editor", state="normal" if key else "disabled",
                      command=lambda: self.run("Open in NPC Editor", lambda: self.ed.open_npcfr(key=key)))
        self._ctx = m
        try: m.tk_popup(e.x_root, e.y_root)
        finally: m.grab_release()
        return "break"

    def open_rules_file(self, name):
        """Show this page with the rule file of this name (named like the NPC Flat Replacer file)."""
        self.app.show("shuffle")
        i = next((k for k, f in enumerate(self.files) if f.kind == "rules" and f.path.name.lower() == str(name).lower()), None)
        if i is None: return self.say(f"No Interior Shuffle rules for {name} yet (they are made when you add a rule for one of its NPCs).")
        self.select_file(i)

    def open_rule_for_record(self, rec):
        """Show this page with the rule(s) of this NPC Flat Replacer record (its texture key ReplaceTextureArchive_Record)."""
        self.app.show("shuffle")
        a, n = rec.get("ReplaceTextureArchive"), rec.get("ReplaceTextureRecord")
        if not (isinstance(a, int) and isinstance(n, int)): return self.say("This record has no replacement archive/record.")
        keys = {f"{a}_{n}", f"{a:03d}_{n}"}; rb = f"{a}/{n}"
        for k, f in enumerate(self.files):
            if f.kind != "rules": continue
            for j, r in enumerate(f.entries()):
                if r.get("Replacement") in keys or r.get("ReplacedBy") == rb:
                    self.select_file(k); self.fill_entries(j); self.pick_entry()
                    return self.say(f"{f.name}: {rule_text(r)}")
        self.say(f"No Interior Shuffle rule for {a}_{n} ({rec.get('Description') or 'no description'}) yet. Check the NPC in the game "
                 "(game link, NPC page) to make one.")

    def entry_tip(self, e):
        f = self.cur_file()
        if not f or f.kind != "rules" or not self.elb.size(): return ""
        i = self.elb.nearest(e.y)
        return rule_where(f.entries()[i]) if 0 <= i < len(f.entries()) else ""

    def fill_entries(self, keep=None):
        f = self.cur_file(); self.elb.delete(0, "end")
        self.elab.config(text="Pose lines" if f and f.kind == "poses" else "Rules")
        if f:
            for e in f.entries():
                self.elb.insert("end", rule_text(e) if f.kind == "rules" else f"{e[2]}: {'vanilla ' if e[0] == 'Vanilla' else ''}{e[1]}")
        n = self.elb.size()
        if keep is not None and n: self.ei = max(0, min(keep, n - 1)); self.elb.selection_set(self.ei); self.elb.see(self.ei)
        elif self.ei is not None and self.ei < n: self.elb.selection_set(self.ei)
        else: self.ei = None
        self.show_form()

    def pick_entry(self):
        s = self.elb.curselection(); self.ei = s[0] if s else None; self.show_form()

    def touch(self, f, refresh=True):
        f.dirty = True; self.fill_files()
        if refresh:
            keep = self.ei; self.fill_entries(keep)

    def toggle_new_file(self):
        if self.nf_on:
            for w in self.nf_box.winfo_children():
                if w is not getattr(self.nf_box, "_glass", None): w.destroy()
            self.nf_box.pack_forget(); self.nf_on = False
            img = btn_face("New file", False, 12); self.nf_btn.config(image=img[0], width=img[1], height=img[2]); self.nf_btn._img = img
            return self.repaint()
        if self.folder("rules") is None: return self.say("New file: set the folders first (Folders).")
        self.nf_on = True
        img = btn_face("New file", True, 12); self.nf_btn.config(image=img[0], width=img[1], height=img[2]); self.nf_btn._img = img
        B = self.nf_box; B.pack(fill="x", pady=(2, 0), after=self.nf_hdr)
        kind = tk.StringVar(value="Rules"); name = tk.StringVar()
        r = tk.Frame(B, bg=PANEL); r.pack(fill="x")
        cb = ttk.Combobox(r, textvariable=kind, values=["Rules", "Poses"], state="readonly", width=7, style="Stone.TCombobox"); cb.pack(side="left")
        olab(r, "Name").pack(side="left", padx=(6, 0))
        en = tk.Entry(r, textvariable=name, bg=BG, fg=FG, insertbackground=FG, relief="sunken", bd=2)
        en.pack(side="left", padx=(3, 0), fill="x", expand=True, ipady=1)
        Tip(en, lambda e: "File name (.json is added). Files are read in name order and later ones win, e.g. 50_Weeberfall.")
        def create():
            n = re.sub(r'[\\/:*?"<>|]', "", name.get().strip()).replace(" ", "_")
            if not n: return self.say("New file: type a name.")
            if not n.lower().endswith(".json"): n += ".json"
            k = "rules" if kind.get() == "Rules" else "poses"
            d = self.folder(k)
            if d is None: return self.say("Set the folders first (Folders).")
            path = d / n
            if path.exists() or any(f.path == path for f in self.files): return self.say(f"{n} already exists.")
            self.add_file(k, path); self.toggle_new_file()
        r2 = tk.Frame(B, bg=PANEL); r2.pack(fill="x", pady=(2, 0))
        btn(r2, "Create file", create, accent=True).pack(side="left")
        en.focus_set(); en.bind("<Return>", lambda e: create())
        self.repaint()

    # ------------------------------------------------------------------ right-click menu of the file list
    def ctx_file(self, e):
        i = self.flb.nearest(e.y); bb = self.flb.bbox(i)
        if bb is None or not (bb[1] <= e.y <= bb[1] + bb[3]) or i >= len(self.files): return
        if i != self.fi: self.select_file(i)
        f = self.files[i]; p = f.path; ed = self.ed
        R = lambda t, fn: (lambda: self.run(t, fn))
        m = ed._menu()
        if f.kind == "rules":
            m.add_command(label="Open in NPC Editor", command=R("Open in NPC Editor", lambda: ed.open_npcfr(file_name=p.name)))
            m.add_separator()
        m.add_command(label=f"Rename…  ({p.name})", command=R("Rename", lambda: self.rename_file(i)))
        m.add_command(label="Duplicate", command=R("Duplicate", lambda: self.duplicate_file(i)))
        m.add_separator()
        on_disk = p.exists()
        st = "normal" if on_disk else "disabled"
        m.add_command(label="Open", command=R("Open", lambda: ed._shell(p)), state=st)
        m.add_command(label="Open in Notepad", command=R("Notepad", lambda: __import__("subprocess").Popen(["notepad.exe", str(p)])), state=st)
        m.add_command(label="Open with…", command=R("Open with", lambda: ed.open_with(p)), state=st)
        m.add_separator()
        m.add_command(label="Show in Explorer", command=R("Show in Explorer", lambda: ed.show_in_explorer(p)), state=st)
        m.add_command(label="Copy full path", command=lambda: (self.cv.clipboard_clear(), self.cv.clipboard_append(str(p)), self.say(f"Copied the path of {p.name}.")))
        m.add_command(label="Copy file name", command=lambda: (self.cv.clipboard_clear(), self.cv.clipboard_append(p.name), self.say(f"Copied {p.name}.")))
        m.add_separator()
        d = ed._menu()
        d.add_command(label=f"Yes, move {p.name} to the Recycle Bin" + (" (unsaved changes are lost)" if f.dirty else ""),
                      command=R("Delete", lambda: self.delete_file(i)))
        m.add_cascade(label="Delete…", menu=d)
        if on_disk: m.add_command(label="Properties", command=R("Properties", lambda: ed.file_properties(p)))
        if f.kind == "rules":
            m.add_separator()
            t = ed._menu()
            t.add_command(label="Yes: one record per NPC (Description first); everything about one building (its quest spots too) "
                                "in one file named after the building, other rules in files named like the NPC Flat Replacer file; "
                                "emptied files go to the Recycle Bin",
                          command=R("Tidy", self.tidy_rules))
            m.add_cascade(label="Tidy all rule files…", menu=t)
        self._ctx = m
        try: m.tk_popup(e.x_root, e.y_root)
        finally: m.grab_release()
        return "break"

    def run(self, what, fn):
        try: fn()
        except Exception as ex: self.say(f"{what} failed: {ex}")

    def rename_file(self, i=None):
        """Rename in place: an entry over the file's row (Enter = rename, Escape or clicking elsewhere = cancel)."""
        i = self.fi if i is None else i
        if i is None or i >= len(self.files): return
        f = self.files[i]; bb = self.flb.bbox(i)
        if bb is None: self.flb.see(i); self.flb.update_idletasks(); bb = self.flb.bbox(i)
        if bb is None: return
        old = getattr(self, "_ren", None)
        if old is not None: old.destroy()
        var = tk.StringVar(value=f.path.stem)
        en = tk.Entry(self.flb, textvariable=var, bg=BG, fg=FG, insertbackground=FG, relief="solid", bd=1)
        en.place(x=0, y=bb[1] - 2, relwidth=1, height=bb[3] + 6); self._ren = en
        en.focus_set(); en.select_range(0, "end")
        def close(*a):
            if self._ren is en: self._ren = None
            en.destroy()
        def ok(*a):
            name = re.sub(r'[\\/:*?"<>|]', "", var.get().strip()).replace(" ", "_")
            close()
            if not name or name == f.path.stem: return
            if not name.lower().endswith(".json"): name += ".json"
            new = f.path.with_name(name)
            if new.exists() or any(x.path == new for x in self.files if x is not f): return self.say(f"{name} already exists.")
            if f.path.exists(): f.path.rename(new)
            if self._last.get(f.kind) == f.path: self._last[f.kind] = new
            oldname, f.path = f.path.name, new
            self.files.sort(key=lambda x: (x.kind != "rules", x.path.name.lower()))
            self.fi = self.files.index(f); self.fill_files(); self.select_file(self.fi)
            self.say(f"Renamed {oldname} to {name}. Files are read in name order (later ones win)."
                     + (" The game reloads the rules (nobody moves until you shuffle)." if self.link_send({"t": "shuffle", "do": "reload"}, quiet=True) else ""))
        en.bind("<Return>", ok); en.bind("<KP_Enter>", ok); en.bind("<Escape>", close); en.bind("<FocusOut>", close)

    def duplicate_file(self, i):
        f = self.files[i]; n = 2
        while True:
            new = f.path.with_name(f"{f.path.stem}_{n}.json")
            if not new.exists() and all(x.path != new for x in self.files): break
            n += 1
        g = SFile(f.kind, new, json.loads(json.dumps(f.data))); g.dirty = True
        self.files.append(g); self.files.sort(key=lambda x: (x.kind != "rules", x.path.name.lower()))
        self.fill_files(); self.select_file(self.files.index(g))
        self.say(f"Copied to {new.name} (not saved yet). Note: both files' rules count until you change one.")

    def tidy_rules(self):
        """Put every rule file in the NPC Flat Replacer layout: one record per NPC and place (its Stay and extra spots
        together, Description first). Rules about one building (and its quest spots) go in one file named after the
        building; building-type and everywhere rules in a file named like the NPC Flat Replacer file of the replacer
        (else Other.json). Same matching as before: Stay = the last one that set it, extra spots all kept,
        general rules before specific ones in each file (so the specific one still wins)."""
        src = [f for f in self.files if f.kind == "rules"]
        if not src: return self.say("No rule files to tidy.")
        if self.folder("rules") is None: return self.say("Set the folders first (Folders).")
        if not getattr(self.ed, "files", None):
            return self.say("Load the NPC Flat Replacer folder in the NPC Editor first: Tidy reads the Descriptions and file names there.")
        auto_note = re.compile(r"(: extra spots|\((" + "|".join(re.escape(x.lower()) for x in SCOPES) + r")\))$")
        groups, order, quests = {}, [], []
        conv = 0
        for f in src:
            for r in f.entries():
                if isinstance(r.get("MapID"), int) and isinstance(r.get("BuildingKey"), int) and not r.get("Layout"):
                    lay = self.layout_of(r["MapID"], r["BuildingKey"])
                    if lay:       # one building's rules -> every building with its layout (user 12-22: all Red Lanterns)
                        r = {("Layout" if k == "MapID" else k): (lay if k == "MapID" else v) for k, v in r.items() if k != "BuildingKey"}; conv += 1
                if isinstance(r.get("QuestSpot"), list):
                    q = r["QuestSpot"]
                    quests[:] = [x for x in quests if not (x.get("Layout") == r.get("Layout") and x.get("MapID") == r.get("MapID") and x.get("BuildingKey") == r.get("BuildingKey")
                                                           and sum((a - b) ** 2 for a, b in zip(x["QuestSpot"], q)) < 0.25)]
                    quests.append(with_description(r.get("Description") or "Quest spot (" + ", ".join(f"{x:g}" for x in q) + ")", r))
                    continue
                key = tuple((k, r.get(k)) for k in IDENT)
                g = groups.get(key)
                if g is None:
                    g = groups[key] = {k: r[k] for k in IDENT if k in r}; order.append(key)
                if r.get("Description") and not g.get("Description"): g["Description"] = r["Description"]
                if "Stay" in r: g["Stay"] = r["Stay"]
                for pnt in r.get("AlsoAt") or []:
                    al = g.setdefault("AlsoAt", [])
                    if not any(sum((a - b) ** 2 for a, b in zip(pnt, x)) < 0.25 for x in al): al.append(pnt)
                if r.get("Note") and not auto_note.search(str(r["Note"])): g["Note"] = r["Note"]
        out = {}
        for key in order:
            g = groups[key]
            info = {"texKey": g.get("Replacement"), "replacedBy": g.get("ReplacedBy"), "vanilla": g.get("Vanilla")}
            nf, desc = self.npcfr_of(info)
            d = g.pop("Description", None) or desc or g.get("Replacement") or g.get("ReplacedBy") or (g.get("Vanilla") and f"vanilla {g['Vanilla']}")
            out.setdefault(self.file_for_rule(g, info), []).append(with_description(d, g))
        for q in quests: out.setdefault(self.file_for_rule(q), []).append(q)
        rank = lambda r: (isinstance(r.get("QuestSpot"), list), isinstance(r.get("Spot"), int), isinstance(r.get("BuildingKey"), int), bool(r.get("Layout")),
                          bool(r.get("BuildingType")), str(r.get("Description") or "").lower())
        for name, rules in out.items():
            f = self.rules_file(name)
            f.data["Rules"] = sorted(rules, key=rank); f.dirty = True
        gone = [f for f in self.files if f.kind == "rules" and f.path.name not in out]
        for f in gone:
            if f.path.exists(): D.trash(f.path)
            self.files.remove(f)
        self.fi = None; self.fill_files()
        bad = self.save_all()
        if not bad:
            n = sum(len(v) for v in out.values())
            unnamed = sorted(x for x in out if re.fullmatch(r"Building -?\d+\.json", x))
            self.say(f"Tidied: {n} record(s) in {', '.join(sorted(out))}" + (f"; {len(gone)} old file(s) to the Recycle Bin" if gone else "") + "."
                     + (f" {conv} rule(s) for one building now apply to every building with its layout." if conv else "")
                     + (f" {', '.join(unnamed)}: the game hasn't told this app the building's name yet (needs link 1.8.6, inside that "
                        "building, any Shuffle button or Check NPC); rename the file yourself or Tidy again then." if unnamed else ""))

    def delete_file(self, i):
        f = self.files[i]
        if f.path.exists(): D.trash(f.path)
        del self.files[i]; self.fi = None; self.ei = None
        self.fill_files(); self.fill_entries()
        self.say(f"Moved {f.path.name} to the Recycle Bin."
                 + (" The game reloads the rules (nobody moves until you shuffle)." if self.link_send({"t": "shuffle", "do": "reload"}, quiet=True) else ""))

    def add_file(self, kind, path):
        data = {"Format": RULES_FORMAT, "Rules": []} if kind == "rules" else {"Format": POSES_FORMAT, "Vanilla": {}, "Replacement": {}}
        f = SFile(kind, path, data); f.dirty = True
        self.files.append(f); self.files.sort(key=lambda x: (x.kind != "rules", x.path.name.lower()))
        self.fill_files(); self.select_file(self.files.index(f))
        self.say(f"New file {f.name} (not saved yet).")
        return f

    def file_for(self, kind):
        """The selected file of that kind, else DevTool.json of that kind (made if missing)."""
        f = self.cur_file()
        if f and f.kind == kind: return f
        f = next((x for x in self.files if x.path == self._last.get(kind)), None)
        if f: return f
        d = self.folder(kind)
        if d is None: return None
        path = d / DEFAULT_FILE
        return next((x for x in self.files if x.path == path), None) or self.add_file(kind, path)

    def save_all(self):
        bad = []
        for f in self.dirty_files():
            try:
                f.path.parent.mkdir(parents=True, exist_ok=True)
                f.path.write_text(json.dumps(f.data, indent=4, ensure_ascii=False) + "\n", encoding="utf-8"); f.dirty = False
            except Exception as ex: bad.append(f"{f.name}: {ex}")
        self.fill_files()
        if bad: self.say("Not saved:\n" + "\n".join(bad))
        else:
            self.say("Saved." + (" The game reloads the rules (nobody moves until you shuffle)." if self.link_send({"t": "shuffle", "do": "reload"}, quiet=True) else ""))
        return bad

    # ------------------------------------------------------------------ entries
    def new_entry(self):
        f = self.cur_file()
        if not f: return self.say("Pick or make a file first.")
        if f.kind == "rules":
            at = (self.ei + 1) if self.ei is not None else len(f.entries())
            f.entries().insert(at, {"Stay": True}); self.ei = at
        else:
            rep = f.data.setdefault("Replacement", {}); n = 1
            while f"NewKey{n}" in rep: n += 1
            rep[f"NewKey{n}"] = "Stand"; self.ei = [e[1] for e in f.entries()].index(f"NewKey{n}")
        self.touch(f)

    def copy_entry(self):
        f = self.cur_file()
        if not f or self.ei is None or f.kind != "rules": return self.say("Pick a rule to copy.")
        f.entries().insert(self.ei + 1, json.loads(json.dumps(f.entries()[self.ei]))); self.ei += 1; self.touch(f)

    def del_entry(self):
        f = self.cur_file()
        if not f or self.ei is None: return
        if f.kind == "rules": del f.entries()[self.ei]
        else:
            sec, k, _ = f.entries()[self.ei]; f.data.get(sec, {}).pop(k, None)
        self.touch(f)

    def move(self, d):
        f = self.cur_file()
        if not f or self.ei is None or f.kind != "rules": return
        L = f.entries(); j = self.ei + d
        if not 0 <= j < len(L): return
        L[self.ei], L[j] = L[j], L[self.ei]; self.ei = j; self.touch(f)

    # ------------------------------------------------------------------ right: entry form + game link
    def build_right(self):
        self.right = tk.Frame(self.cv, bg=PANEL); outer = E.skin(self.right, seed=2); outer.config(padx=6, pady=6)
        self.r_title = olab(outer, "Rule", size=16); self.r_title.pack(anchor="w")
        self.form = tk.Frame(outer, bg=PANEL); self.form.pack(fill="x"); self.form.columnconfigure(1, weight=1)
        self.v = {k: tk.StringVar() for k in ("kind", "Stay", "Replacement", "ReplacedBy", "Vanilla", "MapID", "BuildingKey", "Layout",
                                                "BuildingType", "Spot", "Note", "Description", "qx", "qy", "qz", "Use", "psec", "pkey", "pose")}
        self.rows = {}; self.ents = {}
        def row(key, label, widget, tip):
            l = olab(self.form, label); r = len(self.rows)
            l.grid(row=r, column=0, sticky="w", padx=(0, 4), pady=1); widget.grid(row=r, column=1, sticky="ew", pady=1)
            Tip(widget, lambda e, t=tip: t); self.rows[key] = (l, widget)
        def ent(key): e = tk.Entry(self.form, textvariable=self.v[key], bg=BG, fg=FG, insertbackground=FG, relief="sunken", bd=2); self.ents[key] = e; return e
        def combo(key, vals): return ttk.Combobox(self.form, textvariable=self.v[key], values=vals, state="readonly", style="Stone.TCombobox", width=12)
        row("kind", "Kind", combo("kind", KINDS), "NPC rule: who stays or may move. Quest spot rule: a quest spawn spot NPCs may not use.")
        row("Description", "Description", ent("Description"), "What the list shows. New rules copy it from the NPC's NPC Flat Replacer "
                                                              "record (its Description), else the texture name. The game ignores it.")
        row("Stay", "Moves?", combo("Stay", STAY_VALUES), "Stays put = never moves and nobody else gets its spot. May move = moves even if it "
                                                           "is a shopkeeper, banker or barkeep. Quest NPCs never move whatever the rules say.")
        row("Replacement", "Replacer", ent("Replacement"), "NPC Flat Replacer texture name without its frame number, e.g. 69036_4 "
                                                            "(for 69036_4-0.png). Empty = any.")
        row("ReplacedBy", "Replacer a/r", ent("ReplacedBy"), "archive/record of an NPC Flat Replacer replacement that uses a game texture, "
                                                             "e.g. 182/3. Empty = any.")
        row("Vanilla", "Original a/r", ent("Vanilla"), "archive/record of the original flat, e.g. 182/3. Empty = any.")
        row("Layout", "Layout", ent("Layout"), "The building's interior (RMB block#record). Every building with this layout "
                                               "matches, e.g. all Red Lanterns. Empty = any. The game link fills it.")
        row("MapID", "Map ID", ent("MapID"), "The town/place (PlayerGPS.CurrentMapID). Empty = anywhere. The game link fills it.")
        row("BuildingKey", "Building key", ent("BuildingKey"), "The building inside that place. Empty = any building. The game link fills it.")
        row("BuildingType", "Building type", combo("BuildingType", [ANY] + BTYPES), "Only in this kind of building. Any = all.")
        row("Spot", "Spot", ent("Spot"), "The NPC's own spot in the building (its position hash). Empty = any spot. The game link fills it.")
        q = tk.Frame(self.form, bg=PANEL)
        for k in ("qx", "qy", "qz"):
            e = tk.Entry(q, textvariable=self.v[k], width=7, bg=BG, fg=FG, insertbackground=FG, relief="sunken", bd=2)
            e.pack(side="left", padx=(0, 3), fill="x", expand=True); self.ents[k] = e
        row("QuestSpot", "Quest spot", q, "x, y, z of the quest marker inside the building (local space), matched within 0.5. "
                                          "Use Quest spots on the game link to fill it.")
        row("Use", "NPCs use it", combo("Use", ["Blocked", "Allowed"]), "Blocked = no NPC is moved onto this quest spot.")
        row("psec", "Key kind", combo("psec", ["Replacement", "Vanilla"]), "Replacement = NPC Flat Replacer texture name without frame "
                                                                           "number. Vanilla = archive/record of the original flat.")
        row("pkey", "Key", ent("pkey"), "e.g. 69036_4, or 182/3 for a vanilla flat")
        row("pose", "Pose", combo("pose", POSES), "Stand (default), Sit (drawn seated, kneeling or lying: only goes to seats), "
                                                  "Fixed (the sprite includes its prop, e.g. an anvil: never moves).")
        self.also_lab = tk.Label(self.form, text="", bg=BG, fg=FG, font=("Segoe UI", 9), justify="left", anchor="w", padx=4, pady=2)
        row("AlsoAt", "Extra spots", self.also_lab, "Places this NPC may also go to (interior-local x, y, z of the feet). Add or remove "
                                                     "them on the game link's Spots page: lock the NPC, look at the floor, Add custom spot (or an NPC or quest spot, Add this spot).")
        row("Note", "Note", ent("Note"), "Your own note; the game ignores it.")
        for k, var in self.v.items(): var.trace_add("write", lambda *a, k=k: self.on_field(k))
        self.empty_lab = olab(outer, "Pick a rule on the left, or use the game link below.", fg=DIM, wraplength=320, justify="left")
        self.build_link(outer)
        self.show_form()

    def show_form(self):
        f = self.cur_file(); e = f.entries()[self.ei] if f and self.ei is not None and self.ei < len(f.entries()) else None
        self._loading = True
        try:
            for k, var in self.v.items(): var.set("")
            want = set()
            if e is not None and f.kind == "rules":
                qs = isinstance(e.get("QuestSpot"), list)
                self.v["kind"].set(KINDS[1] if qs else KINDS[0])
                for k in ("MapID", "BuildingKey", "Spot"): self.v[k].set(str(e[k]) if k in e else "")
                self.v["BuildingType"].set(e.get("BuildingType") or ANY); self.v["Note"].set(e.get("Note") or "")
                self.v["Description"].set(e.get("Description") or ""); self.v["Layout"].set(e.get("Layout") or "")
                want = {"kind", "Description", "BuildingType"} | ({"Layout"} if e.get("Layout") else set()) \
                    | ({"MapID", "BuildingKey"} if not e.get("Layout") or "MapID" in e or "BuildingKey" in e else set()) | ({"Note"} if e.get("Note") else set())
                if qs:
                    for k, x in zip(("qx", "qy", "qz"), (e["QuestSpot"] + [0, 0, 0])[:3]): self.v[k].set(f"{x:g}" if isinstance(x, (int, float)) else "")
                    self.v["Use"].set("Allowed" if e.get("Use", True) else "Blocked"); want |= {"QuestSpot", "Use"}
                else:
                    self.v["Stay"].set(STAY_VALUES[0] if e.get("Stay") is True else STAY_VALUES[1] if e.get("Stay") is False else STAY_VALUES[2])
                    for k in ("Replacement", "ReplacedBy", "Vanilla"): self.v[k].set(e.get(k) or "")
                    want |= {"Stay", "Replacement", "ReplacedBy", "Vanilla", "Spot"}
                    if isinstance(e.get("AlsoAt"), list):
                        want.add("AlsoAt")
                        self.also_lab.config(text="\n".join("(" + ", ".join(f"{x:g}" for x in q) + ")" for q in e["AlsoAt"]) or "(none)")
                self.r_title.config(text="Rule")
            elif e is not None:
                self.v["psec"].set(e[0]); self.v["pkey"].set(e[1]); self.v["pose"].set(e[2] if e[2] in POSES else "Stand")
                want = {"psec", "pkey", "pose"}; self.r_title.config(text="Pose")
            else:
                self.r_title.config(text="Rule")
            for k, (l, w) in self.rows.items():
                if k in want: l.grid(); w.grid()
                else: l.grid_remove(); w.grid_remove()
            for en in self.ents.values(): en.config(bg=BG)
            if e is None: self.empty_lab.pack(anchor="w", fill="x", after=self.form)
            else: self.empty_lab.pack_forget()
        finally: self._loading = False
        self.show_sprite(self.entry_sprite(e) if f and f.kind == "rules" and e is not None else
                         (("name", e[1]) if e is not None and e[0] == "Replacement" else self.vanilla_key(e[1]) if e is not None else None))
        self.repaint()

    @staticmethod
    def vanilla_key(s):
        m = re.match(r"^\s*(\d+)\s*/\s*(\d+)\s*$", s or "")
        return (int(m.group(1)), int(m.group(2))) if m else None

    def entry_sprite(self, e):
        if e.get("Replacement"): return ("name", e["Replacement"])
        return self.vanilla_key(e.get("ReplacedBy")) or self.vanilla_key(e.get("Vanilla"))

    def on_field(self, k):
        if self._loading: return
        f = self.cur_file()
        if not f or self.ei is None or self.ei >= len(f.entries()): return
        val = self.v[k].get()
        if f.kind == "poses":
            sec, key, pose = f.entries()[self.ei]
            nsec, nkey, npose = self.v["psec"].get() or sec, self.v["pkey"].get().strip(), self.v["pose"].get() or pose
            if not nkey: self.ents["pkey"].config(bg=BAD); return
            self.ents["pkey"].config(bg=BG)
            f.data.setdefault(sec, {}).pop(key, None); f.data.setdefault(nsec, {})[nkey] = npose
            self.ei = [(x[0], x[1]) for x in f.entries()].index((nsec, nkey))
            self.touch(f, refresh=False); self.refresh_entry_line(f)
            if k == "pkey" or k == "psec": self.show_sprite(("name", nkey) if nsec == "Replacement" else self.vanilla_key(nkey))
            return
        r = f.entries()[self.ei]
        if k == "kind":
            if val == KINDS[1]:
                for x in ("Stay", "Replacement", "ReplacedBy", "Vanilla", "Spot", "AlsoAt"): r.pop(x, None)
                r["QuestSpot"] = r.get("QuestSpot") if isinstance(r.get("QuestSpot"), list) else [0, 0, 0]; r["Use"] = False
            else:
                r.pop("QuestSpot", None); r.pop("Use", None); r.setdefault("Stay", True)
            self.touch(f); return
        if k == "Stay":
            if val == STAY_VALUES[0]: r["Stay"] = True
            elif val == STAY_VALUES[1]: r["Stay"] = False
            else: r.pop("Stay", None)
        elif k in INT_KEYS:
            s = val.strip()
            if not s: r.pop(k, None); self.ents[k].config(bg=BG)
            elif re.fullmatch(r"-?\d+", s): r[k] = int(s); self.ents[k].config(bg=BG)
            else: self.ents[k].config(bg=BAD); return
        elif k == "Description":
            f.entries()[self.ei] = r = with_description(val.strip(), r)
        elif k == "Layout":
            s = val.strip()
            if s: r[k] = s
            else: r.pop(k, None)
        elif k in ("Replacement", "ReplacedBy", "Vanilla", "Note"):
            s = val.strip()
            if k in ("ReplacedBy", "Vanilla") and s and not self.vanilla_key(s): self.ents[k].config(bg=BAD); return
            if k in self.ents: self.ents[k].config(bg=BG)
            if s: r[k] = s.replace(" ", "") if k != "Note" else s
            else: r.pop(k, None)
        elif k == "BuildingType":
            if val and val != ANY: r[k] = val
            else: r.pop(k, None)
        elif k in ("qx", "qy", "qz"):
            try: xyz = [float(self.v[c].get()) for c in ("qx", "qy", "qz")]
            except ValueError: self.ents[k].config(bg=BAD); return
            self.ents[k].config(bg=BG); r["QuestSpot"] = [round(x, 3) for x in xyz]
        elif k == "Use": r["Use"] = val == "Allowed"
        else: return
        self.touch(f, refresh=False); self.refresh_entry_line(f)
        if k in ("Replacement", "ReplacedBy", "Vanilla"): self.show_sprite(self.entry_sprite(r))

    def refresh_entry_line(self, f):
        i = self.ei; e = f.entries()[i]
        txt = rule_text(e) if f.kind == "rules" else f"{e[2]}: {'vanilla ' if e[0] == 'Vanilla' else ''}{e[1]}"
        if f.kind == "poses":       # pose lines are sorted by section: rebuild the list
            return self.fill_entries(i)
        self.elb.delete(i); self.elb.insert(i, txt); self.elb.selection_set(i)

    # ------------------------------------------------------------------ game link (shares the NPC Editor's connection)
    LINK_PAGES = (("npc", "NPC"), ("spots", "Spots"), ("shuffle", "Shuffle"), ("quest", "Quest spots"))
    LINK_TIPS = {"npc": "The looked-at NPC: why it moved or stayed, make it stay put or free to move, set its pose",
                 "spots": "Lock an NPC, then look at other places in the room and add them as spots it may also go to",
                 "shuffle": "Shuffle the room again, preview another day, reroll NPC Flat Replacer's replacers",
                 "quest": "This building's quest spawn spots: block or allow them for shuffled NPCs"}

    def build_link(self, outer):
        bar = tk.Frame(outer, bg=PANEL); bar.pack(side="bottom", fill="x", pady=(6, 0))
        # one button at one spot (the bottom): opens and closes the game link part above it
        self.link_btn = btn(bar, "Game link", self.toggle_link, accent=self.link_on); self.link_btn.pack(side="left")
        Tip(self.link_btn, lambda e: "Open or close the game link part (same button). It uses the NPC Editor's game link connection "
                                     "(Weeberfall Dev Tool Link 1.8.2+ and Interior Shuffle 1.2.3+ in the game). Everything here is "
                                     "done with these buttons; nothing needs a key in the game.")
        c = OCheck(bar, "Follow aim", self.follow); c.pack(side="right")
        Tip(c, lambda e: "Show the Interior Shuffle info of every NPC you look at in the game (off: only when you click Check NPC)")
        P = self.lpanel = tk.Frame(outer, bg=PANEL)
        self.l_state = olab(P, "", fg=DIM, wraplength=320, justify="left"); self.l_state.pack(anchor="w", fill="x")
        self.l_info = olab(P, "Look at an NPC in the game.", wraplength=320, justify="left"); self.l_info.pack(anchor="w", fill="x", pady=(2, 0))
        tabs = tk.Frame(P, bg=PANEL); tabs.pack(fill="x", pady=(4, 0))
        body = tk.Frame(P, bg=PANEL); body.pack(fill="x", pady=(3, 0))
        pg = self._pages = {k: tk.Frame(body, bg=PANEL) for k, _ in self.LINK_PAGES}
        G = self.ed.gl_buttons

        # --- NPC
        N = pg["npc"]
        G(N, [("Check NPC", lambda: self.link_send({"t": "shuffle", "do": "describe"}),
               "Ask the game about the NPC you look at (or talk to): its replacer, spot, pose, whether it moved today and why."),
              ("Open its rule", self.open_its_rule, "Select the rule that decided this NPC (if one did)")])
        r = tk.Frame(N, bg=PANEL); r.pack(fill="x", pady=(2, 0))
        cb = ttk.Combobox(r, textvariable=self.scope, values=SCOPES, state="readonly", width=22, style="Stone.TCombobox")
        cb.pack(side="left", fill="x", expand=True)
        Tip(cb, lambda e: "Where the new rule holds for this NPC's replacer:\nThis spot only = this building, this exact spot.\n"
                          "Anywhere in this building = wherever the game puts it in this building.\nThis building type = in every "
                          "building of this type.\nEverywhere = everywhere.")
        G(N, [("Stays put", lambda: self.make_rule(True), "Add a rule to the selected rule file (else DevTool.json), save it, and the "
                                                          "game reloads it (nobody moves now): this replacer never moves (in the chosen scope)."),
              ("May move", lambda: self.make_rule(False), "Same, but the replacer may move even if it is a shopkeeper, banker or barkeep.")])
        r = tk.Frame(N, bg=PANEL); r.pack(fill="x", pady=(2, 0))
        cb = ttk.Combobox(r, textvariable=self.pose_pick, values=POSES, state="readonly", width=8, style="Stone.TCombobox"); cb.pack(side="left")
        b = btn(r, "Set its pose", self.set_pose); b.pack(side="left", padx=(3, 0))
        Tip(b, lambda e: "Write this pose for the looked-at NPC's replacer (else its original flat) into the selected pose file "
                         "(else NpcPoses/DevTool.json) and save. Sit = only goes to seats, Fixed = never moves.")

        # --- Spots: lock an NPC, then add the places it may also go to
        S = pg["spots"]
        r = tk.Frame(S, bg=PANEL); r.pack(fill="x")
        self.lock_btn = btn(r, "Lock NPC", self.toggle_lock); self.lock_btn.pack(side="left")
        Tip(self.lock_btn, lambda e: "Lock the NPC you checked: 'I am now configuring this NPC'. Then look at other places in the room "
                                     "(the floor: Add custom spot; another NPC or a quest spot: Add this spot). Click again to unlock.")
        self.lock_lab = olab(S, "No NPC locked.", fg=DIM, wraplength=320, justify="left"); self.lock_lab.pack(anchor="w", fill="x", pady=(2, 0))
        self.s_lb = tk.Listbox(S, height=3, bg=BG, fg=FG, selectbackground=E.ACCENT, relief="sunken", bd=2, highlightthickness=0,
                               exportselection=False, activestyle="none")
        self.s_lb.pack(fill="x", pady=(2, 0))
        Tip(self.s_lb, lambda e: "Extra spots of the locked NPC in this building (interior-local x, y, z of the feet)")
        G(S, [("Add custom spot", self.add_spot, "Add the floor point you look at in the game (anywhere, NPC billboards are "
                                                  "looked through) as a spot the locked NPC may also go to. Saved at once; nobody "
                                                  "moves until you press Shuffle again or Another day."),
              ("Add this spot", self.add_this_spot, "Add the own spot of the NPC you look at in the game (it shows on the right "
                                                    "podium), or, when you look at no NPC, the quest spawn spot you look at, as a spot "
                                                    "the locked NPC may also go to. Saved at once; nobody moves until you shuffle."),
              ("Remove spot", self.remove_spot, "Remove the selected spot from the locked NPC")])
        self.s_msg = olab(S, "", fg=DIM, wraplength=320, justify="left"); self.s_msg.pack(anchor="w", fill="x", pady=(2, 0))

        # --- Shuffle
        H = pg["shuffle"]
        G(H, [("Shuffle again", lambda: self.link_send({"t": "shuffle", "do": "reshuffle", "salt": 0}),
               "Everyone home, then shuffle this building again with today's roll"),
              ("Another day", lambda: self.link_send({"t": "shuffle", "do": "reshuffle", "salt": random.randint(1, 99999)}),
               "Shuffle this building with another day's roll (until you leave the building)"),
              ("Everyone home", self.everyone_home,
               "Put every NPC in this building back on its own (vanilla) spot. Nothing is saved: Shuffle again, Another day or "
               "entering the building again shuffles as usual."),
              ("Reload rules", lambda: self.link_send({"t": "shuffle", "do": "reload"}), "Make the game read the rule and pose files again now")])
        r = tk.Frame(H, bg=PANEL); r.pack(fill="x", pady=(4, 0))
        olab(r, "Replacers").pack(side="left")
        cb = ttk.Combobox(r, textvariable=self.ed.tr_reroll, values=[x[0] for x in self.ed.REROLLS], state="readonly", width=20,
                          style="Stone.TCombobox")
        cb.pack(side="left", padx=(3, 0), fill="x", expand=True)
        Tip(cb, lambda e: "Which NPC Flat Replacer replacers to pick from (same list as the NPC Editor's Place page):\n"
                          "Game picks = what NPC Flat Replacer itself could choose here.\nFits here = every record whose conditions "
                          "fit this place.\nAnything = every record for that NPC's sprite.")
        G(H, [("Reroll replacers", self.ed.tr_do_reroll, "Give the NPCs other NPC Flat Replacer replacers (positions stay)"),
              ("Reroll + another day", self.reroll_and_shuffle, "Other replacers AND other positions: reroll the replacers, then "
                                                                "shuffle the building with another day's roll")])

        # --- Quest spots
        Q = pg["quest"]
        r = tk.Frame(Q, bg=PANEL); r.pack(fill="x")
        self.qm_on = False
        self.qm_btn = btn(r, "Show in game", self.toggle_markers); self.qm_btn.pack(side="left")
        Tip(self.qm_btn, lambda e: "Show this building's quest spawn spots in the game as coloured posts (green free, yellow used by a "
                                   "shuffled NPC, red blocked, cyan taken by a quest; white = selected). Click again to hide them.")
        b = btn(r, "Select looked-at", lambda: self.aim("quest")); b.pack(side="left", padx=(3, 0))
        Tip(b, lambda e: "Select the quest spot nearest to the floor point you look at in the game (within 2 m)")
        b = btn(r, "List", lambda: self.link_send({"t": "shuffle", "do": "quests"})); b.pack(side="left", padx=(3, 0))
        Tip(b, lambda e: "List this building's quest spawn spots again (free, used, blocked, occupied)")
        self.q_lb = tk.Listbox(Q, height=3, bg=BG, fg=FG, selectbackground=E.ACCENT, relief="sunken", bd=2, highlightthickness=0,
                               exportselection=False, activestyle="none")
        self.q_lb.pack(fill="x", pady=(2, 0))
        Tip(self.q_lb, lambda e: "Quest spawn spots of this building. Click one (or Select looked-at) to select it; with Show in game "
                                 "on, it turns white in the game.")
        self.q_lb.bind("<<ListboxSelect>>", lambda e: self.send_markers())
        G(Q, [("Not for NPCs", lambda: self.quest_rule(False), "Add a rule: shuffled NPCs are never moved onto the selected quest "
                                                               "spot (quests still use it). Saved at once; nobody moves until you shuffle."),
              ("Allow NPCs", lambda: self.quest_rule(True), "Add a rule: shuffled NPCs may use the selected quest spot again")])

        self._tab_btns = {}; self._tab_faces = {}
        for k, t in self.LINK_PAGES:
            b = btn(tabs, t, lambda k=k: self.show_page(k)); b.pack(side="left", padx=(0, 3)); self._tab_btns[k] = b
            Tip(b, lambda e, k=k: self.LINK_TIPS[k])
            try: self._tab_faces[k] = (btn_face(t, False, 12), btn_face(t, True, 12))
            except Exception: self._tab_faces[k] = None
        mh = 0
        for p_ in pg.values():
            p_.grid(row=0, column=0, sticky="nsew"); p_.update_idletasks(); mh = max(mh, p_.winfo_reqheight()); p_.grid_remove()
        body.columnconfigure(0, weight=1); body.rowconfigure(0, minsize=mh)
        self.show_page(self.app.cfg.get("sh_page", "npc"))
        if self.link_on: P.pack(side="bottom", fill="x", pady=(6, 0), after=bar)
        self.lbar = bar; self.locked = None
        self.update_state()

    def show_page(self, k):
        if k not in self._pages: k = "npc"
        for n, pg in self._pages.items(): (pg.grid if n == k else pg.grid_remove)()
        for n, b in self._tab_btns.items():
            fc = self._tab_faces.get(n)
            if fc: img, w, h = fc[1 if n == k else 0]; b.config(image=img, width=w, height=h)
        if self.app.cfg.get("sh_page") != k: self.app.cfg["sh_page"] = k; self.ed.save_cfg_soon()
        self.repaint()

    def reroll_and_shuffle(self):
        self.ed.tr_do_reroll()
        self.cv.after(1200, lambda: self.link_send({"t": "shuffle", "do": "reshuffle", "salt": random.randint(1, 99999)}, quiet=True))

    # ------------------------------------------------------------------ lock an NPC + its extra spots (rule key AlsoAt)
    @staticmethod
    def who_of(i):
        if i.get("texKey"): return {"Replacement": i["texKey"]}
        if i.get("replacedBy"): return {"ReplacedBy": i["replacedBy"]}
        if i.get("vanilla"): return {"Vanilla": i["vanilla"]}
        return None

    def lock_rule(self, make=False):
        """The locked NPC's one record (who + MapID + BuildingKey, NO Spot: a replacer can spawn on any spot its vanilla sprite
        has in the building, e.g. two dancer poles, and its picked spots must work from each), in any loaded rule file; made
        (with AlsoAt) if asked. An older record pinned to the NPC's spot is turned into the building-wide one."""
        L = self.locked
        if not L or not self.who_of(L): return None, None
        mp, bk = int(L.get("mapId", 0)), int(L.get("buildingKey", 0))
        ident = dict(self.who_of(L), **self.where_keys(mp, bk))
        f, r = self.find_rule(ident)
        if r is None:      # older records: this building only, or pinned to the NPC's spot -> turned into the new one
            bld = dict(self.who_of(L), MapID=mp, BuildingKey=bk)
            for old in (bld, dict(bld, Spot=int(L.get("spot", 0))), dict(ident, Spot=int(L.get("spot", 0)))):
                if old == ident: continue
                f, r = self.find_rule(old)
                if r is not None and isinstance(r.get("AlsoAt"), list):
                    if make:
                        for x in ("Spot", "MapID", "BuildingKey", "Layout"): r.pop(x, None)
                        r.update((k, v) for k, v in ident.items() if k not in r); f.dirty = True
                    break
                f = r = None       # a plain Stay rule for that building/spot stays as it is
        if r is None and make: f, r = self.new_npc_rule(ident, L)
        if r is not None and make and not isinstance(r.get("AlsoAt"), list): r["AlsoAt"] = []
        return f, r

    # ---- the rule files mirror the NPC Flat Replacer files: one record per NPC, Description first
    def npcfr_of(self, info):
        """(NPCFR file name, Description) of the replacer this NPC shows (texKey 69169_22 = ReplaceTextureArchive 69169,
        ReplaceTextureRecord 22; replacedBy "a/r" the same numbers), the Weeberfall files first."""
        key = info.get("texKey") or info.get("replacedBy") or ""
        m = re.fullmatch(r"0*(\d+)[_/](\d+)", str(key).strip())
        if not m: return None, None
        a, n = int(m.group(1)), int(m.group(2))
        for nf in sorted(getattr(self.ed, "files", []), key=lambda x: getattr(x, "source", None) is not None):
            for x in nf.records:
                if x.get("ReplaceTextureArchive") == a and x.get("ReplaceTextureRecord") == n:
                    return nf.name, (str(x.get("Description") or "").strip() or None)
        return None, None

    def find_rule(self, ident):
        """(file, rule) whose who/where keys are exactly ident (no quest spot rule), in any loaded rule file."""
        for f in self.files:
            if f.kind != "rules": continue
            for r in f.entries():
                if isinstance(r.get("QuestSpot"), list): continue
                if all(r.get(k) == ident.get(k) for k in IDENT): return f, r
        return None, None

    def remember_place(self, mp, bk, name, town, layout=""):
        """Building names and layouts come from the game (link 1.8.6 / 1.8.7). Rules for every building with one layout
        (e.g. all Red Lanterns) live in a file named after the building; rules for one building only get the town too."""
        nm = f"{name} - {town}" if town and town.lower() not in name.lower() else name
        k = f"{int(mp)}:{int(bk)}"; mem = self.app.cfg.setdefault("is_places", {}); new = {"name": nm, "layout": layout}
        lays = self.app.cfg.setdefault("is_layouts", {})
        ch = mem.get(k) != new or (layout and lays.get(layout) != name)
        mem[k] = new
        if layout: lays[layout] = name
        if ch: self.ed.save_cfg_soon()

    def layout_of(self, mp, bk):
        e = (self.app.cfg.get("is_places") or {}).get(f"{mp}:{bk}")
        return e.get("layout") if isinstance(e, dict) else None

    def where_keys(self, mp, bk):
        """Where-keys of a building rule: its Layout (all buildings like it) when the game told it, else MapID + BuildingKey."""
        lay = self.layout_of(mp, bk)
        return {"Layout": lay} if lay else {"MapID": int(mp), "BuildingKey": int(bk)}

    def layout_file(self, lay):
        nm = (self.app.cfg.get("is_layouts") or {}).get(lay) or f"Layout {lay}"
        return re.sub(r'[<>:"/\\|?*]+', "", nm).strip(" .") + ".json"

    def place_file(self, mp, bk):
        """File name for the rules of one building: its game name, else a file that already holds only that building's
        rules (not named after an NPC Flat Replacer file), else Building <key>.json."""
        nm = (self.app.cfg.get("is_places") or {}).get(f"{mp}:{bk}")
        if isinstance(nm, dict): nm = nm.get("name")
        if nm: return re.sub(r'[<>:"/\\|?*]+', "", nm).strip(" .") + ".json"
        npcfr = {f.name.lower() for f in (getattr(self.ed, "files", None) or [])} | {OTHER_FILE.lower(), QUEST_FILE.lower()}
        for f in self.files:
            if f.kind != "rules" or f.path.name.lower() in npcfr: continue
            es = f.entries()
            if es and all(r.get("MapID") == mp and r.get("BuildingKey") == bk for r in es): return f.path.name
        return f"Building {bk}.json"

    def file_for_rule(self, r, info=None):
        """Where a rule lives: rules about one building in that building's file (so a place you set up is one file),
        rules for a building type or everywhere in the file named like the NPC's NPC Flat Replacer file (else Other.json)."""
        if r.get("Layout"): return self.layout_file(r["Layout"])
        if isinstance(r.get("BuildingKey"), int) and isinstance(r.get("MapID"), int): return self.place_file(r["MapID"], r["BuildingKey"])
        nf, _ = self.npcfr_of(info or {"texKey": r.get("Replacement"), "replacedBy": r.get("ReplacedBy"), "vanilla": r.get("Vanilla")})
        return nf or OTHER_FILE

    def rules_file(self, name):
        """The rule file of this name in the rules folder (made if missing)."""
        d = self.folder("rules")
        if d is None: return None
        path = d / name
        return next((x for x in self.files if x.kind == "rules" and x.path.name.lower() == name.lower()), None) or self.add_file("rules", path)

    def new_npc_rule(self, ident, info):
        nf, desc = self.npcfr_of(info)
        f = self.rules_file(self.file_for_rule(ident, info))
        if f is None: return None, None
        r = with_description(desc or info.get("texKey") or info.get("replacedBy") or (info.get("vanilla") and f"vanilla {info['vanilla']}"), ident)
        f.entries().append(r); f.dirty = True
        return f, r

    def toggle_lock(self):
        if self.locked is None:
            if not self.info: return self.say("Check an NPC first (NPC page: Check NPC), then lock it.")
            if not self.who_of(self.info) or not self.info.get("buildingKey"):
                return self.say("Lock: check an NPC inside a building first.")
            self.locked = dict(self.info)
            L = self.slots["L"]; i = self.info      # the locked NPC stays on the left podium; the right one shows what comes next
            self.show_sprite(("name", i["texKey"]) if i.get("texKey") else self.vanilla_key(i.get("replacedBy")) or self.vanilla_key(i.get("vanilla")),
                             caption=self.orig_line(i), slot="L")
            self.show_sprite(None, slot="R")
        else:
            self.locked = None
            self.show_sprite(None, slot="R")
        img = btn_face("Lock NPC", self.locked is not None, 12); self.lock_btn.config(image=img[0], width=img[1], height=img[2]); self.lock_btn._img = img
        self.fill_spots()

    def fill_spots(self):
        self.s_lb.delete(0, "end")
        L = self.locked
        if not L:
            self.lock_lab.config(text="No NPC locked."); return self.repaint()
        who = L.get("texKey") or L.get("replacedBy") or L.get("vanilla")
        self.lock_lab.config(text=f"Configuring: {who}" + (f" (original {L.get('vanilla')})" if L.get("texKey") or L.get("replacedBy") else "")
                                  + f", spot {L.get('spot')} in building {L.get('buildingKey')}")
        f, r = self.lock_rule()
        for q in (r or {}).get("AlsoAt", []):
            self.s_lb.insert("end", "(" + ", ".join(f"{x:g}" for x in q) + ")")
        self.repaint()

    def add_spot(self):
        if not self.locked: return self.say("Lock an NPC first (Lock NPC).")
        self.aim("spot")

    def add_this_spot(self):
        """Asks the game what you look at now: an NPC (not the locked one) gives its own spot, else the quest spot looked at."""
        if not self.locked: return self.say("Lock an NPC first (Lock NPC).")
        self._this_pending = True
        if not self.link_send({"t": "shuffle", "do": "describe"}): self._this_pending = False
        else: self.say("Asking the game what you look at...")

    def add_this_from(self, i):
        L = self.locked
        if not L: return
        if i and str(i.get("spot")) == str(L.get("spot")) and str(i.get("buildingKey")) == str(L.get("buildingKey")):
            # the locked NPC itself: where it stands today is a real extra place when it has moved away from home
            who = i.get("texKey") or i.get("name") or "the locked NPC"
            try:
                h = [float(x) for x in i.get("homeLocal") or []]; d = [float(x) for x in i.get("dayLocal") or []]
            except (TypeError, ValueError): h = d = []
            if len(h) == 3 and len(d) == 3 and (d[0] - h[0]) ** 2 + (d[2] - h[2]) ** 2 > 0.25:
                return self.add_point([round(x, 3) for x in d], f"the place {who} stands on today")
            if len(h) != 3: return self.say(f"The game has no spot for {who} (Interior Shuffle has not placed it). Use Add custom spot.")
            # its own place counts too: the same replacer can spawn on another spot of the same vanilla sprite (two dancer
            # poles), and from there this one is a place to go; on this spot Interior Shuffle just skips it
            return self.add_point([round(x, 3) for x in h], f"{who}'s own place (used when this replacer spawns on another spot)")
        if i and str(i.get("spot")) != str(L.get("spot")):
            if str(i.get("mapId")) != str(L.get("mapId")) or str(i.get("buildingKey")) != str(L.get("buildingKey")):
                return self.say("That NPC is in another building than the locked NPC.")
            try: p = [round(float(x), 3) for x in i.get("homeLocal") or []]
            except Exception: p = []
            if len(p) != 3:
                return self.say(f"The game has no spot for {i.get('texKey') or i.get('name') or 'that NPC'} (Interior Shuffle has not "
                                "placed it). Use Add custom spot on the floor where it stands.")
            who = i.get("texKey") or i.get("replacedBy") or i.get("vanilla") or "that NPC"
            return self.add_point(p, f"the spot of {who} (spot {i.get('spot')})")
        self.qspots = []                       # fetch this building's quest spots fresh
        self.aim("questadd")

    def add_point(self, p, what):
        L = self.locked
        f, r = self.lock_rule(make=True)
        if r is None: return self.say("Set the folders first (Folders).")
        if any(sum((a - b) ** 2 for a, b in zip(q, p)) < 0.25 for q in r["AlsoAt"]): return self.say("That spot is already in the list.")
        r["AlsoAt"].append(p); f.dirty = True
        self.select_file(self.files.index(f)); self.fill_entries(f.entries().index(r))
        if not self.save_all():
            self.say(f"Added {what} ({', '.join(f'{x:g}' for x in p)}) for {L.get('texKey') or L.get('name') or 'the locked NPC'}. "
                     "Saved; nobody moved. Press Shuffle again or Another day (Shuffle page) to see it.")
        self.fill_spots()

    def aim(self, purpose):
        self._aim_for = purpose
        self.link_send({"t": "shuffle", "do": "aimpoint"})

    def toggle_markers(self):
        if not self.link_send({"t": "shuffle", "do": "qmarks", "on": not self.qm_on, "sel": self.q_sel()}): return
        self.qm_on = not self.qm_on
        img = btn_face("Show in game", self.qm_on, 12); self.qm_btn.config(image=img[0], width=img[1], height=img[2]); self.qm_btn._img = img
        if self.qm_on and not self.qspots: self.link_send({"t": "shuffle", "do": "quests"}, quiet=True)

    def q_sel(self):
        s = self.q_lb.curselection(); return s[0] if s else -1

    def send_markers(self):
        if self.qm_on: self.link_send({"t": "shuffle", "do": "qmarks", "on": True, "sel": self.q_sel()}, quiet=True)

    def on_aimpoint(self, m):
        why = getattr(self, "_aim_for", "spot")
        if why in ("quest", "questadd"): return self.pick_quest_at(m, add=why == "questadd")
        L = self.locked
        if not L: return
        try: p = [round(float(x), 3) for x in json.loads(m.get("local") or "null")]
        except Exception: p = None
        if not p or len(p) != 3: return self.say("Game: " + (m.get("msg") or "No spot where you look."))
        if str(m.get("mapId")) != str(L.get("mapId")) or str(m.get("buildingKey")) != str(L.get("buildingKey")):
            return self.say("That spot is in another building than the locked NPC. Unlock it, or go back into its building.")
        self.add_point(p, "the floor spot" + (f" behind {m['name']}" if m.get("name") else ""))

    def pick_quest_at(self, m, add=False):
        try: p = [float(x) for x in json.loads(m.get("local") or "null")]
        except Exception: p = None
        if not p: return self.say("Game: " + (m.get("msg") or "No floor where you look."))
        self._quest_bk = (m.get("mapId"), m.get("buildingKey"))
        if not self.qspots: self._aim_retry = (m, add); return self.link_send({"t": "shuffle", "do": "quests"})
        best = min(range(len(self.qspots)), key=lambda i: (self.qspots[i]["local"][0] - p[0]) ** 2 + (self.qspots[i]["local"][2] - p[2]) ** 2)
        q = self.qspots[best]["local"]
        if (q[0] - p[0]) ** 2 + (q[2] - p[2]) ** 2 > 4:
            return self.say("You look at no NPC (other than the locked one) and no quest spot within 2 m. Look at an NPC or a quest "
                            "spot (Quest spots page: Show in game shows them), or use Add custom spot."
                            if add else "No quest spot within 2 m of where you look.")
        self.q_lb.selection_clear(0, "end"); self.q_lb.selection_set(best); self.q_lb.see(best); self.send_markers()
        if not add: return self.say(f"Selected quest spot {best + 1} ({self.qspots[best].get('state')}).")
        L = self.locked
        if not L: return
        if str(m.get("mapId")) != str(L.get("mapId")) or str(m.get("buildingKey")) != str(L.get("buildingKey")):
            return self.say("That quest spot is in another building than the locked NPC.")
        self.add_point([round(float(x), 3) for x in q], f"quest spot {best + 1}")

    def remove_spot(self):
        s = self.s_lb.curselection(); f, r = self.lock_rule()
        if not s or r is None or s[0] >= len(r["AlsoAt"]): return self.say("Pick a spot in the list first.")
        del r["AlsoAt"][s[0]]
        if not r["AlsoAt"]: f.entries().remove(r)
        f.dirty = True; self.fill_entries(self.ei); self.save_all(); self.fill_spots()

    def toggle_link(self):
        self.link_on = not self.link_on
        if self.link_on: self.lpanel.pack(side="bottom", fill="x", pady=(6, 0), after=self.lbar)
        else: self.lpanel.pack_forget()
        img = btn_face("Game link", self.link_on, 12); self.link_btn.config(image=img[0], width=img[1], height=img[2]); self.link_btn._img = img
        self.keep_cfg(); self.repaint()

    def connected(self):
        gl = getattr(self.ed, "gl", None)
        return bool(gl and gl.connected and getattr(self.ed, "gl_hello", None))

    def everyone_home(self):
        v = str((self.ed.gl_hello or {}).get("version") or "0")
        try: old = tuple(int(x) for x in v.split(".")[:3]) < (1, 8, 5)
        except ValueError: old = True
        if self.connected() and old:
            return self.say(f"Everyone home needs Weeberfall Dev Tool Link 1.8.5 or newer in the game; the game runs {v}. Copy "
                            "'weeberfall dev tool link.dfmod' from the Build folder over the one your game loads and restart the game.")
        self.link_send({"t": "shuffle", "do": "home"})

    def link_send(self, m, quiet=False):
        if not self.connected():
            if not quiet: self.say("The game is not connected: open the NPC Editor's Game link (Connect) and start the game with the "
                                   "Weeberfall Dev Tool Link mod.")
            return False
        h = self.ed.gl_hello or {}
        if "shuffle" not in h:
            if not quiet: self.say("The game's link mod is too old for Interior Shuffle: install Weeberfall Dev Tool Link 1.8.1 or newer.")
            return False
        return bool(self.ed.gl.send(m))

    def update_state(self):
        if not self.connected(): t = "Game not connected (the NPC Editor's Game link connects)."
        else:
            h = self.ed.gl_hello or {}
            if "shuffle" not in h: t = f"Link {h.get('version')} is too old for Interior Shuffle (needs 1.8.1)."
            else: t = f"Game connected. Interior Shuffle: {h.get('shuffleVersion') or 'found'}." if h.get("shuffle") else \
                "Game connected, but Interior Shuffle 1.1.0+ is not running in it."
        self.l_state.config(text=t)

    def on_hello(self, m):
        self.update_state()
        if m.get("sa") and not self.dirty_files(): self.reload()      # follow the game's folders / show the mismatch warning
        if self.game_mismatch(): self.say("The connected game reads other rule/pose folders than this page: see the warning above.")

    def on_disconnect(self): self.update_state()

    def on_look(self, m):
        """NPC Editor got an aim change; ask Interior Shuffle about it while this page is shown."""
        if getattr(self.app, "mode", "") != "shuffle" or not self.follow.get() or m.get("none") or not m.get("static"): return
        key = (m.get("object"), m.get("seed"))
        if key == self._last_aim: return
        self._last_aim = key; self.link_send({"t": "shuffle", "do": "describe"}, quiet=True)

    def on_msg(self, m):
        do = m.get("do"); msg = m.get("msg") or ""
        if m.get("placeKey") and m.get("placeName"):
            self.remember_place(m["placeMap"], m["placeKey"], m["placeName"], m.get("placeTown") or "", m.get("placeLayout") or "")
        if msg: self.say("Game: " + msg)
        if do == "describe":
            pend, self._this_pending = getattr(self, "_this_pending", False), False
            if m.get("none") or not m.get("info"):
                self.info = None; self.l_info.config(text=msg or "No NPC in sight."); self.repaint()
                if pend: self.add_this_from(None)
                return
            try: self.info = json.loads(m["info"])
            except Exception: self.info = None
            if self.info is not None:
                self.info["name"] = m.get("name") or ""
                self.show_info()
            if pend: self.add_this_from(self.info)
        elif do == "quests":
            if m.get("buildingKey"): self._quest_bk = (m.get("mapId"), m.get("buildingKey"))
            try: self.qspots = json.loads(m.get("info") or "[]")
            except Exception: self.qspots = []
            self.q_lb.delete(0, "end")
            for q in self.qspots:
                xyz = ", ".join(f"{x:g}" for x in q.get("local", []))
                self.q_lb.insert("end", f"{q.get('state', '?')}: ({xyz})")
            m2, self._aim_retry = getattr(self, "_aim_retry", None), None
            if not self.qspots:
                self.say("You look at no NPC (other than the locked one), and this building has no quest spawn spots. Look at an NPC, "
                         "or use Add custom spot." if m2 and m2[1] else
                         "Game: this building has no quest spawn spots (or Interior Shuffle has not run here).")
            if m2 and self.qspots: self.pick_quest_at(*m2)
        elif do == "aimpoint":
            self.on_aimpoint(m)
        elif do in ("reload", "reshuffle", "home"):
            if self.info and self.follow.get(): self.link_send({"t": "shuffle", "do": "describe"}, quiet=True)
            if self.qspots or self.qm_on: self.link_send({"t": "shuffle", "do": "quests"}, quiet=True)   # states change after a shuffle
        self.repaint()

    @staticmethod
    def orig_line(i):
        return f"original {i['vanilla']}" if i.get("vanilla") and (i.get("texKey") or i.get("replacedBy")) else ""

    def show_info(self):
        i = self.info
        who = i.get("texKey") or (i.get("replacedBy") and f"replacer {i['replacedBy']}") or f"vanilla {i.get('vanilla')}"
        rule = f"{i.get('ruleFile')} rule {int(i.get('ruleIndex', -1)) + 1}" if i.get("ruleFile") else "no rule"
        lines = [f"{who}" + (f"   original {i.get('vanilla')}" if i.get("texKey") or i.get("replacedBy") else ""),
                 f"{'Moved' if i.get('moved') else 'Stayed'} today: {i.get('why')}" + (" (on a quest spot)" if i.get("onQuestSpot") else ""),
                 f"Pose {i.get('pose') or 'Stand'}" + (f" (from {i.get('poseKey')})" if i.get("poseKey") else "") + f", {rule}",
                 f"{i.get('buildingType') or 'outside'}, map {i.get('mapId')}, building {i.get('buildingKey')}, spot {i.get('spot')}",
                 f"(name in game: {i.get('name') or '?'}; only a label, rules use the PNG name)"]
        self.l_info.config(text="\n".join(lines))
        if i.get("pose") in POSES: self.pose_pick.set(i["pose"])
        self.show_sprite(("name", i["texKey"]) if i.get("texKey") else self.vanilla_key(i.get("replacedBy")) or self.vanilla_key(i.get("vanilla")),
                         caption=self.orig_line(i))
        self.repaint()

    def open_its_rule(self):
        i = self.info
        if not i: return self.say("Check an NPC first.")
        if not i.get("ruleFile"): return self.say("No rule decided this NPC.")
        f = next((x for x in self.files if x.kind == "rules" and x.path.name.lower() == str(i["ruleFile"]).lower()), None)
        if not f: return self.say(f"{i['ruleFile']} is not in this folder (the mod's own Rules.json, or another StreamingAssets folder).")
        self.select_file(self.files.index(f)); self.fill_entries(int(i.get("ruleIndex", 0)))

    def make_rule(self, stay):
        i = self.info
        if not i: return self.say("Check an NPC first (Check NPC).")
        if not i.get("buildingKey") and self.scope.get() != SCOPES[3]: return self.say("Go inside a building first.")
        ident = self.who_of(i)
        if not ident: return self.say("This NPC has no replacer or flat to make a rule for.")
        ident = dict(ident)
        sc = self.scope.get()
        if sc in (SCOPES[0], SCOPES[1]): ident.update(self.where_keys(int(i.get("mapId", 0)), int(i.get("buildingKey", 0))))
        if sc == SCOPES[0]: ident["Spot"] = int(i.get("spot", 0))
        if sc == SCOPES[2] and i.get("buildingType"): ident["BuildingType"] = i["buildingType"]
        f, r = self.find_rule(ident)
        if r is None: f, r = self.new_npc_rule(ident, i)
        if r is None: return self.say("Set the folders first (Folders).")
        r["Stay"] = bool(stay); f.dirty = True
        self.select_file(self.files.index(f)); self.fill_entries(f.entries().index(r))
        if not self.save_all(): self.say(f"{f.name}: {rule_text(r)}. Saved. Press Shuffle again (Shuffle page) to see it.")

    def quest_rule(self, use):
        s = self.q_lb.curselection()
        if not s or s[0] >= len(self.qspots): return self.say("Select a quest spot first (List, or Select looked-at).")
        mp, bk = getattr(self, "_quest_bk", (None, None))
        if not bk: return self.say("List the quest spots again (the rule needs the building).")
        where = self.where_keys(int(mp), int(bk))
        q = [round(float(x), 3) for x in self.qspots[s[0]].get("local", [0, 0, 0])]
        for f in self.files:      # the same spot already has a rule: just switch it
            if f.kind != "rules": continue
            for r in f.entries():
                qs = r.get("QuestSpot")
                if isinstance(qs, list) and len(qs) == 3 and all(r.get(k2) == v2 for k2, v2 in where.items()) \
                        and sum((a - b) ** 2 for a, b in zip(qs, q)) < 0.25:
                    r["Use"] = bool(use); f.dirty = True
                    self.select_file(self.files.index(f)); self.fill_entries(f.entries().index(r))
                    if not self.save_all(): self.say(f"{f.name}: quest spot {'allowed' if use else 'not for NPCs'} now. Saved.")
                    return
        r = dict({"Description": f"Quest spot ({', '.join(f'{x:g}' for x in q)})"}, **where, QuestSpot=q, Use=bool(use))
        f = self.rules_file(self.file_for_rule(r))
        if f is None: return self.say("Set the folders first (Folders).")
        f.entries().append(r); f.dirty = True
        self.select_file(self.files.index(f)); self.fill_entries(len(f.entries()) - 1)
        if not self.save_all(): self.say(f"{f.name}: {rule_text(r)}. Saved.")

    def add_rule(self, r):
        f = self.file_for("rules")
        if f is None: return self.say("Set the folders first (Folders).")
        f.entries().append(r); f.dirty = True
        self.select_file(self.files.index(f)); self.fill_entries(len(f.entries()) - 1)
        bad = self.save_all()
        if not bad: self.say(f"Added to {f.name}: {rule_text(r)}. Saved. Press Shuffle again (Shuffle page) to see it.")

    def set_pose(self):
        i = self.info
        if not i: return self.say("Check an NPC first (Check NPC).")
        f = self.file_for("poses")
        if f is None: return self.say("Set the folders first (Folders).")
        if i.get("texKey"): sec, key = "Replacement", i["texKey"]
        elif i.get("vanilla"): sec, key = "Vanilla", i["vanilla"]
        else: return self.say("This NPC has no texture key to set a pose for.")
        f.data.setdefault(sec, {})[key] = self.pose_pick.get(); f.dirty = True
        self.select_file(self.files.index(f))
        self.fill_entries([(x[0], x[1]) for x in f.entries()].index((sec, key)))
        if not self.save_all(): self.say(f"{f.name}: {key} = {self.pose_pick.get()}. Saved. Press Shuffle again (Shuffle page) to see it.")

    # ------------------------------------------------------------------ middle: the NPC on the podium
    def build_mid(self):
        """Two podiums like the NPC Editor: the left one previews (the checked NPC / selected rule); once an NPC is locked it
        stays on the left and whatever you look at or pick next shows on the right."""
        self.slots = {}
        for k in ("L", "R"):
            sl = dict(plat=self.cv.create_image(0, 0, anchor="n", tags=("shview",)),
                      spr=self.cv.create_image(0, 0, anchor="s", tags=("shview",)),
                      title=CText(self.cv, width=300, size=16, fill=TEXT), cap=CText(self.cv, width=300, size=14, fill=FG),
                      im=None, key=None, text="")
            for t in (sl["title"], sl["cap"]): self.cv.dtag(t.it, "edview"); self.cv.addtag_withtag("shview", t.it)
            self.slots[k] = sl
        self.cv.itemconfig("shview", state="hidden"); self.geo = None

    def show_sprite(self, key, caption=None, slot=None):
        slot = slot or ("R" if getattr(self, "locked", None) else "L")
        im = None
        if key is not None:
            try: im = self.ed.br_frame0(key, "repl")
            except Exception: im = None
        sl = self.slots[slot]
        sl["im"], sl["key"] = im, key
        name = key[1] if key and key[0] == "name" else (f"{key[0]}/{key[1]}" if key else "")
        sl["text"] = (name + ("\n" + caption if caption else "")) if key else ""     # the PNG name is what the rules key on
        self.draw_mid()

    def draw_mid(self):
        g = self.geo
        if not g: return
        W, H, lx, rx = g
        mw = rx - lx; plat = E.Editor.art().get("Platform")
        ratio = (plat.height / plat.width) if plat else 0.58
        pw = int(min(mw / 2 * 0.86, H * 0.22 / ratio)); ph = int(pw * ratio)
        ptop = int(H * 0.66) - ph // 2
        if plat is not None and self._imgs.get("plat_size") != (pw, ph):
            self._imgs["plat"] = ImageTk.PhotoImage(plat.resize((pw, ph), Image.NEAREST)); self._imgs["plat_size"] = (pw, ph)
        foot = ptop + ph * E.Editor.PLATFORM_STAND + min(30, ph * 0.2)
        locked = getattr(self, "locked", None) is not None
        titles = {"L": "Configuring" if locked else "Preview", "R": "Looking at" if locked else ""}
        for k, cx in (("L", lx + mw / 4), ("R", lx + mw * 3 / 4)):
            sl = self.slots[k]
            if plat is not None: self.cv.itemconfig(sl["plat"], image=self._imgs["plat"]); self.cv.coords(sl["plat"], cx, ptop)
            im = sl["im"]
            if im is not None:
                maxh = max(40, foot - 140); sc = min(maxh / im.height, pw * 0.8 / im.width)
                if sc >= 1: sc = int(sc)       # whole steps keep the pixel art sharp
                sp = im.resize((max(1, int(im.width * sc)), max(1, int(im.height * sc))), Image.NEAREST)
                self._imgs["spr" + k] = ImageTk.PhotoImage(sp); self.cv.itemconfig(sl["spr"], image=self._imgs["spr" + k])
            else: self.cv.itemconfig(sl["spr"], image="")
            self.cv.coords(sl["spr"], cx, foot)
            sl["title"].config(text=titles[k]); sl["title"].place(cx, 70, "n", int(mw / 2 - 20))
            sl["cap"].config(text=sl["text"]); sl["cap"].place(cx, ptop + ph + 10, "n", int(mw / 2 - 20))

    # ------------------------------------------------------------------ page
    def place(self, W, H, top):
        lw, rw = E.Editor.pillar_widths(W)
        lx, rx = max(260, lw), min(W - 280, W - rw)
        self.cv.coords(self.wins[self.left], 0, top); self.cv.itemconfig(self.wins[self.left], width=lx, height=H - top)
        self.cv.coords(self.wins[self.right], rx, 0); self.cv.itemconfig(self.wins[self.right], width=W - rx, height=H)
        self.geo = (W, H, lx, rx); self.draw_mid(); self.repaint()

    def set_visible(self, on):
        self.cv.itemconfig("shview", state="normal" if on else "hidden")
        if on:
            self.cv.tag_raise("shview"); self.update_state()
            if not self.files: self.reload()

    def repaint(self):
        if getattr(self, "_rp_job", None): self.cv.after_cancel(self._rp_job)
        def go():
            self._rp_job = None
            if getattr(self.app, "mode", None) != "shuffle": return
            self.cv.update_idletasks()
            for p in self.panels: Glass.paint(p)
            Glass.paint(self.app.tabs)
        self._rp_job = self.cv.after(40, go)
