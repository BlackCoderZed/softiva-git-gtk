"""Unit and integration tests for softiva_git.git_backend and config_store."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from softiva_git import git_backend
from softiva_git.config_store import ConfigStore


class TestGitBackend(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = str(Path(self._tmp.name) / "repo")
        res = git_backend.init_repo(self.repo, initial_branch="main")
        self.assertTrue(res.ok, res.output)
        git_backend.run_git(["config", "user.name", "Test User"], cwd=self.repo)
        git_backend.run_git(["config", "user.email", "test@example.com"], cwd=self.repo)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _make_conflict(self, ours: bytes | None, theirs: bytes | None, base: bytes | None = b"base\n") -> Path:
        path = Path(self.repo) / "file [1].txt"

        def save(content, message):
            if content is None:
                path.unlink(missing_ok=True)
            else:
                path.write_bytes(content)
            self.assertTrue(git_backend.stage_all(self.repo).ok)
            result = git_backend.run_git(["commit", "--allow-empty", "-m", message], cwd=self.repo)
            self.assertTrue(result.ok, result.output)

        save(base, "Base")
        self.assertTrue(git_backend.create_branch(self.repo, "feature", checkout=True).ok)
        save(theirs, "Incoming")
        self.assertTrue(git_backend.checkout_branch(self.repo, "main").ok)
        save(ours, "Current")
        self.assertFalse(git_backend.merge_branch(self.repo, "feature").ok)
        self.assertTrue(git_backend.get_status(self.repo)[0].conflicted)
        return path

    def test_conflict_comparison_aligns_index_versions_and_preserves_worktree(self) -> None:
        path = self._make_conflict(b"a\nours\nz\n", b"a\ntheirs\nextra\nz\n")
        path.write_text("manual edits\n")
        preview = git_backend.get_conflict_comparison(self.repo, path.name)
        self.assertEqual(path.read_text(), "manual edits\n")
        self.assertTrue(git_backend.get_status(self.repo)[0].conflicted)
        self.assertEqual([(r.left_no, r.right_no) for r in preview.rows], [(1, 1), (2, 2), (None, 3), (3, 4)])
        self.assertEqual(preview.rows[1], git_backend.SideBySideRow(2, "ours", "del", 2, "theirs", "add"))
        self.assertEqual(preview.rows[2].left_kind, "empty")
        self.assertEqual(preview.rows[3].right_kind, "context")
        result = git_backend.resolve_conflict(self.repo, path.name, "manual", expected=preview)
        self.assertTrue(result.ok, result.output)
        self.assertEqual(git_backend.run_git(["show", f":{path.name}"], cwd=self.repo).stdout, "manual edits\n")
        self.assertFalse(git_backend.resolve_conflict(self.repo, path.name, "ours", expected=preview).ok)
        self.assertEqual(path.read_text(), "manual edits\n")

    def test_conflict_merge_editor_combines_conflict_lines_in_either_order(self) -> None:
        base = b"head\nline two\nline three\nconflict\nline five\nline six\ntail\n"
        ours = b"head\nline two\nline three\nours\nline five\nline six\ntail ours\n"
        theirs = b"head theirs\nline two\nline three\ntheirs\nline five\nline six\ntail\n"
        path = self._make_conflict(ours, theirs, base=base)

        comparison = git_backend.get_conflict_comparison(self.repo, path.name)
        self.assertTrue(comparison.can_combine)
        data = git_backend.get_conflict_resolution_data(self.repo, comparison)
        self.assertEqual(
            data.ours_first_text,
            "head theirs\nline two\nline three\nours\ntheirs\nline five\nline six\ntail ours\n",
        )
        self.assertEqual(
            data.theirs_first_text,
            "head theirs\nline two\nline three\ntheirs\nours\nline five\nline six\ntail ours\n",
        )

        result = git_backend.write_conflict_resolution(self.repo, comparison, data.theirs_first_text)
        self.assertTrue(result.ok, result.output)
        self.assertEqual(path.read_text(), data.theirs_first_text)
        status = git_backend.get_status(self.repo)[0]
        self.assertTrue(status.staged)
        self.assertFalse(status.conflicted)

    def test_conflict_merge_editor_combines_add_add_conflict(self) -> None:
        path = self._make_conflict(b"ours\n", b"theirs\n", base=None)
        comparison = git_backend.get_conflict_comparison(self.repo, path.name)
        self.assertTrue(comparison.can_combine)
        data = git_backend.get_conflict_resolution_data(self.repo, comparison)
        self.assertEqual(data.ours_first_text, "ours\ntheirs\n")
        self.assertEqual(data.theirs_first_text, "theirs\nours\n")

    def test_add_add_conflict_rejects_markers_and_accepts_theirs(self) -> None:
        path = self._make_conflict(b"ours\n", b"theirs\n", base=None)
        preview = git_backend.get_conflict_comparison(self.repo, path.name)
        self.assertFalse(git_backend.resolve_conflict(self.repo, path.name, "manual").ok)
        self.assertEqual(preview.rows[0].right_text, "theirs")
        result = git_backend.resolve_conflict(self.repo, path.name, "theirs", expected=preview)
        self.assertTrue(result.ok, result.output)
        self.assertEqual(path.read_bytes(), b"theirs\n")
        self.assertTrue(git_backend.get_status(self.repo)[0].staged)

    def test_conflict_accept_deletion(self) -> None:
        path = self._make_conflict(b"ours\n", None)
        preview = git_backend.get_conflict_comparison(self.repo, path.name)
        self.assertIsNone(preview.theirs)
        self.assertEqual(preview.rows[0].right_text, "Deleted")
        self.assertEqual(preview.rows[1].left_text, "ours")
        result = git_backend.resolve_conflict(self.repo, path.name, "theirs", expected=preview)
        self.assertTrue(result.ok, result.output)
        self.assertFalse(path.exists())
        self.assertTrue(git_backend.get_status(self.repo)[0].staged)

    def test_conflict_keep_file_instead_of_deletion(self) -> None:
        path = self._make_conflict(None, b"theirs\n")
        preview = git_backend.get_conflict_comparison(self.repo, path.name)
        self.assertIsNone(preview.ours)
        result = git_backend.resolve_conflict(self.repo, path.name, "theirs", expected=preview)
        self.assertTrue(result.ok, result.output)
        self.assertEqual(path.read_bytes(), b"theirs\n")

    def test_binary_conflict_accept_ours(self) -> None:
        path = self._make_conflict(b"ours\0\xff", b"theirs\0\xff")
        preview = git_backend.get_conflict_comparison(self.repo, path.name)
        self.assertFalse(preview.can_combine)
        self.assertIn("Binary file", preview.rows[0].left_text)
        self.assertNotEqual(preview.rows[0].left_text, preview.rows[0].right_text)
        result = git_backend.resolve_conflict(self.repo, path.name, "ours", expected=preview)
        self.assertTrue(result.ok, result.output)
        self.assertEqual(path.read_bytes(), b"ours\0\xff")
        self.assertEqual(git_backend.get_status(self.repo), [])

    def test_status_stage_commit_log_and_diff(self) -> None:
        f = Path(self.repo) / "hello.txt"
        f.write_text("line1\nline2\n", encoding="utf-8")

        statuses = git_backend.get_status(self.repo)
        self.assertEqual(len(statuses), 1)
        self.assertTrue(statuses[0].untracked)

        self.assertTrue(git_backend.stage_files(self.repo, ["hello.txt"]).ok)
        statuses = git_backend.get_status(self.repo)
        self.assertTrue(statuses[0].staged)

        res = git_backend.commit(self.repo, "Initial commit")
        self.assertTrue(res.ok, res.output)

        f.write_text("line1\nline2-edited\nline3\n", encoding="utf-8")
        diff_text = git_backend.get_diff(self.repo, "hello.txt")
        self.assertIn("-line2", diff_text)
        self.assertIn("+line2-edited", diff_text)

        # Verify whole_file=True includes unchanged lines far from the change
        big = Path(self.repo) / "big.txt"
        big_lines = [f"row-{i}" for i in range(1, 31)]
        big.write_text("\n".join(big_lines) + "\n", encoding="utf-8")
        git_backend.stage_files(self.repo, ["big.txt"])
        git_backend.commit(self.repo, "Add big.txt")
        big_lines[14] = "row-15-changed"
        big.write_text("\n".join(big_lines) + "\n", encoding="utf-8")

        short_diff = git_backend.get_diff(self.repo, "big.txt", whole_file=False)
        full_diff = git_backend.get_diff(self.repo, "big.txt", whole_file=True)
        self.assertNotIn("row-1\n", short_diff)
        self.assertIn("row-1\n", full_diff)
        self.assertIn("row-30\n", full_diff)

        rows = git_backend.parse_unified_diff(diff_text)
        self.assertTrue(any(r.left_kind == "del" and r.right_kind == "add" for r in rows))

        git_backend.stage_all(self.repo)
        git_backend.commit(self.repo, "Edit hello")

        commits = git_backend.get_log(self.repo)
        self.assertEqual(len(commits), 3)
        self.assertEqual(commits[0].subject, "Edit hello")
        self.assertEqual(commits[2].subject, "Initial commit")

        blame = git_backend.get_blame(self.repo, "hello.txt")
        self.assertEqual(len(blame), 3)
        self.assertEqual(blame[0].author, "Test User")

    def test_added_file_diff_uses_worktree_or_staged_content(self) -> None:
        path = Path(self.repo) / "new file.txt"
        path.write_text("first line\nsecond line\n", encoding="utf-8")

        untracked_diff = git_backend.get_diff(self.repo, path.name, untracked=True)
        self.assertIn("+first line", untracked_diff)
        self.assertIn("+second line", untracked_diff)

        self.assertTrue(git_backend.stage_files(self.repo, [path.name]).ok)
        path.write_text("worktree-only line\n", encoding="utf-8")
        staged_diff = git_backend.get_added_file_diff(self.repo, path.name, staged=True)
        self.assertIn("+first line", staged_diff)
        self.assertIn("+second line", staged_diff)
        self.assertNotIn("+worktree-only line", staged_diff)
        added_lines = [
            row.right_text
            for row in git_backend.parse_unified_diff(staged_diff)
            if row.right_kind == "add"
        ]
        self.assertEqual(added_lines, ["first line", "second line"])

    def test_branch_merge_tag_and_stash(self) -> None:
        f = Path(self.repo) / "app.py"
        f.write_text("v = 1\n", encoding="utf-8")
        git_backend.stage_all(self.repo)
        git_backend.commit(self.repo, "Base")

        self.assertTrue(git_backend.create_branch(self.repo, "feature", checkout=True).ok)
        f.write_text("v = 2\n", encoding="utf-8")
        git_backend.stage_all(self.repo)
        git_backend.commit(self.repo, "Feature work")

        self.assertTrue(git_backend.checkout_branch(self.repo, "main").ok)
        self.assertTrue(git_backend.merge_branch(self.repo, "feature", no_ff=True).ok)

        commits = git_backend.get_log(self.repo)
        self.assertEqual(len(commits), 3)
        # Merge commit has 2 parents and valid graph edges
        self.assertEqual(len(commits[0].parents), 2)
        self.assertGreaterEqual(len(commits[0].edges), 2)

        self.assertTrue(git_backend.create_tag(self.repo, "v1.0.0", message="Release 1.0").ok)
        tags = git_backend.get_tags(self.repo)
        self.assertEqual([t.name for t in tags], ["v1.0.0"])

        # Stash save and pop
        f.write_text("v = 99\n", encoding="utf-8")
        self.assertTrue(git_backend.stash_save(self.repo, message="wip").ok)
        stashes = git_backend.get_stashes(self.repo)
        self.assertEqual(len(stashes), 1)
        self.assertIn("wip", stashes[0].message)
        self.assertTrue(git_backend.stash_pop(self.repo, stashes[0].ref).ok)
        self.assertEqual(f.read_text(encoding="utf-8"), "v = 99\n")

    def test_clone_and_derive_repo_name(self) -> None:
        self.assertEqual(git_backend.derive_repo_name("https://github.com/org/my-app.git"), "my-app")
        self.assertEqual(git_backend.derive_repo_name("git@github.com:org/my-app.git/"), "my-app")
        self.assertEqual(git_backend.derive_repo_name("user@host:bare-repo.git"), "bare-repo")

        # Create a commit in self.repo and clone it locally
        f = Path(self.repo) / "readme.md"
        f.write_text("# Test\n", encoding="utf-8")
        git_backend.stage_all(self.repo)
        git_backend.commit(self.repo, "Init")

        dest = str(Path(self._tmp.name) / "nested" / "cloned")
        progress_lines: list[str] = []
        res = git_backend.clone_repo(self.repo, dest, progress_cb=progress_lines.append)
        self.assertTrue(res.ok, res.output)
        self.assertTrue((Path(dest) / "readme.md").exists())
        self.assertIsNotNone(git_backend.find_repo_root(dest))

        # Cloning into non-empty directory returns a clear error instead of raising
        res_dup = git_backend.clone_repo(self.repo, dest)
        self.assertFalse(res_dup.ok)
        self.assertIn("not empty", res_dup.output)

    def test_config_store(self) -> None:
        cfg_dir = Path(self._tmp.name) / "cfg"
        store = ConfigStore(config_dir=cfg_dir)
        store.add_recent_repo(self.repo)
        store.diff_mode = "side_by_side"
        store.set_window_size(1100, 750)

        reloaded = ConfigStore(config_dir=cfg_dir)
        self.assertEqual(reloaded.last_repo, str(Path(self.repo).resolve()))
        self.assertEqual(reloaded.diff_mode, "side_by_side")
        self.assertEqual(reloaded.get_window_size(), (1100, 750))


if __name__ == "__main__":
    unittest.main()
