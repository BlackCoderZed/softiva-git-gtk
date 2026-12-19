"""Account management, provider sign-in verification (Git, GitHub, GitLab, GitLab Private), and repo discovery."""

from __future__ import annotations

import json
import os
import ssl
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .config_store import DEFAULT_CONFIG_DIR


PROVIDERS = ("git", "github", "gitlab", "gitlab_private")


@dataclass
class Account:
    id: str
    provider: str  # "git" | "github" | "gitlab" | "gitlab_private"
    label: str
    host: str
    base_url: str
    username: str
    token: str
    email: str = ""
    verify_ssl: bool = True

    @property
    def provider_display(self) -> str:
        return {
            "git": "Git",
            "github": "GitHub",
            "gitlab": "GitLab",
            "gitlab_private": "GitLab (Private)",
        }.get(self.provider, self.provider)


@dataclass
class VerifyResult:
    ok: bool
    username: str = ""
    email: str = ""
    name: str = ""
    message: str = ""


@dataclass
class RemoteRepo:
    name: str
    full_name: str
    clone_url: str
    private: bool = False
    default_branch: str = ""


def normalize_host_and_base_url(provider: str, host_or_url: str = "") -> tuple[str, str]:
    """Return (host, base_url) normalized for the given provider."""
    if provider == "github":
        return "github.com", "https://github.com"
    if provider == "gitlab":
        return "gitlab.com", "https://gitlab.com"

    raw = host_or_url.strip().rstrip("/")
    if not raw:
        return "", ""
    if "://" not in raw:
        raw = f"https://{raw}"
    parsed = urllib.parse.urlparse(raw)
    host = parsed.netloc or parsed.path
    scheme = parsed.scheme or "https"
    base_url = f"{scheme}://{host}"
    return host.lower(), base_url


class AccountStore:
    def __init__(self, config_dir: Path | None = None) -> None:
        self.config_dir = config_dir or DEFAULT_CONFIG_DIR
        self.accounts_file = Path(
            os.environ.get("SOFTIVA_GIT_ACCOUNTS_FILE") or (self.config_dir / "accounts.json")
        )
        self._accounts: list[Account] = []
        self.load()

    def load(self) -> None:
        self._accounts = []
        if not self.accounts_file.exists():
            return
        try:
            raw = json.loads(self.accounts_file.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                for item in raw:
                    if isinstance(item, dict) and item.get("host") and item.get("token"):
                        self._accounts.append(
                            Account(
                                id=str(item.get("id") or uuid.uuid4().hex[:12]),
                                provider=str(item.get("provider") or "git"),
                                label=str(item.get("label") or item.get("host")),
                                host=str(item["host"]).lower(),
                                base_url=str(item.get("base_url") or f"https://{item['host']}"),
                                username=str(item.get("username") or ""),
                                token=str(item["token"]),
                                email=str(item.get("email") or ""),
                                verify_ssl=bool(item.get("verify_ssl", True)),
                            )
                        )
        except Exception:
            self._accounts = []

    def save(self) -> None:
        self.accounts_file.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.accounts_file.parent, 0o700)
        except OSError:
            pass
        payload = [asdict(a) for a in self._accounts]
        self.accounts_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        try:
            os.chmod(self.accounts_file, 0o600)
        except OSError:
            pass

    def list_accounts(self) -> list[Account]:
        return list(self._accounts)

    def add_or_update(self, account: Account) -> Account:
        if not account.id:
            account.id = uuid.uuid4().hex[:12]
        account.host = account.host.lower()
        for idx, existing in enumerate(self._accounts):
            if existing.id == account.id or (
                existing.provider == account.provider
                and existing.host == account.host
                and existing.username == account.username
            ):
                account.id = existing.id
                self._accounts[idx] = account
                self.save()
                return account
        self._accounts.append(account)
        self.save()
        return account

    def remove(self, account_id: str) -> bool:
        before = len(self._accounts)
        self._accounts = [a for a in self._accounts if a.id != account_id]
        if len(self._accounts) != before:
            self.save()
            return True
        return False

    def find_for_host(self, host: str, username: str | None = None) -> Account | None:
        target = host.strip().lower()
        if not target:
            return None
        matches = [a for a in self._accounts if a.host == target]
        if not matches:
            return None
        if username:
            for a in matches:
                if a.username.lower() == username.strip().lower():
                    return a
        return matches[0]


