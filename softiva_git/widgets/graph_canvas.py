"""Cairo-drawn commit graph cell widget for TortoiseGit-style Show Log."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk

from ..git_backend import CommitInfo

LANE_COLORS = [
    (0.22, 0.55, 0.98),  # blue
    (0.18, 0.72, 0.42),  # green
    (0.90, 0.48, 0.16),  # orange
    (0.68, 0.36, 0.90),  # purple
    (0.88, 0.28, 0.36),  # red
    (0.14, 0.70, 0.75),  # teal
    (0.85, 0.68, 0.15),  # gold
]

LANE_WIDTH = 14
LEFT_PAD = 10


class GraphCell(Gtk.DrawingArea):
    """Draws the commit node and branch/merge curves for a single log row."""

    def __init__(self, commit: CommitInfo | None = None) -> None:
        super().__init__()
        self._commit = commit
        self.set_content_height(32)
        self.set_content_width(64)
        self.set_draw_func(self._on_draw)

    def set_commit(self, commit: CommitInfo) -> None:
        self._commit = commit
        max_lane = max(
            [commit.lane, *commit.in_lanes, *commit.out_lanes]
            + [e[0] for e in commit.edges]
            + [e[1] for e in commit.edges],
            default=0,
        )
        width = max(48, LEFT_PAD * 2 + (max_lane + 1) * LANE_WIDTH)
        self.set_content_width(width)
        self.queue_draw()

    def _lane_x(self, lane: int) -> float:
        return LEFT_PAD + lane * LANE_WIDTH + LANE_WIDTH / 2

    def _color(self, idx: int) -> tuple[float, float, float]:
        return LANE_COLORS[idx % len(LANE_COLORS)]

    def _on_draw(self, _area: Gtk.DrawingArea, cr, width: int, height: int) -> None:
        c = self._commit
        if c is None:
            return

        cy = height / 2.0
        cr.set_line_width(2.0)

        # Draw pass-through incoming lanes to center
        for lane in c.in_lanes:
            if lane == c.lane:
                continue
            r, g, b = self._color(lane)
            cr.set_source_rgb(r, g, b)
            x = self._lane_x(lane)
            cr.move_to(x, 0)
            cr.line_to(x, cy)
            cr.stroke()

        # Incoming line into current commit node
        if c.lane in c.in_lanes:
            r, g, b = self._color(c.lane)
            cr.set_source_rgb(r, g, b)
            x = self._lane_x(c.lane)
            cr.move_to(x, 0)
            cr.line_to(x, cy)
            cr.stroke()

        # Pass-through outgoing lanes from center to bottom
        for lane in c.out_lanes:
            if any(from_l == c.lane and to_l == lane for from_l, to_l, _ in c.edges):
                continue
            r, g, b = self._color(lane)
            cr.set_source_rgb(r, g, b)
            x = self._lane_x(lane)
            cr.move_to(x, cy)
            cr.line_to(x, height)
            cr.stroke()

        # Edges from this commit to its parents
        for from_l, to_l, color_idx in c.edges:
            r, g, b = self._color(color_idx)
            cr.set_source_rgb(r, g, b)
            x1 = self._lane_x(from_l)
            x2 = self._lane_x(to_l)
            cr.move_to(x1, cy)
            if from_l == to_l:
                cr.line_to(x2, height)
            else:
                cr.curve_to(x1, cy + height * 0.3, x2, cy + height * 0.2, x2, height)
            cr.stroke()

        # Commit node circle
        nx = self._lane_x(c.lane)
        r, g, b = self._color(c.lane)
        cr.set_source_rgb(r, g, b)
        cr.arc(nx, cy, 4.5, 0, 6.2831853)
        cr.fill()
        cr.set_source_rgb(1.0, 1.0, 1.0)
        cr.set_line_width(1.3)
        cr.arc(nx, cy, 4.5, 0, 6.2831853)
        cr.stroke()
