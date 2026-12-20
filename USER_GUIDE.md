# Softiva Git — User Guide

**Softiva Git** (`softiva-git-gtk`) is a native Linux Git GUI inspired by TortoiseGit, built with Python 3, GTK 4, and Libadwaita.

---

## 1. Installation & Launching

### Install Launcher, Icon, & File-Manager Integration

Open a terminal in the root of your Softiva Git checkout, the folder containing `README.md` and `integration/`.

```bash
./integration/install.sh
```
This automatically:
1. Checks and installs missing system packages (`git`, `python3-gi`, `gir1.2-gtk-4.0`, `gir1.2-adw-1`) via `apt-get`, `dnf`, `pacman`, or `zypper`.
2. Installs the CLI command to `~/.local/bin/softiva-git`.
3. Installs the desktop launcher and SVG icon (`Softiva Git` in your app menu).
4. Installs **Nautilus right-click scripts** (`Scripts → Softiva Git → Git Commit... / Show Log / Git Sync... / Switch & Merge...`).

### Launch from Terminal
```bash
softiva-git [path] [--command <view>]
```
Supported `--command` (`-c`) values:
- `commit` / `status` / `diff` — Commit & Check for Modifications
- `log` — Show Log (commit graph)
- `branches` / `switch` / `merge` / `rebase` — Branches & Tags
- `sync` / `pull` / `push` / `fetch` — Sync & Remotes
- `stash` — Stash Manager
- `blame` — Blame / Annotate
- `clone` — Open Clone Repository dialog
- `init` — Open Create Repository (`git init`) dialog
- `accounts` — Open Accounts & Git Sign-In dialog

Pass `--no-auto-install` (or set `SOFTIVA_GIT_NO_AUTO_INSTALL=1`) to disable automatic system package installation on startup.

---

## 2. Accounts & Sign-In (Git, GitHub, GitLab, Private GitLab)

Click the **Accounts** icon in the top-right HeaderBar (or **Accounts / Sign In...** inside the Clone dialog) to configure:

### Git Global Identity
Set your global `user.name` and `user.email` used for commits when a repository does not have a local override.

### Sign-In Providers
1. **GitHub** (`github.com`):
   - Paste a GitHub Personal Access Token (classic `repo` scope, or fine-grained with Repository Contents read/write) and click **Verify & Sign In to GitHub**.
   - Or click **Import from GitHub CLI (gh)** if you are already logged in via `gh auth login`.
2. **GitLab** (`gitlab.com`):
   - Paste a GitLab Personal Access Token (`read_repository`, `write_repository`, `read_user`) and click **Verify & Sign In to GitLab**.
3. **GitLab (Private / Self-Hosted)**:
   - Enter your server URL (e.g. `https://gitlab.company.com`) and Personal Access Token.
   - Toggle **Verify SSL Certificate** off only if your internal server uses a self-signed certificate.
4. **Git (Generic HTTPS)**:
   - Enter any Git server host/URL (e.g. `git.company.com`), **Username**, and **Password / Token**, then click **Save Git Credentials**.

Credentials are stored with `0600` permissions in `~/.config/softiva-git-gtk/accounts.json` and are automatically supplied to `git clone`, `fetch`, `pull`, and `push`.

---

## 3. Opening, Cloning, & Initializing Repositories

Click the **Repository menu** button in the top-left of the HeaderBar to:
- **Open Local Repository...** — Browse to any folder inside a Git repository.
- **Clone Repository...** — Enter the URL, Parent Directory, optional Folder Name, optional Branch, and toggle recursive submodules. Live `git clone --progress` output is shown; **Cancel** terminates an active clone.
- **Create Repository Here (git init)...** — Initialize a new repository with a custom initial branch (default `main`) or as a bare repository.
- **Recent Repositories** — Quickly switch between previously opened repositories.

---

## 4. Commit & Check for Modifications (`Commit` tab)

- **Staged Changes** (top-left) & **Unstaged / Untracked Changes** (bottom-left):
  - Click `+` to stage a file, `-` to unstage, or `↺` to discard working-tree changes / delete an untracked file (with confirmation).
  - Use **Stage All** / **Unstage All** in the toolbar for bulk operations.
  - **Conflict resolution** — Select a conflicted file or click **Compare** to inspect both versions. The preview opens side by side and leaves your saved diff preference unchanged.
  - **In-progress Merge / Rebase**: Shows a status banner with **Continue** (for rebase) and **Abort** controls.
