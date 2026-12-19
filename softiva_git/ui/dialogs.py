"""TortoiseGit-style modal dialogs (Clone, Init, Branch, Tag, Merge/Rebase, Confirm)."""

from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk

from .. import git_backend


def show_message(parent: Gtk.Window, title: str, body: str) -> None:
    dlg = Adw.MessageDialog(transient_for=parent, heading=title, body=body)
    dlg.add_response("ok", "OK")
    dlg.set_default_response("ok")
    dlg.present()


def show_confirm(
    parent: Gtk.Window,
    title: str,
    body: str,
    confirm_label: str = "Confirm",
    destructive: bool = False,
    on_confirm: Callable[[], None] | None = None,
) -> None:
    dlg = Adw.MessageDialog(transient_for=parent, heading=title, body=body)
    dlg.add_response("cancel", "Cancel")
    dlg.add_response("confirm", confirm_label)
    if destructive:
        dlg.set_response_appearance("confirm", Adw.ResponseAppearance.DESTRUCTIVE)
    else:
        dlg.set_response_appearance("confirm", Adw.ResponseAppearance.SUGGESTED)
    dlg.set_default_response("cancel")

    def on_resp(_d, resp):
        if resp == "confirm" and on_confirm:
            on_confirm()

    dlg.connect("response", on_resp)
    dlg.present()


