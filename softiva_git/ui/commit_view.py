"""TortoiseGit-style Commit & Check for Modifications view."""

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
from .conflict_resolution import ConflictResolutionWindow
from .dialogs import show_confirm, show_message


def _has_diff_target(statuses: list[git_backend.FileStatus], path: str) -> bool:
    return any(
        fs.path == path and (fs.staged or fs.unstaged or fs.untracked or fs.conflicted)
        for fs in statuses
    )


class CommitView(Gtk.Box):
    """Working tree status, staging, conflict resolution, commit & diff preview."""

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
        self._statuses: list[git_backend.FileStatus] = []
        self._last_diff_target: tuple[git_backend.FileStatus, bool] | None = None
        self._refresh_id = 0
        self._manually_unstaged: set[str] = set()
        self._last_repo: str | None = None
        self._unstaged_checks: dict[str, Gtk.CheckButton] = {}
        self._check_column = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)

        # Action toolbar
        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        toolbar.add_css_class("softiva-toolbar")
        toolbar.set_margin_start(8)
        toolbar.set_margin_end(8)
        toolbar.set_margin_top(6)

        self._state_banner = Gtk.Label(label="")
        self._state_banner.add_css_class("warning")
        self._state_banner.set_visible(False)
        toolbar.append(self._state_banner)

        self._btn_stage_all = Gtk.Button(label="Stage All")
        self._btn_stage_all.connect("clicked", self._on_stage_all)
        toolbar.append(self._btn_stage_all)

        self._btn_unstage_all = Gtk.Button(label="Unstage All")
        self._btn_unstage_all.connect("clicked", self._on_unstage_all)
        toolbar.append(self._btn_unstage_all)

        self._btn_continue = Gtk.Button(label="Continue")
        self._btn_continue.add_css_class("suggested-action")
        self._btn_continue.set_visible(False)
        self._btn_continue.connect("clicked", self._on_continue_op)
        toolbar.append(self._btn_continue)

        self._btn_abort = Gtk.Button(label="Abort")
        self._btn_abort.add_css_class("destructive-action")
        self._btn_abort.set_visible(False)
        self._btn_abort.connect("clicked", self._on_abort_op)
        toolbar.append(self._btn_abort)

        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        toolbar.append(spacer)

        self._count_label = Gtk.Label(label="0 changes")
        self._count_label.add_css_class("dim-label")
        toolbar.append(self._count_label)

        refresh_btn = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Refresh Status")
        refresh_btn.connect("clicked", lambda *_: self.refresh())
        toolbar.append(refresh_btn)

        self.append(toolbar)

        # Main split: left (files + commit box) | right (diff)
        paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        paned.set_vexpand(True)
        paned.set_hexpand(True)
        paned.set_position(450)
        paned.set_shrink_start_child(False)
        paned.set_shrink_end_child(False)

        left_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        left_box.set_margin_start(8)
        left_box.set_margin_bottom(8)

        # File lists paned vertically
        files_paned = Gtk.Paned(orientation=Gtk.Orientation.VERTICAL)
        files_paned.set_vexpand(True)
        files_paned.set_position(220)
        files_paned.set_shrink_start_child(False)
        files_paned.set_shrink_end_child(False)

        # Staged section
        staged_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        staged_box.add_css_class("softiva-surface")
        staged_hdr = Gtk.Label(label="Staged Changes")
        staged_hdr.set_xalign(0)
        staged_hdr.add_css_class("heading")
        staged_hdr.add_css_class("softiva-section-heading")
        staged_box.append(staged_hdr)

        self._staged_list = Gtk.ListBox()
        self._staged_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self._staged_list.add_css_class("boxed-list")
        self._staged_list.connect("row-selected", self._on_staged_selected)
        staged_scroll = Gtk.ScrolledWindow()
        staged_scroll.set_child(self._staged_list)
        staged_scroll.set_vexpand(True)
        staged_box.append(staged_scroll)
        files_paned.set_start_child(staged_box)

        # Unstaged / Untracked / Conflicted section
        unstaged_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        unstaged_box.add_css_class("softiva-surface")
        unstaged_hdr = Gtk.Label(label="Unstaged Changes")
        unstaged_hdr.set_xalign(0)
        unstaged_hdr.add_css_class("heading")
        unstaged_hdr.add_css_class("softiva-section-heading")
        unstaged_box.append(unstaged_hdr)

        selection_actions = Gtk.Box(spacing=4, halign=Gtk.Align.END)

        sel_all_btn = Gtk.Button(label="Select All")
        sel_all_btn.add_css_class("flat")
        sel_all_btn.connect("clicked", lambda *_: self._set_all_unstaged_checked(True))
        selection_actions.append(sel_all_btn)

        unsel_all_btn = Gtk.Button(label="Unselect All")
        unsel_all_btn.add_css_class("flat")
        unsel_all_btn.connect("clicked", lambda *_: self._set_all_unstaged_checked(False))
        selection_actions.append(unsel_all_btn)

        stage_sel_btn = Gtk.Button(label="Stage Selected")
        stage_sel_btn.connect("clicked", self._on_stage_selected)
        selection_actions.append(stage_sel_btn)

        unstaged_box.append(selection_actions)

        self._unstaged_list = Gtk.ListBox()
        self._unstaged_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self._unstaged_list.add_css_class("boxed-list")
        self._unstaged_list.connect("row-selected", self._on_unstaged_selected)
        unstaged_scroll = Gtk.ScrolledWindow()
        unstaged_scroll.set_child(self._unstaged_list)
        unstaged_scroll.set_vexpand(True)
        unstaged_box.append(unstaged_scroll)
        files_paned.set_end_child(unstaged_box)

        left_box.append(files_paned)

        # Commit message & options box
        commit_frame = Gtk.Frame()
        commit_frame.add_css_class("softiva-surface")
        commit_inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        commit_inner.set_margin_start(8)
        commit_inner.set_margin_end(8)
        commit_inner.set_margin_top(8)
        commit_inner.set_margin_bottom(8)

        msg_hdr = Gtk.Label(label="Commit Message")
        msg_hdr.set_xalign(0)
        msg_hdr.add_css_class("heading")
        commit_inner.append(msg_hdr)

        self._msg_view = Gtk.TextView()
        self._msg_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self._msg_view.set_top_margin(6)
        self._msg_view.set_bottom_margin(6)
        self._msg_view.set_left_margin(6)
        self._msg_view.set_right_margin(6)
        msg_scroll = Gtk.ScrolledWindow()
        msg_scroll.set_min_content_height(88)
        msg_scroll.set_child(self._msg_view)
        commit_inner.append(msg_scroll)

        opts_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self._amend_chk = Gtk.CheckButton(label="Amend last commit")
        self._amend_chk.connect("toggled", self._on_amend_toggled)
        opts_box.append(self._amend_chk)

        self._signoff_chk = Gtk.CheckButton(label="Sign-off")
        opts_box.append(self._signoff_chk)
        commit_inner.append(opts_box)

        actions_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        self._commit_btn = Gtk.Button(label="Commit")
        self._commit_btn.add_css_class("suggested-action")
        self._commit_btn.connect("clicked", lambda *_: self._do_commit(push_after=False))
        actions_box.append(self._commit_btn)

        self._commit_push_btn = Gtk.Button(label="Commit & Push")
        self._commit_push_btn.connect("clicked", lambda *_: self._do_commit(push_after=True))
        actions_box.append(self._commit_push_btn)
        commit_inner.append(actions_box)

        commit_frame.set_child(commit_inner)
        left_box.append(commit_frame)

        paned.set_start_child(left_box)

        # Right: DiffViewer
        self._diff_viewer = DiffViewer(
            initial_mode=self._config.diff_mode,
            initial_whole_file=self._config.diff_whole_file,
            on_mode_changed=self._save_diff_mode,
            on_whole_file_changed=self._on_whole_file_changed,
        )
        self._diff_viewer.add_css_class("softiva-surface")
        self._diff_viewer.set_margin_end(8)
        self._diff_viewer.set_margin_bottom(8)
        paned.set_end_child(self._diff_viewer)

        self.append(paned)

    def _save_diff_mode(self, mode: str) -> None:
        self._config.diff_mode = mode

    def _on_whole_file_changed(self, whole: bool) -> None:
        self._config.diff_whole_file = whole
        if self._last_diff_target is not None:
            fs, staged = self._last_diff_target
            self._load_diff(fs, staged=staged)

    def refresh(self) -> None:
        self._refresh_id += 1
        refresh_id = self._refresh_id
        repo = self._get_repo()
        if repo != self._last_repo:
            self._last_repo = repo
            self._manually_unstaged.clear()
            self._last_diff_target = None
            self._diff_viewer.clear()
        if not repo:
            self._clear_lists()
            self._diff_viewer.clear("Open or clone a repository to begin.")
            return

        manually_excluded = set(self._manually_unstaged)

        def apply_status(summary, statuses):
            if refresh_id == self._refresh_id and repo == self._get_repo():
                self._apply_status(summary, statuses)

        def worker():
            summary = git_backend.get_repo_summary(repo)
            statuses = git_backend.get_status(repo)
            if summary.state == "clean":
                to_auto_stage = [
                    fs.path
                    for fs in statuses
                    if fs.unstaged and not fs.untracked and not fs.conflicted and fs.path not in manually_excluded
                ]
                if to_auto_stage:
                    git_backend.stage_files(repo, to_auto_stage)
                    statuses = git_backend.get_status(repo)
            GLib.idle_add(apply_status, summary, statuses)

        threading.Thread(target=worker, daemon=True).start()

    def _clear_lists(self) -> None:
        self._unstaged_checks.clear()
        for lb in (self._staged_list, self._unstaged_list):
            while child := lb.get_first_child():
                lb.remove(child)

    def _apply_status(self, summary: git_backend.RepoSummary, statuses: list[git_backend.FileStatus]) -> None:
        if self._last_diff_target is not None:
            selected, _staged = self._last_diff_target
            if not _has_diff_target(statuses, selected.path):
                self._last_diff_target = None
                self._diff_viewer.clear()
        if self._last_diff_target and self._last_diff_target[0].conflicted:
            self._last_diff_target = None
            self._diff_viewer.clear()
        self._statuses = statuses
        self._clear_lists()
        has_conflicts = any(fs.conflicted for fs in statuses)
        for button in (self._btn_stage_all, self._btn_unstage_all):
            button.set_sensitive(not has_conflicts)
            button.set_tooltip_text("Resolve conflicts first" if has_conflicts else None)

        if summary.state in ("merge", "rebase", "cherry-pick", "revert"):
            self._state_banner.set_text(f"In-progress {summary.state.upper()}")
            self._state_banner.set_visible(True)
            self._btn_abort.set_visible(summary.state in ("merge", "rebase"))
            self._btn_continue.set_visible(summary.state == "rebase")
        else:
            self._state_banner.set_visible(False)
            self._btn_abort.set_visible(False)
            self._btn_continue.set_visible(False)

        staged_count = 0
        unstaged_count = 0

        for fs in statuses:
            if fs.staged:
                staged_count += 1
                self._staged_list.append(self._build_file_row(fs, is_staged=True))
            if fs.unstaged or fs.untracked or fs.conflicted:
                unstaged_count += 1
                self._unstaged_list.append(self._build_file_row(fs, is_staged=False))

        self._count_label.set_text(f"{staged_count} staged, {unstaged_count} unstaged")

    def _build_file_row(self, fs: git_backend.FileStatus, is_staged: bool) -> Gtk.ListBoxRow:
        row = Gtk.ListBoxRow()
        row._file_status = fs  # type: ignore[attr-defined]
        row._is_staged = is_staged  # type: ignore[attr-defined]

        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        box.set_margin_start(8)
        box.set_margin_end(6)
        box.set_margin_top(4)
        box.set_margin_bottom(4)

        # Reserve the same checkbox column in both lists, using the theme's width.
        if is_staged or fs.conflicted:
            check_slot = Gtk.Box()
        else:
            chk = Gtk.CheckButton()
            self._unstaged_checks[fs.path] = chk
            check_slot = chk
        self._check_column.add_widget(check_slot)
        box.append(check_slot)

        badge = Gtk.Label(label=fs.status_label[:3].upper())
        badge.add_css_class("monospace")
        badge.set_width_chars(4)
        if fs.conflicted:
            badge.add_css_class("error")
        elif fs.untracked:
            badge.add_css_class("accent")
        elif is_staged:
            badge.add_css_class("success")
        else:
            badge.add_css_class("warning")
        box.append(badge)

        lbl = Gtk.Label(label=fs.path if not fs.orig_path else f"{fs.orig_path} → {fs.path}")
        lbl.set_xalign(0)
        lbl.set_hexpand(True)
        lbl.set_ellipsize(3)  # Pango.EllipsizeMode.END
        box.append(lbl)

        if fs.conflicted:
            compare = Gtk.Button(label="Compare", tooltip_text="Compare Ours and Theirs")
            compare.connect("clicked", lambda *_: self._unstaged_list.select_row(row))
            box.append(compare)
        elif is_staged:
            unstage_btn = Gtk.Button(icon_name="list-remove-symbolic", tooltip_text="Unstage file")
            unstage_btn.add_css_class("flat")
            unstage_btn.connect("clicked", lambda *_: self._unstage([fs.path]))
            box.append(unstage_btn)
        else:
            stage_btn = Gtk.Button(icon_name="list-add-symbolic", tooltip_text="Stage file")
            stage_btn.add_css_class("flat")
            stage_btn.connect("clicked", lambda *_: self._stage([fs.path]))
            box.append(stage_btn)

            discard_btn = Gtk.Button(icon_name="edit-undo-symbolic", tooltip_text="Discard changes")
            discard_btn.add_css_class("flat")
            discard_btn.connect("clicked", lambda *_: self._discard(fs))
            box.append(discard_btn)

        row.set_child(box)
        return row

    def _on_staged_selected(self, _lb: Gtk.ListBox, row: Gtk.ListBoxRow | None) -> None:
        if row is None:
            return
        self._unstaged_list.unselect_all()
        self._load_diff(row._file_status, staged=True)  # type: ignore[attr-defined]

    def _on_unstaged_selected(self, _lb: Gtk.ListBox, row: Gtk.ListBoxRow | None) -> None:
        if row is None:
            return
        self._staged_list.unselect_all()
        fs = row._file_status  # type: ignore[attr-defined]
        self._load_diff(fs, staged=False)

    def _load_diff(self, fs: git_backend.FileStatus, staged: bool) -> None:
        repo = self._get_repo()
        if not repo:
            return
        if fs.conflicted or (self._last_diff_target and self._last_diff_target[0].conflicted):
            self._diff_viewer.clear("Loading comparison…" if fs.conflicted else "Loading diff…")
        target = self._last_diff_target = (fs, staged)
        whole = self._diff_viewer.whole_file
        mode_tag = "Staged" if staged else ("Untracked" if fs.untracked else "Working Tree")
        title = f"{fs.path} ({mode_tag})"

        def show_preview(result):
            if target is not self._last_diff_target or repo != self._get_repo():
                return
            if isinstance(result, git_backend.ConflictComparison):
                self._diff_viewer.set_conflict(result, lambda strategy: self._resolve(repo, result, strategy))
            elif fs.conflicted:
                self._diff_viewer.clear(result)
            else:
                self._diff_viewer.set_diff(result, title)

        def worker():
            if fs.conflicted:
                try:
                    result = git_backend.get_conflict_comparison(repo, fs.path)
                except ValueError as exc:
                    result = str(exc)
            else:
                result = git_backend.get_diff(repo, fs.path, staged=staged, untracked=fs.untracked, whole_file=whole)
                if not result and staged and fs.index_status == "A":
                    result = git_backend.get_added_file_diff(repo, fs.path, staged=True, whole_file=whole)
            GLib.idle_add(show_preview, result)

        threading.Thread(target=worker, daemon=True).start()

    def _set_all_unstaged_checked(self, checked: bool) -> None:
        for chk in self._unstaged_checks.values():
            chk.set_active(checked)

    def _on_stage_selected(self, _btn: Gtk.Button) -> None:
        selected = [p for p, chk in self._unstaged_checks.items() if chk.get_active()]
        if selected:
            self._stage(selected)

    def _stage(self, paths: list[str]) -> None:
        repo = self._get_repo()
        if not repo:
            return
        self._manually_unstaged.difference_update(paths)
        res = git_backend.stage_files(repo, paths)
        if not res.ok:
            show_message(self._get_window(), "Stage Failed", res.output)
        self.refresh()

    def _unstage(self, paths: list[str]) -> None:
        repo = self._get_repo()
        if not repo:
            return
        self._manually_unstaged.update(paths)
        res = git_backend.unstage_files(repo, paths)
        if not res.ok:
            show_message(self._get_window(), "Unstage Failed", res.output)
        self.refresh()

    def _on_stage_all(self, _btn: Gtk.Button) -> None:
        repo = self._get_repo()
        if not repo:
            return
        self._manually_unstaged.clear()
        res = git_backend.stage_all(repo)
        if not res.ok:
            show_message(self._get_window(), "Stage All Failed", res.output)
        self.refresh()

    def _on_unstage_all(self, _btn: Gtk.Button) -> None:
        repo = self._get_repo()
        if not repo:
            return
        self._manually_unstaged.update(fs.path for fs in self._statuses if fs.staged)
        res = git_backend.unstage_all(repo)
        if not res.ok:
            show_message(self._get_window(), "Unstage All Failed", res.output)
        self.refresh()

    def _discard(self, fs: git_backend.FileStatus) -> None:
        repo = self._get_repo()
        if not repo:
            return
        action_desc = "Delete untracked file" if fs.untracked else "Discard working tree changes for"

        def confirmed():
            res = git_backend.discard_changes(repo, [fs.path], remove_untracked=fs.untracked)
            if not res.ok:
                show_message(self._get_window(), "Discard Failed", res.output)
            self.refresh()

        show_confirm(
            self._get_window(),
            "Discard Changes",
            f"{action_desc} '{fs.path}'? This cannot be undone.",
            confirm_label="Discard",
            destructive=True,
            on_confirm=confirmed,
        )

    def _resolve(self, repo: str, comparison: git_backend.ConflictComparison, strategy: str) -> None:
        path = comparison.path
        if strategy == "editor":
            try:
                data = git_backend.get_conflict_resolution_data(repo, comparison)
            except (ValueError, UnicodeDecodeError) as exc:
                show_message(self._get_window(), "Merge Editor Unavailable", str(exc))
                return
            ConflictResolutionWindow(
                self._get_window(),
                path,
                data,
                on_apply=lambda content: self._stage_editor_resolution(repo, comparison, content),
            ).present()
            return

        if strategy == "manual":
            action = "Mark Resolved"
            message = f"Stage your saved changes to ‘{path}’? Check that you removed all conflict markers."
        elif (comparison.ours if strategy == "ours" else comparison.theirs) is None:
            action = "Accept Deletion"
            message = f"Delete ‘{path}’ and stage its removal? Any edits to this file will be lost."
        else:
            action = f"Use {strategy.title()}"
            message = f"Replace the entire file ‘{path}’ with {strategy.title()} and stage it? Any edits will be lost."

        def confirmed():
            if repo != self._get_repo():
                return
            res = git_backend.resolve_conflict(repo, path, strategy, expected=comparison)
            if not res.ok:
                show_message(self._get_window(), "Resolve Failed", res.output)
                return
            self._last_diff_target = None
            self._diff_viewer.clear(f"Resolved {path}.")
            self.refresh()

        show_confirm(
            self._get_window(), "Resolve Conflict", message, confirm_label=action,
            destructive=strategy != "manual", on_confirm=confirmed,
        )

    def _stage_editor_resolution(
        self,
        repo: str,
        comparison: git_backend.ConflictComparison,
        content: str,
    ) -> bool:
        if repo != self._get_repo():
            return False
        res = git_backend.write_conflict_resolution(repo, comparison, content)
        if not res.ok:
            show_message(self._get_window(), "Resolve Failed", res.output)
            return False
        self._last_diff_target = None
        self._diff_viewer.clear(f"Resolved {comparison.path}.")
        self._on_repo_changed()
        return True

    def _on_continue_op(self, _btn: Gtk.Button) -> None:
        repo = self._get_repo()
        if not repo:
            return
        res = git_backend.rebase_continue(repo)
        if not res.ok:
            show_message(self._get_window(), "Rebase Continue", res.output)
        self._on_repo_changed()

    def _on_abort_op(self, _btn: Gtk.Button) -> None:
        repo = self._get_repo()
        if not repo:
            return
        summary = git_backend.get_repo_summary(repo)
        res = git_backend.rebase_abort(repo) if summary.state == "rebase" else git_backend.merge_abort(repo)
        if not res.ok:
            show_message(self._get_window(), "Abort Failed", res.output)
        self._on_repo_changed()

    def _on_amend_toggled(self, chk: Gtk.CheckButton) -> None:
        repo = self._get_repo()
        if not repo or not chk.get_active():
            return
        buf = self._msg_view.get_buffer()
        start, end = buf.get_bounds()
        if not buf.get_text(start, end, False).strip():
            last_msg = git_backend.get_last_commit_message(repo)
            if last_msg:
                buf.set_text(last_msg)

    def _do_commit(self, push_after: bool = False) -> None:
        repo = self._get_repo()
        if not repo:
            return
        buf = self._msg_view.get_buffer()
        start, end = buf.get_bounds()
        message = buf.get_text(start, end, False).strip()
        if not message:
            show_message(self._get_window(), "Commit Message Required", "Please enter a commit message.")
            return

        amend = self._amend_chk.get_active()
        signoff = self._signoff_chk.get_active()

        self._commit_btn.set_sensitive(False)
        self._commit_push_btn.set_sensitive(False)

        def worker():
            res = git_backend.commit(repo, message, amend=amend, signoff=signoff)
            push_res = None
            if res.ok and push_after:
                push_res = git_backend.push(repo)
            GLib.idle_add(self._finish_commit, res, push_res)

        threading.Thread(target=worker, daemon=True).start()

    def _finish_commit(self, res: git_backend.GitResult, push_res: git_backend.GitResult | None) -> None:
        self._commit_btn.set_sensitive(True)
        self._commit_push_btn.set_sensitive(True)
        if not res.ok:
            show_message(self._get_window(), "Commit Failed", res.output)
            return

        self._msg_view.get_buffer().set_text("")
        self._amend_chk.set_active(False)
        self._manually_unstaged.clear()

        if push_res is not None and not push_res.ok:
            show_message(self._get_window(), "Committed, but Push Failed", push_res.output)

        self._on_repo_changed()
