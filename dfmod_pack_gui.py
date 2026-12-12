# dfmod_pack_gui.py - window for dfmod_pack (build .dfmod files without Unity). Built into DfmodPacker.exe.
import json, os, queue, sys, threading, time, traceback
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from PIL import Image, ImageTk

import dfmod_pack
import weeberfall_editor

APP = "DFMod Packer + Weeberfall Editor"
DEFAULT_MODS = r"D:\Modding\DFU\mods\DFU Source Codes\daggerfall-unity-1.1.1-cve-2025\Assets\Game\Mods"
CFG = Path(os.environ.get("APPDATA", Path.home())) / "DfmodPacker" / "settings.json"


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
        for key, text in (("pack", "DFMod Packer"), ("edit", "Weeberfall Editor")):
            b = tk.Button(tabs, text=text, relief="flat", padx=14, pady=3, cursor="hand2", command=lambda k=key: self.show(k))
            b.text_ = text; b.pack(side="left", padx=2); self.tabbtn[key] = b
        self.tabs = tabs

        self.editor = weeberfall_editor.Editor(self, self.cv)
        self.wins = {w: self.cv.create_window(0, 0, window=w, anchor="nw") for w in (left, right, tabs, *self.editor.panels)}
        self.editor.wins = self.wins
        self.mode = None; self.show(cfg.get("tab", "pack"))
        self.cv.bind("<Configure>", self.layout)
        self.refresh(); self.after(100, self.pump)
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
        for j in self.found:
            try: title = dfmod_pack.load_manifest(j).get("ModTitle") or "?"
            except Exception: title = "(unreadable json)"
            self.lb.insert("end", f"  {title}")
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
