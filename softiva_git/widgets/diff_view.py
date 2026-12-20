"""Unified and Side-by-Side colored diff viewer widget."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk, Pango

from ..git_backend import parse_unified_diff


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

        # Header bar
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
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

        paned.set_start_child(left_scroll)
        paned.set_end_child(right_scroll)
        paned.set_position(420)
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

        buf = tv.get_buffer()
        buf.create_tag("add", background="rgba(46, 160, 67, 0.22)", foreground="#2da44e")
        buf.create_tag("del", background="rgba(248, 81, 73, 0.22)", foreground="#f85149")
        buf.create_tag("hunk", background="rgba(56, 139, 253, 0.16)", foreground="#58a6ff", weight=600)
        buf.create_tag("header", foreground="#8b949e", weight=700)
        buf.create_tag("lineno", foreground="#6e7681")
        buf.create_tag("empty", background="rgba(128, 128, 128, 0.10)")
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
        self._title_label.set_text(title)
        self._title_label.set_tooltip_text(title)
        self._diff_text = diff_text or ""
        self._render()

    def clear(self, placeholder: str = "Select a file to view diff.") -> None:
        self._title_label.set_text("Diff Preview")
        self._title_label.set_tooltip_text(None)
        self._diff_text = ""
        for tv in (self._unified_view, self._left_view, self._right_view):
            tv.get_buffer().set_text(placeholder)

    def _render(self) -> None:
        if not self._diff_text.strip():
            self.clear("No changes to display.")
            return

        if self._mode == "unified":
            self._render_unified()
        else:
            self._render_side_by_side()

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

    def _render_side_by_side(self) -> None:
        rows = parse_unified_diff(self._diff_text)
        lbuf = self._left_view.get_buffer()
        rbuf = self._right_view.get_buffer()
        lbuf.set_text("")
        rbuf.set_text("")
        lit = lbuf.get_start_iter()
        rit = rbuf.get_start_iter()

        for row in rows:
            lnum = f"{row.left_no:>4} │ " if row.left_no is not None else "     │ "
            rnum = f"{row.right_no:>4} │ " if row.right_no is not None else "     │ "

            lbuf.insert_with_tags_by_name(lit, lnum, "lineno")
            rbuf.insert_with_tags_by_name(rit, rnum, "lineno")

            l_tag = {"del": "del", "header": "hunk", "empty": "empty"}.get(row.left_kind)
            r_tag = {"add": "add", "header": "hunk", "empty": "empty"}.get(row.right_kind)

            l_text = row.left_text + "\n"
            r_text = row.right_text + "\n"

            if l_tag:
                lbuf.insert_with_tags_by_name(lit, l_text, l_tag)
            else:
                lbuf.insert(lit, l_text)

            if r_tag:
                rbuf.insert_with_tags_by_name(rit, r_text, r_tag)
            else:
                rbuf.insert(rit, r_text)