- **Commit Message**:
  - Enter a message, optionally check **Amend last commit** (auto-fills the previous message) or **Sign-off**, then click **Commit** or **Commit & Push**.
- **Diff Preview** (right pane):
  - Switch between **Unified** and **Side-by-Side** (with synchronized scrolling and line numbers). Your preference is saved automatically.

### Resolving a conflict

**Ours** on the left highlights changes in red. **Theirs** on the right highlights changes in green. The panes show the two versions Git saved in the index before you edited the file. During a merge, Ours is the current branch and Theirs is the incoming branch. During a rebase, Ours is the result built on the target branch so far and Theirs is the commit being replayed.

- Choose **Use Ours** or **Use Theirs** to replace the **entire file** and stage it. This discards any edits you made to that file. If one side deleted it, **Accept Deletion** removes the file and stages the removal.
- Choose **Open Merge Editor** to compare both versions and edit a merged result. The editor keeps non-conflicting changes, lets you combine each conflict section in either order, and lets you insert selected lines from either side. Click **Stage Resolution** when the result is ready.
- To keep parts of both versions, edit the file in your editor, remove the conflict markers, save it, then choose **Mark Resolved**.
- Review the confirmation before proceeding. **Cancel** leaves the working file and index unchanged. Once all conflicts are resolved, commit the merge or continue the rebase.

Binary files and files over 2 MiB or 20,000 lines show a summary instead of a text preview. You can still choose either version. **Stage All** and **Unstage All** are disabled while conflicts remain. You can still stage individual non-conflicted files.

---

## 5. Show Log (`Show Log` tab)

- **Commit Graph**: Color-coded Cairo branch/merge graph with `HEAD`, branch, and tag badges, author, relative date, and short hash.
- **Search & Filter**: Search commit messages and toggle **All Branches**.
- **Commit Details & Files**: Select any commit to inspect its full hash, author, date, message body, changed files, and per-file or full-commit diff.
- **Commit Actions** (top action bar):
  - **Branch Here** — Create a new branch starting at the selected commit.
  - **Tag Here** — Create a lightweight or annotated tag on the selected commit.
  - **Checkout** — Checkout the commit (detached `HEAD`).
  - **Cherry-Pick** — Apply the selected commit onto the current branch.
  - **Revert** — Create a new commit that reverts the selected commit.
  - **Reset (Mixed)** / **Reset (Hard)** — Reset the current branch to the selected commit.

---

## 6. Branches & Tags (`Branches` tab)

- **Branches**: View local and remote branches with ahead/behind counts (`↑ / ↓`) and last commit info.
  - Actions per branch: **Switch**, **Merge**, **Rebase**, and **Delete** (offers force-delete `-D` if not fully merged).
- **Tags**: View tags, **Checkout** a tag, or **Delete** a tag.
- Use **Create Branch...** or **Create Tag...** in the toolbar to create new refs.

---

## 7. Sync & Remotes (`Sync` tab)

- Configure **Remote** (default `origin`) and optional **Branch**.
- Options: **Pull with Rebase**, **Fetch --prune**, **Push --force-with-lease**, and **Push Tags**.
- Run **Fetch All**, **Pull**, or **Push** and watch the live **Command Output** log.
- **Configured Remotes**: View, **Add Remote...**, or remove remotes.

---

## 8. Stash Manager (`Stash` tab)

- Enter an optional message, choose **Include Untracked (-u)** or **Keep Index (-k)**, and click **Stash Save**.
- Select any stash to preview its diff, then **Pop**, **Apply**, or **Drop** it.

---

## 9. Blame / Annotate (`Blame` tab)

- Filter tracked files in the left pane and select a file to view line-by-line commit hash, author, date, and line numbers.

---

## 10. Configuration & Data Locations

- App settings & recent repos: `~/.config/softiva-git-gtk/config.json`
- Saved accounts & tokens (`0600`): `~/.config/softiva-git-gtk/accounts.json`
