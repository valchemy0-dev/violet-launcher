"""Tkinter window for Violet Launcher."""
import os
import queue
import subprocess
import sys
import threading
import traceback
import webbrowser
import tkinter as tk
from tkinter import messagebox, ttk

from . import auth, instances, loaders, versions
from .art import draw_violet
from .launch import LogParser, prepare_and_launch
from .paths import APP_NAME, LAUNCHER_VERSION, ROOT, ensure_dirs, load_config, save_config

BG = "#fbeaf1"         # pale pink
PANEL = "#f5d9e6"      # slightly deeper pink for bars and panels
FIELD = "#fff8fb"      # inputs
FG = "#3b2342"         # dark plum text
MUTED = "#8c6b88"
ACCENT = "#7b4fc9"     # violet
ACCENT_DARK = "#6238aa"
SELECT = "#e4d3f7"
LOG_BG = "#fff6fa"
MAX_LOG_LINES = 4000


def open_folder(path) -> None:
    path = str(path)
    os.makedirs(path, exist_ok=True)
    if sys.platform.startswith("win"):
        os.startfile(path)  # noqa: S606 - opening a folder in Explorer
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.cfg = load_config()
        self.q: "queue.Queue" = queue.Queue()
        self.busy = False
        self.running = {}  # instance dir -> Popen
        self.version_ids = []

        root.title(f"{APP_NAME} {LAUNCHER_VERSION}")
        root.geometry("1000x660")
        root.minsize(840, 540)
        root.configure(bg=BG)
        self._style()
        self._build()
        self.refresh_instances()
        self.refresh_account()
        root.after(50, self._pump)
        root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.run_bg(self._load_manifest)

    # ------------------------------------------------------------------ #
    # Threading helpers
    # ------------------------------------------------------------------ #
    def ui(self, fn, *args):
        """Run fn on the Tk thread."""
        self.q.put((fn, args))

    def _pump(self):
        try:
            while True:
                fn, args = self.q.get_nowait()
                try:
                    fn(*args)
                except Exception:
                    traceback.print_exc()
        except queue.Empty:
            pass
        self.root.after(50, self._pump)

    def run_bg(self, fn, *args):
        def runner():
            try:
                fn(*args)
            except Exception as e:  # show errors instead of dying silently
                self.log("ERROR: " + "".join(traceback.format_exception_only(type(e), e)).strip())
                self.ui(self._error, e)
        threading.Thread(target=runner, daemon=True).start()

    def log(self, text: str):
        self.ui(self._append_log, text)

    def progress(self, done: int, total: int, message: str):
        self.ui(self._set_progress, done, total, message)

    def _error(self, e: Exception):
        self._set_busy(False)
        self._set_progress(0, 1, "Ready")
        messagebox.showerror(APP_NAME, str(e) or e.__class__.__name__, parent=self.root)

    # ------------------------------------------------------------------ #
    # Layout
    # ------------------------------------------------------------------ #
    def _style(self):
        s = ttk.Style(self.root)
        s.theme_use("clam")
        s.configure(".", background=BG, foreground=FG, fieldbackground=FIELD,
                    bordercolor=PANEL, lightcolor=PANEL, darkcolor=PANEL, font=("Segoe UI", 10))
        s.configure("TFrame", background=BG)
        s.configure("Panel.TFrame", background=PANEL)
        s.configure("TLabel", background=BG, foreground=FG)
        s.configure("Panel.TLabel", background=PANEL, foreground=FG)
        s.configure("Muted.TLabel", background=PANEL, foreground=MUTED)
        s.configure("Title.TLabel", background=PANEL, foreground=FG, font=("Segoe UI Semibold", 15))
        s.configure("Big.TLabel", background=BG, foreground=FG, font=("Segoe UI Semibold", 18))
        s.configure("Sub.TLabel", background=BG, foreground=MUTED)
        s.configure("TButton", background=FIELD, foreground=FG, padding=(12, 6), borderwidth=0)
        s.map("TButton", background=[("active", SELECT), ("disabled", PANEL)],
              foreground=[("disabled", MUTED)])
        s.configure("Play.TButton", background=ACCENT, foreground="white",
                    font=("Segoe UI Semibold", 13), padding=(28, 10))
        s.map("Play.TButton", background=[("active", ACCENT_DARK), ("disabled", "#b9a3dd")],
              foreground=[("disabled", "#f4eefc")])
        s.configure("TMenubutton", background=FIELD, foreground=FG, padding=(12, 6))
        s.configure("Treeview", background=PANEL, fieldbackground=PANEL, foreground=FG,
                    rowheight=30, borderwidth=0)
        s.configure("Treeview.Heading", background=FIELD, foreground=MUTED, borderwidth=0)
        s.map("Treeview", background=[("selected", SELECT)], foreground=[("selected", FG)])
        s.configure("TCombobox", fieldbackground=FIELD, background=FIELD, foreground=FG,
                    arrowcolor=FG)
        s.map("TCombobox", fieldbackground=[("readonly", FIELD)], foreground=[("readonly", FG)])
        s.configure("TEntry", fieldbackground=FIELD, foreground=FG, insertcolor=FG)
        s.configure("TSpinbox", fieldbackground=FIELD, foreground=FG, arrowcolor=FG)
        s.configure("TCheckbutton", background=BG, foreground=FG)
        s.map("TCheckbutton", background=[("active", BG)])
        s.configure("Vertical.TScrollbar", background=PANEL, troughcolor=LOG_BG, arrowcolor=MUTED)
        s.configure("Horizontal.TProgressbar", background=ACCENT, troughcolor=PANEL)
        self.root.option_add("*TCombobox*Listbox.background", FIELD)
        self.root.option_add("*TCombobox*Listbox.foreground", FG)
        self.root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)

    def _build(self):
        # Top bar
        top = ttk.Frame(self.root, style="Panel.TFrame", padding=(16, 10))
        top.pack(fill="x")
        logo = tk.Canvas(top, width=30, height=30, bg=PANEL, highlightthickness=0)
        draw_violet(logo, 15, 16, 11, stem=False)
        logo.pack(side="left", padx=(0, 8))
        ttk.Label(top, text=APP_NAME, style="Title.TLabel").pack(side="left")
        ttk.Button(top, text="Settings", command=self.open_settings).pack(side="right", padx=(8, 0))
        self.account_btn = ttk.Menubutton(top, text="Not signed in")
        self.account_menu = tk.Menu(self.account_btn, tearoff=False, bg=FIELD, fg=FG,
                                    activebackground=ACCENT, activeforeground="white", relief="flat")
        self.account_btn["menu"] = self.account_menu
        self.account_btn.pack(side="right")

        body = ttk.Frame(self.root, padding=12)
        body.pack(fill="both", expand=True)

        # Left: instance list
        left = ttk.Frame(body, style="Panel.TFrame", padding=8)
        left.pack(side="left", fill="y")
        self.tree = ttk.Treeview(left, columns=("version", "loader"), show="tree headings",
                                 selectmode="browse", height=14)
        self.tree.heading("#0", text="Instance")
        self.tree.heading("version", text="Version")
        self.tree.heading("loader", text="Loader")
        self.tree.column("#0", width=170)
        self.tree.column("version", width=80, anchor="center")
        self.tree.column("loader", width=80, anchor="center")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._update_details())
        self.tree.bind("<Double-1>", lambda e: self.play())

        btns = ttk.Frame(left, style="Panel.TFrame")
        btns.pack(fill="x", pady=(8, 0))
        ttk.Button(btns, text="New", command=self.new_instance).pack(side="left", expand=True, fill="x")
        ttk.Button(btns, text="Edit", command=self.edit_instance).pack(side="left", expand=True, fill="x", padx=4)
        ttk.Button(btns, text="Folder", command=self.open_instance_folder).pack(side="left", expand=True, fill="x")
        ttk.Button(btns, text="Delete", command=self.delete_instance).pack(side="left", expand=True, fill="x", padx=(4, 0))

        # Right: details, play, log
        right = ttk.Frame(body, padding=(16, 0, 0, 0))
        right.pack(side="left", fill="both", expand=True)
        # Header: pale pink canvas with the instance name, PLAY, and violets growing in it
        self.title_text = "No instance selected"
        self.sub_text = "Create one with New."
        self.header = tk.Canvas(right, height=190, bg=BG, highlightthickness=0)
        self.header.pack(fill="x")
        self.play_btn = ttk.Button(self.header, text="PLAY", style="Play.TButton", command=self.play)
        self.header.bind("<Configure>", lambda e: self._draw_header())

        logframe = ttk.Frame(right, style="Panel.TFrame", padding=1)
        logframe.pack(fill="both", expand=True, pady=(12, 0))
        self.logbox = tk.Text(logframe, bg=LOG_BG, fg=FG, insertbackground=FG,
                              selectbackground=SELECT, selectforeground=FG,
                              relief="flat", wrap="none", font=("Consolas", 9), state="disabled")
        ys = ttk.Scrollbar(logframe, orient="vertical", command=self.logbox.yview)
        self.logbox.configure(yscrollcommand=ys.set)
        ys.pack(side="right", fill="y")
        self.logbox.pack(fill="both", expand=True)
        self.logbox.tag_configure("warn", foreground="#a86a00")
        self.logbox.tag_configure("err", foreground="#c0392b")

        # Bottom status
        bottom = ttk.Frame(self.root, style="Panel.TFrame", padding=(16, 8))
        bottom.pack(fill="x")
        self.status_var = tk.StringVar(value="Ready")
        ttk.Label(bottom, textvariable=self.status_var, style="Muted.TLabel").pack(side="left")
        self.bar = ttk.Progressbar(bottom, length=320, mode="determinate")
        self.bar.pack(side="right")

    # ------------------------------------------------------------------ #
    # UI updates (Tk thread only)
    # ------------------------------------------------------------------ #
    def _append_log(self, text: str):
        self.logbox.configure(state="normal")
        tag = ()
        if "/WARN]" in text or "WARN" in text[:40]:
            tag = ("warn",)
        elif "/ERROR]" in text or "/FATAL]" in text or text.startswith(("ERROR", "Exception")):
            tag = ("err",)
        self.logbox.insert("end", text + "\n", tag)
        lines = int(self.logbox.index("end-1c").split(".")[0])
        if lines > MAX_LOG_LINES:
            self.logbox.delete("1.0", f"{lines - MAX_LOG_LINES}.0")
        self.logbox.see("end")
        self.logbox.configure(state="disabled")

    def _set_progress(self, done, total, message):
        self.status_var.set(message)
        self.bar["maximum"] = max(total, 1)
        self.bar["value"] = done

    def _set_busy(self, busy: bool):
        self.busy = busy
        self.play_btn.state(["disabled"] if busy else ["!disabled"])

    def _load_manifest(self):
        ids = versions.list_versions(show_all=True)
        self.ui(setattr, self, "version_ids", ids)

    def refresh_instances(self, select_dir=None):
        self.instances = {i["dir"]: i for i in instances.list_instances()}
        self.tree.delete(*self.tree.get_children())
        for d, inst in self.instances.items():
            label = ("▶ " if d in self.running else "") + inst["name"]
            self.tree.insert("", "end", iid=d, text=label,
                             values=(inst["mc_version"], inst["loader"]))
        target = select_dir or (next(iter(self.instances)) if self.instances else None)
        if target and target in self.instances:
            self.tree.selection_set(target)
            self.tree.see(target)
        self._update_details()

    def selected(self):
        sel = self.tree.selection()
        return self.instances.get(sel[0]) if sel else None

    def _update_details(self):
        inst = self.selected()
        if not inst:
            self.title_text, self.sub_text = "No instance selected", "Create one with New."
            self._draw_header()
            return
        loader = inst["loader"]
        if loader != "Vanilla" and inst.get("loader_version"):
            loader += f" {inst['loader_version']}"
        self.title_text = inst["name"]
        state = "running" if inst["dir"] in self.running else (
            "ready" if inst.get("version_id") else "downloads on first launch")
        self.sub_text = (f"Minecraft {inst['mc_version']}  •  {loader}  •  "
                         f"{inst.get('memory_mb', 4096)} MB  •  {state}")
        self._draw_header()

    def _draw_header(self):
        c = self.header
        w = max(c.winfo_width(), 400)
        c.delete("all")
        # violets in the background, on the right
        draw_violet(c, w - 95, 62, 44)
        draw_violet(c, w - 205, 118, 22)
        draw_violet(c, w - 30, 150, 15)
        # text and PLAY, left
        c.create_text(4, 42, text=self.title_text, anchor="w", fill=FG,
                      font=("Segoe UI Semibold", 20), width=max(w - 300, 150))
        c.create_text(4, 76, text=self.sub_text, anchor="w", fill=MUTED,
                      font=("Segoe UI", 10), width=max(w - 300, 150))
        c.create_window(4, 135, window=self.play_btn, anchor="w")

    def refresh_account(self):
        m = self.account_menu
        m.delete(0, "end")
        active = auth.get_active()
        accounts = auth.list_accounts()
        self.account_btn.configure(text=f"Signed in: {active['name']}  ▾" if active else "Sign in")
        for a in accounts:
            mark = "✓ " if active and a["uuid"] == active["uuid"] else "    "
            m.add_command(label=mark + a["name"],
                          command=lambda u=a["uuid"]: (auth.set_active(u), self.refresh_account()))
        if accounts:
            m.add_separator()
        m.add_command(label="Add Microsoft account…", command=self.sign_in)
        if active:
            m.add_command(label=f"Sign out {active['name']}", command=self.sign_out)

    # ------------------------------------------------------------------ #
    # Actions
    # ------------------------------------------------------------------ #
    def sign_in(self):
        client_id = self.cfg.get("azure_client_id", "").strip()
        if not client_id:
            messagebox.showinfo(APP_NAME, "Add your Azure app's client ID in Settings first.\n"
                                          "README.md explains how to get one.", parent=self.root)
            self.open_settings()
            return
        SignInDialog(self, client_id)

    def sign_out(self):
        active = auth.get_active()
        if active and messagebox.askyesno(APP_NAME, f"Sign out {active['name']}?", parent=self.root):
            auth.remove_account(active["uuid"])
            self.refresh_account()

    def new_instance(self):
        InstanceDialog(self, None)

    def edit_instance(self):
        inst = self.selected()
        if inst:
            InstanceDialog(self, inst)

    def open_instance_folder(self):
        inst = self.selected()
        if inst:
            open_folder(instances.game_dir(inst))

    def delete_instance(self):
        inst = self.selected()
        if not inst:
            return
        if inst["dir"] in self.running:
            messagebox.showwarning(APP_NAME, "Close the game before deleting this instance.", parent=self.root)
            return
        if messagebox.askyesno(APP_NAME, f"Delete '{inst['name']}' and all its worlds, mods and "
                                         f"settings? This can't be undone.", icon="warning",
                               parent=self.root):
            instances.delete_instance(inst)
            self.refresh_instances()

    def play(self):
        inst = self.selected()
        if not inst or self.busy:
            return
        if inst["dir"] in self.running:
            messagebox.showinfo(APP_NAME, f"{inst['name']} is already running.", parent=self.root)
            return
        account = auth.get_active()
        if not account:
            self.sign_in()
            return
        self._set_busy(True)
        client_id = self.cfg.get("azure_client_id", "")
        threads = int(self.cfg.get("download_threads", 16))

        def work():
            self.log(f"=== {inst['name']} ({inst['mc_version']} {inst['loader']}) ===")
            fresh = auth.ensure_fresh(client_id, account)
            proc = prepare_and_launch(inst, fresh, client_id, self.progress, self.log, threads)
            self.ui(self._game_started, inst, proc)
            parser = LogParser()
            for line in proc.stdout:
                for out in parser.feed(line):
                    self.log(out)
            code = proc.wait()
            self.ui(self._game_exited, inst, code)

        self.run_bg(work)

    def _game_started(self, inst, proc):
        self.running[inst["dir"]] = proc
        self._set_busy(False)
        self._set_progress(1, 1, f"{inst['name']} is running")
        self.refresh_instances(inst["dir"])

    def _game_exited(self, inst, code):
        self.running.pop(inst["dir"], None)
        msg = f"{inst['name']} closed" + ("" if code == 0 else f" (exit code {code})")
        self.log(f"=== {msg} ===")
        self._set_progress(0, 1, msg)
        self.refresh_instances(inst["dir"])
        if code not in (0, None):
            messagebox.showwarning(APP_NAME, f"{msg}. Check the log for the crash reason.", parent=self.root)

    def open_settings(self):
        SettingsDialog(self)

    def _on_close(self):
        if self.running and not messagebox.askyesno(
                APP_NAME, "Close the launcher? Running games keep running.", parent=self.root):
            return
        self.root.destroy()


