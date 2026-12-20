"""TortoiseGit-style Blame / Annotate viewer."""

from __future__ import annotations

import threading
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk

from .. import git_backend


class BlameView(Gtk.Box):
    """File picker and line-by-line git blame annotation viewer."""

    def __init__(self, get_repo: Callable[[], str | None]) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self._get_repo = get_repo
        self._all_files: list[str] = []

        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        bar.add_css_class("softiva-toolbar")
        bar.set_margin_start(8)
        bar.set_margin_end(8)
        bar.set_margin_top(6)

        self._filter_entry = Gtk.SearchEntry(placeholder_text="Filter tracked files for blame...")
        self._filter_entry.set_hexpand(True)
        self._filter_entry.connect("search-changed", lambda *_: self._filter_files())
        bar.append(self._filter_entry)

        refresh_btn = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Refresh File List")
        refresh_btn.connect("clicked", lambda *_: self.refresh())
        bar.append(refresh_btn)
        self.append(bar)

        paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        paned.set_vexpand(True)
        paned.set_position(300)

        self._file_list = Gtk.ListBox()
        self._file_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self._file_list.add_css_class("boxed-list")
        self._file_list.connect("row-selected", self._on_file_selected)
        f_scroll = Gtk.ScrolledWindow()
        f_scroll.add_css_class("softiva-surface")
        f_scroll.set_margin_start(8)
        f_scroll.set_margin_bottom(8)
        f_scroll.set_child(self._file_list)
        paned.set_start_child(f_scroll)

        self._blame_tv = Gtk.TextView()
        self._blame_tv.set_editable(False)
        self._blame_tv.set_cursor_visible(False)
        self._blame_tv.set_monospace(True)
        self._blame_tv.set_left_margin(8)
        self._blame_tv.set_top_margin(6)
        self._blame_tv.set_wrap_mode(Gtk.WrapMode.NONE)
        self._blame_tv.add_css_class("softiva-code-surface")

        buf = self._blame_tv.get_buffer()
        buf.create_tag("meta", foreground="#58a6ff")
        buf.create_tag("lineno", foreground="#8b949e")

        b_scroll = Gtk.ScrolledWindow()
        b_scroll.add_css_class("softiva-surface")
        b_scroll.set_margin_end(8)
        b_scroll.set_margin_bottom(8)
        b_scroll.set_child(self._blame_tv)
        paned.set_end_child(b_scroll)

        self.append(paned)

    def refresh(self) -> None:
        repo = self._get_repo()
        self._blame_tv.get_buffer().set_text("Select a tracked file to view git blame.")
        if not repo:
            self._all_files = []
            self._filter_files()
            return
        self._all_files = git_backend.list_tracked_files(repo)
        self._filter_files()

    def _filter_files(self) -> None:
        while child := self._file_list.get_first_child():
            self._file_list.remove(child)
        q = self._filter_entry.get_text().strip().lower()
        shown = [f for f in self._all_files if q in f.lower()][:500]
        for path in shown:
            row = Gtk.ListBoxRow()
            row._file_path = path  # type: ignore[attr-defined]
            lbl = Gtk.Label(label=path)
            lbl.set_xalign(0)
            lbl.set_ellipsize(3)
            lbl.set_margin_start(8)
            lbl.set_margin_end(8)
            lbl.set_margin_top(4)
            lbl.set_margin_bottom(4)
            row.set_child(lbl)
            self._file_list.append(row)

    def _on_file_selected(self, _lb: Gtk.ListBox, row: Gtk.ListBoxRow | None) -> None:
        if row is None:
            return
        repo = self._get_repo()
        if not repo:
            return
        path = row._file_path  # type: ignore[attr-defined]

        def worker():
            lines = git_backend.get_blame(repo, path)
            GLib.idle_add(self._render_blame, path, lines)

        threading.Thread(target=worker, daemon=True).start()

    def _render_blame(self, path: str, lines: list[git_backend.BlameLine]) -> None:
        buf = self._blame_tv.get_buffer()
        buf.set_text("")
        if not lines:
            buf.set_text(f"No blame data for {path}")
            return
        it = buf.get_start_iter()
        for bl in lines:
            author = bl.author[:14].ljust(14)
            meta = f"{bl.short_hash}  {author}  {bl.date}  "
            lno = f"{bl.line_no:>5} │ "
            buf.insert_with_tags_by_name(it, meta, "meta")
            buf.insert_with_tags_by_name(it, lno, "lineno")
            buf.insert(it, bl.content + "\n")
