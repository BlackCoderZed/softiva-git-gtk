"""Automatic runtime dependency checker and installer for Softiva Git."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass


@dataclass(frozen=True)
class DependencyStatus:
    missing: list[str]  # logical names: "git", "gi", "gtk4", "adw1"

    @property
    def ok(self) -> bool:
        return not self.missing


_PACKAGE_MAP: dict[str, dict[str, list[str]]] = {
    "apt-get": {
        "git": ["git"],
        "gi": ["python3-gi"],
        "gtk4": ["gir1.2-gtk-4.0"],
        "adw1": ["gir1.2-adw-1"],
    },
    "dnf": {
        "git": ["git"],
        "gi": ["python3-gobject"],
        "gtk4": ["gtk4"],
        "adw1": ["libadwaita"],
    },
    "pacman": {
        "git": ["git"],
        "gi": ["python-gobject"],
        "gtk4": ["gtk4"],
        "adw1": ["libadwaita"],
    },
    "zypper": {
        "git": ["git"],
        "gi": ["python3-gobject"],
        "gtk4": ["typelib-1_0-Gtk-4_0"],
        "adw1": ["typelib-1_0-Adw-1"],
    },
}


def check_dependencies() -> DependencyStatus:
    missing: list[str] = []

    if not shutil.which("git") and not os.path.exists("/usr/bin/git"):
        missing.append("git")

    try:
        import gi  # type: ignore[import-not-found]
    except Exception:
        missing.extend(["gi", "gtk4", "adw1"])
        return DependencyStatus(missing=missing)

    try:
        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk  # noqa: F401
    except Exception:
        missing.append("gtk4")

    try:
        gi.require_version("Adw", "1")
        from gi.repository import Adw  # noqa: F401
    except Exception:
        missing.append("adw1")

    return DependencyStatus(missing=missing)


def detect_package_manager() -> str | None:
    for pm in ("apt-get", "dnf", "pacman", "zypper"):
        if shutil.which(pm):
            return pm
    return None


def packages_for_missing(pm: str, missing: list[str]) -> list[str]:
    mapping = _PACKAGE_MAP.get(pm, {})
    pkgs: list[str] = []
    for dep in missing:
        for pkg in mapping.get(dep, []):
            if pkg not in pkgs:
                pkgs.append(pkg)
    return pkgs


def build_install_commands(pm: str, packages: list[str], is_root: bool, has_tty: bool, has_pkexec: bool) -> list[list[str]]:
    if not packages:
        return []

    prefix: list[str] = []
    if not is_root:
        if has_tty and shutil.which("sudo"):
            prefix = ["sudo"]
        elif has_pkexec:
            prefix = ["pkexec"]
        elif shutil.which("sudo"):
            prefix = ["sudo"]

    if pm == "apt-get":
        return [
            [*prefix, "apt-get", "update"],
            [*prefix, "apt-get", "install", "-y", *packages],
        ]
    if pm == "dnf":
        return [[*prefix, "dnf", "install", "-y", *packages]]
    if pm == "pacman":
        return [[*prefix, "pacman", "-Sy", "--noconfirm", *packages]]
    if pm == "zypper":
        return [[*prefix, "zypper", "--non-interactive", "install", *packages]]
    return []


def ensure_dependencies(auto_install: bool = True) -> bool:
    """Verify required runtime dependencies, installing missing system packages if needed."""
    status = check_dependencies()
    if status.ok:
        return True

    if not auto_install or os.environ.get("SOFTIVA_GIT_NO_AUTO_INSTALL") == "1":
        print(f"Missing required dependencies: {', '.join(status.missing)}", file=sys.stderr)
        return False

    pm = detect_package_manager()
    if not pm:
        print(
            f"Missing dependencies ({', '.join(status.missing)}) and no supported package manager (apt-get, dnf, pacman, zypper) found.",
            file=sys.stderr,
        )
        return False

    packages = packages_for_missing(pm, status.missing)
    if not packages:
        return False

    print(f"Missing dependencies detected ({', '.join(status.missing)}). Installing packages via {pm}: {' '.join(packages)}")
    cmds = build_install_commands(
        pm=pm,
        packages=packages,
        is_root=(os.geteuid() == 0),
        has_tty=sys.stdin.isatty(),
        has_pkexec=bool(shutil.which("pkexec")),
    )

    for cmd in cmds:
        proc = subprocess.run(cmd, check=False)
        if proc.returncode != 0:
            print(f"Failed to install dependencies (command exited {proc.returncode}): {' '.join(cmd)}", file=sys.stderr)
            return False

    after = check_dependencies()
    if not after.ok:
        print(f"Dependencies still missing after install: {', '.join(after.missing)}", file=sys.stderr)
        return False
    return True
