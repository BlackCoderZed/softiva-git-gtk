"""Git credential helper entrypoint (`git -c credential.helper='!python3 -m softiva_git.cred_helper'`)."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys

from .accounts import AccountStore


def _fallback_cli_token(host: str) -> tuple[str, str] | None:
    h = host.strip().lower()
    if h == "github.com":
        env_tok = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
        if env_tok:
            return ("x-access-token", env_tok.strip())
        gh_bin = shutil.which("gh")
        if gh_bin:
            try:
                proc = subprocess.run(
                    [gh_bin, "auth", "token"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                tok = proc.stdout.strip()
                if proc.returncode == 0 and tok:
                    return ("x-access-token", tok)
            except Exception:
                pass
    return None


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if not args or args[0] != "get":
        # Only handle 'get'; ignore 'store'/'erase' cleanly
        return 0

    attrs: dict[str, str] = {}
    for line in sys.stdin:
        line = line.rstrip("\r\n")
        if not line:
            break
        if "=" in line:
            k, v = line.split("=", 1)
            attrs[k.strip()] = v.strip()

    host = attrs.get("host", "")
    username = attrs.get("username") or None
    if not host:
        return 0

    store = AccountStore()
    acc = store.find_for_host(host, username=username)
    if acc is not None:
        resolved_user = acc.username or ("x-access-token" if acc.provider == "github" else "oauth2")
        sys.stdout.write(f"username={resolved_user}\npassword={acc.token}\n")
        sys.stdout.flush()
        return 0

    fallback = _fallback_cli_token(host)
    if fallback is not None:
        resolved_user, tok = fallback
        sys.stdout.write(f"username={resolved_user}\npassword={tok}\n")
        sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
