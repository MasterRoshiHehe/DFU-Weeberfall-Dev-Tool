# dfmod_pack_gui.py - window for dfmod_pack (build .dfmod files without Unity). Built into DfmodPacker.exe.
import json, os, queue, sys, threading, time, traceback
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from PIL import Image, ImageTk

import dfmod_pack
import weeberfall_editor

APP = "DFMod Packer + Weeberfall Editor"
VERSION = "0.3.0"     # bump with every GitHub release (tag v<VERSION>); the update check compares against the latest release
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
        self.title(APP); self.configure(bg=BG)
        self.geometry("1500x900"); self.minsize(1100, 680)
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

        # left panel: folders + mod list (sits over the left arch)
        left = tk.Frame(self.cv, bg=PANEL, padx=8, pady=8)
        # project: every folder of both tabs + which mods to build + notes, saved as one JSON
        self.proj = tk.StringVar(value=cfg.get("project", ""))
        tk.Label(left, text="Project", bg=PANEL, fg=FG, font=("TkDefaultFont", 11, "bold")).pack(anchor="w")
        prow = tk.Frame(left, bg=PANEL); prow.pack(fill="x", pady=(2, 2))
        self.proj_cb = ttk.Combobox(prow, textvariable=self.proj, values=self.project_names(), state="readonly")
        self.proj_cb.pack(side="left", fill="x", expand=True); self.proj_cb.bind("<<ComboboxSelected>>", lambda e: self.load_project(self.proj.get()))
        prow2 = tk.Frame(left, bg=PANEL); prow2.pack(fill="x", pady=(0, 8))
        for t, c in (("New", self.new_project), ("Save", self.save_project), ("Save as…", self.save_project_as),
                     ("Load…", self.load_project_file), ("Delete", self.delete_project)):
            self.btn_(prow2, t, c).pack(side="left", fill="x", expand=True, padx=1)
        for label, var, cmd in (("Mods folder", self.mods, self.pick_mods), ("Output folder  (empty = <DFU project>\\ModBuilds)", self.out, self.pick_out)):
            tk.Label(left, text=label, bg=PANEL, fg=FG).pack(anchor="w")
            row = tk.Frame(left, bg=PANEL); row.pack(fill="x", pady=(2, 6))
            self.btn_(row, "…", cmd).pack(side="right", padx=(4, 0))
            tk.Entry(row, textvariable=var, bg=BG, fg=FG, insertbackground=FG, relief="flat").pack(side="left", fill="x", expand=True, ipady=3)
        tk.Label(left, text="Mods  (Ctrl/Shift-click for several)", bg=PANEL, fg=FG).pack(anchor="w", pady=(4, 0))
        lf = tk.Frame(left, bg=PANEL); lf.pack(fill="both", expand=True, pady=(2, 6))
        self.lb = tk.Listbox(lf, selectmode="extended", exportselection=False, bg=BG, fg=FG, relief="flat",
                             selectbackground=ACCENT, selectforeground="white", highlightthickness=0, activestyle="none")
        sb = ttk.Scrollbar(lf, command=self.lb.yview); self.lb.config(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y"); self.lb.pack(side="left", fill="both", expand=True)
        rowb = tk.Frame(left, bg=PANEL); rowb.pack(fill="x")
        self.btn_(rowb, "Open .dfmod…", self.open_dfmod).pack(side="left", fill="x", expand=True, padx=(0, 3))
        self.btn_(rowb, "Refresh list", self.refresh).pack(side="left", fill="x", expand=True)
        self.left = left

        # right panel: log + platforms + build (sits over the right arch)
        right = tk.Frame(self.cv, bg=PANEL, padx=8, pady=8)
        tk.Label(right, text="Project notes", bg=PANEL, fg=FG).pack(anchor="w")
        self.notes = tk.Text(right, height=6, wrap="word", bg=BG, fg=FG, insertbackground=FG, relief="flat", highlightthickness=0)
        self.notes.pack(fill="x", pady=(2, 6))
        self.proj_info = tk.Label(right, text="", bg=PANEL, fg=DIM, justify="left", anchor="w", wraplength=300)
        self.proj_info.pack(fill="x", pady=(0, 6))
        tk.Label(right, text="Log", bg=PANEL, fg=FG).pack(anchor="w")
        self.log = tk.Text(right, wrap="word", state="disabled", bg=BG, fg=FG, relief="flat", highlightthickness=0, font=("Consolas", 9))
        self.log.pack(fill="both", expand=True, pady=(2, 6))
        plat = tk.Frame(right, bg=PANEL); plat.pack(fill="x")
        tk.Label(plat, text="Platforms:", bg=PANEL, fg=FG).pack(side="left")
        for k, label in (("win", "Windows"), ("osx", "macOS"), ("linux", "Linux")):
            tk.Checkbutton(plat, text=label, variable=self.tw[k], bg=PANEL, fg=FG, selectcolor=BG,
                           activebackground=PANEL, activeforeground=FG).pack(side="left")
        btns = tk.Frame(right, bg=PANEL); btns.pack(fill="x", pady=(6, 0))
        self.btn = self.btn_(btns, "Build selected", self.build, accent=True); self.btn.pack(side="right", fill="x", expand=True)
        self.btn_(btns, "Open output", self.open_out).pack(side="left", padx=(0, 6))
        self.right = right

        # tab strip
        tabs = tk.Frame(self.cv, bg=PANEL, padx=4, pady=4); self.tabbtn = {}
        for key, text in (("pack", "Projects"), ("edit", "Weeberfall Editor")):
            b = tk.Button(tabs, text=text, relief="flat", padx=14, pady=3, cursor="hand2", command=lambda k=key: self.show(k))
            b.text_ = text; b.pack(side="left", padx=2); self.tabbtn[key] = b
        self.upd_btn = tk.Button(tabs, text=f"v{VERSION}", relief="flat", padx=10, pady=3, cursor="hand2", command=self.update_dialog,
                                 bg=BG, fg=DIM, activebackground=ACCENT, activeforeground="white", bd=0)
        self.upd_btn.pack(side="left", padx=(8, 2)); self.latest = None
        self.tabs = tabs

        self.editor = weeberfall_editor.Editor(self, self.cv)
        self.wins = {w: self.cv.create_window(0, 0, window=w, anchor="nw") for w in (left, right, tabs, *self.editor.panels)}
        self.editor.wins = self.wins
        self.mode = None; self.show("pack")      # always open on the Projects page
        self.cv.bind("<Configure>", self.layout)
        self.refresh(); self.after(100, self.pump)
        threading.Thread(target=self.check_update, daemon=True).start()
        if getattr(sys, "frozen", False):          # leftover from the last self-update
            try: Path(sys.executable).with_name(Path(sys.executable).stem + ".old.exe").unlink()
            except Exception: pass
        if self.proj.get(): self.after(200, lambda: self.show_project_info(self.read_project(self.proj.get())))
        self.bind("<Control-s>", lambda e: self.save_project() if self.mode == "pack" else None, add="+")
        if self.editor.npcfr_dir.get(): self.after(300, self.editor.reload)
        self.protocol("WM_DELETE_WINDOW", self.on_close)

    def show(self, mode):
        self.mode = mode
        for k, b in self.tabbtn.items():
            if mode == "edit":      # Daggerfall buttons (red = current tab)
                E = weeberfall_editor
                img, w, h = E.btn_face(b.text_, k == mode)
                b.config(image=img, text="", width=w, height=h, padx=0, pady=0, relief="flat", bd=0,
                         bg="#000000", activebackground="#000000", highlightthickness=0)
            else:
                b.config(image="", text=b.text_, width=0, height=0, padx=14, pady=3,
                         bg=ACCENT if k == mode else BG, fg="white" if k == mode else FG, activebackground=ACCENT,
                         activeforeground="white", relief="flat", bd=0, font="TkDefaultFont")
        for w in (self.left, self.right): self.cv.itemconfig(self.wins[w], state="normal" if mode == "pack" else "hidden")
        for w in self.editor.panels: self.cv.itemconfig(self.wins[w], state="normal" if mode == "edit" else "hidden")
        self.editor.set_visible(mode == "edit")
        self.bg_src = self.bg_srcs.get(mode) or self.bg_srcs.get("pack"); self._bg_key = None
        self.tabs.config(bg="#000000" if mode == "edit" else PANEL)
        g = getattr(self.tabs, "_glass", None)
        if g is not None and mode != "edit": g.destroy(); self.tabs._glass = None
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
            self.upd_btn.config(text=f"Update: {self.latest.get('tag_name')}", bg="#b0302a", fg="white")
            if self.cfg.get("skip_update") != self.latest.get("tag_name"):
                self.say(f"Update available: {self.latest.get('tag_name')} (you have v{VERSION}). Click the red button at the top.\n")
        else:
            self.upd_btn.config(text=f"v{VERSION}", bg=BG, fg=DIM)
            if manual: messagebox.showinfo(APP, f"You have the newest version (v{VERSION}).")

    def update_dialog(self):
        rel = self.latest
        if not rel or self._ver(rel.get("tag_name")) <= self._ver(VERSION):
            return threading.Thread(target=self.check_update, args=(True,), daemon=True).start()
        exe = next((a for a in rel.get("assets", []) if a.get("name", "").lower().endswith(".exe")), None)
        d = tk.Toplevel(self, bg=PANEL, padx=10, pady=10); d.title("Update"); d.transient(self); d.geometry("620x440")
        tk.Label(d, text=f"{rel.get('name') or rel.get('tag_name')} is out (you have v{VERSION}).", bg=PANEL, fg=FG,
                 font=("TkDefaultFont", 11, "bold")).pack(anchor="w")
        t = tk.Text(d, wrap="word", bg=BG, fg=FG, relief="flat", height=14); t.pack(fill="both", expand=True, pady=6)
        t.insert("1.0", rel.get("body") or "(no release notes)"); t.config(state="disabled")
        row = tk.Frame(d, bg=PANEL); row.pack(fill="x")
        import webbrowser
        self.btn_(row, "Open on GitHub", lambda: webbrowser.open(rel.get("html_url") or f"https://github.com/{REPO}/releases")).pack(side="left")
        self.btn_(row, "Skip this version", lambda: (self.cfg.__setitem__("skip_update", rel.get("tag_name")), self.store_cfg(), d.destroy())).pack(side="left", padx=4)
        if exe and getattr(sys, "frozen", False):
            self.btn_(row, f"Download and install ({exe.get('size', 0) // 1048576} MB)", lambda: self.install_update(exe, d), accent=True).pack(side="right")
        else:
            tk.Label(row, text="No .exe attached to this release: download it from GitHub." if not exe else
                     "Running from source: update with git pull.", bg=PANEL, fg=DIM, wraplength=260, justify="left").pack(side="right")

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
        if path.exists():
            try: (path.parent / (path.name + ".bak")).write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
            except Exception: pass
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
        if not messagebox.askyesno(APP, f"Delete project {n}? (Only the project file; no mod files are touched. A .bak stays.)"): return
        try: p.replace(p.parent / (p.name + ".bak"))
        except Exception as ex: return messagebox.showerror(APP, str(ex))
        self.proj.set(""); self.cfg["project"] = ""; self.store_cfg(); self.proj_cb.config(values=self.project_names())
        self.show_project_info(None)

    def show_project_info(self, d):
        if not d: self.proj_info.config(text="No project loaded: the folders below and in the editor are just your last settings."); return
        n = len(d.get("build") or [])
        self.proj_info.config(text=f"Saved {d.get('saved', '?')}. NPCFR: {d.get('npcfr') or '-'}. Weeberfall: {d.get('weeb') or '-'}. "
                                   f"{n} mod(s) selected to build. Ctrl+S saves the project here.")

    def on_close(self):
        if any(f.dirty for f in self.editor.files) and not messagebox.askyesno(APP, "Unsaved Weeberfall edits will be lost. Quit anyway?"):
            return
        self.editor.save_cfg(); self.destroy()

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
        elif self.mode != "edit" and self.bg_src is not None and self._bg_key != (W, H):
            img = self.bg_src.resize((max(1, round(sw * sc)), max(1, round(sh * sc))), Image.NEAREST)
            x0, y0 = (img.width - W) // 2, (img.height - H) // 2
            self.bg_pil = img.crop((x0, y0, x0 + W, y0 + H)); self.bg_img = ImageTk.PhotoImage(self.bg_pil)
            self.cv.itemconfig(self.bg_item, image=self.bg_img); self._bg_key = (W, H)
        if not hasattr(self, "wins"): return
        m = 12; top = 52; side = max(270, int(W * 0.235))
        self.cv.coords(self.wins[self.tabs], m, m)
        if self.mode == "edit":
            self.editor.place(W, H, top, self.bg_tf); return
        for w, x in ((self.left, m), (self.right, W - m - side)):
            self.cv.coords(self.wins[w], x, top); self.cv.itemconfig(self.wins[w], width=side, height=H - top - m)

    def pick_mods(self):
        d = filedialog.askdirectory(initialdir=self.mods.get() or None)
        if d: self.mods.set(d); self.refresh()

    def pick_out(self):
        d = filedialog.askdirectory(initialdir=self.out.get() or None)
        if d: self.out.set(d)

    def refresh(self):
        self.lb.delete(0, "end"); root = Path(self.mods.get())
        self.found = sorted(root.rglob("*.dfmod.json")) if root.is_dir() else []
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

    def pump(self):
        try:
            while True: self.say(self.q.get_nowait())
        except queue.Empty: pass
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
        threading.Thread(target=self.worker, args=(sel, targets), daemon=True).start()

    def worker(self, jsons, targets):
        old = sys.stdout; sys.stdout = QueueWriter(self.q); ok = 0
        try:
            for j in jsons:
                t = time.time(); print(f"{j.name}:")
                try:
                    r = dfmod_pack.build(j, self.out_dir_for(j), targets)
                    if r:
                        ok += 1; print(f"  done in {time.time() - t:.0f}s\n")
                        outs = sorted(self.out_dir_for(j).glob("StandaloneWindows/*.dfmod")) or sorted(self.out_dir_for(j).rglob("*.dfmod"))
                        self._built = getattr(self, "_built", []) + [(str(j), [str(o) for o in outs])]
                    else: print("  FAILED\n")
                except SystemExit as e: print(f"  FAILED: {e}\n")
                except Exception: print("  FAILED:\n" + traceback.format_exc() + "\n")
            print(f"Finished: {ok}/{len(jsons)} built.\n")
        finally:
            sys.stdout = old; self.after(0, self.done)

    def done(self):
        self.busy = False; self.btn.config(state="normal")
        built, self._built = getattr(self, "_built", []), []
        origins = self.cfg.get("unpacked", {})
        for j, outs in built:
            src = origins.get(str(Path(j).resolve()))
            if not src or not Path(src).is_file(): continue
            new = next((o for o in outs if Path(o).name.lower() == Path(src).name.lower()), outs[0] if outs else None)
            if new and messagebox.askyesno(APP, f"Save back into the original .dfmod?\n\n{src}\n\nThe old file is kept as .bak."):
                bak = Path(str(src) + ".bak")
                if bak.exists(): bak.unlink()
                Path(src).replace(bak); import shutil; shutil.copyfile(new, src)
                self.say(f"Saved back into {src} (old one: {bak.name})\n")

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
