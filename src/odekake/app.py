"""The window: choose the target folder and the settings, then run builds and watch the log.

The logic that does not need tkinter is in odekake.form. A build runs in a worker thread through
cli.execute; its log lines come back through a queue, because only the main thread may touch tkinter.
"""

import argparse
import os
import queue
import subprocess
import threading
import tkinter as tk
from collections.abc import Callable, Collection
from tkinter import filedialog, messagebox, ttk

from odekake import BuildError, cli, form, gui, log, settings

TITLE = "odekake-winpython"
RESTORED_TEXT = "Using the values from the last build of this project."
CLOSE_QUESTION = (
    "A build is running. Closing the window cancels the build and leaves the work folder. "
    "Close anyway?"
)
# Colors of the log lines and warnings, by the color names of log.write_log
COLORS = {
    "red": "#c62828",
    "green": "#2e7d32",
    "yellow": "#9a6700",
    "cyan": "#00838f",
    "gray": "#757575",
}
# Where the window remembers the values of the last build of each project (see form.WindowState)
STATE_PATH = os.path.join(cli.BUILD_DIR, "window-state.json")
POLL_MS = 100
# Longest wait for a cancelled build before closing: a stage that cannot be stopped must not keep the window open.
# It leaves log time to stop the running command in another way when taskkill does not respond.
CLOSE_WAIT_SECONDS = 10.0

ExecuteFunction = Callable[
    [argparse.Namespace, dict[str, object]], tuple[int, cli.Build]
]


def run(
    args: argparse.Namespace, given: Collection[str], cfg: settings.Settings
) -> None:
    """Opens the window with the arguments and settings as initial values, and returns when it is closed."""
    root = tk.Tk()
    window = BuildWindow(root, args, given, cfg, STATE_PATH)
    root.report_callback_exception = window.report_callback_exception
    root.mainloop()


def exit_process() -> None:
    """Ends the process at once, even if the build thread is still running (when closed during a build)."""
    os._exit(1)


