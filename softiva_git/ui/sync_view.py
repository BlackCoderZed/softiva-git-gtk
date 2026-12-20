"""TortoiseGit-style Sync (Fetch, Pull, Push) and Remote Manager view."""

from __future__ import annotations

import threading
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk

from .. import git_backend
from .dialogs import show_confirm, show_message


class SyncView(Gtk.Box):
    """Fetch, Pull, Push, Remote Manager, and live command log."""

    def __init__(
        self,
        get_repo: Callable[[], str | None],
        get_window: Callable[[], Gtk.Window],
        on_repo_changed: Callable[[], None],
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self._get_repo = get_repo
        self._get_window = get_window
        self._on_repo_changed = on_repo_changed

        self.set_margin_start(12)
        self.set_margin_end(12)
        self.set_margin_top(10)
        self.set_margin_bottom(10)

        # Sync controls card
        sync_group = Adw.PreferencesGroup(title="Git Sync (Fetch / Pull / Push)")

        opts_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        opts_box.set_margin_bottom(8)

        self._remote_entry = Gtk.Entry(placeholder_text="Remote (default: origin)")
        self._remote_entry.set_text("origin")
        opts_box.append(self._remote_entry)

        self._branch_entry = Gtk.Entry(placeholder_text="Branch (optional)")
        opts_box.append(self._branch_entry)

        self._rebase_chk = Gtk.CheckButton(label="Pull with Rebase")
        opts_box.append(self._rebase_chk)

        self._prune_chk = Gtk.CheckButton(label="Fetch --prune")
        opts_box.append(self._prune_chk)

        self._force_lease_chk = Gtk.CheckButton(label="Push --force-with-lease")
        opts_box.append(self._force_lease_chk)

        self._tags_chk = Gtk.CheckButton(label="Push Tags")
        opts_box.append(self._tags_chk)

        sync_group.add(opts_box)

        btn_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._spinner = Gtk.Spinner()

        self._fetch_btn = Gtk.Button(label="Fetch All")
        self._fetch_btn.connect("clicked", self._on_fetch)
        btn_bar.append(self._fetch_btn)

        self._pull_btn = Gtk.Button(label="Pull")
        self._pull_btn.add_css_class("suggested-action")
        self._pull_btn.connect("clicked", self._on_pull)
        btn_bar.append(self._pull_btn)

        self._push_btn = Gtk.Button(label="Push")
        self._push_btn.add_css_class("suggested-action")
        self._push_btn.connect("clicked", self._on_push)
        btn_bar.append(self._push_btn)

        btn_bar.append(self._spinner)
        sync_group.add(btn_bar)
        self.append(sync_group)

        # Split: Remotes list | Output log
        paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        paned.set_vexpand(True)
        paned.set_position(480)

        # Remotes section
        rem_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        rem_box.add_css_class("softiva-surface")
        rem_hdr_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        rem_hdr = Gtk.Label(label="Configured Remotes")
        rem_hdr.set_xalign(0)
        rem_hdr.set_hexpand(True)
        rem_hdr.add_css_class("heading")
        rem_hdr.add_css_class("softiva-section-heading")
        rem_hdr_box.append(rem_hdr)

        add_rem_btn = Gtk.Button(label="Add Remote...")
        add_rem_btn.connect("clicked", self._on_add_remote)
        rem_hdr_box.append(add_rem_btn)
        rem_box.append(rem_hdr_box)

        self._remotes_list = Gtk.ListBox()
        self._remotes_list.set_selection_mode(Gtk.SelectionMode.NONE)
        self._remotes_list.add_css_class("boxed-list")
        rem_scroll = Gtk.ScrolledWindow()
        rem_scroll.set_vexpand(True)
        rem_scroll.set_child(self._remotes_list)
        rem_box.append(rem_scroll)
        paned.set_start_child(rem_box)

        # Command output log
        log_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        log_box.add_css_class("softiva-surface")
        log_box.set_margin_start(8)
        log_hdr = Gtk.Label(label="Command Output")
        log_hdr.set_xalign(0)
        log_hdr.add_css_class("heading")
        log_hdr.add_css_class("softiva-section-heading")
        log_box.append(log_hdr)

        self._log_view = Gtk.TextView()
        self._log_view.set_editable(False)
        self._log_view.set_monospace(True)
        self._log_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        log_scroll = Gtk.ScrolledWindow()
        log_scroll.set_vexpand(True)
        log_scroll.set_child(self._log_view)
        log_box.append(log_scroll)
        paned.set_end_child(log_box)

        self.append(paned)

    def refresh(self) -> None:
        repo = self._get_repo()
        while child := self._remotes_list.get_first_child():
            self._remotes_list.remove(child)
        if not repo:
            return
        remotes = git_backend.get_remotes(repo)
        if remotes and not self._remote_entry.get_text().strip():
            self._remote_entry.set_text(remotes[0].name)
        for r in remotes:
            self._remotes_list.append(self._make_remote_row(r))

    def _make_remote_row(self, r: git_backend.RemoteInfo) -> Gtk.ListBoxRow:
        row = Gtk.ListBoxRow()
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        box.set_margin_start(10)
        box.set_margin_end(8)
        box.set_margin_top(6)
        box.set_margin_bottom(6)

        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        info.set_hexpand(True)
        lbl = Gtk.Label(label=r.name)
        lbl.set_xalign(0)
        lbl.add_css_class("heading")
        info.append(lbl)

        url_lbl = Gtk.Label(label=r.fetch_url)
        url_lbl.set_xalign(0)
        url_lbl.set_ellipsize(3)
        url_lbl.add_css_class("dim-label")
        url_lbl.add_css_class("caption")
        info.append(url_lbl)
        box.append(info)

        del_btn = Gtk.Button(icon_name="user-trash-symbolic", tooltip_text="Remove Remote")
        del_btn.add_css_class("flat")
        del_btn.connect("clicked", lambda *_: self._remove_remote(r.name))
        box.append(del_btn)

        row.set_child(box)
        return row

    def _append_log(self, text: str) -> None:
        buf = self._log_view.get_buffer()
        end = buf.get_end_iter()
        buf.insert(end, text + "\n")

    def _run_sync_op(self, label: str, fn: Callable[[str], git_backend.GitResult]) -> None:
        repo = self._get_repo()
        if not repo:
            return
        for b in (self._fetch_btn, self._pull_btn, self._push_btn):
            b.set_sensitive(False)
        self._spinner.start()
        self._append_log(f"▶ {label}...")

        def worker():
            res = fn(repo)
            GLib.idle_add(self._finish_sync_op, label, res)

        threading.Thread(target=worker, daemon=True).start()

    def _finish_sync_op(self, label: str, res: git_backend.GitResult) -> None:
        self._spinner.stop()
        for b in (self._fetch_btn, self._pull_btn, self._push_btn):
            b.set_sensitive(True)
        status = "OK" if res.ok else f"FAILED (exit {res.returncode})"
        self._append_log(f"[{status}] {label}\n{res.output or '(no output)'}\n")
        if not res.ok:
            show_message(self._get_window(), f"{label} Failed", res.output)
        self._on_repo_changed()

    def _on_fetch(self, _btn: Gtk.Button) -> None:
        prune = self._prune_chk.get_active()
        self._run_sync_op("Fetch All", lambda r: git_backend.fetch(r, "--all", prune=prune))

    def _on_pull(self, _btn: Gtk.Button) -> None:
        remote = self._remote_entry.get_text().strip() or None
        branch = self._branch_entry.get_text().strip() or None
        rebase = self._rebase_chk.get_active()
        self._run_sync_op("Pull", lambda r: git_backend.pull(r, remote=remote, branch=branch, rebase=rebase))

    def _on_push(self, _btn: Gtk.Button) -> None:
        remote = self._remote_entry.get_text().strip() or None
        branch = self._branch_entry.get_text().strip() or None
        force_lease = self._force_lease_chk.get_active()
        tags = self._tags_chk.get_active()
        self._run_sync_op(
            "Push",
            lambda r: git_backend.push(
                r,
                remote=remote,
                branch=branch,
                force_with_lease=force_lease,
                set_upstream=bool(remote and branch),
                tags=tags,
            ),
        )

    def _on_add_remote(self, _btn: Gtk.Button) -> None:
        repo = self._get_repo()
        if not repo:
            return
        dlg = Adw.Window(transient_for=self._get_window(), modal=True, title="Add Remote")
        dlg.set_default_size(420, 210)
        tb = Adw.ToolbarView()
        tb.add_top_bar(Adw.HeaderBar())

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_start(18)
        box.set_margin_end(18)
        box.set_margin_top(12)
        box.set_margin_bottom(18)

        group = Adw.PreferencesGroup()
        name_row = Adw.EntryRow(title="Remote Name")
        name_row.set_text("origin")
        group.add(name_row)
        url_row = Adw.EntryRow(title="Remote URL")
        group.add(url_row)
        box.append(group)

        btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda *_: dlg.close())
        btns.append(cancel)

        save = Gtk.Button(label="Add")
        save.add_css_class("suggested-action")

        def on_save(_b):
            name = name_row.get_text().strip()
            url = url_row.get_text().strip()
            if not name or not url:
                return
            res = git_backend.add_remote(repo, name, url)
            if res.ok:
                dlg.close()
                self.refresh()
            else:
                show_message(dlg, "Add Remote Failed", res.output)

        save.connect("clicked", on_save)
        btns.append(save)
        box.append(btns)
        tb.set_content(box)
        dlg.set_content(tb)
        dlg.present()

    def _remove_remote(self, name: str) -> None:
        repo = self._get_repo()
        if not repo:
            return

        def do_it():
            res = git_backend.remove_remote(repo, name)
            if not res.ok:
                show_message(self._get_window(), "Remove Remote Failed", res.output)
            self.refresh()

        show_confirm(
            self._get_window(),
            "Remove Remote",
            f"Remove remote '{name}'?",
            confirm_label="Remove",
            destructive=True,
            on_confirm=do_it,
        )