class CloneDialog(Adw.Window):
    def __init__(self, parent: Gtk.Window, on_cloned: Callable[[str], None]) -> None:
        super().__init__(transient_for=parent, modal=True, title="Clone Repository")
        self.set_default_size(560, 400)
        self._on_cloned = on_cloned
        self._proc_holder: dict = {}
        self._cancelled = False

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        toolbar.add_top_bar(header)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_start(18)
        box.set_margin_end(18)
        box.set_margin_top(12)
        box.set_margin_bottom(18)

        group = Adw.PreferencesGroup(title="Repository Source & Destination")

        self._url_row = Adw.EntryRow(title="Repository URL")
        self._url_row.connect("changed", self._update_dest_preview)
        group.add(self._url_row)

        self._dir_row = Adw.EntryRow(title="Parent Directory")
        self._dir_row.set_text(str(Path.home() / "Projects"))
        self._dir_row.connect("changed", self._update_dest_preview)
        browse_btn = Gtk.Button(icon_name="folder-open-symbolic", valign=Gtk.Align.CENTER)
        browse_btn.add_css_class("flat")
        browse_btn.connect("clicked", self._on_browse)
        self._dir_row.add_suffix(browse_btn)
        group.add(self._dir_row)

        self._name_row = Adw.EntryRow(title="Folder Name (auto if blank)")
        self._name_row.connect("changed", self._update_dest_preview)
        group.add(self._name_row)

        self._branch_row = Adw.EntryRow(title="Branch (optional)")
        group.add(self._branch_row)

        self._recursive_row = Adw.SwitchRow(title="Clone Submodules Recursively")
        group.add(self._recursive_row)

        box.append(group)

        self._dest_preview = Gtk.Label(label="")
        self._dest_preview.set_xalign(0)
        self._dest_preview.set_wrap(True)
        self._dest_preview.add_css_class("dim-label")
        self._dest_preview.add_css_class("caption")
        box.append(self._dest_preview)

        self._status_label = Gtk.Label(label="")
        self._status_label.set_xalign(0)
        self._status_label.set_wrap(True)
        self._status_label.set_selectable(True)
        self._status_label.add_css_class("dim-label")
        box.append(self._status_label)

        btn_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        self._spinner = Gtk.Spinner()
        btn_box.append(self._spinner)

        accounts_btn = Gtk.Button(label="Accounts / Sign In...")
        accounts_btn.connect("clicked", self._on_open_accounts)
        btn_box.append(accounts_btn)

        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        btn_box.append(spacer)
        btn_box.set_halign(Gtk.Align.FILL)

        cancel_btn = Gtk.Button(label="Cancel")
        cancel_btn.connect("clicked", self._on_cancel)
        btn_box.append(cancel_btn)

        self._clone_btn = Gtk.Button(label="Clone")
        self._clone_btn.add_css_class("suggested-action")
        self._clone_btn.connect("clicked", self._on_clone_clicked)
        btn_box.append(self._clone_btn)

        box.append(btn_box)
        toolbar.set_content(box)
        self.set_content(toolbar)
        self.connect("close-request", self._on_close_request)
        self._update_dest_preview()

    def _on_open_accounts(self, _btn: Gtk.Button) -> None:
        from .accounts_dialog import AccountsDialog

        AccountsDialog(self).present()

    def _compute_dest(self) -> str:
        url = self._url_row.get_text().strip()
        parent_dir = os.path.abspath(os.path.expanduser(self._dir_row.get_text().strip() or str(Path.home() / "Projects")))
        folder_name = self._name_row.get_text().strip() or git_backend.derive_repo_name(url)
        return os.path.join(parent_dir, folder_name)

    def _update_dest_preview(self, *_args) -> None:
        self._dest_preview.set_text(f"Target folder: {self._compute_dest()}")

    def _on_browse(self, _btn: Gtk.Button) -> None:
        fd = Gtk.FileDialog(title="Select Parent Directory")
        fd.select_folder(self, None, self._on_folder_chosen)

    def _on_folder_chosen(self, fd: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
        try:
            folder = fd.select_folder_finish(res)
            if folder:
                self._dir_row.set_text(folder.get_path())
        except Exception:
            pass

    def _terminate_running_clone(self) -> None:
        self._cancelled = True
        proc = self._proc_holder.get("proc")
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                pass

    def _on_cancel(self, _btn: Gtk.Button) -> None:
        self._terminate_running_clone()
        self.close()

    def _on_close_request(self, _win: Gtk.Window) -> bool:
        self._terminate_running_clone()
        return False

    def _on_clone_clicked(self, _btn: Gtk.Button) -> None:
        url = self._url_row.get_text().strip()
        parent_raw = self._dir_row.get_text().strip()
        branch = self._branch_row.get_text().strip() or None
        recursive = self._recursive_row.get_active()

        if not url:
            self._status_label.set_text("Please enter a repository URL.")
            return
        if not parent_raw:
            self._status_label.set_text("Please choose a parent directory.")
            return

        dest = self._compute_dest()
        self._cancelled = False
        self._proc_holder.clear()
        self._clone_btn.set_sensitive(False)
        self._spinner.start()
        self._status_label.set_text(f"Cloning into {dest}...")

        def on_progress(line: str) -> None:
            if not self._cancelled:
                GLib.idle_add(self._status_label.set_text, line)

        def worker():
            try:
                res = git_backend.clone_repo(
                    url,
                    dest,
                    branch=branch,
                    recursive=recursive,
                    progress_cb=on_progress,
                    proc_holder=self._proc_holder,
                )
            except Exception as exc:
                res = git_backend.GitResult(False, -1, "", str(exc))
            GLib.idle_add(self._finish_clone, res, dest)

        threading.Thread(target=worker, daemon=True).start()

    def _finish_clone(self, res: git_backend.GitResult, dest: str) -> None:
        self._spinner.stop()
        self._clone_btn.set_sensitive(True)
        if self._cancelled:
            return
        if res.ok:
            self._on_cloned(dest)
            self.close()
        else:
            out = res.output or "Clone failed."
            if "could not read Username" in out or "Authentication failed" in out or "terminal prompts disabled" in out:
                out += "\n\nAuthentication required — click 'Accounts / Sign In...' below to sign in to GitHub, GitLab, or Git."
            self._status_label.set_text(out)


class InitRepoDialog(Adw.Window):
    def __init__(self, parent: Gtk.Window, on_initialized: Callable[[str], None]) -> None:
        super().__init__(transient_for=parent, modal=True, title="Create Repository Here (git init)")
        self.set_default_size(480, 270)
        self._on_initialized = on_initialized

        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(Adw.HeaderBar())

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_start(18)
        box.set_margin_end(18)
        box.set_margin_top(12)
        box.set_margin_bottom(18)

        group = Adw.PreferencesGroup(title="Initialize New Git Repository")

        self._dir_row = Adw.EntryRow(title="Directory")
        self._dir_row.set_text(str(Path.home() / "Projects" / "new-repo"))
        browse_btn = Gtk.Button(icon_name="folder-open-symbolic", valign=Gtk.Align.CENTER)
        browse_btn.add_css_class("flat")
        browse_btn.connect("clicked", self._on_browse)
        self._dir_row.add_suffix(browse_btn)
        group.add(self._dir_row)

        self._branch_row = Adw.EntryRow(title="Initial Branch")
        self._branch_row.set_text("main")
        group.add(self._branch_row)

        self._bare_row = Adw.SwitchRow(title="Make it a Bare Repository")
        group.add(self._bare_row)

        box.append(group)

        btn_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        cancel_btn = Gtk.Button(label="Cancel")
        cancel_btn.connect("clicked", lambda *_: self.close())
        btn_box.append(cancel_btn)

        create_btn = Gtk.Button(label="Initialize")
        create_btn.add_css_class("suggested-action")
        create_btn.connect("clicked", self._on_create)
        btn_box.append(create_btn)

        box.append(btn_box)
        toolbar.set_content(box)
        self.set_content(toolbar)

    def _on_browse(self, _btn: Gtk.Button) -> None:
        fd = Gtk.FileDialog(title="Select Repository Directory")
        fd.select_folder(self, None, self._on_folder_chosen)

    def _on_folder_chosen(self, fd: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
        try:
            folder = fd.select_folder_finish(res)
            if folder:
                self._dir_row.set_text(folder.get_path())
        except Exception:
            pass

    def _on_create(self, _btn: Gtk.Button) -> None:
        path = self._dir_row.get_text().strip()
        branch = self._branch_row.get_text().strip() or "main"
        bare = self._bare_row.get_active()
        if not path:
            return
        res = git_backend.init_repo(path, bare=bare, initial_branch=branch)
        if res.ok:
            self._on_initialized(os.path.abspath(os.path.expanduser(path)))
            self.close()
        else:
            show_message(self, "Init Failed", res.output)


class CreateBranchDialog(Adw.Window):
    def __init__(
        self,
        parent: Gtk.Window,
        repo_path: str,
        start_point: str = "HEAD",
        on_done: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(transient_for=parent, modal=True, title="Create Branch")
        self.set_default_size(420, 240)
        self._repo_path = repo_path
        self._on_done = on_done

        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(Adw.HeaderBar())

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_start(18)
        box.set_margin_end(18)
        box.set_margin_top(12)
        box.set_margin_bottom(18)

        group = Adw.PreferencesGroup()
        self._name_row = Adw.EntryRow(title="Branch Name")
        group.add(self._name_row)

        self._base_row = Adw.EntryRow(title="Base Commit / Branch")
        self._base_row.set_text(start_point)
        group.add(self._base_row)

        self._checkout_row = Adw.SwitchRow(title="Switch to new branch")
        self._checkout_row.set_active(True)
        group.add(self._checkout_row)
        box.append(group)

        btn_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        cancel_btn = Gtk.Button(label="Cancel")
        cancel_btn.connect("clicked", lambda *_: self.close())
        btn_box.append(cancel_btn)

        ok_btn = Gtk.Button(label="Create Branch")
        ok_btn.add_css_class("suggested-action")
        ok_btn.connect("clicked", self._on_submit)
        btn_box.append(ok_btn)
        box.append(btn_box)

        toolbar.set_content(box)
        self.set_content(toolbar)

    def _on_submit(self, _btn: Gtk.Button) -> None:
        name = self._name_row.get_text().strip()
        base = self._base_row.get_text().strip() or "HEAD"
        if not name:
            return
        res = git_backend.create_branch(
            self._repo_path,
            name=name,
            start_point=base,
            checkout=self._checkout_row.get_active(),
        )
        if res.ok:
            if self._on_done:
                self._on_done()
            self.close()
        else:
            show_message(self, "Create Branch Failed", res.output)


class CreateTagDialog(Adw.Window):
    def __init__(
        self,
        parent: Gtk.Window,
        repo_path: str,
        target: str = "HEAD",
        on_done: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(transient_for=parent, modal=True, title="Create Tag")
        self.set_default_size(420, 240)
        self._repo_path = repo_path
        self._on_done = on_done

        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(Adw.HeaderBar())

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_start(18)
        box.set_margin_end(18)
        box.set_margin_top(12)
        box.set_margin_bottom(18)

        group = Adw.PreferencesGroup()
        self._name_row = Adw.EntryRow(title="Tag Name")
        group.add(self._name_row)

        self._target_row = Adw.EntryRow(title="Target Commit")
        self._target_row.set_text(target)
        group.add(self._target_row)

        self._msg_row = Adw.EntryRow(title="Annotation Message (optional)")
        group.add(self._msg_row)
        box.append(group)

        btn_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        cancel_btn = Gtk.Button(label="Cancel")
        cancel_btn.connect("clicked", lambda *_: self.close())
        btn_box.append(cancel_btn)

        ok_btn = Gtk.Button(label="Create Tag")
        ok_btn.add_css_class("suggested-action")
        ok_btn.connect("clicked", self._on_submit)
        btn_box.append(ok_btn)
        box.append(btn_box)

        toolbar.set_content(box)
        self.set_content(toolbar)

    def _on_submit(self, _btn: Gtk.Button) -> None:
        name = self._name_row.get_text().strip()
        target = self._target_row.get_text().strip() or "HEAD"
        msg = self._msg_row.get_text().strip() or None
        if not name:
            return
        res = git_backend.create_tag(self._repo_path, name=name, target=target, message=msg)
        if res.ok:
            if self._on_done:
                self._on_done()
            self.close()
        else:
            show_message(self, "Create Tag Failed", res.output)