def _ssl_context(verify_ssl: bool) -> ssl.SSLContext | None:
    if verify_ssl:
        return None
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _http_get_json(
    url: str,
    headers: dict[str, str],
    verify_ssl: bool = True,
    timeout: int = 12,
) -> tuple[int, Any, str]:
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_ssl_context(verify_ssl)) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            return resp.status, json.loads(body), ""
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace") if exc.fp else str(exc)
        return exc.code, None, body
    except Exception as exc:
        return 0, None, str(exc)


def verify_github_token(token: str) -> VerifyResult:
    tok = token.strip()
    if not tok:
        return VerifyResult(False, message="Personal Access Token is required.")
    status, data, err = _http_get_json(
        "https://api.github.com/user",
        headers={
            "Authorization": f"Bearer {tok}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "Softiva-Git-GTK/0.1",
        },
    )
    if status == 200 and isinstance(data, dict):
        login = str(data.get("login") or "")
        return VerifyResult(
            ok=True,
            username=login,
            email=str(data.get("email") or ""),
            name=str(data.get("name") or login),
            message=f"Signed in to GitHub as @{login}",
        )
    return VerifyResult(False, message=f"GitHub sign-in failed (HTTP {status}): {err}")


def verify_gitlab_token(base_url: str, token: str, verify_ssl: bool = True) -> VerifyResult:
    tok = token.strip()
    if not tok:
        return VerifyResult(False, message="Personal Access Token is required.")
    url = f"{base_url.rstrip('/')}/api/v4/user"
    status, data, err = _http_get_json(
        url,
        headers={
            "PRIVATE-TOKEN": tok,
            "User-Agent": "Softiva-Git-GTK/0.1",
        },
        verify_ssl=verify_ssl,
    )
    if status == 200 and isinstance(data, dict):
        username = str(data.get("username") or "")
        return VerifyResult(
            ok=True,
            username=username,
            email=str(data.get("email") or ""),
            name=str(data.get("name") or username),
            message=f"Signed in to GitLab as @{username}",
        )
    return VerifyResult(False, message=f"GitLab sign-in failed (HTTP {status}): {err}")


def fetch_account_repos(account: Account) -> tuple[bool, list[RemoteRepo], str]:
    """Fetch accessible repositories for GitHub, GitLab, or GitLab Private accounts."""
    if account.provider == "github":
        status, data, err = _http_get_json(
            "https://api.github.com/user/repos?per_page=50&sort=updated&affiliation=owner,collaborator,organization_member",
            headers={
                "Authorization": f"Bearer {account.token}",
                "Accept": "application/vnd.github+json",
                "User-Agent": "Softiva-Git-GTK/0.1",
            },
            verify_ssl=account.verify_ssl,
        )
        if status != 200 or not isinstance(data, list):
            return False, [], f"Failed to load GitHub repos (HTTP {status}): {err}"
        repos = [
            RemoteRepo(
                name=str(r.get("name") or ""),
                full_name=str(r.get("full_name") or ""),
                clone_url=str(r.get("clone_url") or ""),
                private=bool(r.get("private", False)),
                default_branch=str(r.get("default_branch") or ""),
            )
            for r in data
            if isinstance(r, dict) and r.get("clone_url")
        ]
        return True, repos, ""

    if account.provider in ("gitlab", "gitlab_private"):
        url = f"{account.base_url.rstrip('/')}/api/v4/projects?membership=true&per_page=50&order_by=last_activity_at&simple=true"
        status, data, err = _http_get_json(
            url,
            headers={
                "PRIVATE-TOKEN": account.token,
                "User-Agent": "Softiva-Git-GTK/0.1",
            },
            verify_ssl=account.verify_ssl,
        )
        if status != 200 or not isinstance(data, list):
            return False, [], f"Failed to load GitLab projects (HTTP {status}): {err}"
        repos = [
            RemoteRepo(
                name=str(r.get("name") or ""),
                full_name=str(r.get("path_with_namespace") or ""),
                clone_url=str(r.get("http_url_to_repo") or ""),
                private=(str(r.get("visibility") or "") == "private"),
                default_branch=str(r.get("default_branch") or ""),
            )
            for r in data
            if isinstance(r, dict) and r.get("http_url_to_repo")
        ]
        return True, repos, ""

    return False, [], "Repository listing is supported for GitHub and GitLab accounts."