class BuildWindow:
    """The widgets of the window and what they do.

    Parameters
    ----------
    root
        The window to fill (the main window, or a Toplevel in tests).
    args, cfg
        The parsed arguments and the effective settings (see form.initial_values).
    given
        The keys of the settings given as arguments. For the first project, they take priority over
        the remembered values.
    state_path
        The file with the remembered values (STATE_PATH; a temporary file in tests).
    execute
        Runs a build (cli.execute; replaced in tests).
    on_close_during_build
        Ends the process when the window is closed during a build (exit_process; replaced in tests).
    """

    def __init__(
        self,
        root: tk.Tk | tk.Toplevel,
        args: argparse.Namespace,
        given: Collection[str],
        cfg: settings.Settings,
        state_path: str,
        execute: ExecuteFunction = cli.execute,
        on_close_during_build: Callable[[], None] = exit_process,
    ):
        self.root = root
        self.execute = execute
        self.on_close_during_build = on_close_during_build
        self.config_path: str | None = args.config_path
        self.initial_dir_setting = cfg["initial_dir"]
        self.python_setting = cfg["python_version"]
        initial = form.initial_values(args, cfg)
        self.startup_warnings = initial.warnings
        self.initial_project_values = form.initial_project_values(initial)
        self.given = given
        self.state_path = state_path
        # The last project folder that was read (form.project_key), and what its remembered values gave
        self.project_key: str | None = None
        self.restored = False
        self.state_readable = True
        self.state_warnings: tuple[str, ...] = ()
        self.selected_groups: set[str] = set()
        self.selected_extras: set[str] = set()
        self.summary = form.ProjectSummary()
        self.summary_key: tuple[str, str, str] | None = None
        self.building = False
        self.worker: threading.Thread | None = None
        self.messages: queue.Queue[tuple] = queue.Queue()
        # Widgets disabled during a build, with the state they have otherwise
        self.inputs: list[tuple[tk.Widget, str]] = []
        self.choice_buttons: dict[str, dict[str, tk.Checkbutton]] = {
            "groups": {},
            "extras": {},
        }
        self.choice_variables: dict[str, dict[str, tk.BooleanVar]] = {
            "groups": {},
            "extras": {},
        }

        self._create_variables()
        root.title(TITLE)
        root.columnconfigure(0, weight=1)
        root.rowconfigure(6, weight=1)
        self._build_project_section()
        self._build_source_section()
        self._build_dependencies_section()
        self._build_output_section()
        self._build_advanced_section()
        self._build_command_section()
        self._build_log_section()
        self._build_result_section()
        root.protocol("WM_DELETE_WINDOW", self.close)

        self._show_values(
            form.apply_project_values(initial.values, self.initial_project_values)
        )
        self._update_command_on_changes()
        self.refresh_project(force=True)

    # -----------------------------------------------------------------------
    # Variables and layout
    # -----------------------------------------------------------------------

    def _create_variables(self) -> None:
        self.project_var = tk.StringVar()
        self.source_var = tk.StringVar()
        self.remote_ref_var = tk.StringVar()
        self.installer_var = tk.StringVar()
        self.output_var = tk.StringVar()
        self.archive_var = tk.StringVar()
        self.prune_var = tk.BooleanVar()
        self.scan_var = tk.BooleanVar()
        self.python_var = tk.StringVar()
        self.import_var = tk.StringVar()
        self.export_ignored_var = tk.BooleanVar()
        self.command_var = tk.StringVar()

    def _update_command_on_changes(self) -> None:
        for variable in (
            self.source_var,
            self.remote_ref_var,
            self.installer_var,
            self.output_var,
            self.archive_var,
            self.prune_var,
            self.scan_var,
            self.python_var,
            self.import_var,
            self.export_ignored_var,
            self.project_var,
        ):
            variable.trace_add("write", lambda *_: self.update_command())

    def _section(self, text: str, row: int) -> tk.LabelFrame:
        frame = tk.LabelFrame(self.root, text=text, padx=6, pady=4)
        frame.grid(row=row, column=0, sticky="nsew", padx=8, pady=3)
        frame.columnconfigure(1, weight=1)
        return frame

    def _input(self, widget: tk.Widget, state: str = "normal") -> tk.Widget:
        self.inputs.append((widget, state))
        return widget

    def _build_project_section(self) -> None:
        frame = self._section("Project", 0)
        tk.Label(frame, text="Folder").grid(row=0, column=0, sticky="w")
        entry = tk.Entry(frame, textvariable=self.project_var)
        entry.grid(row=0, column=1, sticky="ew", padx=4)
        entry.bind("<Return>", lambda _e: self.refresh_project())
        entry.bind("<FocusOut>", lambda _e: self.refresh_project())
        self._input(entry)
        browse = tk.Button(frame, text="Browse...", command=self.browse_project)
        browse.grid(row=0, column=2)
        self._input(browse)
        self.summary_label = tk.Label(frame, anchor="w", justify="left")
        self.summary_label.grid(row=1, column=0, columnspan=3, sticky="ew")
        self.warning_label = tk.Label(
            frame, anchor="w", justify="left", fg=COLORS["yellow"], wraplength=640
        )
        self.warning_label.grid(row=2, column=0, columnspan=3, sticky="ew")
        self.restored_frame = tk.Frame(frame)
        self.restored_frame.grid(row=3, column=0, columnspan=3, sticky="w")
        tk.Label(self.restored_frame, text=RESTORED_TEXT).pack(side="left")
        self.reset_button = tk.Button(
            self.restored_frame,
            text="Reset to settings",
            command=self.reset_to_settings,
        )
        self.reset_button.pack(side="left", padx=6)
        self._input(self.reset_button)

    def _build_source_section(self) -> None:
        frame = self._section("Source", 1)
        for column, (value, text) in enumerate(
            (("worktree", "Working tree"), ("remote", "Remote branch"))
        ):
            button = tk.Radiobutton(
                frame,
                text=text,
                value=value,
                variable=self.source_var,
                command=self._on_source_changed,
            )
            button.grid(row=0, column=column, sticky="w")
            self._input(button)
        self.remote_combo = ttk.Combobox(
            frame, textvariable=self.remote_ref_var, width=30
        )
        self.remote_combo.grid(row=0, column=2, sticky="w", padx=4)
        for event in ("<Return>", "<FocusOut>", "<<ComboboxSelected>>"):
            self.remote_combo.bind(event, lambda _e: self.refresh_project())

    def _build_dependencies_section(self) -> None:
        frame = self._section("Dependencies", 2)
        tk.Label(frame, text="Groups").grid(row=0, column=0, sticky="nw")
        self.groups_frame = tk.Frame(frame)
        self.groups_frame.grid(row=0, column=1, sticky="w")
        tk.Label(frame, text="Extras").grid(row=1, column=0, sticky="nw")
        self.extras_frame = tk.Frame(frame)
        self.extras_frame.grid(row=1, column=1, sticky="w")
        self.missing_label = tk.Label(
            frame, anchor="w", justify="left", fg=COLORS["yellow"]
        )
        self.missing_label.grid(row=2, column=0, columnspan=2, sticky="ew")
        tk.Label(frame, text="Installer").grid(row=3, column=0, sticky="w")
        self._radio_row(frame, 3, self.installer_var, ("uv", "pip"))

    def _radio_row(
        self, frame: tk.Widget, row: int, variable: tk.StringVar, values: tuple
    ) -> None:
        holder = tk.Frame(frame)
        holder.grid(row=row, column=1, sticky="w")
        for value in values:
            button = tk.Radiobutton(holder, text=value, value=value, variable=variable)
            button.pack(side="left")
            self._input(button)

    def _check(self, frame: tk.Widget, text: str, variable: tk.BooleanVar) -> None:
        button = tk.Checkbutton(frame, text=text, variable=variable)
        button.pack(side="left")
        self._input(button)

    def _build_output_section(self) -> None:
        frame = self._section("Output", 3)
        tk.Label(frame, text="Folder").grid(row=0, column=0, sticky="w")
        entry = tk.Entry(frame, textvariable=self.output_var)
        entry.grid(row=0, column=1, sticky="ew", padx=4)
        self._input(entry)
        browse = tk.Button(frame, text="Browse...", command=self.browse_output)
        browse.grid(row=0, column=2)
        self._input(browse)
        tk.Label(frame, text="WinPython archive").grid(row=1, column=0, sticky="w")
        self._radio_row(frame, 1, self.archive_var, ("zip", "7z"))
        checks = tk.Frame(frame)
        checks.grid(row=2, column=0, columnspan=3, sticky="w")
        self._check(checks, "Prune WinPython", self.prune_var)
        self._check(checks, "Scan with Microsoft Defender", self.scan_var)

    def _build_advanced_section(self) -> None:
        holder = tk.Frame(self.root)
        holder.grid(row=4, column=0, sticky="ew", padx=8)
        holder.columnconfigure(0, weight=1)
        self.advanced_button = tk.Button(
            holder, text="Advanced ▸", relief="flat", command=self.toggle_advanced
        )
        self.advanced_button.grid(row=0, column=0, sticky="w")
        frame = tk.Frame(holder, padx=6)
        frame.grid(row=1, column=0, sticky="ew")
        frame.columnconfigure(1, weight=1)
        self.advanced_frame = frame
        tk.Label(frame, text="Python").grid(row=0, column=0, sticky="w")
        python_row = tk.Frame(frame)
        python_row.grid(row=0, column=1, sticky="w")
        combo = ttk.Combobox(
            python_row,
            textvariable=self.python_var,
            values=[form.AUTO, *sorted(cli.WINPYTHON_TABLE)],
            state="readonly",
            width=8,
        )
        combo.pack(side="left")
        self._input(combo, "readonly")
        self.auto_label = tk.Label(python_row)
        self.auto_label.pack(side="left", padx=6)
        tk.Label(frame, text="Import name").grid(row=1, column=0, sticky="w")
        entry = tk.Entry(frame, textvariable=self.import_var)
        entry.grid(row=1, column=1, sticky="ew")
        self._input(entry)
        tk.Label(frame, text="Exclude\n(one pattern per line)", justify="left").grid(
            row=2, column=0, sticky="nw"
        )
        self.exclude_text = tk.Text(frame, height=3, width=40)
        self.exclude_text.grid(row=2, column=1, sticky="ew")
        self.exclude_text.bind("<<Modified>>", lambda _e: self._on_exclude_modified())
        self._input(self.exclude_text)
        self.exclude_warning_label = tk.Label(
            frame, anchor="w", justify="left", fg=COLORS["yellow"], wraplength=640
        )
        self.exclude_warning_label.grid(row=3, column=1, sticky="ew")
        checks = tk.Frame(frame)
        checks.grid(row=4, column=0, columnspan=2, sticky="w")
        self._check(checks, "Include export-ignored files", self.export_ignored_var)
        frame.grid_remove()

    def _build_command_section(self) -> None:
        frame = tk.Frame(self.root)
        frame.grid(row=5, column=0, sticky="ew", padx=8, pady=3)
        frame.columnconfigure(1, weight=1)
        tk.Label(frame, text="Command").grid(row=0, column=0, sticky="w")
        ttk.Entry(frame, textvariable=self.command_var, state="readonly").grid(
            row=0, column=1, sticky="ew", padx=4
        )
        tk.Button(
            frame,
            text="Copy",
            command=lambda: self.copy_to_clipboard(self.command_var.get()),
        ).grid(row=0, column=2, sticky="e")
        self.command_warning_label = tk.Label(
            frame, anchor="w", justify="left", fg=COLORS["yellow"], wraplength=640
        )
        self.command_warning_label.grid(row=1, column=0, columnspan=2, sticky="new")
        buttons = tk.Frame(frame)
        buttons.grid(row=1, column=2, pady=4, sticky="e")
        self.build_button = tk.Button(
            buttons, text="Build", width=12, command=self.start_build
        )
        self.build_button.pack(side="left")
        self.cancel_button = tk.Button(
            buttons,
            text="Cancel",
            width=12,
            state="disabled",
            command=self.cancel_build,
        )
        self.cancel_button.pack(side="left", padx=(4, 0))

    def _build_log_section(self) -> None:
        frame = self._section("Log", 6)
        frame.rowconfigure(0, weight=1)
        self.log_text = tk.Text(frame, height=14, wrap="none", state="disabled")
        self.log_text.grid(row=0, column=0, columnspan=2, sticky="nsew")
        scroll = tk.Scrollbar(frame, command=self.log_text.yview)
        scroll.grid(row=0, column=2, sticky="ns")
        self.log_text.configure(yscrollcommand=scroll.set)
        for name, color in COLORS.items():
            self.log_text.tag_configure(name, foreground=color)

    def _build_result_section(self) -> None:
        frame = self._section("Result", 7)
        self.result_text = tk.Text(frame, height=6, wrap="word", state="disabled")
        self.result_text.grid(row=0, column=0, columnspan=2, sticky="ew")
        self.result_text.tag_configure("red", foreground=COLORS["red"])
        buttons = tk.Frame(frame)
        buttons.grid(row=1, column=0, columnspan=2, sticky="w")
        self.open_folder_button = tk.Button(
            buttons, text="Open folder", command=self.open_folder
        )
        self.copy_sha_button = tk.Button(
            buttons,
            text="Copy SHA-256",
            command=lambda: self.copy_to_clipboard(self.last_sha256),
        )
        self.open_log_button = tk.Button(
            buttons, text="Open log", command=self.open_log
        )
        self.last_zip_path = ""
        self.last_sha256 = ""
        self.last_log_path = ""

    # -----------------------------------------------------------------------
    # The form
    # -----------------------------------------------------------------------

    def form_values(self) -> form.FormValues:
        """Returns the current values of the form."""
        python = self.python_var.get()
        return form.FormValues(
            project_root=self.project_var.get().strip(),
            source=self.source_var.get(),
            remote_ref=self.remote_ref_var.get().strip(),
            output_dir=self.output_var.get().strip(),
            groups=tuple(
                name
                for name in self.summary.choices.groups
                if name in self.selected_groups
            ),
            extras=tuple(
                name
                for name in self.summary.choices.extras
                if name in self.selected_extras
            ),
            exclude=form.parse_exclude(self.exclude_text.get("1.0", "end")),
            include_export_ignored=self.export_ignored_var.get(),
            prune_winpython=self.prune_var.get(),
            import_name=self.import_var.get().strip(),
            installer=self.installer_var.get(),
            winpython_archive_format=self.archive_var.get(),
            virus_scan=self.scan_var.get(),
            python_version=None if python == form.AUTO else python,
        )

    def _show_values(self, values: form.FormValues) -> None:
        """Puts the values in the form. The groups and extras are shown when the project is read."""
        self.project_var.set(values.project_root)
        self.source_var.set(values.source)
        self.remote_ref_var.set(values.remote_ref)
        self.installer_var.set(values.installer)
        self.output_var.set(values.output_dir)
        self.archive_var.set(values.winpython_archive_format)
        self.prune_var.set(values.prune_winpython)
        self.scan_var.set(values.virus_scan)
        self.python_var.set(values.python_version or form.AUTO)
        self.import_var.set(values.import_name)
        self.export_ignored_var.set(values.include_export_ignored)
        self.exclude_text.delete("1.0", "end")
        self.exclude_text.insert("1.0", "\n".join(values.exclude))
        # Tk sends <<Modified>> only when the flag changes, so clear what the lines above set
        self.exclude_text.edit_modified(False)
        self.selected_groups = set(values.groups)
        self.selected_extras = set(values.extras)
        self._update_remote_state()

    def _show_project_values(self, applied: form.ProjectValues) -> None:
        """Puts the values of a project in the form, and keeps the values that do not belong to a project."""
        self._show_values(form.apply_project_values(self.form_values(), applied))

    def update_command(self) -> None:
        """Shows the command and the warnings for the current form, and enables Build when it can run."""
        values = self.form_values()
        self.command_var.set(form.format_command(form.command_arguments(values)))
        self.command_warning_label.configure(text=form.command_warning(values))
        self.exclude_warning_label.configure(text=form.exclude_warning(values.exclude))
        can_build = bool(values.project_root) and not self.building
        self.build_button.configure(state="normal" if can_build else "disabled")

    def refresh_project(self, force: bool = False) -> None:
        """Reads the project again when the folder, the source, or the remote branch has changed.

        Does nothing during a build, which reads it when it ends: a cancel request would stop these git
        commands too. An edited folder field still sends <FocusOut> after it is disabled.
        """
        if self.building:
            return
        entered = self._enter_project(self.project_var.get().strip())
        key = (
            self.project_var.get().strip(),
            self.source_var.get(),
            self.remote_ref_var.get().strip(),
        )
        if key == self.summary_key and not (force or entered):
            return
        self.summary_key = key
        root, source, remote_ref = key
        self.summary = form.read_project_summary(
            root, source, remote_ref, self.python_setting
        )
        self.remote_combo.configure(values=form.list_remote_branches(root))
        self.summary_label.configure(text=self.summary.description)
        self._show_project_notes()
        python = self.summary.python or "cannot be decided"
        self.auto_label.configure(text=f"{form.AUTO}: {python}")
        self._show_choices()
        self.update_command()

    def _enter_project(self, root: str) -> bool:
        """Puts the values of the project in the form when the folder is another project than the last one read.

        They are the remembered values, or the initial values when there are none, so that the values of
        one project do not get into another. Before the first project, the user may have filled in the
        form already, which stays unless there are remembered values. A folder that does not exist (such
        as a path being typed) changes nothing.

        Returns
        -------
        bool
            Whether another project was entered.
        """
        if not os.path.isdir(root):
            return False
        key = form.project_key(root)
        if key == self.project_key:
            return False
        is_first = self.project_key is None
        self.project_key = key
        state = form.read_window_state(self.state_path)
        self.state_readable = state.readable
        self.state_warnings = (state.warning,) if state.warning else ()
        remembered = state.projects.get(key)
        self.restored = remembered is not None
        if remembered is not None:
            values, warnings = form.values_to_restore(
                remembered, self.initial_project_values, self.given if is_first else ()
            )
            self.state_warnings += warnings
            self._show_project_values(values)
        elif not is_first:
            self._show_project_values(self.initial_project_values)
        return True

    def _is_current_project(self) -> bool:
        """Whether the folder field still names the last project folder that was read."""
        root = self.project_var.get().strip()
        return bool(root) and form.project_key(root) == self.project_key

    def _show_project_notes(self) -> None:
        """Shows the warnings about the project, and whether its values are those of its last build."""
        warnings = (
            *self.startup_warnings,
            *self.state_warnings,
            *self.summary.warnings,
        )
        self.warning_label.configure(text="\n".join(warnings))
        if self.restored and self._is_current_project():
            self.restored_frame.grid()
        else:
            self.restored_frame.grid_remove()

    def reset_to_settings(self) -> None:
        """Puts the initial values of the project in the form, and forgets those of its last build."""
        if self.building or self.project_key is None:
            return
        if not self._is_current_project():
            # The folder field was edited but not read yet: clicking a button does not take the focus from it.
            # The values in the state file are those of the previous project, which must stay.
            self.refresh_project()
            return
        try:
            form.forget_project(self.state_path, self.project_key)
        except OSError as e:
            self._append_log(
                f"Could not forget the values for this project: {e}", "yellow"
            )
        self.restored = False
        self.state_warnings = ()
        self._show_project_values(self.initial_project_values)
        self.refresh_project(force=True)

    def _remember_project(self, values: form.FormValues) -> None:
        """Remembers the values of the build that starts. A failure is logged and does not stop the build.

        Does nothing for a folder that does not exist: its build fails, and the form does not have its values.
        Does not replace values that could not be read when the project was opened: the user has not seen them.
        """
        if not os.path.isdir(values.project_root):
            return
        if not self.state_readable:
            self._append_log(
                "Could not remember the values for this project: "
                "those of its last build could not be read, and are kept",
                "yellow",
            )
            return
        try:
            form.remember_project(
                self.state_path, values.project_root, form.project_values(values)
            )
        except OSError as e:
            self._append_log(
                f"Could not remember the values for this project: {e}", "yellow"
            )
            return
        # The file was written again, so what was wrong with it no longer holds
        self.state_warnings = ()
        self._show_project_notes()

    def _show_choices(self) -> None:
        choices = self.summary.choices
        default_groups = choices.default_groups
        missing = []
        for kind, frame, names, selected in (
            ("groups", self.groups_frame, choices.groups, self.selected_groups),
            ("extras", self.extras_frame, choices.extras, self.selected_extras),
        ):
            for button in self.choice_buttons[kind].values():
                button.destroy()
            self.choice_buttons[kind] = {}
            self.choice_variables[kind] = {}
            shown, lacking = form.visible_choices(names, frozenset(selected))
            for name, checked in shown:
                label = (
                    f"{name} (default)"
                    if kind == "groups" and name in default_groups
                    else name
                )
                self._add_choice(kind, frame, name, label, checked, selected)
            missing += lacking
        text = f"Not in the project (not used): {', '.join(missing)}" if missing else ""
        self.missing_label.configure(text=text)

    def _add_choice(
        self,
        kind: str,
        frame: tk.Frame,
        name: str,
        label: str,
        checked: bool,
        selected: set[str],
    ) -> None:
        variable = tk.BooleanVar(value=checked)

        def toggle() -> None:
            if variable.get():
                selected.add(name)
            else:
                selected.discard(name)
            self.update_command()

        button = tk.Checkbutton(frame, text=label, variable=variable, command=toggle)
        button.pack(side="left")
        # tkinter forgets a variable that Python no longer refers to, which unchecks the button
        self.choice_variables[kind][name] = variable
        if self.building:
            button.configure(state="disabled")
        self.choice_buttons[kind][name] = button

    def _on_exclude_modified(self) -> None:
        # Clearing the flag, which lets Tk report the next change, sends <<Modified>> again
        if self.exclude_text.edit_modified():
            self.exclude_text.edit_modified(False)
            self.update_command()

    def _on_source_changed(self) -> None:
        self._update_remote_state()
        self.refresh_project()
        self.update_command()

    def _update_remote_state(self) -> None:
        remote = self.source_var.get() == "remote" and not self.building
        self.remote_combo.configure(state="normal" if remote else "disabled")

    def toggle_advanced(self) -> None:
        """Shows or hides the advanced settings."""
        if self.advanced_frame.winfo_manager():
            self.advanced_frame.grid_remove()
            self.advanced_button.configure(text="Advanced ▸")
        else:
            self.advanced_frame.grid()
            self.advanced_button.configure(text="Advanced ▾")

    def browse_project(self) -> None:
        """Lets the user choose the project folder, starting at initial_dir."""
        try:
            initial_dir = gui.resolve_initial_dir(self.initial_dir_setting)
        except BuildError as e:
            messagebox.showerror(TITLE, str(e), parent=self.root)
            return
        selected = filedialog.askdirectory(
            parent=self.root,
            title=gui.PROJECT_DIALOG_TITLE,
            initialdir=initial_dir or None,
            mustexist=True,
        )
        if selected:
            self.project_var.set(os.path.normpath(selected))
            self.refresh_project(force=True)

    def browse_output(self) -> None:
        """Lets the user choose the output folder."""
        selected = filedialog.askdirectory(
            parent=self.root,
            title="Select the folder to write the ZIP to",
            initialdir=self.output_var.get() or None,
            mustexist=True,
        )
        if selected:
            self.output_var.set(os.path.normpath(selected))

    # -----------------------------------------------------------------------
    # Building
    # -----------------------------------------------------------------------

    def start_build(self) -> None:
        """Starts a build of the current form in a worker thread, and remembers its values."""
        # An edited folder field may not have been read yet: clicking Build does not take the focus from it.
        # The values of the previous project must not be remembered as those of this one.
        self.refresh_project()
        values = self.form_values()
        if self.building or not values.project_root:
            return
        args, given = form.build_input(values, self.config_path)
        self._set_text(self.log_text, "")
        self._show_result("", None)
        self._remember_project(values)
        self.building = True
        self._set_inputs_enabled(False)
        log.reset_cancel()
        self.cancel_button.configure(state="normal")
        log.start(
            on_line=lambda message, color: self.messages.put(("line", message, color))
        )
        self.worker = threading.Thread(
            target=self._run_build, args=(args, given), daemon=True
        )
        self.worker.start()
        self.root.after(POLL_MS, self._poll)

    def cancel_build(self) -> None:
        """Cancels the running build. It ends as cancelled when the build thread notices (see _finish_build)."""
        self.cancel_button.configure(text="Cancelling...", state="disabled")
        log.request_cancel()

    def _run_build(self, args: argparse.Namespace, given: dict[str, object]) -> None:
        # execute reports build errors itself; finally keeps the window usable even if it raises
        result: tuple = (1, None, "The build stopped unexpectedly.")
        try:
            code, build = self.execute(args, given)
            result = (code, build, build.error_message)
        finally:
            self.messages.put(("done", *result))

    def _poll(self) -> None:
        while True:
            try:
                message = self.messages.get_nowait()
            except queue.Empty:
                break
            if message[0] == "line":
                self._append_log(message[1], message[2])
            else:
                self._finish_build(*message[1:])
                return
        self.root.after(POLL_MS, self._poll)

    def _finish_build(
        self, code: int, build: cli.Build | None, error_message: str
    ) -> None:
        self.last_log_path = log.log_path() or ""
        # Stop writing to this build's log file; reading the project logs git commands too
        log.start()
        # A request that is still set would make those git commands fail
        log.reset_cancel()
        self.building = False
        self.cancel_button.configure(text="Cancel", state="disabled")
        self._set_inputs_enabled(True)
        if code == 0 and build is not None and not build.cancelled:
            self.last_zip_path = build.zip_path
            self.last_sha256 = build.sha256
            self._show_result(build.result_text, "success")
        elif build is not None and build.cancelled_by_user:
            text = f"Cancelled.\n\nLog:\n{self.last_log_path}"
            self._show_result(text, "cancelled")
        else:
            text = f"Failed: {error_message}\n\nLog:\n{self.last_log_path}"
            self._show_result(text, "failure")
        self.refresh_project()

    def _append_log(self, message: str, color: str | None) -> None:
        self.log_text.configure(state="normal")
        self.log_text.insert("end", message + "\n", (color,) if color in COLORS else ())
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    @staticmethod
    def _set_text(widget: tk.Text, text: str, tags: tuple[str, ...] = ()) -> None:
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", text, tags)
        widget.configure(state="disabled")

    def _show_result(self, text: str, outcome: str | None) -> None:
        self._set_text(self.result_text, text, ("red",) if outcome == "failure" else ())
        for button in (
            self.open_folder_button,
            self.copy_sha_button,
            self.open_log_button,
        ):
            button.pack_forget()
        if outcome == "success":
            self.open_folder_button.pack(side="left")
            self.copy_sha_button.pack(side="left", padx=4)
        elif outcome in ("failure", "cancelled") and self.last_log_path:
            self.open_log_button.pack(side="left")

    def _set_inputs_enabled(self, enabled: bool) -> None:
        for widget, state in self.inputs:
            widget["state"] = state if enabled else "disabled"
        for buttons in self.choice_buttons.values():
            for button in buttons.values():
                button.configure(state="normal" if enabled else "disabled")
        self._update_remote_state()
        self.update_command()

    # -----------------------------------------------------------------------
    # Results and closing
    # -----------------------------------------------------------------------

    def copy_to_clipboard(self, text: str) -> None:
        """Puts the text on the clipboard."""
        self.root.clipboard_clear()
        self.root.clipboard_append(text)

    def open_folder(self) -> None:
        """Opens the output folder in Explorer with the ZIP selected."""
        subprocess.Popen(f'explorer /select,"{self.last_zip_path}"')

    def open_log(self) -> None:
        """Opens the log file of the failed or cancelled build."""
        os.startfile(self.last_log_path)

    def close(self) -> None:
        """Closes the window; during a build, only after the user confirms, by cancelling it and ending the process."""
        if not self.building:
            self.root.destroy()
            return
        if messagebox.askokcancel(TITLE, CLOSE_QUESTION, parent=self.root):
            self.cancel_build()
            if self.worker is not None:
                self.worker.join(CLOSE_WAIT_SECONDS)
            self.on_close_during_build()

    def report_callback_exception(
        self, _exc: type[BaseException], value: BaseException, _tb: object
    ) -> None:
        # Under pythonw there is no console that would show the error
        messagebox.showerror(TITLE, f"Unexpected error: {value}", parent=self.root)
