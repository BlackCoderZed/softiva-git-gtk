"""Git CLI backend with structured models and TortoiseGit-like operations."""

from __future__ import annotations

import difflib
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable


def _find_git_bin() -> str:
    return shutil.which("git") or "/usr/bin/git"


GIT_BIN = _find_git_bin()


@dataclass
class GitResult:
    ok: bool
    returncode: int
    stdout: str
    stderr: str
    command: list[str] = field(default_factory=list)

    @property
    def output(self) -> str:
        parts = [p for p in (self.stdout.strip(), self.stderr.strip()) if p]
        return "\n".join(parts)


@dataclass
class RepoSummary:
    root: str
    name: str
    branch: str
    is_detached: bool = False
    has_commits: bool = True
    ahead: int = 0
    behind: int = 0
    state: str = "clean"  # clean, merge, rebase, cherry-pick, revert
    user_name: str = ""
    user_email: str = ""


@dataclass
class FileStatus:
    path: str
    index_status: str
    worktree_status: str
    orig_path: str | None = None

    @property
    def staged(self) -> bool:
        return self.index_status not in (" ", "?", "!") and not self.conflicted

    @property
    def unstaged(self) -> bool:
        return self.worktree_status not in (" ", "?", "!") and not self.conflicted

    @property
    def untracked(self) -> bool:
        return self.index_status == "?" and self.worktree_status == "?"

    @property
    def conflicted(self) -> bool:
        pair = self.index_status + self.worktree_status
        return pair in ("DD", "AU", "UD", "UA", "DU", "AA", "UU")

    @property
    def status_label(self) -> str:
        if self.conflicted:
            return "Conflicted"
        if self.untracked:
            return "Untracked"
        code = self.worktree_status if self.worktree_status != " " else self.index_status
        mapping = {
            "M": "Modified",
            "A": "Added",
            "D": "Deleted",
            "R": "Renamed",
            "C": "Copied",
            "T": "Typechange",
        }
        return mapping.get(code, code)


@dataclass
class CommitInfo:
    hash: str
    short_hash: str
    parents: list[str]
    author_name: str
    author_email: str
    date_iso: str
    relative_date: str
    subject: str
    body: str
    refs: list[str] = field(default_factory=list)
    lane: int = 0
    in_lanes: list[int] = field(default_factory=list)
    out_lanes: list[int] = field(default_factory=list)
    edges: list[tuple[int, int, int]] = field(default_factory=list)  # (from_lane, to_lane, color_idx)


@dataclass
class BranchInfo:
    name: str
    is_remote: bool
    is_current: bool
    upstream: str = ""
    ahead: int = 0
    behind: int = 0
    last_hash: str = ""
    last_subject: str = ""


@dataclass
class TagInfo:
    name: str
    target_hash: str
    date_iso: str = ""
    subject: str = ""


@dataclass
class RemoteInfo:
    name: str
    fetch_url: str
    push_url: str


@dataclass
class StashInfo:
    index: int
    ref: str
    branch: str
    message: str


@dataclass
class BlameLine:
    commit_hash: str
    short_hash: str
    author: str
    date: str
    line_no: int
    content: str


@dataclass
class SideBySideRow:
    left_no: int | None
    left_text: str
    left_kind: str  # context, del, empty, header
    right_no: int | None
    right_text: str
    right_kind: str  # context, add, empty, header


_PACKAGE_ROOT = str(Path(__file__).resolve().parent.parent)


def _build_git_command_and_env(
    args: list[str],
    env_extra: dict[str, str] | None = None,
) -> tuple[list[str], dict[str, str]]:
    env = os.environ.copy()
    env.setdefault("GIT_TERMINAL_PROMPT", "0")
    env["LC_ALL"] = "C.UTF-8"
    existing_pp = env.get("PYTHONPATH", "")
    if _PACKAGE_ROOT not in existing_pp.split(os.pathsep):
        env["PYTHONPATH"] = f"{_PACKAGE_ROOT}{os.pathsep}{existing_pp}" if existing_pp else _PACKAGE_ROOT
    if env_extra:
        env.update(env_extra)

    config_flags: list[str] = []
    if args and args[0] in ("clone", "fetch", "pull", "push", "ls-remote"):
        helper_cmd = f"!{shlex.quote(sys.executable)} -m softiva_git.cred_helper"
        config_flags.extend(["-c", f"credential.helper={helper_cmd}"])
        try:
            from .accounts import AccountStore

            for acc in AccountStore().list_accounts():
                if not acc.verify_ssl and acc.base_url:
                    config_flags.extend(["-c", f"http.{acc.base_url}.sslVerify=false"])
        except Exception:
            pass

    return [GIT_BIN, *config_flags, *args], env


