# dfmod_pack_gui.py - window for dfmod_pack (build .dfmod files without Unity). Built into DfmodPacker.exe.
import json, os, queue, shutil, sys, tempfile, threading, time, traceback
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from PIL import Image, ImageTk

# Crash log: the exe has no console, so errors would vanish. Everything goes to %APPDATA%\DfmodPacker\crash.log
# (Python errors, Tk callback errors and hard crashes); send that file when reporting a crash.
CRASH_LOG = Path(os.environ.get("APPDATA", Path.home())) / "DfmodPacker" / "crash.log"
try:
    CRASH_LOG.parent.mkdir(parents=True, exist_ok=True)
    if CRASH_LOG.exists() and CRASH_LOG.stat().st_size > 2_000_000: CRASH_LOG.unlink()
    _crash_f = open(CRASH_LOG, "a", encoding="utf-8", buffering=1)
    _crash_f.write(f"\n==== {time.strftime('%Y-%m-%d %H:%M:%S')} start, Python {sys.version.split()[0]}, {sys.platform}\n")
    import faulthandler; faulthandler.enable(_crash_f)
    if sys.stderr is None: sys.stderr = _crash_f
    def _log_exc(et, ev, tb):
        _crash_f.write(time.strftime("%H:%M:%S ") + "".join(traceback.format_exception(et, ev, tb)))
    sys.excepthook = _log_exc
    threading.excepthook = lambda a: _log_exc(a.exc_type, a.exc_value, a.exc_traceback)
    tk.Tk.report_callback_exception = lambda self, et, ev, tb: _log_exc(et, ev, tb)
except Exception:
    pass

import dfmod_pack
import dfdata as D
import weeberfall_editor
import shuffle_editor

APP = "DFMod Packer + Weeberfall Editor"
VERSION = "0.7.31"     # bump with every GitHub release (tag v<VERSION>); the update check compares against the latest release
REPO = "MasterRoshiHehe/DFU-Weeberfall-Dev-Tool"
DEFAULT_MODS = r"D:\Modding\DFU\mods\DFU Source Codes\daggerfall-unity-1.1.1-cve-2025\Assets\Game\Mods"
CFG = Path(os.environ.get("APPDATA", Path.home())) / "DfmodPacker" / "settings.json"
PROJECTS = CFG.parent / "projects"          # <name>.dfproj.json; Save as… / Load… also take any path
PROJECT_KEYS = ("mods", "out", "targets", "npcfr", "arena2", "streaming", "weeb", "sfw", "censored", "orig_src",
                "others", "patch_dir", "report")


def load_cfg():
    try: return json.loads(CFG.read_text(encoding="utf-8"))
    except Exception: return {}


def save_cfg(d):
    try:
        CFG.parent.mkdir(parents=True, exist_ok=True); CFG.write_text(json.dumps(d, indent=2), encoding="utf-8")
    except Exception: pass


def dfmod_pack_name(j):
    """Lower-case mod title (the .dfmod file name start) from a .dfmod.json."""
    try: return json.loads(Path(j).read_text(encoding="utf-8-sig")).get("ModTitle", "").lower() or "*"
    except Exception: return "*"


def ensure_harmony_dependency(json_path):
    """A mod that carries a Harmony-patching script (Weeberfall DE's WeeberfallCensor.dll.bytes) lists Daggerfall.Harmony
    as an optional dependency, exactly like Conversation Mode. -> message when the manifest was changed, else ''."""
    json_path = Path(json_path); mod = json_path.parent
    if not any(mod.rglob("WeeberfallCensor.dll.bytes")): return ""
    info = json.loads(json_path.read_text(encoding="utf-8-sig")); deps = info.get("Dependencies") or []
    if any(str(d.get("Name", "")).lower() == "daggerfall.harmony" for d in deps if isinstance(d, dict)): return ""
    deps.append({"Name": "daggerfall.harmony", "IsOptional": True, "IsPeer": False}); info["Dependencies"] = deps
    json_path.write_text(json.dumps(info, indent=4, ensure_ascii=False), encoding="utf-8")
    return "added the optional Daggerfall.Harmony dependency (for WeeberfallCensor)"


def keep_out_of_git(folder, git_root):
    """Release .dfmods are far over GitHub's 100 MB file limit: list their folder in the checkout's local
    .git/info/exclude (never committed, the repo's own .gitignore stays untouched). -> log line or ''."""
    if not git_root: return ""
    try: rel = Path(folder).resolve().relative_to(Path(git_root).resolve()).as_posix()
    except ValueError: return ""
    line = "/" + rel.rstrip("/") + "/"
    ex = Path(git_root) / ".git" / "info" / "exclude"
    try:
        have = ex.read_text(encoding="utf-8", errors="replace").splitlines() if ex.exists() else []
        if line in have: return ""
        ex.parent.mkdir(parents=True, exist_ok=True)
        with open(ex, "a", encoding="utf-8") as f: f.write(("\n" if have and have[-1] else "") + line + "\n")
        return f"Release folder {line} kept out of git (.git/info/exclude).\n"
    except Exception as e: return f"Could not add the release folder to .git/info/exclude: {e}\n"


class QueueWriter:
    def __init__(self, q): self.q = q
    def write(self, s):
        if s: self.q.put(s)
    def flush(self): pass


