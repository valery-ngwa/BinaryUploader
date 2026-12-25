"""Saved PlatformIO folders and responsive navigation for the main window."""
from pathlib import Path
import tkinter as tk
import bench_icons
from tkinter import filedialog, messagebox, ttk


class Projects:
    def __init__(self, app):
        self.app = app
        self.folders = {}
        self.frame = ttk.Frame(app.notebook, padding=12)
        app.notebook.add(self.frame, text="Projects")
        bar = ttk.Frame(self.frame)
        bar.pack(fill="x", pady=(0, 10))
        ttk.Label(bar, text="Saved projects", font=("Segoe UI", 13, "bold")).pack(side="left")
        for text, action in (("Open", self.open), ("Add folder", self.add),
                             ("Save current", self.save_current), ("Remove", self.remove)):
            button = ttk.Button(bar, text=text, command=action,
                                style="Primary.TButton" if text == "Open" else "TButton")
            app._remember(button).pack(side="right", padx=(6, 0))
        panel = ttk.Frame(self.frame)
        panel.pack(fill="both", expand=True)
        self.list = ttk.Treeview(panel, columns=("name", "env", "folder"), show="headings",
                                  selectmode="browse", height=10)
        for column, label, width in (("name", "Project", 220), ("env", "Environment", 200),
                                     ("folder", "Folder", 500)):
            self.list.heading(column, text=label, anchor="w")
            self.list.column(column, width=width, stretch=column == "folder", minwidth=100)
        for direction in ("vertical", "horizontal"):
            scroll = ttk.Scrollbar(panel, orient=direction)
            vertical = direction == "vertical"
            scroll.grid(row=int(not vertical), column=int(vertical), sticky="ns" if vertical else "ew")
            scroll.configure(command=self.list.yview if vertical else self.list.xview)
            self.list.configure(**{("yscrollcommand" if vertical else "xscrollcommand"): scroll.set})
        panel.rowconfigure(0, weight=1)
        panel.columnconfigure(0, weight=1)
        self.list.grid(row=0, column=0, sticky="nsew")
        self.list.bind("<Double-1>", lambda e: self.open() if self.list.identify_row(e.y) else None)
        self.list.bind("<Return>", lambda e: self.open())
        self.hint = ttk.Label(self.frame, style="Hint.TLabel")
        self.hint.pack(anchor="w", pady=(8, 0))
        self.render()

    def render(self, selected=None):
        self.list.delete(*self.list.get_children())
        for path, env in self.folders.items():
            item = self.list.insert("", "end", values=(path.name, env, str(path)))
            if path == selected:
                self.list.selection_set(item)
                self.list.see(item)
        self.hint.configure(text="Double-click a project to load it. Remove keeps all files on disk."
                            if self.folders else "Add a folder containing platformio.ini or save the current build project.")

    def remember(self):
        folder = self.app.project_path.get().strip()
        env = self.app.environment.get().strip()
        if folder and env and Path(folder) in self.folders:
            self.folders[Path(folder)] = env

    def state(self):
        self.remember()
        return {str(path): env for path, env in self.folders.items()}

    def restore(self, state):
        self.folders = {Path(path): env for path, env in state.items()
                        if isinstance(path, str) and Path(path).is_absolute() and isinstance(env, str)}
        self.render()

    def add(self):
        folder = filedialog.askdirectory(parent=self.app.root, title="Add PlatformIO project", mustexist=True)
        if folder:
            self.save(folder)

    def save_current(self):
        folder = self.app.project_path.get().strip()
        if not folder:
            self.add()
            return
        self.save(folder)

    def save(self, folder):
        try:
            path = Path(folder).absolute()
            envs = self.app.core.project_environments(path)
        except (ValueError, OSError) as exc:
            messagebox.showerror("Projects", str(exc), parent=self.app.root)
            return
        current = self.app.project_path.get().strip()
        env = self.app.environment.get() if current and Path(current).absolute() == path else self.folders.get(path)
        self.folders[path] = env if env in envs else envs[0]
        self.render(path)
        self.app.core.save_settings(self.app.current_settings())
        self.app.status.configure(text=f"Saved {path.name} in Projects.")

    def selected(self):
        items = self.list.selection()
        if items:
            return Path(self.list.set(items[0], "folder"))
        self.hint.configure(text="Choose a saved project first.")
        return None

    def open(self):
        if self.app.busy:
            return
        path = self.selected()
        if path and self.app.set_project(path):
            self.app.profile.set("")
            self.app.select_tab(self.app.notebook.tabs()[0])

    def remove(self):
        path = self.selected()
        if path and messagebox.askyesno("Remove saved project", f"Remove {path} from Projects?\nFiles stay on disk.",
                                        parent=self.app.root):
            del self.folders[path]
            self.render()
            self.app.core.save_settings(self.app.current_settings())


