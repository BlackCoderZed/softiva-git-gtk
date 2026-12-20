"""Main Adwaita application window for Softiva Git."""

from __future__ import annotations

from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, Gtk

from .. import APP_ID, APP_NAME, git_backend
from ..config_store import ConfigStore
from .accounts_dialog import AccountsDialog
from .blame_view import BlameView
from .branches_view import BranchesView
from .commit_view import CommitView
from .dialogs import CloneDialog, InitRepoDialog, show_message
from .log_view import LogView
from .stash_view import StashView
from .sync_view import SyncView


class MainWindow(Adw.ApplicationWindow):
    def __init__(
        self,
        app: Adw.Application,
        config: ConfigStore,
        initial_repo: str | None = None,
        initial_view: str = "commit",
    ) -> None:
        super().__init__(application=app, title=APP_NAME)
        self._config = config
        self._repo_path: str | None = None

        # Register bundled icon path so window icon works even before running install.sh
        icons_dir = Path(__file__).resolve().parent.parent.parent / "integration" / "icons"
        display = Gdk.Display.get_default()
        if display is not None:
            if icons_dir.is_dir():
                Gtk.IconTheme.get_for_display(display).add_search_path(str(icons_dir))
            stylesheet = Path(__file__).with_name("style.css")
            if stylesheet.is_file():
                self._style_provider = Gtk.CssProvider()
                self._style_provider.load_from_path(str(stylesheet))
                Gtk.StyleContext.add_provider_for_display(
                    display,
                    self._style_provider,
                    Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
                )
        self.set_icon_name(APP_ID)

        w, h = config.get_window_size()
        self.set_default_size(w, h)
        self.connect("close-request", self._on_close)

        toolbar_view = Adw.ToolbarView()

        # HeaderBar with repo menu, ViewSwitcher, and quick actions
        header = Adw.HeaderBar()

        self._repo_btn = Gtk.MenuButton()
        self._repo_btn_label = Gtk.Label(label="Open Repository")
        self._repo_btn_label.set_ellipsize(3)
        self._repo_btn.set_child(self._repo_btn_label)
        self._repo_popover = Gtk.Popover()
        self._repo_btn.set_popover(self._repo_popover)
        header.pack_start(self._repo_btn)

        self._view_stack = Adw.ViewStack()
        self._view_stack.connect("notify::visible-child-name", self._on_tab_changed)

        switcher = Adw.ViewSwitcher()
        switcher.set_stack(self._view_stack)
        switcher.set_policy(Adw.ViewSwitcherPolicy.WIDE)
        header.set_title_widget(switcher)

        refresh_btn = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Refresh All (F5)")
        refresh_btn.connect("clicked", lambda *_: self.refresh_all())
        header.pack_end(refresh_btn)

        accounts_btn = Gtk.Button(
            icon_name="avatar-default-symbolic",
            tooltip_text="Accounts & Sign-In (Git / GitHub / GitLab / Private GitLab)",
        )
        accounts_btn.connect("clicked", lambda *_: self.open_accounts_dialog())
        header.pack_end(accounts_btn)

        clone_btn = Gtk.Button(icon_name="folder-download-symbolic", tooltip_text="Clone Repository")
        clone_btn.connect("clicked", lambda *_: self.open_clone_dialog())
        header.pack_end(clone_btn)

        toolbar_view.add_top_bar(header)

        # Build views
        self._commit_view = CommitView(
            config=self._config,
            get_repo=self.get_repo,
            get_window=lambda: self,
            on_repo_changed=self.refresh_all,
        )
        self._log_view = LogView(
            config=self._config,
            get_repo=self.get_repo,
            get_window=lambda: self,
            on_repo_changed=self.refresh_all,
        )
        self._branches_view = BranchesView(
            get_repo=self.get_repo,
            get_window=lambda: self,
            on_repo_changed=self.refresh_all,
        )
        self._sync_view = SyncView(
            get_repo=self.get_repo,
            get_window=lambda: self,
            on_repo_changed=self.refresh_all,
        )
        self._stash_view = StashView(
            config=self._config,
            get_repo=self.get_repo,
            get_window=lambda: self,
            on_repo_changed=self.refresh_all,
        )
        self._blame_view = BlameView(get_repo=self.get_repo)

        self._add_tab(self._commit_view, "commit", "Commit", "document-edit-symbolic")
        self._add_tab(self._log_view, "log", "Show Log", "view-list-symbolic")
        self._add_tab(self._branches_view, "branches", "Branches", "git-branch-symbolic")
        self._add_tab(self._sync_view, "sync", "Sync", "emblem-synchronizing-symbolic")
        self._add_tab(self._stash_view, "stash", "Stash", "folder-templates-symbolic")
        self._add_tab(self._blame_view, "blame", "Blame", "text-x-generic-symbolic")

        # Bottom status bar
        self._status_bar = Gtk.Label(label="No repository open")
        self._status_bar.set_xalign(0)
        self._status_bar.add_css_class("dim-label")
        self._status_bar.add_css_class("caption")
        self._status_bar.add_css_class("softiva-status")
        self._status_bar.set_margin_start(12)
        self._status_bar.set_margin_end(12)
        self._status_bar.set_margin_top(4)
        self._status_bar.set_margin_bottom(6)

        main_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        main_box.append(self._view_stack)
        main_box.append(Gtk.Separator())
        main_box.append(self._status_bar)

        toolbar_view.set_content(main_box)
        self.set_content(toolbar_view)

        # Load initial repo
        target = initial_repo or self._config.last_repo
        if target:
            self.open_repository(target)
        else:
            self._rebuild_repo_menu()

        if initial_view in ("commit", "log", "branches", "sync", "stash", "blame"):
            self._view_stack.set_visible_child_name(initial_view)

    def _add_tab(self, widget: Gtk.Widget, name: str, title: str, icon_name: str) -> None:
        page = self._view_stack.add_titled(widget, name, title)
        page.set_icon_name(icon_name)

    def get_repo(self) -> str | None:
        return self._repo_path

    def open_repository(self, path: str) -> None:
        root = git_backend.find_repo_root(path)
        if not root:
            show_message(self, "Not a Git Repository", f"'{path}' is not inside a Git repository.")
            return
        self._repo_path = root
        self._config.add_recent_repo(root)
        self.refresh_all()

    def refresh_all(self) -> None:
        self._rebuild_repo_menu()
        if not self._repo_path:
            self._repo_btn_label.set_text("Open Repository")
            self._status_bar.set_text("No repository open — click Open Repository or Clone")
            return

        summary = git_backend.get_repo_summary(self._repo_path)
        ab = ""
        if summary.ahead or summary.behind:
            ab = f" (↑{summary.ahead} ↓{summary.behind})"
        self._repo_btn_label.set_text(f"{summary.name}  [{summary.branch}{ab}]")
        self.set_title(f"{summary.name} ({summary.branch}) — {APP_NAME}")
        self._status_bar.set_text(
            f"Repo: {summary.root}  |  Branch: {summary.branch}{ab}  |  State: {summary.state}  |  User: {summary.user_name} <{summary.user_email}>"
        )

        self._commit_view.refresh()
        self._log_view.refresh()
        self._branches_view.refresh()
        self._sync_view.refresh()
        self._stash_view.refresh()
        self._blame_view.refresh()

    def _on_tab_changed(self, _stack: Adw.ViewStack, _pspec) -> None:
        name = self._view_stack.get_visible_child_name()
        if name == "commit":
            self._commit_view.refresh()
        elif name == "log":
            self._log_view.refresh()
        elif name == "branches":
            self._branches_view.refresh()
        elif name == "sync":
            self._sync_view.refresh()
        elif name == "stash":
            self._stash_view.refresh()

    def _rebuild_repo_menu(self) -> None:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.set_margin_start(8)
        box.set_margin_end(8)
        box.set_margin_top(8)
        box.set_margin_bottom(8)
        box.set_size_request(280, -1)

        open_btn = Gtk.Button(label="Open Local Repository...")
        open_btn.connect("clicked", self._on_open_folder)
        box.append(open_btn)

        clone_btn = Gtk.Button(label="Clone Repository...")
        clone_btn.connect("clicked", lambda *_: (self._repo_popover.popdown(), self.open_clone_dialog()))
        box.append(clone_btn)

        init_btn = Gtk.Button(label="Create Repository Here (git init)...")
        init_btn.connect("clicked", lambda *_: (self._repo_popover.popdown(), self.open_init_dialog()))
        box.append(init_btn)

        recent = self._config.recent_repos
        if recent:
            box.append(Gtk.Separator())
            hdr = Gtk.Label(label="Recent Repositories")
            hdr.set_xalign(0)
            hdr.add_css_class("dim-label")
            hdr.add_css_class("caption")
            box.append(hdr)

            for r in recent:
                btn = Gtk.Button(label=r)
                btn.add_css_class("flat")
                btn.get_child().set_xalign(0)
                btn.get_child().set_ellipsize(2)  # MIDDLE
                btn.connect("clicked", lambda _b, path=r: (self._repo_popover.popdown(), self.open_repository(path)))
                box.append(btn)

        self._repo_popover.set_child(box)

    def _on_open_folder(self, _btn: Gtk.Button) -> None:
        self._repo_popover.popdown()
        fd = Gtk.FileDialog(title="Open Git Repository Folder")
        fd.select_folder(self, None, self._on_folder_chosen)

    def _on_folder_chosen(self, fd: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
        try:
            folder = fd.select_folder_finish(res)
            if folder:
                self.open_repository(folder.get_path())
        except Exception:
            pass

    def open_clone_dialog(self) -> None:
        CloneDialog(self, on_cloned=self.open_repository).present()

    def open_init_dialog(self) -> None:
        InitRepoDialog(self, on_initialized=self.open_repository).present()

    def open_accounts_dialog(self) -> None:
        AccountsDialog(self, on_changed=self.refresh_all).present()

    def _on_close(self, _win: Gtk.Window) -> bool:
        w = self.get_width()
        h = self.get_height()
        if w > 0 and h > 0:
            self._config.set_window_size(w, h)
        return False