BG, PANEL, FG, ACCENT, DIM = "#1b1424", "#241a31", "#eee4ff", "#8a5cc7", "#a99bc0"
SRC = dfmod_pack.HERE / "src"


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        try: weeberfall_editor.fit_dropdowns(self)      # dropdown lists open upward near the bottom (taskbar / window edge)
        except Exception: traceback.print_exc()
        self.title(APP); self.configure(bg=BG)
        self.geometry("1500x900"); self.minsize(1100, 680)
        try: self.state("zoomed")                       # Windows: open maximized (the layout is made for a big window)
        except tk.TclError:
            try: self.attributes("-zoomed", True)
            except tk.TclError: pass
        try:
            self.iconbitmap(default=str(SRC / "icon.ico"))
        except Exception:
            try: self.iconphoto(True, ImageTk.PhotoImage(Image.open(SRC / "Icon.png")))
            except Exception: pass
        cfg = self.cfg = load_cfg()
        self.mods = tk.StringVar(value=cfg.get("mods", DEFAULT_MODS))
        self.out = tk.StringVar(value=cfg.get("out", ""))
        self.tw = {k: tk.BooleanVar(value=k in cfg.get("targets", ["win"])) for k in ("win", "osx", "linux")}
        self.q = queue.Queue(); self.busy = False; self.found = []
        self.style()

        # background canvas (pixel art scaled with nearest-neighbour, cropped to fill)
        self.cv = tk.Canvas(self, bg=BG, highlightthickness=0); self.cv.pack(fill="both", expand=True)
        self.bg_srcs = {}
        for k, n in (("pack", "Background image.png"),):
            try: self.bg_srcs[k] = Image.open(SRC / n).convert("RGB")
            except Exception: pass
        self.bg_src = self.bg_srcs.get("pack")
        self.bg_item = self.cv.create_image(0, 0, anchor="nw"); self._bg_key = None

        # Projects page, styled like the editor: menus written onto the pillars (see-through), Daggerfall font + buttons
        E = weeberfall_editor
        P_, B_, F_, T_, D_ = E.PANEL, E.BG, E.FG, E.TEXT, E.DIM

        def entry(parent, var):
            return tk.Entry(parent, textvariable=var, bg=B_, fg=F_, insertbackground=F_, relief="sunken", bd=2)

        left = tk.Frame(self.cv, bg=P_); lf_ = tk.Frame(left, bg=P_); lf_.pack(fill="both", expand=True, padx=14, pady=10)
        # project: every folder of both tabs + which mods to build + notes, saved as one JSON
        self.proj = tk.StringVar(value=cfg.get("project", ""))
        E.olab(lf_, "Project", size=16).pack(anchor="w")
        prow = tk.Frame(lf_, bg=P_); prow.pack(fill="x", pady=(2, 2))
        self.proj_cb = ttk.Combobox(prow, textvariable=self.proj, values=self.project_names(), state="readonly", style="Stone.TCombobox")
        self.proj_cb.pack(side="left", fill="x", expand=True); self.proj_cb.bind("<<ComboboxSelected>>", lambda e: self.load_project(self.proj.get()))
        prow2 = tk.Frame(lf_, bg=P_); prow2.pack(fill="x", pady=(2, 0)); prow3 = tk.Frame(lf_, bg=P_); prow3.pack(fill="x", pady=(3, 8))
        for i, (t, c) in enumerate((("New", self.new_project), ("Save", self.save_project), ("Save as…", self.save_project_as),
                                    ("Load…", self.load_project_file), ("Delete", self.delete_project))):
            E.btn(prow2 if i < 3 else prow3, t, c, accent=(t == "Save")).pack(side="left", padx=(0, 3))
        for label, var, cmd in (("Mods folder", self.mods, self.pick_mods), ("Output folder (empty = ModBuilds)", self.out, self.pick_out)):
            E.olab(lf_, label).pack(anchor="w")
            row = tk.Frame(lf_, bg=P_); row.pack(fill="x", pady=(2, 6))
            E.btn(row, "…", cmd).pack(side="right", padx=(4, 0))
            entry(row, var).pack(side="left", fill="x", expand=True, ipady=2)
        E.olab(lf_, "Mods (Ctrl/Shift-click for several)").pack(anchor="w", pady=(4, 0))
        lf = tk.Frame(lf_, bg=P_); lf.pack(fill="both", expand=True, pady=(2, 6))
        self.lb = tk.Listbox(lf, selectmode="extended", exportselection=False, bg=B_, fg=F_, relief="sunken", bd=2,
                             selectbackground=E.ACCENT, selectforeground="white", highlightthickness=0, activestyle="none")
        sb = ttk.Scrollbar(lf, command=self.lb.yview, style="Stone.Vertical.TScrollbar"); self.lb.config(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y"); self.lb.pack(side="left", fill="both", expand=True)
        rowb = tk.Frame(lf_, bg=P_); rowb.pack(fill="x")
        E.btn(rowb, "Open .dfmod…", self.open_dfmod).pack(side="left", padx=(0, 3))
        E.btn(rowb, "Refresh list", self.refresh).pack(side="left")
        self.left = left

        # right panel: notes + log + platforms + build
        right = tk.Frame(self.cv, bg=P_); rf = tk.Frame(right, bg=P_); rf.pack(fill="both", expand=True, padx=14, pady=10)
        E.olab(rf, "Project notes", size=16).pack(anchor="w")
        self.notes = tk.Text(rf, height=6, wrap="word", bg=B_, fg=F_, insertbackground=F_, relief="sunken", bd=2, highlightthickness=0)
        self.notes.pack(fill="x", pady=(2, 6))
        self.proj_info = E.OText(rf, "", fg=D_, wraplength=300); self.proj_info.pack(fill="x", pady=(0, 6))
        E.olab(rf, "Log", size=16).pack(anchor="w")
        self.log = tk.Text(rf, wrap="word", state="disabled", bg=B_, fg=F_, relief="sunken", bd=2, highlightthickness=0, font=("Consolas", 9))
        self.log.pack(fill="both", expand=True, pady=(2, 6))
        E.olab(rf, "Platforms").pack(anchor="w")
        plat = tk.Frame(rf, bg=P_); plat.pack(fill="x")
        for k, label in (("win", "Windows"), ("osx", "macOS"), ("linux", "Linux")):
            E.OCheck(plat, label, self.tw[k]).pack(side="left", padx=(0, 8))
        btns = tk.Frame(rf, bg=P_); btns.pack(fill="x", pady=(6, 0))
        self.btn = E.btn(btns, "Build selected", self.build, accent=True); self.btn.pack(side="right")
        E.btn(btns, "Open output", self.open_out).pack(side="left")
        bb = E.btn(btns, "Backup", self.backup); bb.pack(side="left", padx=(3, 0))
        E.Tip(bb, lambda e: "Zip your NPCFR JSONs, the project and the Weeberfall mod's manifests/XMLs/JSONs into the backup folder "
                            "(asked once). Tick 'with textures' to include every PNG/WAV of the mod too (big). The tool makes no other backups.")
        self.bk_tex = tk.BooleanVar(value=False); E.OCheck(btns, "with textures", self.bk_tex).pack(side="left", padx=(4, 0))
        self.right = right

        # tab strip (Daggerfall buttons, red = current tab) + version / update button
        # Projects (+ version) on top; the editors (NPC Editor, Interior Shuffle) in a row under it
        tabs = tk.Frame(self.cv, bg="#000000", padx=0, pady=0); self.tabbtn = {}
        rows = [tk.Frame(tabs, bg="#000000") for _ in range(2)]
        rows[0].pack(anchor="w"); rows[1].pack(anchor="w", pady=(3, 0))
        for key, text, r in (("pack", "Projects", 0), ("edit", "NPC Editor", 1), ("shuffle", "Interior Shuffle", 1)):
            b = tk.Button(rows[r], text=text, relief="flat", cursor="hand2", command=lambda k=key: self.show(k))
            b.text_ = text; b.pack(side="left", padx=2); self.tabbtn[key] = b
        self.upd_btn = E.btn(rows[0], f"v{VERSION}", self.update_dialog)
        self.upd_btn.pack(side="left", padx=(10, 2)); self.latest = None
        self.tabs = tabs

        self.editor = weeberfall_editor.Editor(self, self.cv)
        self.shuffle = shuffle_editor.ShuffleEditor(self, self.cv, self.editor)
        self.wins = {w: self.cv.create_window(0, 0, window=w, anchor="nw")
                     for w in (left, right, tabs, *self.editor.panels, *self.shuffle.panels)}
        self.editor.wins = self.wins; self.shuffle.wins = self.wins
        self.mode = None; self.show("pack")      # always open on the Projects page
        self.cv.bind("<Configure>", self.layout)
        self.refresh(); self.after(100, self.pump)
        threading.Thread(target=self.check_update, daemon=True).start()
        if getattr(sys, "frozen", False):          # leftover from the last self-update
            try: Path(sys.executable).with_name(Path(sys.executable).stem + ".old.exe").unlink()
            except Exception: pass
        if self.proj.get(): self.after(200, lambda: self.show_project_info(self.read_project(self.proj.get())))
        self.bind("<Control-s>", lambda e: self.save_project() if self.mode == "pack" else None, add="+")
        last = self.cfg.get("project")
        if last and self.read_project(last) is not None:
            self.after(300, lambda: self.load_project(last))            # start where you left off
        elif self.editor.npcfr_dir.get(): self.after(300, self.editor.reload)
        self.protocol("WM_DELETE_WINDOW", self.on_close)

    def show(self, mode):
        self.mode = mode
        for k, b in self.tabbtn.items():      # Daggerfall buttons (red = current tab) on both pages
            img, w, h = weeberfall_editor.btn_face(b.text_, k == mode)
            b.config(image=img, text="", width=w, height=h, padx=0, pady=0, relief="flat", bd=0,
                     bg="#000000", activebackground="#000000", highlightthickness=0)
        for w in (self.left, self.right): self.cv.itemconfig(self.wins[w], state="normal" if mode == "pack" else "hidden")
        for w in self.editor.panels: self.cv.itemconfig(self.wins[w], state="normal" if mode == "edit" else "hidden")
        for w in self.shuffle.panels: self.cv.itemconfig(self.wins[w], state="normal" if mode == "shuffle" else "hidden")
        self.editor.set_visible(mode == "edit"); self.shuffle.set_visible(mode == "shuffle")
        self.bg_src = self.bg_srcs.get(mode) or self.bg_srcs.get("pack"); self._bg_key = None
        self.cfg["tab"] = mode; self.layout()

    def store_cfg(self):
        save_cfg(self.cfg)

    # ---------- updates from GitHub releases
    @staticmethod
    def _ver(t):
        import re
        return tuple(int(x) for x in re.findall(r"\d+", t or "")[:3]) or (0,)

    def check_update(self, manual=False):
        import urllib.request
        try:
            req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/releases/latest",
                                         headers={"Accept": "application/vnd.github+json", "User-Agent": "DfmodPacker"})
            with urllib.request.urlopen(req, timeout=10) as r: rel = json.loads(r.read().decode("utf-8"))
            self.latest = rel
            newer = self._ver(rel.get("tag_name")) > self._ver(VERSION)
            self.after(0, lambda: self.show_update(newer, manual))
        except Exception as ex:
            self.latest = None
            if manual: self.after(0, lambda: messagebox.showinfo(APP, f"Could not check GitHub for updates:\n{ex}"))

    def show_update(self, newer, manual):
        if newer:
            img, w, h = weeberfall_editor.btn_face(f"Update: {self.latest.get('tag_name')}", True)
            self.upd_btn.config(image=img, width=w, height=h)
            if self.cfg.get("skip_update") != self.latest.get("tag_name"):
                self.say(f"Update available: {self.latest.get('tag_name')} (you have v{VERSION}). Click the red button at the top.\n")
        else:
            img, w, h = weeberfall_editor.btn_face(f"v{VERSION}", False)
            self.upd_btn.config(image=img, width=w, height=h)
            if manual: messagebox.showinfo(APP, f"You have the newest version (v{VERSION}).")

    def update_dialog(self):
        rel = self.latest
        if not rel or self._ver(rel.get("tag_name")) <= self._ver(VERSION):
            return threading.Thread(target=self.check_update, args=(True,), daemon=True).start()
        exe = next((a for a in rel.get("assets", []) if a.get("name", "").lower().endswith(".exe")), None)
        W = weeberfall_editor      # same Daggerfall look as the NPC Editor windows: stone panel, yellow text, stone/red buttons
        d = tk.Toplevel(self, bg=W.PANEL, padx=12, pady=10); d.title("Update"); d.transient(self); d.geometry("640x460")
        W.lab(d, f"{rel.get('name') or rel.get('tag_name')} is out (you have v{VERSION}).", font=("Georgia", 11, "bold")).pack(anchor="w")
        t = tk.Text(d, wrap="word", bg=W.BG, fg=W.FG, relief="sunken", bd=2, height=14, font=("Georgia", 10),
                    padx=6, pady=4, highlightthickness=0); t.pack(fill="both", expand=True, pady=6)
        t.insert("1.0", rel.get("body") or "(no release notes)"); t.config(state="disabled")
        row = tk.Frame(d, bg=W.PANEL); row.pack(fill="x")
        import webbrowser
        W.btn(row, "Open on GitHub", lambda: webbrowser.open(rel.get("html_url") or f"https://github.com/{REPO}/releases")).pack(side="left")
        W.btn(row, "Skip this version", lambda: (self.cfg.__setitem__("skip_update", rel.get("tag_name")), self.store_cfg(), d.destroy())).pack(side="left", padx=4)
        if exe and getattr(sys, "frozen", False):
            W.btn(row, f"Download and install ({exe.get('size', 0) // 1048576} MB)", lambda: self.install_update(exe, d), accent=True).pack(side="right")
        else:
            W.lab(row, "No .exe attached to this release: download it from GitHub." if not exe else
                  "Running from source: update with git pull.", fg=W.DIM, wraplength=260, justify="left").pack(side="right")

    def install_update(self, asset, dlg):
        """Download the new exe next to this one, then a small .bat swaps them once this app has closed and starts it."""
        if any(f.dirty for f in self.editor.files) and not messagebox.askyesno(APP, "Unsaved Weeberfall edits will be lost. Update anyway?"):
            return
        me = Path(sys.executable); new = me.with_name(me.stem + ".new.exe")
        dlg.destroy(); self.say(f"Downloading {asset.get('name')}...\n")

        def work():
            import urllib.request
            try:
                req = urllib.request.Request(asset["browser_download_url"], headers={"User-Agent": "DfmodPacker"})
                with urllib.request.urlopen(req, timeout=60) as r, open(new, "wb") as f:
                    while True:
                        b = r.read(1 << 20)
                        if not b: break
                        f.write(b)
                if new.stat().st_size < 1_000_000: raise IOError("download too small")
                bat = me.with_name("update-dfmodpacker.bat")
                bat.write_text("@echo off\r\n"
                               f"set PID={os.getpid()}\r\n"
                               ":wait\r\n"
                               'tasklist /FI "PID eq %PID%" | find "%PID%" >nul && (timeout /t 1 >nul & goto wait)\r\n'
                               f'move /y "{me}" "{me.with_name(me.stem + ".old.exe")}" >nul\r\n'
                               f'move /y "{new}" "{me}" >nul\r\n'
                               f'start "" "{me}"\r\n'
                               'del "%~f0"\r\n', encoding="ascii")
                import subprocess
                subprocess.Popen(["cmd", "/c", str(bat)], creationflags=0x08000000)   # CREATE_NO_WINDOW
                self.after(0, lambda: (self.say("Update downloaded; restarting...\n"), self.editor.save_cfg(), self.destroy()))
            except Exception as ex:
                self.after(0, lambda: messagebox.showerror(APP, f"Update failed:\n{ex}\n\nDownload it from GitHub instead."))
        threading.Thread(target=work, daemon=True).start()

    # ---------- projects
    def project_names(self):
        try: return sorted((p.name[:-len(".dfproj.json")] for p in PROJECTS.glob("*.dfproj.json")), key=str.lower)
        except Exception: return []

    def project_path(self, name):
        return Path(name) if str(name).lower().endswith(".json") and Path(name).is_absolute() else PROJECTS / f"{name}.dfproj.json"

    def read_project(self, name):
        try: return json.loads(self.project_path(name).read_text(encoding="utf-8"))
        except Exception: return None

    def current_state(self):
        self.editor.save_cfg()
        self.cfg.update(mods=self.mods.get(), out=self.out.get(), targets=[k for k, v in self.tw.items() if v.get()])
        sel = [str(self.found[i]) for i in self.lb.curselection()]
        return dict(tool="DfmodPacker project 1", name=self.proj.get(), notes=self.notes.get("1.0", "end").rstrip(),
                    build=sel, saved=time.strftime("%Y-%m-%d %H:%M"), **{k: self.cfg.get(k) for k in PROJECT_KEYS if k in self.cfg})

    def write_project(self, path, d):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(d, indent=2), encoding="utf-8")

    def save_project(self):
        if not self.proj.get(): return self.save_project_as()
        d = self.current_state(); self.write_project(self.project_path(self.proj.get()), d)
        self.cfg["project"] = self.proj.get(); self.store_cfg(); self.show_project_info(d)
        self.say(f"Saved project {self.proj.get()}.\n")

    def save_project_as(self):
        from tkinter import simpledialog
        name = simpledialog.askstring(APP, "Project name:", initialvalue=self.proj.get() or "Weeberfall", parent=self)
        if not name: return
        name = "".join(c for c in name if c not in '\\/:*?"<>|').strip()
        if not name: return
        if self.project_path(name).exists() and name != self.proj.get() and not messagebox.askyesno(APP, f"Overwrite project {name}?"): return
        self.proj.set(name); self.save_project(); self.proj_cb.config(values=self.project_names())

    def new_project(self):
        from tkinter import simpledialog
        name = simpledialog.askstring(APP, "New project name (starts from the current folders; change them, then Save):", parent=self)
        if not name: return
        name = "".join(c for c in name if c not in '\\/:*?"<>|').strip()
        if not name or (self.project_path(name).exists() and not messagebox.askyesno(APP, f"Overwrite project {name}?")): return
        self.proj.set(name); self.notes.delete("1.0", "end"); self.lb.selection_clear(0, "end")
        self.save_project(); self.proj_cb.config(values=self.project_names())

    def backup(self):
        import zipfile
        ed = self.editor; ed.save_cfg()
        dest = self.cfg.get("backup_dir")
        if not dest or not Path(dest).is_dir():
            dest = filedialog.askdirectory(title="Where should backups go?")
            if not dest: return
            self.cfg["backup_dir"] = dest; self.store_cfg()
        name = (self.proj.get() or "Weeberfall").replace(" ", "_")
        out = Path(dest) / f"{name}-backup-{time.strftime('%Y%m%d-%H%M%S')}.zip"
        srcs = [("NPCFR", Path(ed.npcfr_dir.get()), None)] if ed.npcfr_dir.get() else []
        if ed.weeb_dir.get():
            srcs.append(("Weeberfall", Path(ed.weeb_dir.get()), None if self.bk_tex.get() else {".json", ".xml", ".txt", ".cs", ".bytes"}))
        n = 0
        try:
            with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
                for tag, root, exts in srcs:
                    if not root.is_dir(): continue
                    for f in root.rglob("*"):
                        if not f.is_file() or any(x.lower() in ("_replaced", ".git") for x in f.relative_to(root).parts): continue
                        if f.suffix.lower() in (".meta", ".bak") or (exts is not None and f.suffix.lower() not in exts): continue
                        z.write(f, f"{tag}/{f.relative_to(root).as_posix()}"); n += 1
                if self.proj.get():
                    z.writestr("project.dfproj.json", json.dumps(self.current_state(), indent=2)); n += 1
        except Exception as ex:
            return messagebox.showerror(APP, f"Backup failed:\n{ex}")
        self.say(f"Backup: {n} files -> {out}\n")

    def load_project_file(self):
        p = filedialog.askopenfilename(title="Load project", filetypes=[("DfmodPacker project", "*.dfproj.json"), ("JSON", "*.json")],
                                       initialdir=str(PROJECTS) if PROJECTS.is_dir() else None)
        if not p: return
        d = self.read_project(p)
        if d is None: return messagebox.showerror(APP, f"Not a readable project:\n{p}")
        name = d.get("name") or Path(p).name.split(".")[0]
        if Path(p).parent != PROJECTS and messagebox.askyesno(APP, f"Copy {name} into your project list?"):
            self.write_project(self.project_path(name), d); self.proj_cb.config(values=self.project_names())
            self.load_project(name)
        else:
            self.load_project(p, d)

    def load_project(self, name, d=None):
        d = d or self.read_project(name)
        if d is None: return messagebox.showerror(APP, f"Could not read project {name}.")
        ed = self.editor
        if any(f.dirty for f in ed.files) and not messagebox.askyesno(APP, "Unsaved Weeberfall edits will be lost. Load the project anyway?"):
            self.proj.set(self.cfg.get("project", "")); return
        for k in PROJECT_KEYS:
            if k in d: self.cfg[k] = d[k]
        self.mods.set(d.get("mods", self.mods.get())); self.out.set(d.get("out", ""))
        for k, v in self.tw.items(): v.set(k in (d.get("targets") or ["win"]))
        for var, k in ((ed.npcfr_dir, "npcfr"), (ed.arena2_dir, "arena2"), (ed.streaming_dir, "streaming"), (ed.weeb_dir, "weeb"),
                       (ed.sfw_dir, "sfw"), (ed.patch_dir, "patch_dir")):
            var.set(d.get(k) or "")
        ed.censored.set(bool(d.get("censored"))); ed.orig_src.set(d.get("orig_src") or "weeb")
        ed.others = list(d.get("others") or []); ed.report = None
        if hasattr(ed, "flt"): ed.flt["report"].set(False)
        self.notes.delete("1.0", "end"); self.notes.insert("1.0", d.get("notes", ""))
        self.refresh()
        want = set(d.get("build") or [])
        for i, j in enumerate(self.found):
            if str(j) in want: self.lb.selection_set(i)
        self.proj.set(d.get("name") or str(name)); self.cfg["project"] = self.proj.get() if not Path(str(name)).is_absolute() else ""
        self.store_cfg(); self.show_project_info(d)
        for f in ed.files: f.dirty = False
        if ed.npcfr_dir.get(): ed.reload()
        self.say(f"Loaded project {self.proj.get()}.\n")

    def delete_project(self):
        n = self.proj.get(); p = self.project_path(n) if n else None
        if not p or not p.exists(): return
        if not messagebox.askyesno(APP, f"Delete project {n}? (Only the project file goes to the Recycle Bin; no mod files are touched.)"): return
        try: D.trash(p)
        except Exception as ex: return messagebox.showerror(APP, str(ex))
        self.proj.set(""); self.cfg["project"] = ""; self.store_cfg(); self.proj_cb.config(values=self.project_names())
        self.show_project_info(None)

    def show_project_info(self, d):
        if not d: self.proj_info.config(text="No project loaded: the folders below and in the editor are just your last settings."); return
        n = len(d.get("build") or [])
        nm = lambda v: Path(v).name if v else "-"
        self.proj_info.config(text=f"Saved {d.get('saved', '?')}. NPCFR: {nm(d.get('npcfr'))}. Weeberfall: {nm(d.get('weeb'))}. "
                                   f"{n} mod(s) selected to build. Ctrl+S saves the project here.")

    def on_close(self):
        dirty = self.editor.dirty_files() + self.shuffle.dirty_files()
        if dirty: return self.confirm_quit(dirty)
        self.editor.save_cfg(); self.destroy()

    def confirm_quit(self, dirty):
        """Unsaved NPCFR JSON files: an in-window box (no new window) with Save all / Quit without saving / Cancel."""
        E = weeberfall_editor
        if getattr(self, "_quitbox", None) is not None: return
        dark = "#1a1612"
        box = tk.Frame(self, bg=dark, highlightthickness=2, highlightbackground=E.TEXT, padx=16, pady=12)
        self._quitbox = box
        names = [f.name for f in dirty]
        E.lab(box, "Unsaved changes", bg=dark).pack(anchor="w")
        txt = (f"{len(names)} file(s) have unsaved changes (saving the project does not save them):\n\n"
               + "\n".join(names[:15]) + (f"\n... and {len(names) - 15} more" if len(names) > 15 else ""))
        E.lab(box, txt, bg=dark, fg=E.FG, justify="left", anchor="w", wraplength=480).pack(anchor="w", pady=(6, 0))
        msg = E.lab(box, "", bg=dark, fg="#ff6060", justify="left", wraplength=480); msg.pack(anchor="w")
        def close(): self._quitbox = None; box.destroy()
        def save_all():
            bad = (self.editor.save_all() if self.editor.dirty_files() else []) + self.shuffle.save_all()
            if bad: return msg.config(text="Not saved (they would be bad JSON):\n" + "\n".join(bad[:10]))
            self.editor.save_cfg(); self.destroy()
        def discard(): self.editor.save_cfg(); self.destroy()
        row = tk.Frame(box, bg=dark); row.pack(anchor="e", pady=(12, 0))
        for t, c, acc in (("Save all and quit", save_all, True), ("Quit without saving", discard, False), ("Cancel", close, False)):
            E.btn(row, t, c, accent=acc).pack(side="left", padx=(6, 0))
        box.place(relx=0.5, rely=0.4, anchor="center"); box.lift()
        self.bind("<Escape>", lambda e: close() if getattr(self, "_quitbox", None) else None, add="+")

    def style(self):
        st = ttk.Style(self)
        try: st.theme_use("clam")
        except Exception: pass
        st.configure("Vertical.TScrollbar", background=PANEL, troughcolor=BG, bordercolor=PANEL, arrowcolor=FG)

    def btn_(self, parent, text, cmd, accent=False):
        return tk.Button(parent, text=text, command=cmd, relief="flat", padx=10, pady=2,
                         bg=ACCENT if accent else BG, fg="white" if accent else FG,
                         activebackground=ACCENT, activeforeground="white", cursor="hand2")

    def layout(self, e=None):
        W, H = self.cv.winfo_width(), self.cv.winfo_height()
        if W < 10 or H < 10: return
        if self.bg_src is not None:
            sw, sh = self.bg_src.size; sc = max(W / sw, H / sh)
            self.bg_tf = (sc, (round(sw * sc) - W) // 2, (round(sh * sc) - H) // 2, sw, sh)
        else:
            self.bg_tf = (1, 0, 0, W, H)
        if self.mode == "edit" and hasattr(self, "editor") and self._bg_key != ("edit", W, H):
            self.bg_pil = self.editor.compose_bg(W, H); self.bg_img = ImageTk.PhotoImage(self.bg_pil)
            self.cv.itemconfig(self.bg_item, image=self.bg_img); self._bg_key = ("edit", W, H)
        elif self.mode != "edit" and hasattr(self, "editor") and self._bg_key != ("pack", W, H):
            self.bg_pil = self.editor.compose_projects_bg(W, H, self.bg_src); self.bg_img = ImageTk.PhotoImage(self.bg_pil)
            self.cv.itemconfig(self.bg_item, image=self.bg_img); self._bg_key = ("pack", W, H)
        if not hasattr(self, "wins"): return
        m = 12; top = m + max(40, self.tabs.winfo_reqheight()) + 8; side = max(270, int(W * 0.235))
        self.cv.coords(self.wins[self.tabs], m, m)
        if self.mode == "edit":
            self.editor.place(W, H, top, self.bg_tf); return
        if self.mode == "shuffle":
            self.shuffle.place(W, H, top); return
        lw, rw = self.editor.pillar_widths(W)      # menus span the pillars edge to edge, like the editor
        self.cv.coords(self.wins[self.left], 0, top); self.cv.itemconfig(self.wins[self.left], width=lw, height=H - top)
        self.cv.coords(self.wins[self.right], W - rw, 0); self.cv.itemconfig(self.wins[self.right], width=rw, height=H)
        self.repaint_pack()

    def repaint_pack(self):
        if getattr(self, "_rpp", None): self.after_cancel(self._rpp)
        def go():
            self._rpp = None
            if self.mode != "pack": return
            self.update_idletasks()
            for p in (self.left, self.right, self.tabs): weeberfall_editor.Glass.paint(p)
        self._rpp = self.after(40, go)

    def pick_mods(self):
        d = filedialog.askdirectory(initialdir=self.mods.get() or None)
        if d: self.mods.set(d); self.refresh()

    def pick_out(self):
        d = filedialog.askdirectory(initialdir=self.out.get() or None)
        if d: self.out.set(d); self.cfg["out"] = d; save_cfg(self.cfg)

    def refresh(self):
        self.lb.delete(0, "end"); root = Path(self.mods.get())
        # skip backup copies of manifests (the editor's _replaced\<time>\ backups, backup folders)
        skip = lambda j: any(part.lower() in ("_replaced", "backups") or part.lower().startswith("backup-")
                             for part in j.relative_to(root).parts[:-1])
        self.found = sorted(j for j in root.rglob("*.dfmod.json") if not skip(j)) if root.is_dir() else []
        titles = []
        for j in self.found:
            try: titles.append(dfmod_pack.load_manifest(j).get("ModTitle") or "?")
            except Exception: titles.append("(unreadable json)")
        for j in self.found:
            try: title = dfmod_pack.load_manifest(j).get("ModTitle") or "?"
            except Exception: title = "(unreadable json)"
            self.lb.insert("end", f"  {title}" + (f"   [{j.parent.name}]" if titles.count(title) > 1 else ""))
        if not self.found: self.say(f"No *.dfmod.json found in {root}\n")

    def say(self, s):
        self.log.config(state="normal"); self.log.insert("end", s); self.log.see("end"); self.log.config(state="disabled")
        ed = getattr(self, "editor", None)
        if ed is not None and hasattr(ed, "build_log"): ed.build_log(s)

    def pump(self):
        try:
            while True: self.say(self.q.get_nowait())
        except queue.Empty: pass
        p = getattr(self, "_prog", None)
        if p is not None and p != getattr(self, "_prog_shown", None):
            self._prog_shown = p
            try: self.editor.build_progress(*p, time.time() - getattr(self, "_t0", time.time()))
            except Exception: pass
        self.after(100, self.pump)

    def out_dir_for(self, j):
        return Path(self.out.get()) if self.out.get().strip() else dfmod_pack.project_root_of(j) / "ModBuilds"

    def open_out(self):
        sel = [self.found[i] for i in self.lb.curselection()] or self.found[:1]
        d = Path(self.out.get()) if self.out.get().strip() else (self.out_dir_for(sel[0]) if sel else None)
        if d and d.exists(): os.startfile(str(d))
        else: messagebox.showinfo(APP, "Nothing built yet.")

    def build(self):
        if self.busy: return
        sel = [self.found[i] for i in self.lb.curselection()]
        targets = [k for k, v in self.tw.items() if v.get()]
        if not sel: return messagebox.showinfo(APP, "Select one or more mods in the list.")
        if not targets: return messagebox.showinfo(APP, "Tick at least one platform.")
        self.cfg.update(mods=self.mods.get(), out=self.out.get(), targets=targets); save_cfg(self.cfg)
        self.busy = True; self.btn.config(state="disabled")
        self._split = False; self._rel = None; threading.Thread(target=self.worker, args=(sel, targets), daemon=True).start()

    def save_and_build(self):
        """Weeberfall Editor Build panel: save every changed JSON, then (as ticked) sync the .dfmod.json file lists and build
        the .dfmod(s), copy the NPCFR JSONs and the mod's sounds to their folders."""
        ed = self.editor
        if self.busy: return ed.build_say("A build is already running (log on the Projects page).")
        bad = ed.save_all() if ed.dirty_files() else []
        if bad: return messagebox.showerror(APP, "Not built: these files have problems that would make bad JSON:\n\n" + "\n".join(bad[:20]))
        if not ed.b_dfmod.get():
            return ed.build_say(" ".join(self.install_outputs()) or "Nothing ticked to build.")
        jsons = []
        for d in (ed.weeb_dir.get(), ed.sfw_dir.get() if ed.build_sfw.get() else ""):
            if d and Path(d).is_dir(): jsons += sorted(Path(d).glob("*.dfmod.json"))
        if not jsons: return ed.build_say("Set the Weeberfall mod folder (the one with its .dfmod.json) first.")
        targets = [k for k, v in self.tw.items() if v.get()] or ["win"]
        self._rel = None
        if ed.b_rel.get():
            rel = ed.rel_dest()
            if not rel: return ed.build_say("Release builds: set the Weeberfall mod folder or a Release folder first.")
            self._rel = rel; self.say(keep_out_of_git(rel, ed.git_root(rel)))
        for j in jsons:
            try:
                dep = ensure_harmony_dependency(j)
                if dep: self.say(f"{j.name}: {dep}\n")
                add, rem = dfmod_pack.sync_manifest(j)
                self.say(f"{j.name}: manifest +{len(add)} new file(s), -{len(rem)} missing" + (f" (e.g. {Path(add[0]).name})" if add else "") + "\n")
            except SystemExit as e: self.say(f"{j.name}: {e}\n")
            except Exception as ex: self.say(f"{j.name}: could not update the manifest: {ex}\n")
        self._install_json = True; ed._new_pngs = set()
        self.cfg.update(mods=self.mods.get(), out=self.out.get(), targets=targets); save_cfg(self.cfg)
        self.busy = True; self.btn.config(state="disabled")
        ed.build_say(f"Building {', '.join(j.name.split('.')[0] for j in jsons)}... (about 2 minutes for the full mod)")
        self._t0 = time.time(); self._prog = (0.0, "starting...")
        self._split = ed.b_split.get(); self._flat = not ed.b_sub.get()
        threading.Thread(target=self.worker, args=(jsons, targets), daemon=True).start()

    def install_outputs(self):
        """Copy the NPCFR JSONs and the mod's sounds (as ticked in the Build panel). Only changed files are rewritten."""
        import shutil
        ed = self.editor; msgs = []
        def copy(files, dst):
            dst.mkdir(parents=True, exist_ok=True); n = 0
            for f in files:
                t = dst / f.name
                if t.resolve() == f.resolve(): continue
                if not t.exists() or t.read_bytes() != f.read_bytes(): shutil.copyfile(f, t); n += 1
            return n
        def sub(d, name):
            return next((q for q in d.iterdir() if q.is_dir() and q.name.lower() == name.lower()), None) if d and d.is_dir() else None
        if ed.b_json.get():
            src = ed.npcfr_dir.get(); dst = ed.json_dest()
            if not src or not dst: msgs.append("JSONs not copied: no JSON folder set.")
            else:
                src = Path(src); src = sub(src, "FlatReplacements") or src
                try: msgs.append(f"{copy(sorted(src.glob('*.json')), dst)} changed JSON(s) copied to {dst}.")
                except Exception as ex: msgs.append(f"Could not copy the JSONs: {ex}")
                side = src.parent / "FlatReplacements-CM"   # CM/DP/censor keys (sidecar files, same names)
                if side.is_dir():
                    try: msgs.append(f"{copy(sorted(side.glob('*.json')), dst.parent / side.name)} changed sidecar JSON(s) copied to {dst.parent / side.name}.")
                    except Exception as ex: msgs.append(f"Could not copy the sidecar JSONs: {ex}")
        if ed.b_snd.get():
            snd = sub(Path(ed.weeb_dir.get()), "Sound") if ed.weeb_dir.get() else None; dst = ed.sound_dest()
            if not dst: msgs.append("Sounds not copied: no sound folder set.")
            elif not snd: msgs.append("No Sound folder in the Weeberfall mod folder.")
            else:
                n = 0
                try:
                    for name in ("PortraitSounds", "SpriteSounds"):
                        s_ = sub(snd, name)
                        if s_: n += copy(sorted(q for q in s_.iterdir() if q.suffix.lower() in (".wav", ".json")), dst / name)
                    msgs.append(f"{n} changed sound file(s) copied to {dst}.")
                except Exception as ex: msgs.append(f"Could not copy the sounds: {ex}")
        return msgs

    def worker(self, jsons, targets):
        old = sys.stdout; sys.stdout = QueueWriter(self.q); ok = 0
        try:
            for j in jsons:
                t = time.time(); print(f"{j.name}:")
                try:
                    ji = jsons.index(j)
                    def prog(i, n, text, ji=ji, name=j.name.split(".")[0]):
                        self._prog = ((ji + (i / n if n else 1) * 0.9) / len(jsons), f"{name}: {text}")
                    flat = getattr(self, "_flat", False); final = self.out_dir_for(j); rel = getattr(self, "_rel", None)
                    dest = Path(tempfile.mkdtemp(prefix="dfmod-build-")) if (flat or rel) else final
                    # release builds: every platform once (the textures are converted once, each platform is only rewritten)
                    bt = list(dict.fromkeys(list(targets) + (["win", "osx", "linux"] if rel else [])))
                    if getattr(self, "_split", False): r = dfmod_pack.build_split(j, dest, bt, progress=prog)
                    else: r = dfmod_pack.build(j, dest, bt, progress=prog)
                    if r and (flat or rel):
                        mine = {dfmod_pack.TARGETS[k][0] for k in targets}
                        for f in dest.rglob("*.dfmod"):
                            plat = f.parent.name
                            if rel:    # <release folder>/<platform>/<name>.dfmod
                                to = rel / plat; to.mkdir(parents=True, exist_ok=True)
                                if (to / f.name).exists(): (to / f.name).unlink()
                                shutil.copyfile(f, to / f.name); print(f"  release -> {to / f.name}")
                            if plat not in mine: continue
                            # Windows .dfmod straight into the chosen folder when flat, other platforms in their subfolders
                            to = final if (flat and plat == "StandaloneWindows") else final / plat
                            to.mkdir(parents=True, exist_ok=True)
                            if (to / f.name).exists(): (to / f.name).unlink()
                            shutil.move(str(f), str(to / f.name)); print(f"  -> {to / f.name}")
                    if dest != final: shutil.rmtree(dest, ignore_errors=True)
                    self._prog = ((ji + 1) / len(jsons), f"{j.name.split('.')[0]}: " + ("done" if r else "FAILED"))
                    if r:
                        ok += 1; print(f"  done in {time.time() - t:.0f}s\n")
                        outs = (sorted(self.out_dir_for(j).glob(f"{dfmod_pack_name(j)}*.dfmod")) if getattr(self, "_flat", False) else []) \
                            or sorted(self.out_dir_for(j).glob("StandaloneWindows/*.dfmod")) or sorted(self.out_dir_for(j).rglob("*.dfmod"))
                        self._built = getattr(self, "_built", []) + [(str(j), [str(o) for o in outs])]
                    else: print("  FAILED\n")
                except SystemExit as e: print(f"  FAILED: {e}\n")
                except Exception: print("  FAILED:\n" + traceback.format_exc() + "\n")
            print(f"Finished: {ok}/{len(jsons)} built.\n")
        finally:
            sys.stdout = old; self.after(0, self.done)

    def done(self):
        self.busy = False; self.btn.config(state="normal")
        if getattr(self, "_install_json", False):
            self._install_json = False
            try: msg = " ".join(self.install_outputs())
            except Exception as ex: msg = f"Could not copy: {ex}"
            outs = [o for _, os_ in getattr(self, "_built", []) for o in os_]
            self.say(msg + "\n")
            self.editor.build_say(("Built: " + ", ".join(Path(o).name for o in outs) + f" in {Path(outs[0]).parent}. " if outs
                             else "Build FAILED, see the log on the Projects page. ") + msg)
        built, self._built = getattr(self, "_built", []), []
        origins = self.cfg.get("unpacked", {})
        for j, outs in built:
            src = origins.get(str(Path(j).resolve()))
            if not src or not Path(src).is_file(): continue
            new = next((o for o in outs if Path(o).name.lower() == Path(src).name.lower()), outs[0] if outs else None)
            if new and messagebox.askyesno(APP, f"Save back into the original .dfmod?\n\n{src}\n\nThe old file goes to the Recycle Bin."):
                import shutil
                try: D.trash(src)
                except Exception as ex: self.say(f"{ex}\n"); continue
                shutil.copyfile(new, src)
                self.say(f"Saved back into {src} (old one in the Recycle Bin)\n")

    # ---------- open a .dfmod: unpack it into a workspace so it can be edited and packed again
    def open_dfmod(self):
        if self.busy: return
        src = filedialog.askopenfilename(title="Open which .dfmod?", filetypes=[("DFU mod", "*.dfmod"), ("All files", "*.*")])
        if not src: return
        ws = filedialog.askdirectory(title="Unpack into which workspace folder? (it gets an Assets\\Game\\Mods\\... tree)",
                                     initialdir=str(Path(src).parent))
        if not ws: return
        self.busy = True; self.btn.config(state="disabled")
        threading.Thread(target=self.unpack_worker, args=(src, ws), daemon=True).start()

    def unpack_worker(self, src, ws):
        old = sys.stdout; sys.stdout = QueueWriter(self.q); res = None
        try:
            print(f"Unpacking {Path(src).name} into {ws}:")
            res = dfmod_pack.unpack(src, ws)
            print(f"  manifest: {res[0]}\n")
        except Exception:
            print("  FAILED:\n" + traceback.format_exc() + "\n")
        finally:
            sys.stdout = old; self.after(0, lambda: self.unpacked(src, ws, res))

    def unpacked(self, src, ws, res):
        self.busy = False; self.btn.config(state="normal")
        if not res: return
        man, written, skipped = res
        self.cfg.setdefault("unpacked", {})[str(Path(man).resolve())] = str(Path(src).resolve()); save_cfg(self.cfg)
        msg = (f"Unpacked {len(written)} file(s)" + (f", skipped {len(skipped)} (see log; packing back would drop them)" if skipped else "") +
               ".\n\nShow it in the mod list? (sets the Mods folder to the workspace)\n\nAfter editing, select it and Build: you'll be asked "
               "whether to save back into the original .dfmod.")
        if messagebox.askyesno(APP, msg):
            self.mods.set(ws); self.refresh()
            for i, j in enumerate(self.found):
                if Path(j).resolve() == Path(man).resolve(): self.lb.selection_clear(0, "end"); self.lb.selection_set(i)
        tex = next((p for p in Path(man).parent.iterdir() if p.is_dir() and p.name.lower() == "textures"), None)
        if tex and messagebox.askyesno(APP, f"It has a Textures folder. Use\n{Path(man).parent}\nas the Weeberfall mod folder in the editor?"):
            self.editor.weeb_dir.set(str(Path(man).parent)); self.editor.save_cfg(); self.editor.reload_index_only(); self.editor.refresh_preview()


if __name__ == "__main__":
    App().mainloop()
