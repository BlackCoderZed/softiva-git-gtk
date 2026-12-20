from __future__ import annotations

import unittest

from softiva_git.git_backend import FileStatus
from softiva_git.ui.commit_view import _has_diff_target


class TestDiffTargetStatus(unittest.TestCase):
    def test_clean_file_is_not_a_diff_target(self) -> None:
        self.assertFalse(_has_diff_target([FileStatus("file.txt", " ", " ")], "file.txt"))

    def test_file_remains_a_target_if_it_is_still_unstaged(self) -> None:
        self.assertTrue(_has_diff_target([FileStatus("file.txt", " ", "M")], "file.txt"))

    def test_file_remains_a_target_if_it_is_still_staged(self) -> None:
        self.assertTrue(_has_diff_target([FileStatus("file.txt", "M", " ")], "file.txt"))

    def test_missing_file_invalidates_preview(self) -> None:
        self.assertFalse(_has_diff_target([], "file.txt"))


if __name__ == "__main__":
    unittest.main()
