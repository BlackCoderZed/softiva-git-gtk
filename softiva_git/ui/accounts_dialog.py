"""Accounts & Sign-In dialog for Git, GitHub, GitLab, and GitLab (Private)."""

from __future__ import annotations

import threading
import uuid
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk

from .. import git_backend
from ..accounts import (
    Account,
    AccountStore,
    VerifyResult,
    normalize_host_and_base_url,
    verify_github_token,
    verify_gitlab_token,
)
from .dialogs import show_confirm, show_message


class AccountsDialog(Adw.Window):
    """Manage Git identity and Git / GitHub / GitLab / Private GitLab sign-ins."""

    def __init__(
        self,
        parent: Gtk.Window,
        on_changed: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(transient_for=parent, modal=True, title="Accounts & Git Sign-In")
        self.set_default_size(620, 660)
        self._store = AccountStore()
        self._on_changed = on_changed

        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(Adw.HeaderBar())

        scroll = Gtk.ScrolledWindow()
        scroll.set_vexpand(True)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        content.set_margin_start(18)
        content.set_margin_end(18)
        content.set_margin_top(12)
        content.set_margin_bottom(18)

        # 1. Global Git Identity
        id_group = Adw.PreferencesGroup(
            title="Git Global Identity",
            description="Used for commits across repositories when no repo-local identity is set.",
        )
        uname, uemail = git_backend.get_global_identity()

        self._git_name_row = Adw.EntryRow(title="User Name (user.name)")
        self._git_name_row.set_text(uname)
        id_group.add(self._git_name_row)

        self._git_email_row = Adw.EntryRow(title="User Email (user.email)")
        self._git_email_row.set_text(uemail)
        id_group.add(self._git_email_row)

        save_id_btn = Gtk.Button(label="Save Git Identity")
        save_id_btn.set_halign(Gtk.Align.END)
        save_id_btn.set_margin_top(6)
        save_id_btn.connect("clicked", self._on_save_identity)
        id_group.add(save_id_btn)
        content.append(id_group)

        # 2. Signed-In Accounts List
        self._accounts_group = Adw.PreferencesGroup(
            title="Signed-In Accounts",
            description="Credentials are used automatically for Clone, Fetch, Pull, and Push.",
        )
        self._accounts_list = Gtk.ListBox()
        self._accounts_list.set_selection_mode(Gtk.SelectionMode.NONE)
        self._accounts_list.add_css_class("boxed-list")
        self._accounts_group.add(self._accounts_list)
        content.append(self._accounts_group)

        # 3. Add / Sign In Form
        add_group = Adw.PreferencesGroup(
            title="Add Account / Sign In",
            description="Choose GitHub, GitLab, GitLab (Private), or Generic Git HTTPS credentials.",
        )

        # Provider toggle buttons
        provider_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        provider_box.add_css_class("linked")
        provider_box.set_margin_bottom(8)

        self._provider_btns: dict[str, Gtk.ToggleButton] = {}
        first_btn: Gtk.ToggleButton | None = None
        for key, title in (
            ("github", "GitHub"),
            ("gitlab", "GitLab"),
            ("gitlab_private", "GitLab (Private)"),
            ("git", "Git (Generic)"),
        ):
            btn = Gtk.ToggleButton(label=title)
            btn.set_hexpand(True)
            if first_btn is None:
                first_btn = btn
                btn.set_active(True)
            else:
                btn.set_group(first_btn)
            btn.connect("toggled", self._on_provider_toggled, key)
            provider_box.append(btn)
            self._provider_btns[key] = btn

        add_group.add(provider_box)

        self._host_row = Adw.EntryRow(title="Server URL / Host (e.g. https://gitlab.company.com)")
        add_group.add(self._host_row)

        self._label_row = Adw.EntryRow(title="Account Label (optional)")
        add_group.add(self._label_row)

        self._user_row = Adw.EntryRow(title="Username")
        add_group.add(self._user_row)

        self._token_row = Adw.PasswordEntryRow(title="Personal Access Token / Password")
        add_group.add(self._token_row)

        self._ssl_row = Adw.SwitchRow(title="Verify SSL Certificate")
        self._ssl_row.set_active(True)
        add_group.add(self._ssl_row)

        self._hint_label = Gtk.Label(label="")
        self._hint_label.set_xalign(0)
        self._hint_label.set_wrap(True)
        self._hint_label.add_css_class("dim-label")
        self._hint_label.add_css_class("caption")
        self._hint_label.set_margin_top(6)
        add_group.add(self._hint_label)

        action_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        action_box.set_margin_top(8)
        self._spinner = Gtk.Spinner()
        action_box.append(self._spinner)

        self._signin_btn = Gtk.Button(label="Verify & Sign In")
        self._signin_btn.add_css_class("suggested-action")
        self._signin_btn.connect("clicked", self._on_signin_clicked)
        action_box.append(self._signin_btn)

        self._gh_cli_btn = Gtk.Button(label="Import from GitHub CLI (gh)")
        self._gh_cli_btn.connect("clicked", self._on_import_gh_cli)
        action_box.append(self._gh_cli_btn)

        add_group.add(action_box)

        self._status_label = Gtk.Label(label="")
        self._status_label.set_xalign(0)
        self._status_label.set_wrap(True)
        self._status_label.set_margin_top(4)
        add_group.add(self._status_label)

        content.append(add_group)
        scroll.set_child(content)
        toolbar.set_content(scroll)
        self.set_content(toolbar)

        self._current_provider = "github"
        self._update_form_for_provider("github")
        self._refresh_accounts_list()

    def _on_provider_toggled(self, btn: Gtk.ToggleButton, key: str) -> None:
        if btn.get_active():
            self._current_provider = key
            self._update_form_for_provider(key)

    def _update_form_for_provider(self, provider: str) -> None:
        self._status_label.set_text("")
        if provider == "github":
            self._host_row.set_visible(False)
            self._user_row.set_visible(False)
            self._ssl_row.set_visible(False)
            self._gh_cli_btn.set_visible(True)
            self._signin_btn.set_label("Verify & Sign In to GitHub")
            self._hint_label.set_text(
                "Create a GitHub Personal Access Token (classic: 'repo' scope, or fine-grained with Repository Contents read/write), or import from 'gh' CLI."
            )
        elif provider == "gitlab":
            self._host_row.set_visible(False)
            self._user_row.set_visible(False)
            self._ssl_row.set_visible(False)
            self._gh_cli_btn.set_visible(False)
            self._signin_btn.set_label("Verify & Sign In to GitLab")
            self._hint_label.set_text(
                "Create a GitLab Personal Access Token on gitlab.com with 'read_repository' / 'write_repository' and 'read_user' scopes."
            )
        elif provider == "gitlab_private":
            self._host_row.set_visible(True)
            self._host_row.set_title("Private GitLab URL (e.g. https://gitlab.company.com)")
            self._user_row.set_visible(False)
            self._ssl_row.set_visible(True)
            self._gh_cli_btn.set_visible(False)
            self._signin_btn.set_label("Verify & Sign In to Private GitLab")
            self._hint_label.set_text(
                "Enter your self-hosted GitLab URL and Personal Access Token. Disable SSL verification only for self-signed internal servers."
            )
        else:  # "git"
            self._host_row.set_visible(True)
            self._host_row.set_title("Git Server Host / URL (e.g. git.company.com)")
            self._user_row.set_visible(True)
            self._ssl_row.set_visible(True)
            self._gh_cli_btn.set_visible(False)
            self._signin_btn.set_label("Save Git Credentials")
            self._hint_label.set_text(
                "Store HTTPS username and password/token for any Git server (Bitbucket, Gitea, Azure DevOps, or custom Git)."
            )

    def _on_save_identity(self, _btn: Gtk.Button) -> None:
        res = git_backend.set_global_identity(
            self._git_name_row.get_text(),
            self._git_email_row.get_text(),
        )
        if res.ok:
            show_message(self, "Saved", "Global Git user.name and user.email updated.")
            if self._on_changed:
                self._on_changed()
        else:
            show_message(self, "Failed", res.output)

    def _refresh_accounts_list(self) -> None:
        while child := self._accounts_list.get_first_child():
            self._accounts_list.remove(child)

        accounts = self._store.list_accounts()
        if not accounts:
            row = Gtk.ListBoxRow()
            lbl = Gtk.Label(label="No accounts signed in yet.")
            lbl.add_css_class("dim-label")
            lbl.set_margin_top(12)
            lbl.set_margin_bottom(12)
            row.set_child(lbl)
            self._accounts_list.append(row)
            return

        for acc in accounts:
            row = Gtk.ListBoxRow()
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            box.set_margin_start(12)
            box.set_margin_end(8)
            box.set_margin_top(8)
            box.set_margin_bottom(8)

            info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            info.set_hexpand(True)

            title = Gtk.Label(label=f"{acc.provider_display} — {acc.label}")
            title.set_xalign(0)
            title.add_css_class("heading")
            info.append(title)

            sub_parts = [acc.host]
            if acc.username:
                sub_parts.append(f"@{acc.username}")
            if not acc.verify_ssl:
                sub_parts.append("SSL verify off")
            sub = Gtk.Label(label="  •  ".join(sub_parts))
            sub.set_xalign(0)
            sub.add_css_class("dim-label")
            sub.add_css_class("caption")
            info.append(sub)
            box.append(info)

            if acc.provider in ("github", "gitlab", "gitlab_private"):
                test_btn = Gtk.Button(label="Verify")
                test_btn.connect("clicked", lambda _b, a=acc: self._verify_existing(a))
                box.append(test_btn)

            del_btn = Gtk.Button(icon_name="user-trash-symbolic", tooltip_text="Sign Out / Remove")
            del_btn.add_css_class("flat")
            del_btn.connect("clicked", lambda _b, a=acc: self._remove_account(a))
            box.append(del_btn)

            row.set_child(box)
            self._accounts_list.append(row)

    def _verify_existing(self, acc: Account) -> None:
        self._spinner.start()
        self._status_label.set_text(f"Verifying {acc.provider_display} ({acc.host})...")

        def worker():
            if acc.provider == "github":
                vr = verify_github_token(acc.token)
            else:
                vr = verify_gitlab_token(acc.base_url, acc.token, verify_ssl=acc.verify_ssl)
            GLib.idle_add(self._on_existing_verified, vr)

        threading.Thread(target=worker, daemon=True).start()

    def _on_existing_verified(self, vr: VerifyResult) -> None:
        self._spinner.stop()
        self._status_label.set_text(vr.message)

    def _remove_account(self, acc: Account) -> None:
        def do_remove():
            self._store.remove(acc.id)
            self._refresh_accounts_list()
            if self._on_changed:
                self._on_changed()

        show_confirm(
            self,
            "Sign Out",
            f"Remove saved credentials for {acc.provider_display} ({acc.host})?",
            confirm_label="Remove",
            destructive=True,
            on_confirm=do_remove,
        )

    def _on_import_gh_cli(self, _btn: Gtk.Button) -> None:
        import shutil
        import subprocess

        gh_bin = shutil.which("gh")
        if not gh_bin:
            self._status_label.set_text("GitHub CLI ('gh') is not installed on this system.")
            return
        try:
            proc = subprocess.run([gh_bin, "auth", "token"], capture_output=True, text=True, timeout=5)
            tok = proc.stdout.strip()
        except Exception as exc:
            self._status_label.set_text(f"Failed to read token from gh CLI: {exc}")
            return

        if proc.returncode != 0 or not tok:
            self._status_label.set_text("GitHub CLI is not logged in. Run 'gh auth login' or paste a token above.")
            return

        self._token_row.set_text(tok)
        self._on_signin_clicked(self._signin_btn)

    def _on_signin_clicked(self, _btn: Gtk.Button) -> None:
        provider = self._current_provider
        host_raw = self._host_row.get_text().strip()
        label = self._label_row.get_text().strip()
        username = self._user_row.get_text().strip()
        token = self._token_row.get_text().strip()
        verify_ssl = self._ssl_row.get_active()

        host, base_url = normalize_host_and_base_url(provider, host_raw)
        if not host:
            self._status_label.set_text("Please enter a valid server host or URL.")
            return
        if not token:
            self._status_label.set_text("Please enter a Personal Access Token or password.")
            return
        if provider == "git" and not username:
            self._status_label.set_text("Please enter a username for Generic Git credentials.")
            return

        if provider == "git":
            acc = Account(
                id=uuid.uuid4().hex[:12],
                provider="git",
                label=label or f"{username}@{host}",
                host=host,
                base_url=base_url,
                username=username,
                token=token,
                verify_ssl=verify_ssl,
            )
            self._store.add_or_update(acc)
            self._token_row.set_text("")
            self._status_label.set_text(f"Saved Git credentials for {host}.")
            self._refresh_accounts_list()
            if self._on_changed:
                self._on_changed()
            return

        self._signin_btn.set_sensitive(False)
        self._spinner.start()
        self._status_label.set_text(f"Verifying credentials with {host}...")

        def worker():
            if provider == "github":
                vr = verify_github_token(token)
            else:
                vr = verify_gitlab_token(base_url, token, verify_ssl=verify_ssl)
            GLib.idle_add(self._finish_signin, provider, host, base_url, label, token, verify_ssl, vr)

        threading.Thread(target=worker, daemon=True).start()

    def _finish_signin(
        self,
        provider: str,
        host: str,
        base_url: str,
        label: str,
        token: str,
        verify_ssl: bool,
        vr: VerifyResult,
    ) -> None:
        self._spinner.stop()
        self._signin_btn.set_sensitive(True)
        if not vr.ok:
            self._status_label.set_text(vr.message)
            return

        acc = Account(
            id=uuid.uuid4().hex[:12],
            provider=provider,
            label=label or (f"@{vr.username}" if vr.username else host),
            host=host,
            base_url=base_url,
            username=vr.username,
            token=token,
            email=vr.email,
            verify_ssl=verify_ssl,
        )
        self._store.add_or_update(acc)
        self._token_row.set_text("")
        self._label_row.set_text("")
        self._status_label.set_text(vr.message)
        self._refresh_accounts_list()
        if self._on_changed:
            self._on_changed()