# ---------------------------------------------------------------------- #
# Dialogs
# ---------------------------------------------------------------------- #
class Dialog(tk.Toplevel):
    def __init__(self, app: App, title: str):
        super().__init__(app.root)
        self.app = app
        self.title(title)
        self.configure(bg=BG)
        self.transient(app.root)
        self.resizable(False, False)
        self.body = ttk.Frame(self, padding=18)
        self.body.pack(fill="both", expand=True)
        self.bind("<Escape>", lambda e: self.destroy())

    def finish_layout(self):
        self.update_idletasks()
        r = self.app.root
        x = r.winfo_rootx() + (r.winfo_width() - self.winfo_width()) // 2
        y = r.winfo_rooty() + (r.winfo_height() - self.winfo_height()) // 3
        self.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        try:
            self.grab_set()
        except tk.TclError:
            pass
        self.focus_set()


class InstanceDialog(Dialog):
    def __init__(self, app: App, inst):
        super().__init__(app, "Edit instance" if inst else "New instance")
        self.inst = inst
        self.loader_gen = 0
        b = self.body
        b.columnconfigure(1, weight=1)

        self.name = tk.StringVar(value=inst["name"] if inst else "")
        self.mc = tk.StringVar(value=inst["mc_version"] if inst else "")
        self.show_all = tk.BooleanVar(value=False)
        self.loader = tk.StringVar(value=inst["loader"] if inst else "Vanilla")
        self.loader_ver = tk.StringVar(value=(inst.get("loader_version") or "") if inst else "")
        self.memory = tk.IntVar(value=inst.get("memory_mb", 4096) if inst else app.cfg.get("default_memory_mb", 4096))
        self.jvm = tk.StringVar(value=inst.get("jvm_args", "") if inst else "")

        row = 0
        ttk.Label(b, text="Name").grid(row=row, column=0, sticky="w", pady=4)
        ttk.Entry(b, textvariable=self.name, width=38).grid(row=row, column=1, columnspan=2, sticky="ew")
        row += 1
        ttk.Label(b, text="Minecraft").grid(row=row, column=0, sticky="w", pady=4)
        self.mc_box = ttk.Combobox(b, textvariable=self.mc, state="readonly", width=20)
        self.mc_box.grid(row=row, column=1, sticky="w")
        ttk.Checkbutton(b, text="Snapshots & old", variable=self.show_all,
                        command=self._fill_versions).grid(row=row, column=2, sticky="w", padx=(8, 0))
        row += 1
        ttk.Label(b, text="Loader").grid(row=row, column=0, sticky="w", pady=4)
        self.loader_box = ttk.Combobox(b, textvariable=self.loader, values=loaders.LOADERS,
                                       state="readonly", width=20)
        self.loader_box.grid(row=row, column=1, sticky="w")
        row += 1
        ttk.Label(b, text="Loader version").grid(row=row, column=0, sticky="w", pady=4)
        self.lv_box = ttk.Combobox(b, textvariable=self.loader_ver, state="readonly", width=28)
        self.lv_box.grid(row=row, column=1, columnspan=2, sticky="w")
        row += 1
        ttk.Label(b, text="Memory (MB)").grid(row=row, column=0, sticky="w", pady=4)
        ttk.Spinbox(b, from_=1024, to=32768, increment=512, textvariable=self.memory,
                    width=10).grid(row=row, column=1, sticky="w")
        row += 1
        ttk.Label(b, text="Extra JVM args").grid(row=row, column=0, sticky="w", pady=4)
        ttk.Entry(b, textvariable=self.jvm, width=38).grid(row=row, column=1, columnspan=2, sticky="ew")
        row += 1

        bar = ttk.Frame(b)
        bar.grid(row=row, column=0, columnspan=3, sticky="e", pady=(14, 0))
        ttk.Button(bar, text="Cancel", command=self.destroy).pack(side="right")
        ttk.Button(bar, text="Save" if inst else "Create", style="Play.TButton",
                   command=self._save).pack(side="right", padx=(0, 8))

        self.mc_box.bind("<<ComboboxSelected>>", lambda e: self._refresh_loader_versions())
        self.loader_box.bind("<<ComboboxSelected>>", lambda e: self._refresh_loader_versions())
        self._fill_versions()
        self._refresh_loader_versions(keep=True)
        self.finish_layout()

    def _fill_versions(self):
        ids = self.app.version_ids
        if not ids:
            self.mc_box.configure(values=["Loading…"])
            self.after(500, self._fill_versions)
            return
        if not self.show_all.get():
            try:
                ids = versions.list_versions(show_all=False)
            except Exception:
                pass
        self.mc_box.configure(values=ids)
        if not self.mc.get() or self.mc.get() == "Loading…":
            self.mc.set(ids[0])
            self._refresh_loader_versions()

    def _refresh_loader_versions(self, keep=False):
        loader, mc = self.loader.get(), self.mc.get()
        self.loader_gen += 1
        gen = self.loader_gen
        if loader == "Vanilla" or not mc or mc == "Loading…":
            self.lv_box.configure(values=[], state="disabled")
            self.loader_ver.set("")
            return
        self.lv_box.configure(values=[], state="disabled")
        previous = self.loader_ver.get() if keep else ""
        self.loader_ver.set("Loading…")

        def fetch():
            try:
                found = loaders.list_loader_versions(loader, mc)
            except Exception as e:
                found, err = [], str(e)
            else:
                err = None
            self.app.ui(self._got_loader_versions, gen, found, previous, err, loader, mc)

        threading.Thread(target=fetch, daemon=True).start()

    def _got_loader_versions(self, gen, found, previous, err, loader, mc):
        if gen != self.loader_gen or not self.winfo_exists():
            return
        if not found:
            self.loader_ver.set("")
            self.lv_box.configure(values=[], state="disabled")
            messagebox.showinfo(APP_NAME, err or f"{loader} has no builds for Minecraft {mc}.", parent=self)
            return
        self.lv_box.configure(values=found, state="readonly")
        self.loader_ver.set(previous if previous in found else found[0])

    def _save(self):
        name = self.name.get().strip()
        mc = self.mc.get()
        loader = self.loader.get()
        lv = self.loader_ver.get()
        if not name:
            messagebox.showwarning(APP_NAME, "Give the instance a name.", parent=self)
            return
        if not mc or mc == "Loading…":
            messagebox.showwarning(APP_NAME, "Pick a Minecraft version.", parent=self)
            return
        if loader != "Vanilla" and (not lv or lv == "Loading…"):
            messagebox.showwarning(APP_NAME, f"Pick a {loader} version.", parent=self)
            return
        try:
            mem = int(self.memory.get())
        except (tk.TclError, ValueError):
            mem = 4096
        lv = lv if loader != "Vanilla" else None

        if self.inst:
            inst = self.inst
            if (inst["mc_version"], inst["loader"], inst.get("loader_version")) != (mc, loader, lv):
                inst["version_id"] = None  # reinstall on next launch
            inst.update(name=name, mc_version=mc, loader=loader, loader_version=lv,
                        memory_mb=mem, jvm_args=self.jvm.get().strip())
            instances.save_instance(inst)
        else:
            inst = instances.create_instance(name, mc, loader, lv, mem, self.jvm.get().strip())
        self.app.refresh_instances(inst["dir"])
        self.destroy()