class Navigation:
    def __init__(self, app, parent):
        self.app = app
        self.frame = ttk.Frame(parent, style="Sidebar.TFrame", padding=(8, 4, 8, 10))
        self.frame.pack(side="left", fill="y", before=app.workspace)
        self.collapsed = False
        self.tip = None
        self.toggle_button = ttk.Button(self.frame, text="Collapse sidebar", style="Sidebar.TButton",
                                        command=self.toggle)
        self.toggle_button.pack(fill="x", pady=2)
        self.value = tk.StringVar()
        self.buttons = []
        tabs = {app.notebook.tab(tab, "text"): tab for tab in app.notebook.tabs()}
        groups = (
            ("Projects", ("Projects", "Build & Upload", "Library")),
            ("Programming", ("Flash from Files", "Wi-Fi OTA", "Batch Flash")),
            ("Monitoring", ("Serial Monitor", "Live Graph", "Bench Tests")),
            ("Device", ("Board Config", "Device")),
        )
        labels = {"Projects": "Saved projects", "Device": "Device details", "Library": "Firmware library"}
        self.headings = []
        def heading(title):
            label = ttk.Label(self.frame, text=title.upper(), style="Sidebar.TLabel")
            label.pack(fill="x", padx=10, pady=(10, 3))
            self.headings.append(label)

        for title, names in groups:
            heading(title)
            for name in names:
                target = tabs[name]
                button = ttk.Radiobutton(self.frame, text=labels.get(name, name), style="Nav.TRadiobutton",
                                         value=target, variable=self.value,
                                         command=lambda tab=target: app.select_tab(tab))
                button.pack(fill="x", pady=1)
                self.buttons.append(button)
        from bench_targets import TargetWindow
        from bench_mcu import Configurator
        from bench_tools import ToolManager
        heading("Tools")
        self.tool_buttons = []
        self.windows = {}
        for name, command in (("MCU Configurator", lambda: self.open_tool(Configurator)),
                              ("PowerShell", app.open_shell),
                              ("Programming tools", lambda: self.open_tool(ToolManager)),
                              ("Controllers and\nOTA packages", lambda: self.open_tool(TargetWindow))):
            button = ttk.Button(self.frame, text=name, style="Sidebar.TButton", command=command)
            button.pack(fill="x", pady=1)
            self.tool_buttons.append(button)
        self.last = None
        self.compact = False
        self.items = self.buttons + self.tool_buttons
        self.starts = [self.items[i] for i in (0, 3, 6, 9, 11)]
        for button in [self.toggle_button, *self.items]:
            button.bind("<Enter>", self.show_tip)
            button.bind("<Leave>", self.hide_tip)
            button.bind("<ButtonPress-1>", self.hide_tip)
            button.bind("<FocusIn>", self.show_tip)
            button.bind("<FocusOut>", self.hide_tip)
        self.refresh_icons()
        self.frame.bind("<Configure>", self.fit_height)
        self.frame.bind("<Unmap>", self.hide_tip)
        self.sync()

    def state(self):
        return {"collapsed": self.collapsed}

    def restore(self, state):
        if self.collapsed != (state.get("collapsed") is True):
            self.toggle()

    def refresh_icons(self):
        size = max(16, self.frame.winfo_pixels("13p"))
        icons = {}
        for button in [self.toggle_button, *self.items]:
            name = button.cget("text").replace("\n", " ")
            icons[button] = bench_icons.icon(self.frame, name, self.app.palette["accent"], size)
            images = [icons[button]]
            if button in self.buttons:
                icons[name] = bench_icons.icon(self.frame, name, "#ffffff", size)
                images.extend(("selected", icons[name]))
            button.configure(image=images, compound="image" if self.collapsed else "left")
        self.images = icons

    def toggle(self):
        self.hide_tip()
        self.collapsed = not self.collapsed
        self.toggle_button.configure(text="Expand sidebar" if self.collapsed else "Collapse sidebar")
        for label, first in zip(self.headings, self.starts):
            if self.collapsed:
                label.pack_forget()
                first.pack_configure(pady=(8, 1))
            else:
                first.pack_configure(pady=1)
                label.pack(before=first, fill="x", padx=10, pady=(4, 1) if self.compact else (10, 3))
        self.refresh_icons()
        self.app.fit_notebook()

    def show_tip(self, event):
        if not self.collapsed:
            return
        self.hide_tip()
        button = event.widget
        self.tip = tk.Toplevel(self.app.root)
        self.tip.overrideredirect(True)
        self.tip.geometry(f"+{button.winfo_rootx()+button.winfo_width()+6}+{button.winfo_rooty()}")
        tk.Label(self.tip, text=button.cget("text").replace("\n", " "), font=("Segoe UI", 10),
                 bg=self.app.palette["text"], fg=self.app.palette["bg"], padx=9, pady=5).pack()

    def hide_tip(self, event=None):
        if self.tip is not None:
            self.tip.destroy()
            self.tip = None

    def fit_height(self, event):
        # Leave room for the last launcher when Windows scales the UI fonts.
        buttons = self.buttons + self.tool_buttons
        normal_height = self.frame.winfo_reqheight()
        if self.compact:
            normal_height += 8 * (len(buttons) + (0 if self.collapsed else len(self.headings)))
        compact = event.height < normal_height
        if compact == self.compact:
            return
        self.compact = compact
        if not self.collapsed:
            for label in self.headings:
                label.pack_configure(pady=(4, 1) if compact else (10, 3))
        for button in buttons:
            button.configure(padding=(10, 1 if compact else 5))

    def open_tool(self, factory):
        window = self.windows.get(factory)
        if window is None or not window.winfo_exists():
            window = factory(self.app).win
            self.windows[factory] = window
        window.deiconify()
        window.lift()
        window.focus_set()

    def sync(self):
        selected = self.app.notebook.select()
        self.value.set(selected)
        if selected == str(self.app.projects.frame) and self.last != selected:
            self.app.projects.remember()
            self.app.projects.render(Path(self.app.project_path.get()))
        self.last = selected
