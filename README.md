# Softiva Git (`softiva-git-gtk`)

A native Linux **TortoiseGit-inspired Git GUI** built with **Python 3**, **GTK 4**, and **Libadwaita**.

## Features

- **Commit & Check for Modifications**: Stage/unstage individual files or all changes, discard changes, resolve merge conflicts with an editable merge view, amend last commit, sign-off, Commit & Push.
- **Unified & Side-by-Side Diff Viewer**: Syntax-colored diffs with synchronized scrolling and line numbers.
- **Show Log**: Cairo-rendered commit graph, branch/tag/HEAD badges, message search, changed-files list, diff preview, and commit actions (Checkout, Create Branch, Create Tag, Cherry-Pick, Revert, Reset Soft/Mixed/Hard).
- **Branches & Tags**: Create branch, Switch/Checkout, Merge, Rebase, Delete branch (safe & force), Create/Delete tags.
- **Sync & Remotes**: Fetch All (with `--prune`), Pull (with `--rebase`), Push (with `--force-with-lease` and `--tags`), Add/Remove remotes, live command output log.
- **Stash Manager**: Save stash (with `-u` untracked / `-k` keep index), Pop, Apply, Drop, and diff preview.
- **Blame / Annotate**: Filter tracked files and inspect line-by-line commit/author/date annotations.
- **Clone & Init + Recent Repos**: Clone repositories, initialize new repos, and switch quickly between recent repositories.
- **Desktop & File Manager Integration**: `.desktop` launcher + Nautilus right-click scripts (`Softiva Git -> Git Commit...`, `Show Log`, `Git Sync...`, `Switch & Merge...`).

## Documentation

See [USER_GUIDE.md](USER_GUIDE.md) for full instructions on signing in (Git, GitHub, GitLab, Private GitLab), cloning, committing, viewing logs, branching, syncing, stashing, and blame.

Run all commands below from the root of your Softiva Git checkout, the folder containing `README.md` and `integration/`.

## Running

```bash
python3 -m softiva_git.main
```

You can also pass a repository path or a file inside it as the first argument. Use `--command` to choose a view (`commit`, `log`, `branches`, `sync`, `stash`, `blame`, `clone`, or `init`).

## Installing Launcher & File Manager Scripts

```bash
./integration/install.sh
```

## Running Tests

```bash
python3 -m unittest discover -s tests -v
```
