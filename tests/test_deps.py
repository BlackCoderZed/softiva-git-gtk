"""Tests for automatic dependency detection and install command generation."""

from __future__ import annotations

import unittest

from softiva_git import deps


class TestDeps(unittest.TestCase):
    def test_check_dependencies_ok_on_current_system(self) -> None:
        status = deps.check_dependencies()
        self.assertTrue(status.ok, f"Expected all deps installed, missing: {status.missing}")

    def test_packages_for_missing_apt(self) -> None:
        pkgs = deps.packages_for_missing("apt-get", ["git", "gi", "gtk4", "adw1"])
        self.assertEqual(pkgs, ["git", "python3-gi", "gir1.2-gtk-4.0", "gir1.2-adw-1"])

    def test_build_install_commands_apt_with_sudo(self) -> None:
        cmds = deps.build_install_commands(
            "apt-get",
            ["git", "gir1.2-adw-1"],
            is_root=False,
            has_tty=True,
            has_pkexec=True,
        )
        self.assertEqual(
            cmds,
            [
                ["sudo", "apt-get", "update"],
                ["sudo", "apt-get", "install", "-y", "git", "gir1.2-adw-1"],
            ],
        )

    def test_build_install_commands_gui_uses_pkexec(self) -> None:
        cmds = deps.build_install_commands(
            "dnf",
            ["gtk4", "libadwaita"],
            is_root=False,
            has_tty=False,
            has_pkexec=True,
        )
        self.assertEqual(cmds, [["pkexec", "dnf", "install", "-y", "gtk4", "libadwaita"]])


if __name__ == "__main__":
    unittest.main()