def run_git(
    args: list[str],
    cwd: str | None = None,
    timeout: int = 120,
    env_extra: dict[str, str] | None = None,
) -> GitResult:
    cmd, env = _build_git_command_and_env(args, env_extra=env_extra)
    try:
        proc = subprocess.run(
            cmd,
            cwd=cwd,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        return GitResult(
            ok=proc.returncode == 0,
            returncode=proc.returncode,
            stdout=proc.stdout,
            stderr=proc.stderr,
            command=cmd,
        )
    except subprocess.TimeoutExpired as exc:
        return GitResult(
            ok=False,
            returncode=-1,
            stdout=exc.stdout or "" if isinstance(exc.stdout, str) else "",
            stderr=f"Command timed out after {timeout}s",
            command=cmd,
        )
    except Exception as exc:
        return GitResult(
            ok=False,
            returncode=-1,
            stdout="",
            stderr=str(exc),
            command=cmd,
        )


def get_global_identity() -> tuple[str, str]:
    name = run_git(["config", "--global", "user.name"]).stdout.strip()
    email = run_git(["config", "--global", "user.email"]).stdout.strip()
    return name, email


def set_global_identity(name: str, email: str) -> GitResult:
    if name.strip():
        res = run_git(["config", "--global", "user.name", name.strip()])
        if not res.ok:
            return res
    if email.strip():
        res = run_git(["config", "--global", "user.email", email.strip()])
        if not res.ok:
            return res
    return GitResult(True, 0, "Global Git identity saved.", "")


def find_repo_root(path: str) -> str | None:
    p = Path(path).resolve()
    if p.is_file():
        p = p.parent
    if not p.exists():
        return None
    res = run_git(["rev-parse", "--show-toplevel"], cwd=str(p))
    if res.ok:
        return res.stdout.strip()
    return None


def init_repo(path: str, bare: bool = False, initial_branch: str = "main") -> GitResult:
    target = Path(path).expanduser().resolve()
    target.mkdir(parents=True, exist_ok=True)
    args = ["init"]
    if bare:
        args.append("--bare")
    if initial_branch:
        args.extend(["-b", initial_branch])
    res = run_git(args, cwd=str(target))
    if not res.ok and "unknown switch" in res.stderr:
        # Fallback for older git versions
        fallback = ["init", "--bare"] if bare else ["init"]
        res = run_git(fallback, cwd=str(target))
    return res


def derive_repo_name(url: str) -> str:
    """Extract repository folder name from HTTPS, file, or SCP-style SSH URLs."""
    cleaned = url.strip().rstrip("/")
    if not cleaned:
        return "cloned-repo"
    if "/" in cleaned:
        name = cleaned.rsplit("/", 1)[-1]
    elif ":" in cleaned:
        name = cleaned.rsplit(":", 1)[-1]
    else:
        name = cleaned
    if name.endswith(".git"):
        name = name[:-4]
    return name or "cloned-repo"


def clone_repo(
    url: str,
    destination: str,
    branch: str | None = None,
    recursive: bool = False,
    progress_cb: Callable[[str], None] | None = None,
    proc_holder: dict[str, subprocess.Popen[str]] | None = None,
) -> GitResult:
    dest_path = os.path.abspath(os.path.expanduser(destination))
    parent_dir = os.path.dirname(dest_path)
    try:
        if parent_dir:
            os.makedirs(parent_dir, exist_ok=True)
    except OSError as exc:
        return GitResult(False, -1, "", f"Cannot create destination directory '{parent_dir}': {exc}")

    if os.path.exists(dest_path) and os.listdir(dest_path):
        return GitResult(False, -1, "", f"Destination '{dest_path}' already exists and is not empty.")

    args = ["clone", "--progress"]
    if branch:
        args.extend(["--branch", branch])
    if recursive:
        args.append("--recursive")
    args.extend([url.strip(), dest_path])

    cmd, env = _build_git_command_and_env(args)

    try:
        proc = subprocess.Popen(
            cmd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if proc_holder is not None:
            proc_holder["proc"] = proc

        lines: list[str] = []
        assert proc.stdout is not None
        buf = ""
        while True:
            ch = proc.stdout.read(1)
            if not ch:
                break
            if ch in ("\r", "\n"):
                line = buf.strip()
                buf = ""
                if line:
                    lines.append(line)
                    if progress_cb:
                        progress_cb(line)
            else:
                buf += ch
        if buf.strip():
            lines.append(buf.strip())
            if progress_cb:
                progress_cb(buf.strip())

        rc = proc.wait(timeout=600)
        output = "\n".join(lines[-20:])
        return GitResult(
            ok=(rc == 0),
            returncode=rc,
            stdout=output if rc == 0 else "",
            stderr="" if rc == 0 else output,
            command=cmd,
        )
    except Exception as exc:
        return GitResult(False, -1, "", str(exc), command=cmd)
    finally:
        if "proc" in locals() and proc.stdout is not None:
            proc.stdout.close()


def get_repo_summary(repo_path: str) -> RepoSummary:
    root = find_repo_root(repo_path) or os.path.abspath(repo_path)
    name = os.path.basename(root.rstrip(os.sep)) or root

    branch_res = run_git(["symbolic-ref", "--short", "HEAD"], cwd=root)
    is_detached = False
    if branch_res.ok:
        branch = branch_res.stdout.strip()
    else:
        head_res = run_git(["rev-parse", "--short", "HEAD"], cwd=root)
        if head_res.ok:
            branch = f"HEAD ({head_res.stdout.strip()})"
            is_detached = True
        else:
            branch = "(unborn)"

    has_commits = run_git(["rev-parse", "--verify", "HEAD"], cwd=root).ok

    ahead = 0
    behind = 0
    if has_commits and not is_detached:
        ab = run_git(["rev-list", "--left-right", "--count", "HEAD...@{upstream}"], cwd=root)
        if ab.ok:
            parts = ab.stdout.strip().split()
            if len(parts) == 2:
                ahead, behind = int(parts[0]), int(parts[1])

    git_dir_res = run_git(["rev-parse", "--git-dir"], cwd=root)
    git_dir = Path(git_dir_res.stdout.strip()) if git_dir_res.ok else Path(root) / ".git"
    if not git_dir.is_absolute():
        git_dir = Path(root) / git_dir

    state = "clean"
    if (git_dir / "rebase-merge").exists() or (git_dir / "rebase-apply").exists():
        state = "rebase"
    elif (git_dir / "MERGE_HEAD").exists():
        state = "merge"
    elif (git_dir / "CHERRY_PICK_HEAD").exists():
        state = "cherry-pick"
    elif (git_dir / "REVERT_HEAD").exists():
        state = "revert"

    uname = run_git(["config", "user.name"], cwd=root).stdout.strip()
    uemail = run_git(["config", "user.email"], cwd=root).stdout.strip()

    return RepoSummary(
        root=root,
        name=name,
        branch=branch,
        is_detached=is_detached,
        has_commits=has_commits,
        ahead=ahead,
        behind=behind,
        state=state,
        user_name=uname,
        user_email=uemail,
    )


def get_status(repo_path: str) -> list[FileStatus]:
    res = run_git(["status", "--porcelain=v1", "-z", "-uall"], cwd=repo_path)
    if not res.ok:
        return []

    tokens = res.stdout.split("\0")
    entries: list[FileStatus] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if not tok:
            i += 1
            continue
        if len(tok) < 4:
            i += 1
            continue
        x = tok[0]
        y = tok[1]
        path = tok[3:]
        orig_path = None
        if x in ("R", "C") or y in ("R", "C"):
            if i + 1 < len(tokens) and tokens[i + 1]:
                orig_path = tokens[i + 1]
                i += 1
        entries.append(
            FileStatus(
                path=path,
                index_status=x,
                worktree_status=y,
                orig_path=orig_path,
            )
        )
        i += 1
    return entries


def stage_files(repo_path: str, paths: list[str]) -> GitResult:
    if not paths:
        return GitResult(True, 0, "", "")
    return run_git(["add", "--", *paths], cwd=repo_path)


def unstage_files(repo_path: str, paths: list[str]) -> GitResult:
    if not paths:
        return GitResult(True, 0, "", "")
    has_head = run_git(["rev-parse", "--verify", "HEAD"], cwd=repo_path).ok
    if has_head:
        return run_git(["reset", "HEAD", "--", *paths], cwd=repo_path)
    return run_git(["rm", "--cached", "--", *paths], cwd=repo_path)


def stage_all(repo_path: str) -> GitResult:
    return run_git(["add", "-A"], cwd=repo_path)


def unstage_all(repo_path: str) -> GitResult:
    has_head = run_git(["rev-parse", "--verify", "HEAD"], cwd=repo_path).ok
    if has_head:
        return run_git(["reset", "HEAD"], cwd=repo_path)
    return run_git(["rm", "-r", "--cached", "."], cwd=repo_path)


def discard_changes(repo_path: str, paths: list[str], remove_untracked: bool = False) -> GitResult:
    if not paths:
        return GitResult(True, 0, "", "")
    statuses = {s.path: s for s in get_status(repo_path)}
    tracked = [p for p in paths if p in statuses and not statuses[p].untracked]
    untracked = [p for p in paths if p in statuses and statuses[p].untracked]

    if tracked:
        res = run_git(["checkout", "--", *tracked], cwd=repo_path)
        if not res.ok:
            return res
    if untracked and remove_untracked:
        for rel in untracked:
            full = Path(repo_path) / rel
            if full.is_dir():
                shutil.rmtree(full, ignore_errors=True)
            elif full.exists() or full.is_symlink():
                full.unlink(missing_ok=True)
    return GitResult(True, 0, "Discarded selected changes.", "")


@dataclass(frozen=True)
class ConflictVersion:
    mode: str
    oid: str


@dataclass
class ConflictComparison:
    path: str
    base: ConflictVersion | None
    ours: ConflictVersion | None
    theirs: ConflictVersion | None
    rows: list[SideBySideRow]
    can_combine: bool = False


@dataclass
class ConflictResolutionData:
    ours_text: str
    theirs_text: str
    ours_first_text: str
    theirs_first_text: str


def _conflict_versions(
    repo_path: str, path: str,
) -> tuple[ConflictVersion | None, ConflictVersion | None, ConflictVersion | None]:
    """An absent stage means deletion only if this exact path is unmerged."""
    result = run_git(["--literal-pathspecs", "ls-files", "-u", "-z", "--", path], cwd=repo_path)
    if not result.ok:
        raise ValueError(result.output)
    stages = {}
    for entry in result.stdout.split("\0"):
        info, _, name = entry.partition("\t")
        if name == path:
            mode, oid, stage = info.split()
            stages[stage] = ConflictVersion(mode, oid)
    if not stages:
        raise ValueError(f"{path} is no longer conflicted. Refresh the file list.")
    return stages.get("1"), stages.get("2"), stages.get("3")


def _conflict_lines(repo_path: str, version: ConflictVersion | None) -> tuple[str, list[str]]:
    if version is None:
        return "Deleted", []
    if version.mode == "160000":
        return f"Submodule {version.oid[:12]}", []
    size = run_git(["cat-file", "-s", version.oid], cwd=repo_path)
    if not size.ok:
        raise ValueError(size.output)
    length = int(size.stdout)
    summary = f"{length:,} bytes · {version.oid[:12]}"
    if length > 2 * 1024 * 1024:
        return f"Too large to preview · {summary}", []
    blob = run_git(["cat-file", "blob", version.oid], cwd=repo_path)
    if not blob.ok:
        raise ValueError(blob.output)
    if "\0" in blob.stdout:
        return f"Binary file · {summary}", []
    if not blob.stdout:
        return "Empty file", []
    lines = blob.stdout.splitlines(keepends=True)
    if len(lines) > 20000:
        return f"Too many lines to preview · {summary}", []
    if not lines[-1].endswith("\n"):
        lines[-1] += "  [no newline at end of file]"
    return "", lines


def get_conflict_comparison(repo_path: str, path: str) -> ConflictComparison:
    """Compare index stages 2 and 3 without reading or rewriting the working file."""
    base, ours, theirs = _conflict_versions(repo_path, path)
    base_info, _base_lines = _conflict_lines(repo_path, base)
    left_info, left = _conflict_lines(repo_path, ours)
    right_info, right = _conflict_lines(repo_path, theirs)
    rows = []
    if left_info or right_info:
        rows.append(SideBySideRow(None, left_info, "header", None, right_info, "header"))
    for op, i, end_i, j, end_j in difflib.SequenceMatcher(None, left, right).get_opcodes():
        for offset in range(max(end_i - i, end_j - j)):
            li, ri = i + offset, j + offset
            rows.append(SideBySideRow(
                li + 1 if li < end_i else None,
                left[li].rstrip("\n") if li < end_i else "",
                "empty" if li >= end_i else "context" if op == "equal" else "del",
                ri + 1 if ri < end_j else None,
                right[ri].rstrip("\n") if ri < end_j else "",
                "empty" if ri >= end_j else "context" if op == "equal" else "add",
            ))
    versions = [version for version in (base, ours, theirs) if version is not None]
    summaries = [base_info, left_info, right_info]
    can_combine = (
        ours is not None
        and theirs is not None
        and all(version.mode in ("100644", "100755") for version in versions)
        and not any(
            summary.startswith(("Binary file", "Submodule ", "Too large", "Too many lines"))
            for summary in summaries
        )
    )
    return ConflictComparison(path, base, ours, theirs, rows, can_combine)


def _read_blob_bytes(repo_path: str, version: ConflictVersion) -> bytes:
    command, env = _build_git_command_and_env(["cat-file", "blob", version.oid])
    try:
        result = subprocess.run(
            command,
            cwd=repo_path,
            env=env,
            capture_output=True,
            timeout=120,
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError("Timed out reading a conflict version.") from exc
    except OSError as exc:
        raise ValueError(f"Unable to read a conflict version: {exc}") from exc
    if result.returncode:
        message = result.stderr.decode("utf-8", errors="replace").strip()
        raise ValueError(message or "Unable to read a conflict version.")
    return result.stdout


def _combine_conflict_markers(merged: bytes, ours_first: bool) -> bytes:
    start_marker = b"<" * 20
    separator = b"=" * 20
    end_marker = b">" * 20
    output: list[bytes] = []
    ours_lines: list[bytes] = []
    theirs_lines: list[bytes] = []
    state = "outside"

    lines = merged.splitlines(keepends=True)
    for index, line in enumerate(lines):
        if state == "outside":
            if line.startswith(start_marker):
                ours_lines = []
                theirs_lines = []
                state = "ours"
            else:
                output.append(line)
        elif state == "ours":
            if line.startswith(separator):
                state = "theirs"
            else:
                ours_lines.append(line)
        elif state == "theirs":
            if line.startswith(end_marker):
                first, second = (ours_lines, theirs_lines) if ours_first else (theirs_lines, ours_lines)
                combined = b"".join(first)
                other = b"".join(second)
                if combined and other and not combined.endswith((b"\n", b"\r")):
                    combined += b"\n"
                combined += other
                if index + 1 < len(lines) and combined and not combined.endswith((b"\n", b"\r")):
                    combined += b"\n"
                output.append(combined)
                state = "outside"
            else:
                theirs_lines.append(line)

    if state != "outside":
        raise ValueError("Unable to combine conflict sections.")
    return b"".join(output)


def _merge_conflict_versions(
    repo_path: str,
    base: ConflictVersion | None,
    ours: ConflictVersion,
    theirs: ConflictVersion,
    ours_first: bool,
) -> bytes:
    ours_content = _read_blob_bytes(repo_path, ours)
    theirs_content = _read_blob_bytes(repo_path, theirs)
    base_content = _read_blob_bytes(repo_path, base) if base is not None else b""
    if any(b"\0" in content for content in (ours_content, base_content, theirs_content)):
        raise ValueError("Binary conflicts cannot be combined in the merge editor.")

    with tempfile.TemporaryDirectory(prefix="softiva-merge-") as directory:
        root = Path(directory)
        ours_path = root / "ours"
        base_path = root / "base"
        theirs_path = root / "theirs"
        ours_path.write_bytes(ours_content)
        base_path.write_bytes(base_content)
        theirs_path.write_bytes(theirs_content)
        command, env = _build_git_command_and_env([
            "merge-file",
            "-p",
            "--marker-size=20",
            "-L", "Ours",
            "-L", "Base",
            "-L", "Theirs",
            str(ours_path),
            str(base_path),
            str(theirs_path),
        ])
        try:
            result = subprocess.run(
                command,
                cwd=repo_path,
                env=env,
                capture_output=True,
                timeout=120,
            )
        except subprocess.TimeoutExpired as exc:
            raise ValueError("Timed out combining conflict changes.") from exc
        except OSError as exc:
            raise ValueError(f"Unable to combine conflict changes: {exc}") from exc
        if result.returncode not in (0, 1):
            message = result.stderr.decode("utf-8", errors="replace").strip()
            raise ValueError(message or "Unable to combine conflict changes.")
        return _combine_conflict_markers(result.stdout, ours_first)


def get_conflict_resolution_data(
    repo_path: str, expected: ConflictComparison,
) -> ConflictResolutionData:
    base, ours, theirs = _conflict_versions(repo_path, expected.path)
    if (expected.base, expected.ours, expected.theirs) != (base, ours, theirs):
        raise ValueError("The conflict changed. Refresh and compare again.")
    if not expected.can_combine or ours is None or theirs is None:
        raise ValueError("This conflict cannot be combined in the merge editor.")
    try:
        ours_text = _read_blob_bytes(repo_path, ours).decode("utf-8")
        theirs_text = _read_blob_bytes(repo_path, theirs).decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("This conflict contains text that the merge editor cannot represent.") from exc
    ours_first = _merge_conflict_versions(repo_path, base, ours, theirs, ours_first=True)
    theirs_first = _merge_conflict_versions(repo_path, base, ours, theirs, ours_first=False)
    try:
        ours_first_text = ours_first.decode("utf-8")
        theirs_first_text = theirs_first.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("The merged result contains text that the editor cannot represent.") from exc
    return ConflictResolutionData(
        ours_text=ours_text,
        theirs_text=theirs_text,
        ours_first_text=ours_first_text,
        theirs_first_text=theirs_first_text,
    )


def write_conflict_resolution(
    repo_path: str, expected: ConflictComparison, content: str,
) -> GitResult:
    try:
        base, ours, theirs = _conflict_versions(repo_path, expected.path)
    except ValueError as exc:
        return GitResult(False, 1, "", str(exc))
    if (expected.base, expected.ours, expected.theirs) != (base, ours, theirs):
        return GitResult(False, 1, "", "The conflict changed. Refresh and compare again.")

    target = Path(repo_path) / expected.path
    if target.is_symlink():
        return GitResult(False, 1, "", "Cannot write a merge result over a symbolic link.")
    try:
        target.write_text(content, encoding="utf-8")
    except OSError as exc:
        return GitResult(False, 1, "", f"Unable to write the merge result: {exc}")
    return resolve_conflict(repo_path, expected.path, "manual", expected=expected)


def resolve_conflict(
    repo_path: str, path: str, strategy: str, expected: ConflictComparison | None = None,
) -> GitResult:
    if strategy not in ("ours", "theirs", "manual"):
        return GitResult(False, 1, "", f"Invalid strategy: {strategy}")
    try:
        base, ours, theirs = _conflict_versions(repo_path, path)
    except ValueError as exc:
        return GitResult(False, 1, "", str(exc))
    if expected and (expected.path, expected.base, expected.ours, expected.theirs) != (path, base, ours, theirs):
        return GitResult(False, 1, "", "The conflict changed. Refresh and compare again.")
    if strategy == "manual":
        check = run_git(["--literal-pathspecs", "diff", "--check", "--", path], cwd=repo_path)
        if "leftover conflict marker" in check.stdout:
            return GitResult(False, 1, "", f"Remove the conflict markers from {path} before staging it.")
        if check.returncode not in (0, 2):  # --check also reports whitespace issues with exit code 2.
            return check
    else:
        chosen = ours if strategy == "ours" else theirs
        if chosen is None:
            return run_git(["--literal-pathspecs", "rm", "--", path], cwd=repo_path)
        if chosen.mode == "160000":
            return GitResult(False, 1, "", "Resolve this submodule manually, then mark it resolved.")
        res = run_git(["--literal-pathspecs", "checkout", f"--{strategy}", "--", path], cwd=repo_path)
        if not res.ok:
            return res
    return run_git(["--literal-pathspecs", "add", "--", path], cwd=repo_path)


def get_last_commit_message(repo_path: str) -> str:
    res = run_git(["log", "-1", "--pretty=%B"], cwd=repo_path)
    return res.stdout.strip() if res.ok else ""


def commit(
    repo_path: str,
    message: str,
    amend: bool = False,
    signoff: bool = False,
    no_verify: bool = False,
) -> GitResult:
    args = ["commit", "-m", message]
    if amend:
        args.append("--amend")
    if signoff:
        args.append("--signoff")
    if no_verify:
        args.append("--no-verify")
    return run_git(args, cwd=repo_path)


def get_diff(
    repo_path: str,
    path: str | None = None,
    staged: bool = False,
    commit_hash: str | None = None,
    untracked: bool = False,
    whole_file: bool = True,
) -> str:
    if untracked and path:
        full = Path(repo_path) / path
        if full.is_file():
            try:
                content = full.read_text(encoding="utf-8", errors="replace")
            except Exception as exc:
                return f"Cannot read file: {exc}"
            lines = content.splitlines()
            max_lines = 20000 if whole_file else 2000
            header = f"diff --git a/{path} b/{path}\nnew file mode 100644\n--- /dev/null\n+++ b/{path}\n@@ -0,0 +1,{len(lines)} @@\n"
            body = "\n".join(f"+{ln}" for ln in lines[:max_lines])
            if len(lines) > max_lines:
                body += "\n... (truncated)"
            return header + body
        return ""

    ctx_flag = "-U999999" if whole_file else "-U3"

    if commit_hash:
        args = ["show", "--format=", "--patch", ctx_flag, commit_hash]
        if path:
            args.extend(["--", path])
        res = run_git(args, cwd=repo_path)
        return res.stdout if res.ok else res.stderr

    args = ["diff", ctx_flag]
    if staged:
        args.append("--cached")
    if path:
        args.extend(["--", path])
    res = run_git(args, cwd=repo_path)
    return res.stdout if res.ok else res.stderr


def get_added_file_diff(repo_path: str, path: str, staged: bool = False, whole_file: bool = True) -> str:
    if staged:
        res = run_git(["show", f":{path}"], cwd=repo_path)
        if not res.ok:
            return res.stderr
        content = res.stdout
    else:
        full = Path(repo_path) / path
        if not full.is_file():
            return ""
        try:
            content = full.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            return f"Cannot read file: {exc}"

    lines = content.splitlines()
    max_lines = 20000 if whole_file else 2000
    header = (
        f"diff --git a/{path} b/{path}\nnew file mode 100644\n"
        f"--- /dev/null\n+++ b/{path}\n@@ -0,0 +1,{len(lines)} @@\n"
    )
    body = "\n".join(f"+{line}" for line in lines[:max_lines])
    if len(lines) > max_lines:
        body += "\n... (truncated)"
    return header + body


_HUNK_RE = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@(.*)$")


def parse_unified_diff(diff_text: str) -> list[SideBySideRow]:
    rows: list[SideBySideRow] = []
    left_no = 0
    right_no = 0
    pending_del: list[tuple[int, str]] = []
    pending_add: list[tuple[int, str]] = []

    def flush_pending() -> None:
        nonlocal pending_del, pending_add
        count = max(len(pending_del), len(pending_add))
        for idx in range(count):
            if idx < len(pending_del):
                l_no, l_txt = pending_del[idx]
                l_kind = "del"
            else:
                l_no, l_txt, l_kind = None, "", "empty"
            if idx < len(pending_add):
                r_no, r_txt = pending_add[idx]
                r_kind = "add"
            else:
                r_no, r_txt, r_kind = None, "", "empty"
            rows.append(SideBySideRow(l_no, l_txt, l_kind, r_no, r_txt, r_kind))
        pending_del = []
        pending_add = []

    for line in diff_text.splitlines():
        if line.startswith(("diff --git", "index ", "--- ", "+++ ", "new file ", "deleted file ")):
            flush_pending()
            rows.append(SideBySideRow(None, line, "header", None, line, "header"))
            continue
        m = _HUNK_RE.match(line)
        if m:
            flush_pending()
            left_no = int(m.group(1))
            right_no = int(m.group(2))
            rows.append(SideBySideRow(None, line, "header", None, line, "header"))
            continue
        if line.startswith("-"):
            pending_del.append((left_no, line[1:]))
            left_no += 1
        elif line.startswith("+"):
            pending_add.append((right_no, line[1:]))
            right_no += 1
        elif line.startswith(" "):
            flush_pending()
            rows.append(SideBySideRow(left_no, line[1:], "context", right_no, line[1:], "context"))
            left_no += 1
            right_no += 1
        elif line.startswith("\\"):
            flush_pending()
            rows.append(SideBySideRow(None, line, "header", None, line, "header"))

    flush_pending()
    return rows


def get_log(
    repo_path: str,
    limit: int = 250,
    branch: str | None = None,
    search: str | None = None,
    file_path: str | None = None,
    all_branches: bool = True,
) -> list[CommitInfo]:
    sep = "\x1f"
    rec_sep = "\x1e"
    fmt = sep.join(["%H", "%h", "%P", "%an", "%ae", "%aI", "%ar", "%s", "%b", "%D"]) + rec_sep
    args = ["log", f"--max-count={limit}", f"--pretty=format:{fmt}", "--topo-order"]
    if branch:
        args.append(branch)
    elif all_branches:
        args.append("--all")
    if search:
        args.extend(["--grep", search, "-i"])
    if file_path:
        args.extend(["--", file_path])

    res = run_git(args, cwd=repo_path)
    if not res.ok or not res.stdout.strip():
        return []

    commits: list[CommitInfo] = []
    for record in res.stdout.split(rec_sep):
        record = record.strip("\n\r")
        if not record:
            continue
        parts = record.split(sep)
        if len(parts) < 10:
            continue
        refs_raw = parts[9].strip()
        refs = [r.strip() for r in refs_raw.split(",") if r.strip()] if refs_raw else []
        commits.append(
            CommitInfo(
                hash=parts[0],
                short_hash=parts[1],
                parents=parts[2].split() if parts[2].strip() else [],
                author_name=parts[3],
                author_email=parts[4],
                date_iso=parts[5],
                relative_date=parts[6],
                subject=parts[7],
                body=parts[8].strip(),
                refs=refs,
            )
        )
    compute_graph_lanes(commits)
    return commits


def compute_graph_lanes(commits: list[CommitInfo]) -> None:
    """Assign topological lane positions and edges for Cairo graph drawing."""
    active: list[str | None] = []

    for c in commits:
        if c.hash in active:
            lane = active.index(c.hash)
        else:
            if None in active:
                lane = active.index(None)
                active[lane] = c.hash
            else:
                lane = len(active)
                active.append(c.hash)

        c.lane = lane
        c.in_lanes = [idx for idx, h in enumerate(active) if h is not None]

        # Collapse duplicate pointers to this commit
        for idx in range(len(active)):
            if idx != lane and active[idx] == c.hash:
                active[idx] = None

        edges: list[tuple[int, int, int]] = []
        if not c.parents:
            active[lane] = None
        else:
            first_parent = c.parents[0]
            if first_parent in active:
                target_lane = active.index(first_parent)
                active[lane] = None
                edges.append((lane, target_lane, target_lane))
            else:
                active[lane] = first_parent
                edges.append((lane, lane, lane))

            for extra_parent in c.parents[1:]:
                if extra_parent in active:
                    p_lane = active.index(extra_parent)
                elif None in active:
                    p_lane = active.index(None)
                    active[p_lane] = extra_parent
                else:
                    p_lane = len(active)
                    active.append(extra_parent)
                edges.append((lane, p_lane, p_lane))

        while active and active[-1] is None:
            active.pop()

        c.out_lanes = [idx for idx, h in enumerate(active) if h is not None]
        c.edges = edges


def get_commit_files(repo_path: str, commit_hash: str) -> list[tuple[str, str]]:
    res = run_git(
        ["diff-tree", "--no-commit-id", "--name-status", "-r", "--root", commit_hash],
        cwd=repo_path,
    )
    if not res.ok:
        return []
    items: list[tuple[str, str]] = []
    for line in res.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) >= 2:
            items.append((parts[0], parts[-1]))
    return items


def get_branches(repo_path: str) -> list[BranchInfo]:
    fmt = "%(HEAD)%09%(refname)%09%(refname:short)%09%(upstream:short)%09%(upstream:track,nobracket)%09%(objectname:short)%09%(contents:subject)"
    res = run_git(
        ["for-each-ref", f"--format={fmt}", "refs/heads", "refs/remotes"],
        cwd=repo_path,
    )
    if not res.ok:
        return []
    branches: list[BranchInfo] = []
    for line in res.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) < 7:
            continue
        head_mark, full_ref, short_name, upstream, track, obj_hash, subj = parts[:7]
        if full_ref.endswith("/HEAD"):
            continue
        is_remote = full_ref.startswith("refs/remotes/")
        ahead = 0
        behind = 0
        m_a = re.search(r"ahead (\d+)", track)
        m_b = re.search(r"behind (\d+)", track)
        if m_a:
            ahead = int(m_a.group(1))
        if m_b:
            behind = int(m_b.group(1))
        branches.append(
            BranchInfo(
                name=short_name,
                is_remote=is_remote,
                is_current=(head_mark.strip() == "*"),
                upstream=upstream,
                ahead=ahead,
                behind=behind,
                last_hash=obj_hash,
                last_subject=subj,
            )
        )
    return branches


def create_branch(
    repo_path: str,
    name: str,
    start_point: str = "HEAD",
    checkout: bool = True,
) -> GitResult:
    if checkout:
        return run_git(["checkout", "-b", name, start_point], cwd=repo_path)
    return run_git(["branch", name, start_point], cwd=repo_path)


def checkout_branch(repo_path: str, name: str) -> GitResult:
    return run_git(["checkout", name], cwd=repo_path)


def delete_branch(repo_path: str, name: str, force: bool = False) -> GitResult:
    return run_git(["branch", "-D" if force else "-d", name], cwd=repo_path)


def merge_branch(
    repo_path: str,
    branch: str,
    no_ff: bool = False,
    squash: bool = False,
) -> GitResult:
    args = ["merge"]
    if no_ff:
        args.append("--no-ff")
    if squash:
        args.append("--squash")
    args.append(branch)
    return run_git(args, cwd=repo_path)


def merge_abort(repo_path: str) -> GitResult:
    return run_git(["merge", "--abort"], cwd=repo_path)


def rebase_branch(repo_path: str, onto: str) -> GitResult:
    return run_git(["rebase", onto], cwd=repo_path)


def rebase_continue(repo_path: str) -> GitResult:
    return run_git(["rebase", "--continue"], cwd=repo_path, env_extra={"GIT_EDITOR": "true"})


def rebase_abort(repo_path: str) -> GitResult:
    return run_git(["rebase", "--abort"], cwd=repo_path)


def cherry_pick(repo_path: str, commit_hash: str) -> GitResult:
    return run_git(["cherry-pick", commit_hash], cwd=repo_path)


def revert_commit(repo_path: str, commit_hash: str) -> GitResult:
    return run_git(["revert", "--no-edit", commit_hash], cwd=repo_path)


def reset_to_commit(repo_path: str, commit_hash: str, mode: str = "mixed") -> GitResult:
    if mode not in ("soft", "mixed", "hard"):
        return GitResult(False, 1, "", f"Invalid reset mode: {mode}")
    return run_git(["reset", f"--{mode}", commit_hash], cwd=repo_path)


def get_tags(repo_path: str) -> list[TagInfo]:
    fmt = "%(refname:short)%09%(objectname:short)%09%(creatordate:short)%09%(contents:subject)"
    res = run_git(["for-each-ref", "--sort=-creatordate", f"--format={fmt}", "refs/tags"], cwd=repo_path)
    if not res.ok:
        return []
    tags: list[TagInfo] = []
    for line in res.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) >= 2:
            tags.append(
                TagInfo(
                    name=parts[0],
                    target_hash=parts[1],
                    date_iso=parts[2] if len(parts) > 2 else "",
                    subject=parts[3] if len(parts) > 3 else "",
                )
            )
    return tags


