"""Window to fetch algo server config files and deploy edited ones.

    python config_gui.py

Top:        the tool address and the config folder (Browse... to choose it). Both are saved in
            settings.json next to the code, so everybody using a shared copy gets the same ones.
Fetch tab:  tick the instances, press "Fetch selected". Files land in <config folder>/<instance>/.
Deploy tab: a grid of files x instances. Tick the files to send for each instance (each
            instance receives its own local file). For every tick the tool loads the live
            version, shows the differences and only submits after you confirm.
"""
import os
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from algotool import (DEFAULT_PROFILE, INSTANCES, NotOnServer, Session, config_folder, local_files, save_setting,
                      save_url, saved_url)

# palette
BG, CARD, BORDER = "#0d1320", "#151d2e", "#263147"
FIELD = "#0d1320"  # inputs and lists
INK, MUTED = "#e5e9f0", "#8a94a8"
HEADER, HEADER_SUB = "#0d1320", "#8a94a8"  # same as the window, so the title bar blends in
ACCENT, ACCENT_DARK, ACCENT_SOFT = "#3b82f6", "#2563eb", "#1e3a66"
DANGER, DANGER_DARK = "#ea580c", "#c2410c"
GHOST, GHOST_DARK, OFF = "#222c42", "#2c3854", "#2a3245"
CONSOLE_BG, CONSOLE_INK = "#080c15", "#c3cad8"
ADD_BG, ADD_INK, DEL_BG, DEL_INK = "#12301f", "#86efac", "#3a1619", "#fca5a5"
FONT, FONT_BOLD, FONT_SMALL = ("Segoe UI", 10), ("Segoe UI Semibold", 10), ("Segoe UI", 9)
MONO = ("Consolas", 10)
BUTTON_COLORS = {"primary": (ACCENT, ACCENT_DARK, "#ffffff"), "danger": (DANGER, DANGER_DARK, "#ffffff"),
                 "ghost": (GHOST, GHOST_DARK, INK)}


def dark_title_bar(window, color=HEADER):
    """Paint the Windows title bar (title, minimise and close buttons) in the app colour."""
    try:
        import ctypes
        window.update_idletasks()
        handle = ctypes.windll.user32.GetParent(window.winfo_id())
        set_attribute = ctypes.windll.dwmapi.DwmSetWindowAttribute
        value = ctypes.c_int(1)
        set_attribute(handle, 20, ctypes.byref(value), 4)  # dark caption (Windows 10 and 11)
        red, green, blue = (int(color[i:i + 2], 16) for i in (1, 3, 5))
        value = ctypes.c_int(red | green << 8 | blue << 16)
        set_attribute(handle, 35, ctypes.byref(value), 4)  # exact caption colour (Windows 11)
        set_attribute(handle, 34, ctypes.byref(value), 4)  # window border colour (Windows 11)
    except Exception:
        pass  # not Windows, or an older version: keep the default title bar


def card(parent, **pack):
    frame = tk.Frame(parent, bg=CARD, highlightthickness=1, highlightbackground=BORDER, padx=16, pady=14)
    frame.pack(**pack)
    return frame


def caption(parent, text, bg=CARD):
    return tk.Label(parent, text=text.upper(), bg=bg, fg=MUTED, font=("Segoe UI Semibold", 8))


def flat_button(parent, text, command, kind="primary", small=False):
    normal, hover, ink = BUTTON_COLORS[kind]
    button = tk.Button(parent, text=text, command=command, bg=normal, fg=ink, activebackground=hover,
                       activeforeground=ink, disabledforeground=MUTED, relief="flat", bd=0, cursor="hand2",
                       padx=10 if small else 16, pady=2 if small else 7, font=FONT_SMALL if small else FONT_BOLD)
    button.bind("<Enter>", lambda _e: button["state"] == "normal" and button.config(bg=hover))
    button.bind("<Leave>", lambda _e: button["state"] == "normal" and button.config(bg=normal))

    def enable(on):
        button.config(state="normal" if on else "disabled", bg=normal if on else OFF,
                      cursor="hand2" if on else "arrow")

    button.enable = enable
    return button


