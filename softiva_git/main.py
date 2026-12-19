"""Application entry point for Softiva Git (supports TortoiseGit-style CLI flags)."""

from __future__ import annotations

import argparse
import os
import sys

from .deps import ensure_dependencies


def _parse_cli(argv: list[str] | None = None):
    parser = argparse.ArgumentParser(
        prog="softiva-git",
        description="Softiva Git — TortoiseGit-inspired Git GUI for Linux",
    )
    parser.add_argument(
        "path",
        nargs="?",
        default=None,
        help="Path to repository or file inside a repository",
    )
    parser.add_argument(
        "-c",
        "--command",
        default="commit",
        choices=[
            "commit",
            "status",
            "diff",
            "log",
            "branches",
            "switch",
            "merge",
            "rebase",
            "sync",
            "pull",
            "push",
            "fetch",
            "stash",
            "blame",
            "clone",
            "init",
            "accounts",
        ],
        help="TortoiseGit-style initial view or dialog to open",
    )
    parser.add_argument(
        "--no-auto-install",
        action="store_true",
        help="Do not automatically install missing system packages",
    )
    return parser.parse_known_args(argv)


def main(argv: list[str] | None = None) -> int:
    args, remaining = _parse_cli(argv)

    if not ensure_dependencies(auto_install=not args.no_auto_install):
        return 1

    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import Adw, Gio

    from . import APP_ID
    from .config_store import ConfigStore
    from .ui.main_window import MainWindow

    class SoftivaGitApp(Adw.Application):
        def __init__(self, initial_repo: str | None = None, initial_command: str = "commit") -> None:
            super().__init__(
                application_id=APP_ID,
                flags=Gio.ApplicationFlags.NON_UNIQUE,
            )
            self._initial_repo = initial_repo
            self._initial_command = initial_command
            self._config = ConfigStore()
            self.connect("activate", self._on_activate)

        def _on_activate(self, _app: Adw.Application) -> None:
            cmd_map = {
                "commit": "commit",
                "status": "commit",
                "diff": "commit",
                "log": "log",
                "branches": "branches",
                "switch": "branches",
                "merge": "branches",
                "rebase": "branches",
                "sync": "sync",
                "pull": "sync",
                "push": "sync",
                "fetch": "sync",
                "stash": "stash",
                "blame": "blame",
            }
            view_name = cmd_map.get(self._initial_command, "commit")
            win = MainWindow(
                self,
                self._config,
                initial_repo=self._initial_repo,
                initial_view=view_name,
            )
            win.present()
            if self._initial_command == "clone":
                win.open_clone_dialog()
            elif self._initial_command == "init":
                win.open_init_dialog()
            elif self._initial_command == "accounts":
                win.open_accounts_dialog()

    repo_path = os.path.abspath(args.path) if args.path else None
    app = SoftivaGitApp(initial_repo=repo_path, initial_command=args.command)
    return app.run([sys.argv[0], *remaining])


if __name__ == "__main__":
    raise SystemExit(main())