def create_tag(
    repo_path: str,
    name: str,
    target: str = "HEAD",
    message: str | None = None,
) -> GitResult:
    args = ["tag"]
    if message:
        args.extend(["-a", name, target, "-m", message])
    else:
        args.extend([name, target])
    return run_git(args, cwd=repo_path)


def delete_tag(repo_path: str, name: str) -> GitResult:
    return run_git(["tag", "-d", name], cwd=repo_path)


def get_remotes(repo_path: str) -> list[RemoteInfo]:
    res = run_git(["remote", "-v"], cwd=repo_path)
    if not res.ok:
        return []
    by_name: dict[str, dict[str, str]] = {}
    for line in res.stdout.splitlines():
        m = re.match(r"^(\S+)\s+(\S+)\s+\((fetch|push)\)$", line.strip())
        if not m:
            continue
        name, url, kind = m.groups()
        by_name.setdefault(name, {})[kind] = url
    return [
        RemoteInfo(
            name=name,
            fetch_url=urls.get("fetch", ""),
            push_url=urls.get("push", urls.get("fetch", "")),
        )
        for name, urls in by_name.items()
    ]


def add_remote(repo_path: str, name: str, url: str) -> GitResult:
    return run_git(["remote", "add", name, url], cwd=repo_path)


def remove_remote(repo_path: str, name: str) -> GitResult:
    return run_git(["remote", "remove", name], cwd=repo_path)