class SignInDialog(Dialog):
    def __init__(self, app: App, client_id: str):
        super().__init__(app, "Sign in with Microsoft")
        self.cancel = threading.Event()
        self.code = ""
        self.url = "https://www.microsoft.com/link"
        b = self.body
        self.msg = tk.StringVar(value="Contacting Microsoft…")
        ttk.Label(b, textvariable=self.msg, wraplength=360, justify="left").pack(anchor="w")
        self.code_var = tk.StringVar(value="")
        ttk.Label(b, textvariable=self.code_var, font=("Consolas", 26, "bold"),
                  foreground=ACCENT).pack(pady=14)
        bar = ttk.Frame(b)
        bar.pack(fill="x")
        self.open_btn = ttk.Button(bar, text="Copy code & open browser", style="Play.TButton",
                                   command=self._open, state="disabled")
        self.open_btn.pack(side="left")
        ttk.Button(bar, text="Cancel", command=self.destroy).pack(side="right")
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.finish_layout()

        def work():
            try:
                acct = auth.sign_in(client_id, lambda dc: app.ui(self._show_code, dc), self.cancel)
            except auth.AuthError as e:
                if not self.cancel.is_set():
                    app.ui(self._fail, str(e))
                return
            except Exception as e:
                app.ui(self._fail, f"Sign-in failed: {e}")
                return
            app.ui(self._done, acct)

        threading.Thread(target=work, daemon=True).start()

    def destroy(self):
        self.cancel.set()
        super().destroy()

    def _show_code(self, dc):
        if not self.winfo_exists():
            return
        self.code = dc["user_code"]
        self.url = dc.get("verification_uri", self.url)
        self.code_var.set(self.code)
        self.msg.set(f"Go to {self.url} and enter this code. This window will finish "
                     f"by itself once you've signed in.")
        self.open_btn.state(["!disabled"])

    def _open(self):
        self.clipboard_clear()
        self.clipboard_append(self.code)
        webbrowser.open(self.url)

    def _fail(self, text):
        if self.winfo_exists():
            super().destroy()
        messagebox.showerror(APP_NAME, text, parent=self.app.root)

    def _done(self, acct):
        if self.winfo_exists():
            super().destroy()
        self.app.refresh_account()
        self.app.log(f"Signed in as {acct['name']}.")


