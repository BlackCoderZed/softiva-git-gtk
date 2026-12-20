"""Unified and Side-by-Side colored diff viewer widget."""

from __future__ import annotations

from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk, Pango

from ..git_backend import ConflictComparison, SideBySideRow, parse_unified_diff


class DiffViewer(Gtk.Box):
    """Displays git diffs in Unified or Side-by-Side mode."""

    def __init__(
        self,
        initial_mode: str = "unified",
        initial_whole_file: bool = True,
        on_mode_changed=None,
        on_whole_file_changed=None,
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self._diff_text = ""
        self._mode = initial_mode if initial_mode in ("unified", "side_by_side") else "unified"
        self._whole_file = bool(initial_whole_file)
        self._on_mode_changed = on_mode_changed
        self._on_whole_file_changed = on_whole_file_changed
        self._resolve: Callable[[str], None] | None = None

        # Header bar
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        bar.add_css_class("softiva-toolbar")
        bar.set_margin_start(6)
        bar.set_margin_end(6)
        bar.set_margin_top(4)

        self._title_label = Gtk.Label(label="Diff Preview")
        self._title_label.set_xalign(0)
        self._title_label.set_hexpand(True)
        self._title_label.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        self._title_label.add_css_class("heading")
        bar.append(self._title_label)

        self._btn_whole = Gtk.ToggleButton(
            label="Whole File",
            tooltip_text="Show full file context instead of 3-line hunks",
        )
        self._btn_whole.set_active(self._whole_file)
        self._btn_whole.connect("toggled", self._on_whole_toggled)
        bar.append(self._btn_whole)

        self._btn_unified = Gtk.ToggleButton(label="Unified")
        self._btn_side = Gtk.ToggleButton(label="Side-by-Side")
        self._btn_side.set_group(self._btn_unified)

        if self._mode == "unified":
            self._btn_unified.set_active(True)
        else:
            self._btn_side.set_active(True)

        self._btn_unified.connect("toggled", self._on_toggle)
        self._btn_side.connect("toggled", self._on_toggle)

        mode_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        mode_box.add_css_class("linked")
        mode_box.append(self._btn_unified)
        mode_box.append(self._btn_side)
        bar.append(mode_box)
        self._mode_box = mode_box
        self._manual = Gtk.Button(label="Mark Resolved", tooltip_text="Stage the file you edited on disk")
        self._manual.connect("clicked", self._on_resolve, "manual")
        self._manual.set_visible(False)
        bar.append(self._manual)
        self._merge_editor = Gtk.Button(label="Open Merge Editor")
        self._merge_editor.set_tooltip_text("Combine or edit lines from both sides")
        self._merge_editor.connect("clicked", self._on_resolve, "editor")
        self._merge_editor.set_visible(False)
        bar.append(self._merge_editor)
        self.append(bar)

        # Stack for unified vs side-by-side
        self._stack = Gtk.Stack()
        self._stack.set_vexpand(True)
        self._stack.set_hexpand(True)

        # Unified TextView
        self._unified_view = self._make_text_view()
        unified_scroll = Gtk.ScrolledWindow()
        unified_scroll.set_child(self._unified_view)
        unified_scroll.set_vexpand(True)
        unified_scroll.set_hexpand(True)
        self._stack.add_named(unified_scroll, "unified")

        # Side-by-side Paned
        paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        paned.set_wide_handle(True)
        paned.set_vexpand(True)
        paned.set_hexpand(True)

        self._left_view = self._make_text_view()
        self._right_view = self._make_text_view()

        left_scroll = Gtk.ScrolledWindow()
        left_scroll.set_child(self._left_view)
        left_scroll.set_vexpand(True)
        left_scroll.set_hexpand(True)

        right_scroll = Gtk.ScrolledWindow()
        right_scroll.set_child(self._right_view)
        right_scroll.set_vexpand(True)
        right_scroll.set_hexpand(True)

        # Synchronize vertical scrolling between left and right panes
        vadj_left = left_scroll.get_vadjustment()
        vadj_right = right_scroll.get_vadjustment()
        self._syncing_scroll = False

        def sync_l(adj):
            if not self._syncing_scroll:
                self._syncing_scroll = True
                vadj_right.set_value(adj.get_value())
                self._syncing_scroll = False

        def sync_r(adj):
            if not self._syncing_scroll:
                self._syncing_scroll = True
                vadj_left.set_value(adj.get_value())
                self._syncing_scroll = False

        vadj_left.connect("value-changed", sync_l)
        vadj_right.connect("value-changed", sync_r)

        self._side_headers = []
        self._side_buttons = []
        header_width = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)
        for name, scroll in (("Ours", left_scroll), ("Theirs", right_scroll)):
            column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            header = Gtk.Box(spacing=6, margin_start=8, margin_end=8)
            label = Gtk.Label(label=name, xalign=0, hexpand=True)
            label.add_css_class("heading")
            header.append(label)
            button = Gtk.Button()
            button.connect("clicked", self._on_resolve, name.lower())
            header.append(button)
            header_width.add_widget(header)
            header.set_visible(False)
            self._side_headers.append(header)
            self._side_buttons.append(button)
            column.append(header)
            column.append(scroll)
            if name == "Ours":
                paned.set_start_child(column)
            else:
                paned.set_end_child(column)
        self._paned = paned
        self._stack.add_named(paned, "side_by_side")

        self.append(self._stack)
        self._stack.set_visible_child_name(self._mode)

    def _make_text_view(self) -> Gtk.TextView:
        tv = Gtk.TextView()
        tv.set_editable(False)
        tv.set_cursor_visible(False)
        tv.set_monospace(True)
        tv.set_left_margin(8)
        tv.set_right_margin(8)
        tv.set_top_margin(6)
        tv.set_bottom_margin(6)
        tv.set_wrap_mode(Gtk.WrapMode.NONE)
        tv.add_css_class("softiva-code-surface")

        buf = tv.get_buffer()
        buf.create_tag("add", background="rgba(46, 160, 67, 0.22)", foreground="#2da44e")
        buf.create_tag("del", background="rgba(248, 81, 73, 0.22)", foreground="#f85149")
        buf.create_tag("hunk", background="rgba(56, 139, 253, 0.16)", foreground="#58a6ff", weight=600)
        buf.create_tag("header", foreground="#8b949e", weight=700)
        buf.create_tag("lineno", foreground="#6e7681")
        buf.create_tag("empty", background="rgba(128, 128, 128, 0.10)")
        buf.create_tag("ours", paragraph_background="rgba(248, 81, 73, 0.20)")
        buf.create_tag("theirs", paragraph_background="rgba(46, 160, 67, 0.20)")
        return tv

    @property
    def whole_file(self) -> bool:
        return self._whole_file

    def _on_whole_toggled(self, btn: Gtk.ToggleButton) -> None:
        self._whole_file = btn.get_active()
        if self._on_whole_file_changed:
            self._on_whole_file_changed(self._whole_file)

    def _on_toggle(self, _btn: Gtk.ToggleButton) -> None:
        new_mode = "side_by_side" if self._btn_side.get_active() else "unified"
        if new_mode == self._mode:
            return
        self._mode = new_mode
        self._stack.set_visible_child_name(self._mode)
        self._render()
        if self._on_mode_changed:
            self._on_mode_changed(self._mode)

    def set_diff(self, diff_text: str, title: str = "Diff Preview") -> None:
        self._set_conflict_mode(None)
        self._title_label.set_text(title)
        self._title_label.set_tooltip_text(title)
        self._diff_text = diff_text or ""
        self._render()

    def clear(self, placeholder: str = "Select a file to view diff.") -> None:
        self._set_conflict_mode(None)
        self._title_label.set_text("Diff Preview")
        self._title_label.set_tooltip_text(None)
        self._diff_text = ""
        for tv in (self._unified_view, self._left_view, self._right_view):
            tv.get_buffer().set_text(placeholder)

    def _on_resolve(self, _button: Gtk.Button, strategy: str) -> None:
        if self._resolve:
            self._resolve(strategy)

    def _set_conflict_mode(
        self,
        resolve: Callable[[str], None] | None,
        can_combine: bool = False,
    ) -> None:
        self._resolve = resolve
        active = resolve is not None
        self._manual.set_visible(active)
        self._merge_editor.set_visible(active and can_combine)
        self._btn_whole.set_visible(not active)
        self._mode_box.set_visible(not active)
        for header in self._side_headers:
            header.set_visible(active)
        self._paned.set_shrink_start_child(not active)
        self._paned.set_shrink_end_child(not active)
        self._stack.set_visible_child_name("side_by_side" if active else self._mode)

    def set_conflict(self, comparison: ConflictComparison, resolve: Callable[[str], None]) -> None:
        self._diff_text = ""
        self._title_label.set_text(f"Conflict · {comparison.path}")
        self._title_label.set_tooltip_text(comparison.path)
        versions = (comparison.ours, comparison.theirs)
        for button, side, version in zip(self._side_buttons, ("Ours", "Theirs"), versions):
            button.set_label(f"Use {side}" if version else "Accept Deletion")
            button.set_sensitive(version is None or version.mode != "160000")
        self._set_conflict_mode(resolve, can_combine=comparison.can_combine)
        self._render_side_by_side(comparison.rows)
        first_change = next((i for i, row in enumerate(comparison.rows) if row.left_kind != "context"), 0)
        for view in (self._left_view, self._right_view):
            buf = view.get_buffer()
            _, start = buf.get_iter_at_line(first_change)
            buf.place_cursor(start)
            view.scroll_to_mark(buf.get_insert(), 0, True, 0, 0.3)

    def _render(self) -> None:
        if not self._diff_text.strip():
            self.clear("No changes to display.")
            return

        if self._mode == "unified":
            self._render_unified()
        else:
            self._render_side_by_side(parse_unified_diff(self._diff_text))

    def _render_unified(self) -> None:
        buf = self._unified_view.get_buffer()
        buf.set_text("")
        it = buf.get_start_iter()
        for line in self._diff_text.splitlines(keepends=True):
            tag = None
            if line.startswith(("diff --git", "index ", "--- ", "+++ ", "new file ", "deleted file ")):
                tag = "header"
            elif line.startswith("@@"):
                tag = "hunk"
            elif line.startswith("+"):
                tag = "add"
            elif line.startswith("-"):
                tag = "del"
            if tag:
                buf.insert_with_tags_by_name(it, line, tag)
            else:
                buf.insert(it, line)

    def _render_side_by_side(self, rows: list[SideBySideRow]) -> None:
        lbuf = self._left_view.get_buffer()
        rbuf = self._right_view.get_buffer()
        lbuf.set_text("")
        rbuf.set_text("")
        lit = lbuf.get_start_iter()
        rit = rbuf.get_start_iter()
        left_tags = {"del": "ours" if self._resolve else "del", "header": "hunk", "empty": "empty"}
        right_tags = {"add": "theirs" if self._resolve else "add", "header": "hunk", "empty": "empty"}

        for row in rows:
            lnum = f"{row.left_no:>4} │ " if row.left_no is not None else "     │ "
            rnum = f"{row.right_no:>4} │ " if row.right_no is not None else "     │ "

            l_tag = left_tags.get(row.left_kind)
            r_tag = right_tags.get(row.right_kind)

            for buf, it, number, text, tag in (
                (lbuf, lit, lnum, row.left_text, l_tag),
                (rbuf, rit, rnum, row.right_text, r_tag),
            ):
                if tag in ("ours", "theirs"):
                    buf.insert_with_tags_by_name(it, number, "lineno", tag)
                else:
                    buf.insert_with_tags_by_name(it, number, "lineno")
                if tag:
                    buf.insert_with_tags_by_name(it, text + "\n", tag)
                else:
                    buf.insert(it, text + "\n")
