"""Editable merge view for combining conflict changes."""

from __future__ import annotations

from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk

from ..git_backend import ConflictResolutionData


class ConflictResolutionWindow(Adw.Window):
    def __init__(
        self,
        parent: Gtk.Window,
        path: str,
        data: ConflictResolutionData,
        on_apply: Callable[[str], bool],
    ) -> None:
        super().__init__(transient_for=parent, modal=True, title=f"Resolve Conflict — {path}")
        self.set_default_size(1100, 760)
        self._on_apply = on_apply

        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(Adw.HeaderBar())

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        content.set_margin_start(12)
        content.set_margin_end(12)
        content.set_margin_top(10)
        content.set_margin_bottom(12)

        intro = Gtk.Label(
            label="Select lines from either side, combine conflict sections, or edit the merged result."
        )
        intro.set_xalign(0)
        intro.set_wrap(True)
        intro.add_css_class("dim-label")
        content.append(intro)

        sides = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        sides.set_vexpand(True)
        sides.set_position(540)
        sides.set_wide_handle(True)
        ours_pane, self._ours_view = self._source_pane("Ours — Current Branch", data.ours_text)
        theirs_pane, self._theirs_view = self._source_pane("Theirs — Incoming Branch", data.theirs_text)
        sides.set_start_child(ours_pane)
        sides.set_end_child(theirs_pane)
        content.append(sides)

        edit_actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        insert_ours = Gtk.Button(label="Insert Ours Selection")
        insert_ours.connect("clicked", lambda *_: self._insert_selection(self._ours_view))
        edit_actions.append(insert_ours)

        insert_theirs = Gtk.Button(label="Insert Theirs Selection")
        insert_theirs.connect("clicked", lambda *_: self._insert_selection(self._theirs_view))
        edit_actions.append(insert_theirs)

        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        edit_actions.append(spacer)

        ours_first = Gtk.Button(label="Combine Ours → Theirs")
        ours_first.set_tooltip_text("Combine both sides in this order within conflicting sections.")
        ours_first.connect("clicked", lambda *_: self._set_result(data.ours_first_text))
        edit_actions.append(ours_first)

        theirs_first = Gtk.Button(label="Combine Theirs → Ours")
        theirs_first.set_tooltip_text("Combine both sides in this order within conflicting sections.")
        theirs_first.connect("clicked", lambda *_: self._set_result(data.theirs_first_text))
        edit_actions.append(theirs_first)
        content.append(edit_actions)

        result_heading = Gtk.Label(label="Merged Result")
        result_heading.set_xalign(0)
        result_heading.add_css_class("heading")
        result_heading.add_css_class("softiva-section-heading")
        content.append(result_heading)

        self._result_view = Gtk.TextView()
        self._result_view.set_monospace(True)
        self._result_view.set_wrap_mode(Gtk.WrapMode.NONE)
        self._result_view.set_left_margin(8)
        self._result_view.set_right_margin(8)
        self._result_view.set_top_margin(8)
        self._result_view.set_bottom_margin(8)
        self._result_view.add_css_class("softiva-code-surface")
        self._result_view.get_buffer().set_text(data.ours_first_text)
        result_scroll = Gtk.ScrolledWindow()
        result_scroll.set_vexpand(True)
        result_scroll.set_min_content_height(220)
        result_scroll.add_css_class("softiva-surface")
        result_scroll.set_child(self._result_view)
        content.append(result_scroll)

        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._status = Gtk.Label(label="Edit the result, then stage it to mark this conflict resolved.")
        self._status.set_xalign(0)
        self._status.set_hexpand(True)
        self._status.add_css_class("dim-label")
        footer.append(self._status)

        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda *_: self.close())
        footer.append(cancel)

        apply = Gtk.Button(label="Stage Resolution")
        apply.add_css_class("suggested-action")
        apply.connect("clicked", self._on_stage)
        footer.append(apply)
        content.append(footer)

        toolbar.set_content(content)
        self.set_content(toolbar)

    @staticmethod
    def _source_pane(title: str, text: str) -> tuple[Gtk.Box, Gtk.TextView]:
        pane = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        pane.add_css_class("softiva-surface")
        heading = Gtk.Label(label=title)
        heading.set_xalign(0)
        heading.add_css_class("heading")
        pane.append(heading)

        view = Gtk.TextView()
        view.set_editable(False)
        view.set_cursor_visible(False)
        view.set_monospace(True)
        view.set_wrap_mode(Gtk.WrapMode.NONE)
        view.set_left_margin(8)
        view.set_right_margin(8)
        view.set_top_margin(8)
        view.set_bottom_margin(8)
        view.add_css_class("softiva-code-surface")
        view.get_buffer().set_text(text)

        scroll = Gtk.ScrolledWindow()
        scroll.set_vexpand(True)
        scroll.set_child(view)
        pane.append(scroll)
        return pane, view

    def _insert_selection(self, source: Gtk.TextView) -> None:
        source_buffer = source.get_buffer()
        bounds = source_buffer.get_selection_bounds()
        if not bounds:
            self._status.set_text("Select lines in the source pane first.")
            return
        text = source_buffer.get_text(bounds[0], bounds[1], True)
        result_buffer = self._result_view.get_buffer()
        result_buffer.insert(result_buffer.get_iter_at_mark(result_buffer.get_insert()), text)
        self._result_view.grab_focus()
        self._status.set_text("Selected lines inserted. Review the merged result before staging.")

    def _set_result(self, text: str) -> None:
        self._result_view.get_buffer().set_text(text)
        self._status.set_text("Review or edit the merged result before staging.")

    def _on_stage(self, _button: Gtk.Button) -> None:
        buffer = self._result_view.get_buffer()
        start, end = buffer.get_bounds()
        content = buffer.get_text(start, end, True)
        if self._on_apply(content):
            self.close()
