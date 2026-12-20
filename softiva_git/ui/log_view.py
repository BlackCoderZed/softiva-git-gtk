"""TortoiseGit-style Show Log view with Cairo commit graph, search, and commit actions."""

from __future__ import annotations

import threading
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import GLib, Gtk, Pango

from .. import git_backend
from ..config_store import ConfigStore
from ..widgets.diff_view import DiffViewer
from ..widgets.graph_canvas import GraphCell
from .dialogs import CreateBranchDialog, CreateTagDialog, show_confirm, show_message


class LogView(Gtk.Box):
    """Commit graph, history search, commit details, changed files, and actions."""

    def __init__(
        self,
        config: ConfigStore,
        get_repo: Callable[[], str | None],
        get_window: Callable[[], Gtk.Window],
        on_repo_changed: Callable[[], None],
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self._config = config
        self._get_repo = get_repo
        self._get_window = get_window
        self._on_repo_changed = on_repo_changed
        self._selected_commit: git_backend.CommitInfo | None = None
        self._selected_file_path: str | None = None

        # Top search & filter bar
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        bar.add_css_class("softiva-toolbar")
        bar.set_margin_start(8)
        bar.set_margin_end(8)
        bar.set_margin_top(6)

        self._search_entry = Gtk.SearchEntry(placeholder_text="Search commit messages...")
        self._search_entry.set_hexpand(True)
        self._search_entry.connect("activate", lambda *_: self.refresh())
        bar.append(self._search_entry)

        self._all_branches_chk = Gtk.CheckButton(label="All Branches")
        self._all_branches_chk.set_active(True)
        self._all_branches_chk.connect("toggled", lambda *_: self.refresh())
        bar.append(self._all_branches_chk)

        refresh_btn = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Refresh Log")
        refresh_btn.connect("clicked", lambda *_: self.refresh())
        bar.append(refresh_btn)

        self.append(bar)

        # Selected commit action bar (TortoiseGit context actions)
        self._action_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self._action_bar.add_css_class("softiva-toolbar")
        self._action_bar.set_margin_start(8)
        self._action_bar.set_margin_end(8)

        self._selected_lbl = Gtk.Label(label="Select a commit to inspect or act on it")
        self._selected_lbl.set_xalign(0)
        self._selected_lbl.set_hexpand(True)
        self._selected_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        self._selected_lbl.add_css_class("dim-label")
        self._action_bar.append(self._selected_lbl)

        self._btn_branch = Gtk.Button(label="Branch Here")
        self._btn_branch.connect("clicked", self._on_create_branch)
        self._action_bar.append(self._btn_branch)

        self._btn_tag = Gtk.Button(label="Tag Here")
        self._btn_tag.connect("clicked", self._on_create_tag)
        self._action_bar.append(self._btn_tag)

        self._btn_checkout = Gtk.Button(label="Checkout")
        self._btn_checkout.connect("clicked", self._on_checkout_commit)
        self._action_bar.append(self._btn_checkout)

        self._btn_cherry = Gtk.Button(label="Cherry-Pick")
        self._btn_cherry.connect("clicked", self._on_cherry_pick)
        self._action_bar.append(self._btn_cherry)

        self._btn_revert = Gtk.Button(label="Revert")
        self._btn_revert.connect("clicked", self._on_revert)
        self._action_bar.append(self._btn_revert)

        self._btn_reset_mixed = Gtk.Button(label="Reset (Mixed)")
        self._btn_reset_mixed.connect("clicked", lambda *_: self._on_reset("mixed"))
        self._action_bar.append(self._btn_reset_mixed)

        self._btn_reset_hard = Gtk.Button(label="Reset (Hard)")
        self._btn_reset_hard.add_css_class("destructive-action")
        self._btn_reset_hard.connect("clicked", lambda *_: self._on_reset("hard"))
        self._action_bar.append(self._btn_reset_hard)

        self._set_actions_sensitive(False)
        self.append(self._action_bar)

        # Vertical paned: top (commit list) | bottom (details + files + diff)
        vpaned = Gtk.Paned(orientation=Gtk.Orientation.VERTICAL)
        vpaned.set_vexpand(True)
        vpaned.set_hexpand(True)
        vpaned.set_position(340)

        self._commit_list = Gtk.ListBox()
        self._commit_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self._commit_list.connect("row-selected", self._on_commit_selected)
        list_scroll = Gtk.ScrolledWindow()
        list_scroll.add_css_class("softiva-surface")
        list_scroll.set_margin_start(8)
        list_scroll.set_margin_end(8)
        list_scroll.set_child(self._commit_list)
        vpaned.set_start_child(list_scroll)

        # Bottom split: left (commit message + changed files) | right (diff)
        bpaned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        bpaned.set_position(380)

        left_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        left_box.add_css_class("softiva-surface")
        left_box.set_margin_start(8)
        left_box.set_margin_bottom(8)

        self._details_label = Gtk.Label(label="")
        self._details_label.set_xalign(0)
        self._details_label.set_wrap(True)
        self._details_label.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        self._details_label.set_selectable(True)
        left_box.append(self._details_label)

        files_hdr = Gtk.Label(label="Changed Files")
        files_hdr.set_xalign(0)
        files_hdr.add_css_class("heading")
        files_hdr.add_css_class("softiva-section-heading")
        left_box.append(files_hdr)

        self._files_list = Gtk.ListBox()
        self._files_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self._files_list.add_css_class("boxed-list")
        self._files_list.connect("row-selected", self._on_file_selected)
        files_scroll = Gtk.ScrolledWindow()
        files_scroll.set_vexpand(True)
        files_scroll.set_child(self._files_list)
        left_box.append(files_scroll)
        bpaned.set_start_child(left_box)

        self._diff_viewer = DiffViewer(
            initial_mode=self._config.diff_mode,
            initial_whole_file=self._config.diff_whole_file,
            on_mode_changed=self._save_diff_mode,
            on_whole_file_changed=self._on_whole_file_changed,
        )
        self._diff_viewer.set_margin_end(8)
        self._diff_viewer.set_margin_bottom(8)
        bpaned.set_end_child(self._diff_viewer)

        vpaned.set_end_child(bpaned)
        self.append(vpaned)

    def _save_diff_mode(self, mode: str) -> None:
        self._config.diff_mode = mode

    def _on_whole_file_changed(self, whole: bool) -> None:
        self._config.diff_whole_file = whole
        repo = self._get_repo()
        c = self._selected_commit
        if not repo or not c:
            return
        path = self._selected_file_path
        title = f"{path} @ {c.short_hash}" if path else f"Commit {c.short_hash}"

        def worker():
            diff = git_backend.get_diff(repo, path=path, commit_hash=c.hash, whole_file=whole)
            GLib.idle_add(self._diff_viewer.set_diff, diff, title)

        threading.Thread(target=worker, daemon=True).start()

    def _set_actions_sensitive(self, enabled: bool) -> None:
        for btn in (
            self._btn_branch,
            self._btn_tag,
            self._btn_checkout,
            self._btn_cherry,
            self._btn_revert,
            self._btn_reset_mixed,
            self._btn_reset_hard,
        ):
            btn.set_sensitive(enabled)

    def refresh(self) -> None:
        repo = self._get_repo()
        if not repo:
            self._clear()
            return
        search = self._search_entry.get_text().strip() or None
        all_branches = self._all_branches_chk.get_active()

        def worker():
            commits = git_backend.get_log(repo, limit=250, search=search, all_branches=all_branches)
            GLib.idle_add(self._populate_commits, commits)

        threading.Thread(target=worker, daemon=True).start()

    def _clear(self) -> None:
        while child := self._commit_list.get_first_child():
            self._commit_list.remove(child)
        while child := self._files_list.get_first_child():
            self._files_list.remove(child)
        self._details_label.set_text("")
        self._diff_viewer.clear("No commit selected.")
        self._selected_commit = None
        self._set_actions_sensitive(False)

    def _populate_commits(self, commits: list[git_backend.CommitInfo]) -> None:
        self._clear()
        date_column = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)
        hash_column = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)
        for c in commits:
            row = Gtk.ListBoxRow()
            row._commit = c  # type: ignore[attr-defined]

            hbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            hbox.set_margin_end(8)

            graph = GraphCell(c)
            hbox.append(graph)

            # Keep the subject next to the graph even when a commit has refs.
            subj = Gtk.Label(label=c.subject)
            subj.set_xalign(0)
            subj.set_hexpand(True)
            subj.set_ellipsize(Pango.EllipsizeMode.END)
            subj.set_tooltip_text(c.subject)
            hbox.append(subj)

            if c.refs:
                ref_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4, valign=Gtk.Align.CENTER)
                for ref in c.refs[:4]:
                    badge = Gtk.Label(label=ref)
                    badge.set_max_width_chars(18)
                    badge.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
                    badge.set_tooltip_text(ref)
                    badge.add_css_class("caption")
                    if "HEAD" in ref:
                        badge.add_css_class("accent")
                    elif ref.startswith("tag:"):
                        badge.add_css_class("warning")
                    else:
                        badge.add_css_class("success")
                    ref_box.append(badge)
                hbox.append(ref_box)

            author = Gtk.Label(label=c.author_name)
            author.add_css_class("dim-label")
            author.set_width_chars(16)
            author.set_max_width_chars(16)
            author.set_xalign(1)
            author.set_ellipsize(Pango.EllipsizeMode.END)
            author.set_tooltip_text(c.author_name)
            hbox.append(author)

            date_lbl = Gtk.Label(label=c.relative_date)
            date_lbl.add_css_class("dim-label")
            date_lbl.set_width_chars(14)
            date_lbl.set_xalign(1)
            date_column.add_widget(date_lbl)
            hbox.append(date_lbl)

            hash_lbl = Gtk.Label(label=c.short_hash)
            hash_lbl.add_css_class("monospace")
            hash_lbl.add_css_class("dim-label")
            hash_lbl.set_xalign(1)
            hash_column.add_widget(hash_lbl)
            hbox.append(hash_lbl)

            row.set_child(hbox)
            self._commit_list.append(row)

    def _on_commit_selected(self, _lb: Gtk.ListBox, row: Gtk.ListBoxRow | None) -> None:
        if row is None:
            return
        c: git_backend.CommitInfo = row._commit  # type: ignore[attr-defined]
        self._selected_commit = c
        self._selected_file_path = None
        self._selected_lbl.set_text(f"{c.short_hash} — {c.subject}")
        self._selected_lbl.set_tooltip_text(self._selected_lbl.get_text())
        self._set_actions_sensitive(True)

        body_part = f"\n\n{c.body}" if c.body else ""
        self._details_label.set_text(
            f"Commit: {c.hash}\nAuthor: {c.author_name} <{c.author_email}>\nDate: {c.date_iso}{body_part}"
        )

        repo = self._get_repo()
        if not repo:
            return
        whole = self._diff_viewer.whole_file

        def worker():
            files = git_backend.get_commit_files(repo, c.hash)
            full_diff = git_backend.get_diff(repo, commit_hash=c.hash, whole_file=whole)
            GLib.idle_add(self._populate_commit_files, c, files, full_diff)

        threading.Thread(target=worker, daemon=True).start()

    def _populate_commit_files(
        self,
        c: git_backend.CommitInfo,
        files: list[tuple[str, str]],
        full_diff: str,
    ) -> None:
        while child := self._files_list.get_first_child():
            self._files_list.remove(child)

        status_column = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)
        for status, path in files:
            row = Gtk.ListBoxRow()
            row._file_path = path  # type: ignore[attr-defined]
            row._commit_hash = c.hash  # type: ignore[attr-defined]

            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            box.set_margin_start(8)
            box.set_margin_end(8)
            box.set_margin_top(4)
            box.set_margin_bottom(4)

            st_lbl = Gtk.Label(label=status)
            st_lbl.set_width_chars(3)
            st_lbl.set_xalign(0)
            status_column.add_widget(st_lbl)
            st_lbl.add_css_class("heading")
            box.append(st_lbl)

            p_lbl = Gtk.Label(label=path)
            p_lbl.set_xalign(0)
            p_lbl.set_hexpand(True)
            p_lbl.set_ellipsize(3)
            box.append(p_lbl)

            row.set_child(box)
            self._files_list.append(row)

        self._diff_viewer.set_diff(full_diff, f"Commit {c.short_hash}")

    def _on_file_selected(self, _lb: Gtk.ListBox, row: Gtk.ListBoxRow | None) -> None:
        if row is None:
            return
        repo = self._get_repo()
        if not repo:
            return
        path = row._file_path  # type: ignore[attr-defined]
        commit_hash = row._commit_hash  # type: ignore[attr-defined]
        self._selected_file_path = path
        whole = self._diff_viewer.whole_file

        def worker():
            diff = git_backend.get_diff(repo, path=path, commit_hash=commit_hash, whole_file=whole)
            GLib.idle_add(self._diff_viewer.set_diff, diff, f"{path} @ {commit_hash[:8]}")

        threading.Thread(target=worker, daemon=True).start()

    def _on_create_branch(self, _btn: Gtk.Button) -> None:
        repo = self._get_repo()
        if not repo or not self._selected_commit:
            return
        CreateBranchDialog(
            self._get_window(),
            repo,
            start_point=self._selected_commit.short_hash,
            on_done=self._on_repo_changed,
        ).present()

    def _on_create_tag(self, _btn: Gtk.Button) -> None:
        repo = self._get_repo()
        if not repo or not self._selected_commit:
            return
        CreateTagDialog(
            self._get_window(),
            repo,
            target=self._selected_commit.short_hash,
            on_done=self._on_repo_changed,
        ).present()

    def _on_checkout_commit(self, _btn: Gtk.Button) -> None:
        repo = self._get_repo()
        if not repo or not self._selected_commit:
            return
        c = self._selected_commit

        def do_it():
            res = git_backend.checkout_branch(repo, c.hash)
            if not res.ok:
                show_message(self._get_window(), "Checkout Failed", res.output)
            self._on_repo_changed()

        show_confirm(
            self._get_window(),
            "Checkout Commit (Detached HEAD)",
            f"Checkout commit {c.short_hash} ({c.subject})?",
            confirm_label="Checkout",
            on_confirm=do_it,
        )

    def _on_cherry_pick(self, _btn: Gtk.Button) -> None:
        repo = self._get_repo()
        if not repo or not self._selected_commit:
            return
        c = self._selected_commit
        res = git_backend.cherry_pick(repo, c.hash)
        if not res.ok:
            show_message(self._get_window(), "Cherry-Pick Failed", res.output)
        self._on_repo_changed()

    def _on_revert(self, _btn: Gtk.Button) -> None:
        repo = self._get_repo()
        if not repo or not self._selected_commit:
            return
        c = self._selected_commit

        def do_it():
            res = git_backend.revert_commit(repo, c.hash)
            if not res.ok:
                show_message(self._get_window(), "Revert Failed", res.output)
            self._on_repo_changed()

        show_confirm(
            self._get_window(),
            "Revert Commit",
            f"Create a new commit that reverts {c.short_hash} ({c.subject})?",
            confirm_label="Revert",
            on_confirm=do_it,
        )

    def _on_reset(self, mode: str) -> None:
        repo = self._get_repo()
        if not repo or not self._selected_commit:
            return
        c = self._selected_commit

        def do_it():
            res = git_backend.reset_to_commit(repo, c.hash, mode=mode)
            if not res.ok:
                show_message(self._get_window(), "Reset Failed", res.output)
            self._on_repo_changed()

        show_confirm(
            self._get_window(),
            f"Reset Branch ({mode.upper()})",
            f"Reset current branch to {c.short_hash} ({c.subject}) using --{mode}?",
            confirm_label=f"Reset --{mode}",
            destructive=(mode == "hard"),
            on_confirm=do_it,
        )