def set_remote_url(repo_path: str, name: str, url: str) -> GitResult:
    return run_git(["remote", "set-url", name, url], cwd=repo_path)


def fetch(repo_path: str, remote: str = "--all", prune: bool = False) -> GitResult:
    args = ["fetch", remote]
    if prune:
        args.append("--prune")
    return run_git(args, cwd=repo_path, timeout=300)


def pull(
    repo_path: str,
    remote: str | None = None,
    branch: str | None = None,
    rebase: bool = False,
) -> GitResult:
    args = ["pull"]
    if rebase:
        args.append("--rebase")
    if remote:
        args.append(remote)
        if branch:
            args.append(branch)
    return run_git(args, cwd=repo_path, timeout=300)


def push(
    repo_path: str,
    remote: str | None = None,
    branch: str | None = None,
    force_with_lease: bool = False,
    set_upstream: bool = False,
    tags: bool = False,
) -> GitResult:
    args = ["push"]
    if force_with_lease:
        args.append("--force-with-lease")
    if set_upstream:
        args.append("-u")
    if tags:
        args.append("--tags")
    if remote:
        args.append(remote)
        if branch:
            args.append(branch)
    return run_git(args, cwd=repo_path, timeout=300)


def get_stashes(repo_path: str) -> list[StashInfo]:
    res = run_git(["stash", "list", "--pretty=format:%gd%x09%gs"], cwd=repo_path)
    if not res.ok:
        return []
    stashes: list[StashInfo] = []
    for idx, line in enumerate(res.stdout.splitlines()):
        parts = line.split("\t", 1)
        if not parts:
            continue
        ref = parts[0].strip()
        msg = parts[1].strip() if len(parts) > 1 else ""
        branch = ""
        m = re.match(r"^(?:WIP on|On)\s+([^:]+):\s*(.*)$", msg)
        if m:
            branch = m.group(1)
        stashes.append(StashInfo(index=idx, ref=ref, branch=branch, message=msg))
    return stashes