def instance_chips(parent, title):
    """Title, "Select all" / "Clear" buttons and one toggle per instance. Returns (frame, {name: BooleanVar})."""
    frame = tk.Frame(parent, bg=CARD)
    row = tk.Frame(frame, bg=CARD)
    row.pack(fill="x", pady=(0, 8))
    caption(row, title).pack(side="left")
    ticks = {}

    def set_all(value):
        for var in ticks.values():
            var.set(value)

    flat_button(row, "Select all", lambda: set_all(True), "ghost", small=True).pack(side="left", padx=(14, 6))
    flat_button(row, "Clear", lambda: set_all(False), "ghost", small=True).pack(side="left")
    count = tk.Label(row, text="", bg=CARD, fg=MUTED, font=FONT_SMALL)
    count.pack(side="right")
    grid = tk.Frame(frame, bg=CARD)
    grid.pack(fill="x")
    for index, name in enumerate(INSTANCES):
        var = tk.BooleanVar(value=False)
        chip = tk.Checkbutton(grid, text=name, variable=var, indicatoron=False, width=9, bg=GHOST, fg=INK,
                              selectcolor=ACCENT, activebackground=GHOST_DARK, activeforeground=INK, relief="flat",
                              bd=0, overrelief="flat", offrelief="flat", pady=7, font=FONT_BOLD, cursor="hand2")
        chip.grid(row=index // 6, column=index % 6, padx=(0, 8), pady=(0, 8), sticky="ew")

        def changed(*_args, chip=chip, var=var):
            chip.config(fg="#ffffff" if var.get() else INK)
            count.config(text=f"{sum(v.get() for v in ticks.values())} of {len(ticks)} selected")

        var.trace_add("write", changed)
        ticks[name] = var
    for column in range(6):
        grid.grid_columnconfigure(column, weight=1)
    count.config(text=f"0 of {len(ticks)} selected")
    return frame, ticks


def scrolled_text(parent, **options):
    """Text widget with a slim vertical scrollbar; returns (frame, text)."""
    frame = tk.Frame(parent, bg=options.get("bg", CARD))
    text = tk.Text(frame, bd=0, highlightthickness=0, wrap="none", **options)
    bar = ttk.Scrollbar(frame, orient="vertical", command=text.yview)
    text.config(yscrollcommand=bar.set)
    bar.pack(side="right", fill="y")
    text.pack(side="left", fill="both", expand=True)
    return frame, text


class App:
    def __init__(self, root, out=None, headless=False, profile=DEFAULT_PROFILE, timeout=30):
        self.root, self.out = root, Path(out) if out else config_folder()
        self.remember_folder = out is None  # a folder passed in by code is not saved as the user's choice
        self.headless, self.profile, self.timeout = headless, profile, timeout
        self.queue = queue.Queue()
        self.busy = False
        root.title("Algo server configs")
        try:  # window, dialogs and taskbar icon
            root.iconbitmap(default=str(Path(__file__).resolve().parent / "app.ico"))
        except tk.TclError:
            pass  # icon file missing: keep the default one
        self.scale = max(1.0, root.winfo_fpixels("1i") / 96)  # Windows display scaling
        height = min(int(800 * self.scale), root.winfo_screenheight() - 110)  # stay on screen
        root.geometry(f"{int(900 * self.scale)}x{height}+60+20")
        root.minsize(int(760 * self.scale), min(int(680 * self.scale), height))
        root.configure(bg=BG)
        self._style()

        header = tk.Frame(root, bg=HEADER, padx=22, pady=14)
        header.pack(fill="x")
        tk.Label(header, text="Algo server configs", bg=HEADER, fg="#ffffff",
                 font=("Segoe UI Semibold", 15)).pack(anchor="w")
        tk.Label(header, text="Fetch the live config files, edit them locally, deploy them back.",
                 bg=HEADER, fg=HEADER_SUB, font=FONT_SMALL).pack(anchor="w")
        tk.Frame(root, height=1, bg=BORDER).pack(fill="x")
        dark_title_bar(root)

        # status bar first so it keeps its place at the bottom
        status = tk.Frame(root, bg=BG, padx=22, pady=8)
        status.pack(side="bottom", fill="x")
        self.status = tk.Label(status, text="Ready", bg=BG, fg=MUTED, font=FONT_SMALL)
        self.status.pack(side="left")
        self.progress = ttk.Progressbar(status, mode="indeterminate", length=160)

        body = tk.Frame(root, bg=BG, padx=22, pady=18)
        body.pack(fill="both", expand=True)

        address = card(body, fill="x")
        caption(address, "Tool address").pack(anchor="w")
        self.url = tk.StringVar(value=saved_url())
        entry = ttk.Entry(address, textvariable=self.url, font=FONT)
        entry.pack(fill="x", pady=(6, 0))
        entry.bind("<Return>", lambda _e: self.apply_url())
        entry.bind("<FocusOut>", lambda _e: self.apply_url())
        root.protocol("WM_DELETE_WINDOW", self.close)  # also save what is in the boxes when closing
        caption(address, "Config folder").pack(anchor="w", pady=(12, 0))
        row = tk.Frame(address, bg=CARD)
        row.pack(fill="x", pady=(6, 0))
        self.folder = tk.StringVar(value=str(self.out))
        flat_button(row, "Open", self.open_folder, "ghost").pack(side="right")
        flat_button(row, "Browse...", self.browse_folder, "ghost").pack(side="right", padx=8)
        entry = ttk.Entry(row, textvariable=self.folder, font=FONT)
        entry.pack(side="left", fill="x", expand=True)
        entry.bind("<Return>", lambda _e: self.apply_folder())
        entry.bind("<FocusOut>", lambda _e: self.apply_folder())

        # ---- tabs
        tabbar = tk.Frame(body, bg=BG)
        tabbar.pack(fill="x", pady=(16, 0))
        panel = tk.Frame(body, bg=CARD, highlightthickness=1, highlightbackground=BORDER)
        panel.pack(fill="x")
        self.tabs = {}
        for key, title in (("fetch", "Fetch"), ("deploy", "Deploy")):
            holder = tk.Frame(tabbar, bg=BG)
            holder.pack(side="left", padx=(0, 4))
            label = tk.Label(holder, text=title, bg=BG, fg=MUTED, font=("Segoe UI Semibold", 11),
                             padx=18, pady=7, cursor="hand2")
            label.pack()
            line = tk.Frame(holder, height=3, bg=BG)
            line.pack(fill="x")
            label.bind("<Button-1>", lambda _e, k=key: self.show_tab(k))
            self.tabs[key] = (label, line, tk.Frame(panel, bg=CARD, padx=16, pady=16))

        # ---- fetch tab
        fetch = self.tabs["fetch"][2]
        tk.Label(fetch, text="Copy the live files of the selected instances into the config folder, one subfolder "
                             "per instance. Local copies are overwritten.", bg=CARD, fg=MUTED, font=FONT_SMALL,
                 anchor="w", justify="left").pack(fill="x")
        chips, self.ticks = instance_chips(fetch, "Instances")
        chips.pack(fill="x", pady=(12, 0))
        self.fetch_button = flat_button(fetch, "Fetch selected", self.start_fetch)
        self.fetch_button.pack(anchor="w", pady=(8, 0))

        # ---- deploy tab
        deploy = self.tabs["deploy"][2]
        tk.Label(deploy, text="Tick what to send: each instance receives its own local file. You review the "
                              "differences with the live version before anything is sent.",
                 bg=CARD, fg=MUTED, font=FONT_SMALL, anchor="w", justify="left").pack(fill="x")
        row = tk.Frame(deploy, bg=CARD)
        row.pack(fill="x", pady=(12, 8))
        caption(row, "Files to deploy").pack(side="left")
        flat_button(row, "Select all", lambda: self._toggle(lambda key: True, True), "ghost",
                    small=True).pack(side="left", padx=(14, 6))
        flat_button(row, "Clear", lambda: self._toggle(lambda key: True, False), "ghost", small=True).pack(side="left")
        flat_button(row, "Refresh list", self.refresh_matrix, "ghost", small=True).pack(side="left", padx=6)
        self.cells_note = tk.Label(row, text="", bg=CARD, fg=MUTED, font=FONT_SMALL)
        self.cells_note.pack(side="right")
        self.matrix = tk.Frame(deploy, bg=CARD)
        self.matrix.pack(fill="x")
        self.cells = {}  # (instance, filename) -> BooleanVar, only where a local file exists
        self.deploy_button = flat_button(deploy, "Compare with live and deploy...", self.start_deploy)
        self.deploy_button.pack(anchor="w", pady=(10, 0))
        self._deploying = {"position": "", "stop": False}
        self.refresh_matrix()

        # ---- activity log
        activity = tk.Frame(body, bg=CONSOLE_BG, highlightthickness=1, highlightbackground=BORDER)
        activity.pack(fill="both", expand=True, pady=(16, 0))
        caption(activity, "Activity", bg=CONSOLE_BG).pack(anchor="w", padx=14, pady=(10, 0))
        frame, self.log = scrolled_text(activity, bg=CONSOLE_BG, fg=CONSOLE_INK, font=MONO, height=10,
                                        padx=14, pady=8, state="disabled", insertbackground=CONSOLE_INK)
        frame.pack(fill="both", expand=True)
        self.log.tag_config("head", foreground="#ffffff", font=("Consolas", 10, "bold"))
        self.log.tag_config("ok", foreground="#4ade80")
        self.log.tag_config("warn", foreground="#fbbf24")
        self.log.tag_config("err", foreground="#f87171")
        self.log.tag_config("dim", foreground="#64748b")

        self.show_tab("fetch")
        self.root.after(100, self._pump)

    def _style(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("TEntry", padding=7, fieldbackground=FIELD, foreground=INK, bordercolor=BORDER,
                        lightcolor=FIELD, darkcolor=FIELD, insertcolor=INK, selectbackground=ACCENT_DARK,
                        selectforeground="#ffffff")
        style.map("TEntry", bordercolor=[("focus", ACCENT)])
        style.configure("TCombobox", padding=6, fieldbackground=FIELD, background=GHOST, foreground=INK,
                        bordercolor=BORDER, lightcolor=FIELD, darkcolor=FIELD, arrowcolor=INK)
        style.map("TCombobox", fieldbackground=[("readonly", FIELD)], bordercolor=[("focus", ACCENT)],
                  foreground=[("readonly", INK)], background=[("active", GHOST_DARK)],
                  selectbackground=[("readonly", FIELD)], selectforeground=[("readonly", INK)])
        style.configure("Vertical.TScrollbar", background=GHOST_DARK, troughcolor=CONSOLE_BG, bordercolor=CONSOLE_BG,
                        lightcolor=GHOST_DARK, darkcolor=GHOST_DARK, arrowcolor=MUTED, gripcount=0)
        style.map("Vertical.TScrollbar", background=[("active", "#3a4868"), ("disabled", CONSOLE_BG)],
                  arrowcolor=[("disabled", CONSOLE_BG)])
        style.configure("Horizontal.TProgressbar", background=ACCENT, troughcolor=GHOST, bordercolor=BG,
                        lightcolor=ACCENT, darkcolor=ACCENT)
        self.root.option_add("*TCombobox*Listbox.font", FONT)
        self.root.option_add("*TCombobox*Listbox.background", FIELD)
        self.root.option_add("*TCombobox*Listbox.foreground", INK)
        self.root.option_add("*TCombobox*Listbox.selectBackground", ACCENT_DARK)
        self.root.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")

    # ---- small helpers ------------------------------------------------------

    def show_tab(self, key):
        for name, (label, line, frame) in self.tabs.items():
            active = name == key
            label.config(fg=INK if active else MUTED)
            line.config(bg=ACCENT if active else BG)
            frame.pack_forget()
            if active:
                frame.pack(fill="x")

    def apply_url(self):
        """Save the tool address as soon as it is typed or pasted, not only when a fetch starts."""
        url = self.url.get().strip()
        if url and self.remember_folder and url != saved_url() and not save_url(url):
            self.write("WARNING could not save the tool address in settings.json (no write access to the "
                       "code folder); it is used for this session only")

    def close(self):
        self.apply_url()
        self.apply_folder()
        self.root.destroy()

    def apply_folder(self):
        """Use the folder typed or browsed at the top. Returns True if it changed."""
        text = self.folder.get().strip().strip('"')
        if not text:
            self.folder.set(str(self.out))
            return False
        chosen = Path(text).expanduser()
        if chosen == self.out:
            return False
        self.out = chosen
        if self.remember_folder and not save_setting("config_folder", str(chosen)):
            self.write("WARNING could not save the config folder in settings.json (no write access to the "
                       "code folder); it is used for this session only")
        for var in self.cells.values():  # ticks belonged to the files of the previous folder
            var.set(False)
        self.refresh_matrix()
        self.write(f"Config folder: {chosen}")
        return True

    def browse_folder(self):
        start = self.out if self.out.is_dir() else Path.home()
        chosen = filedialog.askdirectory(parent=self.root, title="Choose the config folder", initialdir=str(start))
        if chosen:
            self.folder.set(str(Path(chosen)))
            self.apply_folder()

    def open_folder(self):
        self.apply_folder()
        if not self.out.is_dir():
            messagebox.showinfo("Folder not created yet", f"{self.out}\n\nIt is created by the first fetch.",
                                parent=self.root)
            return
        os.startfile(self.out)

    def refresh_matrix(self):
        """Rebuild the files x instances grid from the local folders, keeping the ticks."""
        chosen = {key for key, var in self.cells.items() if var.get()}
        for child in self.matrix.winfo_children():
            child.destroy()
        self.cells = {}
        available = {name: set(local_files(self.out, name)) for name in INSTANCES}
        filenames = sorted(set().union(*available.values()))
        if not filenames:
            tk.Label(self.matrix, text="No local files yet. Fetch the instances first.", bg=CARD, fg=MUTED,
                     font=FONT).grid(row=0, column=0, sticky="w", pady=8)
            self._count_cells()
            return
        tk.Label(self.matrix, text="click a name to tick its whole row or column", bg=CARD, fg=MUTED,
                 font=("Segoe UI", 8)).grid(row=0, column=0, sticky="w")
        for column, name in enumerate(INSTANCES, 1):
            head = tk.Label(self.matrix, text=name, bg=CARD, fg=INK if available[name] else MUTED,
                            font=("Segoe UI Semibold", 9), cursor="hand2")
            head.grid(row=0, column=column, padx=2, pady=(0, 4))
            head.bind("<Button-1>", lambda _e, n=name: self._toggle(lambda key: key[0] == n))
            self.matrix.grid_columnconfigure(column, weight=1, uniform="cell")
        for line, filename in enumerate(filenames, 1):
            label = tk.Label(self.matrix, text=filename, bg=CARD, fg=INK, font=FONT, anchor="w", cursor="hand2")
            label.grid(row=line, column=0, sticky="w", padx=(0, 14))
            label.bind("<Button-1>", lambda _e, f=filename: self._toggle(lambda key: key[1] == f))
            for column, name in enumerate(INSTANCES, 1):
                if filename not in available[name]:  # no local copy: nothing to deploy
                    tk.Label(self.matrix, text="\u2013", bg=CARD, fg=BORDER, font=FONT).grid(row=line, column=column)
                    continue
                var = tk.BooleanVar(value=(name, filename) in chosen)
                cell = tk.Checkbutton(self.matrix, variable=var, indicatoron=False, text="\u2713" if var.get() else "",
                                      bg=GHOST, fg="#ffffff", selectcolor=ACCENT, activebackground=GHOST_DARK,
                                      activeforeground="#ffffff", relief="flat", bd=0, overrelief="flat",
                                      offrelief="flat", width=3, pady=3, font=FONT_BOLD, cursor="hand2")
                cell.grid(row=line, column=column, padx=2, pady=2, sticky="ew")

                def changed(*_args, cell=cell, var=var):
                    cell.config(text="\u2713" if var.get() else "")
                    self._count_cells()

                var.trace_add("write", changed)
                self.cells[(name, filename)] = var
        self._count_cells()

    def _toggle(self, match, value=None):
        """Tick or untick the cells whose (instance, filename) key matches; default: flip the group."""
        keys = [key for key in self.cells if match(key)]
        if value is None:
            value = not all(self.cells[key].get() for key in keys)
        for key in keys:
            self.cells[key].set(value)

    def _count_cells(self):
        picked = [key for key, var in self.cells.items() if var.get()]
        instances = len({name for name, _ in picked})
        self.cells_note.config(text=f"{len(picked)} file(s) on {instances} instance(s) selected" if picked
                               else "Nothing selected")

    def write(self, text):
        """Add a line to the activity log; safe from any thread."""
        self.queue.put(("log", text))

    @staticmethod
    def _tag(text):
        if "FAILED" in text:
            return "err"
        if "WARNING" in text or "not attempted" in text:
            return "warn"
        if "deployed" in text or text.startswith(("Fetch done", "Deploy done")):
            return "ok"
        if "[popup" in text or "saved in" in text or "skipped" in text:
            return "dim"
        return "head" if text.strip() and not text.startswith(" ") else ""

    def _set_busy(self, busy, what=""):
        self.busy = busy
        self.fetch_button.enable(not busy)
        self.deploy_button.enable(not busy)
        self.status.config(text=what if busy else "Ready")
        if busy:
            self.progress.pack(side="right")
            self.progress.start(12)
        else:
            self.progress.stop()
            self.progress.pack_forget()

    def _pump(self):
        try:
            while True:
                item = self.queue.get_nowait()
                if item[0] == "log":
                    self.log.config(state="normal")
                    for line in item[1].split("\n"):
                        self.log.insert("end", line + "\n", self._tag(line))
                    self.log.see("end")
                    self.log.config(state="disabled")
                elif item[0] == "ask":
                    messagebox.showinfo("Action needed in the browser", item[1], parent=self.root)
                    item[2].set()
                elif item[0] == "confirm":
                    _, name, filename, diff, answer, event = item
                    answer["ok"] = self.confirm_deploy(name, filename, diff)
                    event.set()
                elif item[0] == "done":
                    self._set_busy(False)
                    self.refresh_matrix()
        except queue.Empty:
            pass
        self.root.after(100, self._pump)

    # called from the worker thread; block until the window answered
    def _ask(self, message):
        event = threading.Event()
        self.queue.put(("ask", message, event))
        event.wait()

    def _confirm(self, name, filename, diff):
        answer, event = {}, threading.Event()
        self.queue.put(("confirm", name, filename, diff, answer, event))
        event.wait()
        return answer["ok"]

    def confirm_deploy(self, name, filename, diff):
        """Show live-vs-local differences; True only if the user presses the deploy button."""
        lines = diff.split("\n")
        added = sum(1 for line in lines[2:] if line.startswith("+"))
        removed = sum(1 for line in lines[2:] if line.startswith("-"))
        window = tk.Toplevel(self.root)
        window.title(f"Deploy {filename} to {name}?")
        window.geometry(f"{int(900 * self.scale)}x{int(640 * self.scale)}")
        window.configure(bg=BG)
        window.transient(self.root)
        dark_title_bar(window)

        header = tk.Frame(window, bg=HEADER, padx=22, pady=14)
        header.pack(fill="x")
        tk.Label(header, text=f"Deploy {filename} to {name}?", bg=HEADER, fg="#ffffff",
                 font=("Segoe UI Semibold", 13)).pack(anchor="w")
        tk.Label(header, text=f"{added} line(s) added, {removed} line(s) removed compared with what is "
                              f"live on {name}.", bg=HEADER, fg=HEADER_SUB, font=FONT_SMALL).pack(anchor="w")
        if self._deploying["position"]:
            tk.Label(header, text=self._deploying["position"], bg=HEADER, fg=HEADER_SUB,
                     font=FONT_SMALL).place(relx=1.0, rely=0.0, anchor="ne")

        buttons = tk.Frame(window, bg=BG, padx=22, pady=14)
        buttons.pack(side="bottom", fill="x")
        legend = tk.Frame(buttons, bg=BG)
        legend.pack(side="left")
        tk.Label(legend, text=f" - live on {name} ", bg=DEL_BG, fg=DEL_INK, font=MONO).pack(side="left")
        tk.Label(legend, text=" + your local file ", bg=ADD_BG, fg=ADD_INK, font=MONO).pack(side="left", padx=8)

        holder = tk.Frame(window, bg=BG, padx=22, pady=16)
        holder.pack(fill="both", expand=True)
        frame, text = scrolled_text(holder, bg=CONSOLE_BG, fg=CONSOLE_INK, font=MONO, padx=12, pady=10)
        frame.config(highlightthickness=1, highlightbackground=BORDER)
        frame.pack(fill="both", expand=True)
        text.tag_config("add", foreground=ADD_INK, background=ADD_BG)
        text.tag_config("del", foreground=DEL_INK, background=DEL_BG)
        text.tag_config("hunk", foreground=MUTED)
        for index, line in enumerate(lines):
            tag = "hunk" if index < 2 or line.startswith("@@") else "add" if line.startswith("+") else \
                "del" if line.startswith("-") else ""
            text.insert("end", line + "\n", tag)
        text.config(state="disabled")
        result = {"ok": False}

        def accept():
            result["ok"] = True
            window.destroy()

        def stop():
            self._deploying["stop"] = True
            window.destroy()

        several = bool(self._deploying["position"])
        flat_button(buttons, f"Deploy to {name}", accept, "danger").pack(side="right")
        cancel = flat_button(buttons, "Skip this one" if several else "Cancel", window.destroy, "ghost")
        cancel.pack(side="right", padx=10)
        if several:
            flat_button(buttons, "Stop everything", stop, "ghost").pack(side="right")
        cancel.focus_set()
        window.bind("<Escape>", lambda _e: window.destroy())
        window.grab_set()
        self.root.wait_window(window)
        return result["ok"]

    # ---- jobs ---------------------------------------------------------------

    def _start(self, job, what):
        url = self.url.get().strip()
        if not url:
            messagebox.showerror("Tool address missing", "Paste the address of the tool's main page "
                                                         "(the page with the instance table) at the top.", parent=self.root)
            return
        if self.apply_folder():  # the folder box was edited without leaving it
            messagebox.showinfo("Config folder changed", f"Now using {self.out}\n\nCheck the selection and start again.",
                                parent=self.root)
            return
        self.apply_url()
        self._set_busy(True, what)

        def work():
            try:
                with Session(url, self.out, self.timeout, headless=self.headless, profile=self.profile,
                             log=self.write, ask=self._ask) as session:
                    job(session)
            except Exception as error:
                self.write(f"FAILED: {str(error).splitlines()[0]}")
            finally:
                self.queue.put(("done",))

        threading.Thread(target=work, daemon=True).start()

    def start_fetch(self):
        names = [name for name in INSTANCES if self.ticks[name].get()]
        if not names:
            messagebox.showinfo("Nothing selected", "Select at least one instance.", parent=self.root)
            return

        def job(session):
            failed, warnings = [], []
            for name in names:
                self.write(f"\n{name}")
                try:
                    warnings += session.fetch(name)
                except Exception as error:  # keep going with the other instances
                    failed.append(name)
                    self.write(f"    FAILED: {str(error).splitlines()[0]}")
                    self.write(f"    page HTML saved in {session.dump_debug(name)}")
            self.write(f"\nFetch done: {len(names) - len(failed)} ok, {len(failed)} failed"
                       + (f" ({' '.join(failed)})" if failed else "") + f", {len(warnings)} warning(s)")
            for warning in warnings:
                self.write(f"  WARNING {warning}")

        self._start(job, f"Fetching {len(names)} instance(s)...")

    def start_deploy(self):
        todo = sorted(key for key, var in self.cells.items() if var.get())
        todo.sort(key=lambda key: INSTANCES.index(key[0]))  # instance by instance, in the usual order
        if not todo:
            messagebox.showinfo("Nothing selected", "Tick at least one file for one instance.", parent=self.root)
            return
        self._deploying.update(position="", stop=False)

        def job(session):
            self.write("")
            counts, current = {}, None
            for number, (name, filename) in enumerate(todo, 1):
                if name != current:
                    current = name
                    self.write(f"Deploy to {name}")
                self._deploying["position"] = f"{number} of {len(todo)}" if len(todo) > 1 else ""
                try:
                    result = session.deploy(name, filename, self._confirm)
                except NotOnServer as error:  # nothing was sent: carry on with the rest
                    result = "skipped"
                    self.write(f"    {error}, skipped")
                except Exception as error:  # anything else: stop, do not touch more servers
                    counts["FAILED"] = 1
                    self.write(f"    FAILED {name}/{filename}: {str(error).splitlines()[0]}")
                    self.write(f"    page HTML saved in {session.dump_debug(name)}")
                    left = [f"{n}/{f}" for n, f in todo[number:]]
                    if left:
                        self.write(f"    not attempted: {', '.join(left)}")
                    break
                counts[result] = counts.get(result, 0) + 1
                if self._deploying["stop"]:
                    left = [f"{n}/{f}" for n, f in todo[number:]]
                    self.write("    stopped by you" + (f"; not attempted: {', '.join(left)}" if left else ""))
                    break
            self.write("Deploy done: " + ", ".join(f"{count} {result}" for result, count in counts.items()))

        self._start(job, f"Deploying {len(todo)} file(s)...")


def main():
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # crisp text on high-resolution screens
        # own taskbar entry with the app icon, instead of being grouped under Python's icon
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("AlgoConfigTool.ConfigWindow")
    except Exception:
        pass
    window = tk.Tk()
    App(window)
    window.mainloop()


if __name__ == "__main__":
    main()
