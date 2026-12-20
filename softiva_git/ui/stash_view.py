"""TortoiseGit-style Stash Save / Pop / Apply / Drop manager view."""

from __future__ import annotations

import threading
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import GLib, Gtk

from .. import git_backend
from ..config_store import ConfigStore
from ..widgets.diff_view import DiffViewer
from .dialogs import show_confirm, show_message


class StashView(Gtk.Box):
    """Manage git stashes with diff preview."""

    def __init__(
        self,
        config: ConfigStore,
        get_repo: Callable[[], str | None],
        get_window: Callable[[], Gtk.Window],
        on_repo_changed: Callable[[], None],
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self._config = config
        self._get_repo = get_repo
        self._get_window = get_window
        self._on_repo_changed = on_repo_changed
        self._selected_stash_ref: str | None = None

        # Save Stash bar
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        bar.add_css_class("softiva-toolbar")
        bar.set_margin_start(8)
        bar.set_margin_end(8)
        bar.set_margin_top(6)

        self._msg_entry = Gtk.Entry(placeholder_text="Stash message (optional)")
        self._msg_entry.set_hexpand(True)
        bar.append(self._msg_entry)

        self._untracked_chk = Gtk.CheckButton(label="Include Untracked (-u)")
        bar.append(self._untracked_chk)

        self._keep_idx_chk = Gtk.CheckButton(label="Keep Index (-k)")
        bar.append(self._keep_idx_chk)

        save_btn = Gtk.Button(label="Stash Save")
        save_btn.add_css_class("suggested-action")
        save_btn.connect("clicked", self._on_save_stash)
        bar.append(save_btn)

        refresh_btn = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Refresh Stashes")
        refresh_btn.connect("clicked", lambda *_: self.refresh())
        bar.append(refresh_btn)

        self.append(bar)

        paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        paned.set_vexpand(True)
        paned.set_position(450)

        self._stash_list = Gtk.ListBox()
        self._stash_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self._stash_list.add_css_class("boxed-list")
        self._stash_list.connect("row-selected", self._on_stash_selected)
        s_scroll = Gtk.ScrolledWindow()
        s_scroll.add_css_class("softiva-surface")
        s_scroll.set_margin_start(8)
        s_scroll.set_margin_bottom(8)
        s_scroll.set_child(self._stash_list)
        paned.set_start_child(s_scroll)

        self._diff_viewer = DiffViewer(
            initial_mode=self._config.diff_mode,
            initial_whole_file=self._config.diff_whole_file,
            on_mode_changed=self._save_diff_mode,
            on_whole_file_changed=self._on_whole_file_changed,
        )
        self._diff_viewer.set_margin_end(8)
        self._diff_viewer.set_margin_bottom(8)
        paned.set_end_child(self._diff_viewer)

        self.append(paned)

    def _save_diff_mode(self, mode: str) -> None:
        self._config.diff_mode = mode

    def _on_whole_file_changed(self, whole: bool) -> None:
        self._config.diff_whole_file = whole
        repo = self._get_repo()
        ref = self._selected_stash_ref
        if not repo or not ref:
            return

        def worker():
            diff = git_backend.stash_diff(repo, ref, whole_file=whole)
            GLib.idle_add(self._diff_viewer.set_diff, diff, ref)

        threading.Thread(target=worker, daemon=True).start()

    def refresh(self) -> None:
        repo = self._get_repo()
        while child := self._stash_list.get_first_child():
            self._stash_list.remove(child)
        self._diff_viewer.clear("Select a stash to preview changes.")
        if not repo:
            return
        stashes = git_backend.get_stashes(repo)
        for st in stashes:
            self._stash_list.append(self._make_row(st))

    def _make_row(self, st: git_backend.StashInfo) -> Gtk.ListBoxRow:
        row = Gtk.ListBoxRow()
        row._stash = st  # type: ignore[attr-defined]

        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        box.set_margin_start(10)
        box.set_margin_end(8)
        box.set_margin_top(6)
        box.set_margin_bottom(6)

        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        info.set_hexpand(True)

        lbl = Gtk.Label(label=st.ref)
        lbl.set_xalign(0)
        lbl.add_css_class("heading")
        info.append(lbl)

        msg = Gtk.Label(label=st.message)
        msg.set_xalign(0)
        msg.set_ellipsize(3)
        msg.add_css_class("dim-label")
        msg.add_css_class("caption")
        info.append(msg)
        box.append(info)

        pop_btn = Gtk.Button(label="Pop")
        pop_btn.connect("clicked", lambda *_: self._pop(st.ref))
        box.append(pop_btn)

        apply_btn = Gtk.Button(label="Apply")
        apply_btn.connect("clicked", lambda *_: self._apply(st.ref))
        box.append(apply_btn)

        drop_btn = Gtk.Button(icon_name="user-trash-symbolic", tooltip_text="Drop Stash")
        drop_btn.add_css_class("flat")
        drop_btn.connect("clicked", lambda *_: self._drop(st.ref))
        box.append(drop_btn)

        row.set_child(box)
        return row

    def _on_stash_selected(self, _lb: Gtk.ListBox, row: Gtk.ListBoxRow | None) -> None:
        if row is None:
            return
        repo = self._get_repo()
        if not repo:
            return
        st: git_backend.StashInfo = row._stash  # type: ignore[attr-defined]
        self._selected_stash_ref = st.ref
        whole = self._diff_viewer.whole_file

        def worker():
            diff = git_backend.stash_diff(repo, st.ref, whole_file=whole)
            GLib.idle_add(self._diff_viewer.set_diff, diff, st.ref)

        threading.Thread(target=worker, daemon=True).start()

    def _on_save_stash(self, _btn: Gtk.Button) -> None:
        repo = self._get_repo()
        if not repo:
            return
        msg = self._msg_entry.get_text().strip()
        res = git_backend.stash_save(
            repo,
            message=msg,
            include_untracked=self._untracked_chk.get_active(),
            keep_index=self._keep_idx_chk.get_active(),
        )
        if not res.ok:
            show_message(self._get_window(), "Stash Save Failed", res.output)
        else:
            self._msg_entry.set_text("")
        self._on_repo_changed()

    def _pop(self, ref: str) -> None:
        repo = self._get_repo()
        if not repo:
            return
        res = git_backend.stash_pop(repo, ref)
        if not res.ok:
            show_message(self._get_window(), "Stash Pop Failed", res.output)
        self._on_repo_changed()

    def _apply(self, ref: str) -> None:
        repo = self._get_repo()
        if not repo:
            return
        res = git_backend.stash_apply(repo, ref)
        if not res.ok:
            show_message(self._get_window(), "Stash Apply Failed", res.output)
        self._on_repo_changed()

    def _drop(self, ref: str) -> None:
        repo = self._get_repo()
        if not repo:
            return

        def do_it():
            res = git_backend.stash_drop(repo, ref)
            if not res.ok:
                show_message(self._get_window(), "Stash Drop Failed", res.output)
            self.refresh()

        show_confirm(
            self._get_window(),
            "Drop Stash",
            f"Drop '{ref}'? This permanently deletes the stashed changes.",
            confirm_label="Drop",
            destructive=True,
            on_confirm=do_it,
        )
