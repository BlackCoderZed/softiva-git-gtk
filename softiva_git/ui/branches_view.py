"""TortoiseGit-style Branches, Switch/Checkout, Merge, Rebase & Tags manager."""

from __future__ import annotations

import threading
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import GLib, Gtk

from .. import git_backend
from .dialogs import CreateBranchDialog, CreateTagDialog, show_confirm, show_message


class BranchesView(Gtk.Box):
    """Manage local/remote branches, switch, merge, rebase, and tags."""

    def __init__(
        self,
        get_repo: Callable[[], str | None],
        get_window: Callable[[], Gtk.Window],
        on_repo_changed: Callable[[], None],
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self._get_repo = get_repo
        self._get_window = get_window
        self._on_repo_changed = on_repo_changed

        # Top toolbar
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        bar.add_css_class("softiva-toolbar")
        bar.set_margin_start(8)
        bar.set_margin_end(8)
        bar.set_margin_top(6)

        new_branch_btn = Gtk.Button(label="Create Branch...")
        new_branch_btn.add_css_class("suggested-action")
        new_branch_btn.connect("clicked", self._on_new_branch)
        bar.append(new_branch_btn)

        new_tag_btn = Gtk.Button(label="Create Tag...")
        new_tag_btn.connect("clicked", self._on_new_tag)
        bar.append(new_tag_btn)

        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        bar.append(spacer)

        refresh_btn = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Refresh Branches & Tags")
        refresh_btn.connect("clicked", lambda *_: self.refresh())
        bar.append(refresh_btn)
        self.append(bar)

        paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        paned.set_vexpand(True)
        paned.set_hexpand(True)
        paned.set_position(660)

        # Left: Branches
        b_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        b_box.add_css_class("softiva-surface")
        b_box.set_margin_start(8)
        b_box.set_margin_bottom(8)
        b_hdr = Gtk.Label(label="Branches (Local & Remote)")
        b_hdr.set_xalign(0)
        b_hdr.add_css_class("heading")
        b_hdr.add_css_class("softiva-section-heading")
        b_box.append(b_hdr)

        self._branch_list = Gtk.ListBox()
        self._branch_list.set_selection_mode(Gtk.SelectionMode.NONE)
        self._branch_list.add_css_class("boxed-list")
        b_scroll = Gtk.ScrolledWindow()
        b_scroll.set_vexpand(True)
        b_scroll.set_child(self._branch_list)
        b_box.append(b_scroll)
        paned.set_start_child(b_box)

        # Right: Tags
        t_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        t_box.add_css_class("softiva-surface")
        t_box.set_margin_end(8)
        t_box.set_margin_bottom(8)
        t_hdr = Gtk.Label(label="Tags")
        t_hdr.set_xalign(0)
        t_hdr.add_css_class("heading")
        t_hdr.add_css_class("softiva-section-heading")
        t_box.append(t_hdr)

        self._tag_list = Gtk.ListBox()
        self._tag_list.set_selection_mode(Gtk.SelectionMode.NONE)
        self._tag_list.add_css_class("boxed-list")
        t_scroll = Gtk.ScrolledWindow()
        t_scroll.set_vexpand(True)
        t_scroll.set_child(self._tag_list)
        t_box.append(t_scroll)
        paned.set_end_child(t_box)

        self.append(paned)

    def refresh(self) -> None:
        repo = self._get_repo()
        if not repo:
            self._clear()
            return

        def worker():
            branches = git_backend.get_branches(repo)
            tags = git_backend.get_tags(repo)
            GLib.idle_add(self._populate, branches, tags)

        threading.Thread(target=worker, daemon=True).start()

    def _clear(self) -> None:
        for lb in (self._branch_list, self._tag_list):
            while child := lb.get_first_child():
                lb.remove(child)

    def _populate(self, branches: list[git_backend.BranchInfo], tags: list[git_backend.TagInfo]) -> None:
        self._clear()
        for b in branches:
            self._branch_list.append(self._make_branch_row(b))
        for t in tags:
            self._tag_list.append(self._make_tag_row(t))

    def _make_branch_row(self, b: git_backend.BranchInfo) -> Gtk.ListBoxRow:
        row = Gtk.ListBoxRow()
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        box.set_margin_start(10)
        box.set_margin_end(8)
        box.set_margin_top(6)
        box.set_margin_bottom(6)

        info_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        info_box.set_hexpand(True)

        top_line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        prefix = "● " if b.is_current else ""
        kind = "[Remote]" if b.is_remote else "[Local]"
        name_lbl = Gtk.Label(label=f"{prefix}{b.name}")
        name_lbl.set_xalign(0)
        if b.is_current:
            name_lbl.add_css_class("heading")
            name_lbl.add_css_class("accent")
        top_line.append(name_lbl)

        kind_lbl = Gtk.Label(label=kind)
        kind_lbl.add_css_class("dim-label")
        kind_lbl.add_css_class("caption")
        top_line.append(kind_lbl)

        if b.ahead or b.behind:
            ab_lbl = Gtk.Label(label=f"↑{b.ahead} ↓{b.behind}")
            ab_lbl.add_css_class("caption")
            top_line.append(ab_lbl)

        info_box.append(top_line)

        sub_lbl = Gtk.Label(label=f"{b.last_hash}  {b.last_subject}")
        sub_lbl.set_xalign(0)
        sub_lbl.set_ellipsize(3)
        sub_lbl.add_css_class("dim-label")
        sub_lbl.add_css_class("caption")
        info_box.append(sub_lbl)
        box.append(info_box)

        if not b.is_current:
            sw_btn = Gtk.Button(label="Switch")
            sw_btn.connect("clicked", lambda *_: self._checkout(b.name))
            box.append(sw_btn)

            merge_btn = Gtk.Button(label="Merge")
            merge_btn.connect("clicked", lambda *_: self._merge(b.name))
            box.append(merge_btn)

            rebase_btn = Gtk.Button(label="Rebase")
            rebase_btn.connect("clicked", lambda *_: self._rebase(b.name))
            box.append(rebase_btn)

            if not b.is_remote:
                del_btn = Gtk.Button(icon_name="user-trash-symbolic", tooltip_text="Delete Branch")
                del_btn.add_css_class("flat")
                del_btn.connect("clicked", lambda *_: self._delete_branch(b.name))
                box.append(del_btn)

        row.set_child(box)
        return row

    def _make_tag_row(self, t: git_backend.TagInfo) -> Gtk.ListBoxRow:
        row = Gtk.ListBoxRow()
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        box.set_margin_start(10)
        box.set_margin_end(8)
        box.set_margin_top(6)
        box.set_margin_bottom(6)

        info_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        info_box.set_hexpand(True)

        name_lbl = Gtk.Label(label=f"🏷 {t.name} ({t.target_hash})")
        name_lbl.set_xalign(0)
        name_lbl.add_css_class("heading")
        info_box.append(name_lbl)

        sub_lbl = Gtk.Label(label=f"{t.date_iso}  {t.subject}".strip())
        sub_lbl.set_xalign(0)
        sub_lbl.set_ellipsize(3)
        sub_lbl.add_css_class("dim-label")
        sub_lbl.add_css_class("caption")
        info_box.append(sub_lbl)
        box.append(info_box)

        co_btn = Gtk.Button(label="Checkout")
        co_btn.connect("clicked", lambda *_: self._checkout(t.name))
        box.append(co_btn)

        del_btn = Gtk.Button(icon_name="user-trash-symbolic", tooltip_text="Delete Tag")
        del_btn.add_css_class("flat")
        del_btn.connect("clicked", lambda *_: self._delete_tag(t.name))
        box.append(del_btn)

        row.set_child(box)
        return row

    def _on_new_branch(self, _btn: Gtk.Button) -> None:
        repo = self._get_repo()
        if repo:
            CreateBranchDialog(self._get_window(), repo, on_done=self._on_repo_changed).present()

    def _on_new_tag(self, _btn: Gtk.Button) -> None:
        repo = self._get_repo()
        if repo:
            CreateTagDialog(self._get_window(), repo, on_done=self._on_repo_changed).present()

    def _checkout(self, ref: str) -> None:
        repo = self._get_repo()
        if not repo:
            return
        res = git_backend.checkout_branch(repo, ref)
        if not res.ok:
            show_message(self._get_window(), "Switch / Checkout Failed", res.output)
        self._on_repo_changed()

    def _merge(self, branch: str) -> None:
        repo = self._get_repo()
        if not repo:
            return

        def do_it():
            res = git_backend.merge_branch(repo, branch)
            if not res.ok:
                show_message(self._get_window(), "Merge Result", res.output)
            self._on_repo_changed()

        show_confirm(
            self._get_window(),
            "Merge Branch",
            f"Merge '{branch}' into current branch?",
            confirm_label="Merge",
            on_confirm=do_it,
        )

    def _rebase(self, branch: str) -> None:
        repo = self._get_repo()
        if not repo:
            return

        def do_it():
            res = git_backend.rebase_branch(repo, branch)
            if not res.ok:
                show_message(self._get_window(), "Rebase Result", res.output)
            self._on_repo_changed()

        show_confirm(
            self._get_window(),
            "Rebase Current Branch",
            f"Rebase current branch onto '{branch}'?",
            confirm_label="Rebase",
            on_confirm=do_it,
        )

    def _delete_branch(self, name: str) -> None:
        repo = self._get_repo()
        if not repo:
            return

        def do_it():
            res = git_backend.delete_branch(repo, name, force=False)
            if not res.ok:
                show_confirm(
                    self._get_window(),
                    "Branch Not Fully Merged",
                    f"{res.output}\n\nForce delete '{name}' (-D)?",
                    confirm_label="Force Delete",
                    destructive=True,
                    on_confirm=lambda: self._force_delete_branch(repo, name),
                )
            else:
                self._on_repo_changed()

        show_confirm(
            self._get_window(),
            "Delete Branch",
            f"Delete local branch '{name}'?",
            confirm_label="Delete",
            destructive=True,
            on_confirm=do_it,
        )

    def _force_delete_branch(self, repo: str, name: str) -> None:
        res = git_backend.delete_branch(repo, name, force=True)
        if not res.ok:
            show_message(self._get_window(), "Delete Failed", res.output)
        self._on_repo_changed()

    def _delete_tag(self, name: str) -> None:
        repo = self._get_repo()
        if not repo:
            return

        def do_it():
            res = git_backend.delete_tag(repo, name)
            if not res.ok:
                show_message(self._get_window(), "Delete Tag Failed", res.output)
            self._on_repo_changed()

        show_confirm(
            self._get_window(),
            "Delete Tag",
            f"Delete tag '{name}'?",
            confirm_label="Delete",
            destructive=True,
            on_confirm=do_it,
        )