def stash_save(
    repo_path: str,
    message: str = "",
    include_untracked: bool = False,
    keep_index: bool = False,
) -> GitResult:
    args = ["stash", "push"]
    if include_untracked:
        args.append("-u")
    if keep_index:
        args.append("-k")
    if message:
        args.extend(["-m", message])
    return run_git(args, cwd=repo_path)


def stash_apply(repo_path: str, ref: str) -> GitResult:
    return run_git(["stash", "apply", ref], cwd=repo_path)


def stash_pop(repo_path: str, ref: str) -> GitResult:
    return run_git(["stash", "pop", ref], cwd=repo_path)


def stash_drop(repo_path: str, ref: str) -> GitResult:
    return run_git(["stash", "drop", ref], cwd=repo_path)


def stash_diff(repo_path: str, ref: str, whole_file: bool = True) -> str:
    ctx_flag = "-U999999" if whole_file else "-U3"
    res = run_git(["stash", "show", "-p", ctx_flag, ref], cwd=repo_path)
    return res.stdout if res.ok else res.stderr


def list_tracked_files(repo_path: str) -> list[str]:
    res = run_git(["ls-files"], cwd=repo_path)
    if not res.ok:
        return []
    return [line for line in res.stdout.splitlines() if line.strip()]


def get_blame(repo_path: str, file_path: str) -> list[BlameLine]:
    res = run_git(["blame", "--line-porcelain", "--", file_path], cwd=repo_path)
    if not res.ok:
        return []

    lines: list[BlameLine] = []
    commits_meta: dict[str, tuple[str, str]] = {}
    cur_hash = ""
    cur_author = ""
    cur_date = ""
    cur_line_no = 0

    for raw in res.stdout.splitlines():
        if raw.startswith("\t"):
            content = raw[1:]
            if cur_hash in commits_meta and not cur_author:
                cur_author, cur_date = commits_meta[cur_hash]
            else:
                commits_meta[cur_hash] = (cur_author, cur_date)
            lines.append(
                BlameLine(
                    commit_hash=cur_hash,
                    short_hash=cur_hash[:8],
                    author=cur_author,
                    date=cur_date,
                    line_no=cur_line_no,
                    content=content,
                )
            )
            cur_author = ""
            cur_date = ""
            continue

        m = re.match(r"^([0-9a-f]{40})\s+\d+\s+(\d+)", raw)
        if m:
            cur_hash = m.group(1)
            cur_line_no = int(m.group(2))
            if cur_hash in commits_meta:
                cur_author, cur_date = commits_meta[cur_hash]
        elif raw.startswith("author "):
            cur_author = raw[7:].strip()
        elif raw.startswith("author-time "):
            try:
                import datetime
                ts = int(raw[12:].strip())
                cur_date = datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")
            except Exception:
                cur_date = ""

    return lines