class SettingsDialog(Dialog):
    def __init__(self, app: App):
        super().__init__(app, "Settings")
        b = self.body
        b.columnconfigure(1, weight=1)
        self.client_id = tk.StringVar(value=app.cfg.get("azure_client_id", ""))
        self.threads = tk.IntVar(value=app.cfg.get("download_threads", 16))
        self.memory = tk.IntVar(value=app.cfg.get("default_memory_mb", 4096))

        ttk.Label(b, text="Azure client ID").grid(row=0, column=0, sticky="w", pady=4)
        ttk.Entry(b, textvariable=self.client_id, width=42).grid(row=0, column=1, sticky="ew")
        ttk.Label(b, text="Needed for Microsoft sign-in. See README.md.",
                  style="Sub.TLabel").grid(row=1, column=1, sticky="w")
        ttk.Label(b, text="Download threads").grid(row=2, column=0, sticky="w", pady=4)
        ttk.Spinbox(b, from_=1, to=64, textvariable=self.threads, width=8).grid(row=2, column=1, sticky="w")
        ttk.Label(b, text="Default memory (MB)").grid(row=3, column=0, sticky="w", pady=4)
        ttk.Spinbox(b, from_=1024, to=32768, increment=512, textvariable=self.memory,
                    width=8).grid(row=3, column=1, sticky="w")
        ttk.Label(b, text="Data folder").grid(row=4, column=0, sticky="w", pady=4)
        df = ttk.Frame(b)
        df.grid(row=4, column=1, sticky="ew")
        ttk.Label(df, text=str(ROOT), style="Sub.TLabel").pack(side="left")
        ttk.Button(df, text="Open", command=lambda: open_folder(ROOT)).pack(side="right")

        bar = ttk.Frame(b)
        bar.grid(row=5, column=0, columnspan=2, sticky="e", pady=(14, 0))
        ttk.Button(bar, text="Cancel", command=self.destroy).pack(side="right")
        ttk.Button(bar, text="Save", style="Play.TButton", command=self._save).pack(side="right", padx=(0, 8))
        self.finish_layout()

    def _save(self):
        cfg = self.app.cfg
        cfg["azure_client_id"] = self.client_id.get().strip()
        try:
            cfg["download_threads"] = max(1, min(64, int(self.threads.get())))
            cfg["default_memory_mb"] = max(1024, int(self.memory.get()))
        except (tk.TclError, ValueError):
            pass
        save_config(cfg)
        self.destroy()


def main():
    ensure_dirs()
    if sys.platform.startswith("win"):
        try:  # crisp text on high-DPI screens
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    root = tk.Tk()
    App(root)
    root.mainloop()
