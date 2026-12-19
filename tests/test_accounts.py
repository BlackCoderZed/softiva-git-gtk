"""Tests for Git, GitHub, GitLab, and Private GitLab account store and credential helper."""

from __future__ import annotations

import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from softiva_git import accounts, cred_helper, git_backend


class TestAccounts(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.cfg_dir = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_normalize_host_and_base_url(self) -> None:
        self.assertEqual(
            accounts.normalize_host_and_base_url("github"),
            ("github.com", "https://github.com"),
        )
        self.assertEqual(
            accounts.normalize_host_and_base_url("gitlab"),
            ("gitlab.com", "https://gitlab.com"),
        )
        self.assertEqual(
            accounts.normalize_host_and_base_url("gitlab_private", "gitlab.internal.corp/"),
            ("gitlab.internal.corp", "https://gitlab.internal.corp"),
        )
        self.assertEqual(
            accounts.normalize_host_and_base_url("git", "http://git.local:8080/org"),
            ("git.local:8080", "http://git.local:8080"),
        )

    def test_account_store_and_cred_helper(self) -> None:
        store = accounts.AccountStore(config_dir=self.cfg_dir)
        store.add_or_update(
            accounts.Account(
                id="gh1",
                provider="github",
                label="@octocat",
                host="github.com",
                base_url="https://github.com",
                username="octocat",
                token="ghp_secret123",
            )
        )
        store.add_or_update(
            accounts.Account(
                id="glp1",
                provider="gitlab_private",
                label="Corp GitLab",
                host="gitlab.corp.local",
                base_url="https://gitlab.corp.local",
                username="devuser",
                token="glpat_private456",
                verify_ssl=False,
            )
        )

        reloaded = accounts.AccountStore(config_dir=self.cfg_dir)
        self.assertEqual(len(reloaded.list_accounts()), 2)
        self.assertEqual(reloaded.find_for_host("github.com").token, "ghp_secret123")
        self.assertEqual(reloaded.find_for_host("gitlab.corp.local").username, "devuser")

        # Verify credential helper output via SOFTIVA_GIT_ACCOUNTS_FILE
        stdin = io.StringIO("protocol=https\nhost=gitlab.corp.local\n\n")
        stdout = io.StringIO()
        with patch.dict(os.environ, {"SOFTIVA_GIT_ACCOUNTS_FILE": str(store.accounts_file)}):
            with patch("sys.stdin", stdin), patch("sys.stdout", stdout):
                rc = cred_helper.main(["get"])
        self.assertEqual(rc, 0)
        self.assertEqual(stdout.getvalue(), "username=devuser\npassword=glpat_private456\n")

        # Verify git_backend injects credential.helper and scoped sslVerify=false
        with patch.dict(os.environ, {"SOFTIVA_GIT_ACCOUNTS_FILE": str(store.accounts_file)}):
            cmd, _env = git_backend._build_git_command_and_env(["fetch", "origin"])
        joined = " ".join(cmd)
        self.assertIn("credential.helper=", joined)
        self.assertIn("http.https://gitlab.corp.local.sslVerify=false", joined)

    def test_github_device_flow_start_and_poll(self) -> None:
        with patch.object(
            accounts,
            "_http_post_form_json",
            return_value=(
                200,
                {
                    "device_code": "dev123",
                    "user_code": "ABCD-1234",
                    "verification_uri": "https://github.com/login/device",
                    "expires_in": 600,
                    "interval": 1,
                },
                "",
            ),
        ):
            ok, info, err = accounts.start_github_device_flow()
        self.assertTrue(ok, err)
        assert info is not None
        self.assertEqual(info.user_code, "ABCD-1234")

        responses = [
            (200, {"error": "authorization_pending"}, ""),
            (200, {"access_token": "gho_browser_token"}, ""),
        ]
        with patch.object(accounts, "_http_post_form_json", side_effect=responses):
            with patch("softiva_git.accounts.time.sleep", return_value=None):
                ok_tok, tok, tok_err = accounts.poll_github_device_token("dev123", interval=1, expires_in=60)
        self.assertTrue(ok_tok, tok_err)
        self.assertEqual(tok, "gho_browser_token")


if __name__ == "__main__":
    unittest.main()
