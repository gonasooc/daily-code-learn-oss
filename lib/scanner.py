import os
import stat


class ScannedRepos(list):
    """List-compatible scan results carrying partial directory traversal errors."""

    def __init__(self, values=(), errors=None):
        super().__init__(values)
        self.errors = list(errors or [])


def get_path_identity(path):
    """Return a filesystem identity that survives aliases and path casing."""
    info = os.stat(path, follow_symlinks=True)
    return info.st_dev, info.st_ino


def get_directory_ancestor_identities(path):
    """Return identities for a directory and every resolved ancestor."""
    identities = set()
    current = os.path.realpath(os.path.abspath(path))
    while True:
        identities.add(get_path_identity(current))
        parent = os.path.dirname(current)
        if parent == current:
            break
        current = parent
    return identities


def _probe_git_repo(path):
    """Recognize regular repositories and linked worktrees, surfacing OSErrors."""
    git_entry = os.path.join(path, ".git")
    try:
        info = os.stat(git_entry, follow_symlinks=True)
    except (FileNotFoundError, NotADirectoryError):
        return False
    return stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)


def _is_git_repo(path):
    """Recognize regular repositories and linked worktrees."""
    try:
        return _probe_git_repo(path)
    except OSError:
        return False


def scan_repos(root_path, max_depth=1):
    """Return repositories under root_path up to max_depth levels deep.

    Depth 1 means direct children, preserving the original behavior. Once a
    repository is found its contents are not traversed, which prevents nested
    dependencies from being treated as workspace repositories. Unreadable
    subdirectories are recorded on the returned ``ScannedRepos.errors`` list
    so healthy sibling repositories under the same root are still discovered.
    """
    repos = []
    scan_errors = []
    if not os.path.isdir(root_path) or max_depth < 1:
        return ScannedRepos()

    root_path = os.path.abspath(root_path)
    try:
        if _probe_git_repo(root_path):
            return ScannedRepos([root_path])
    except OSError as error:
        return ScannedRepos(errors=[(root_path, error)])

    def _record_walk_error(error):
        error_path = getattr(error, "filename", None) or root_path
        scan_errors.append((error_path, error))

    for current_path, dir_names, _file_names in os.walk(
        root_path,
        onerror=_record_walk_error,
    ):
        relative = os.path.relpath(current_path, root_path)
        current_depth = 0 if relative == "." else len(relative.split(os.sep))

        if current_depth >= max_depth:
            dir_names[:] = []
            continue

        can_descend = (current_depth + 1) < max_depth
        kept_dirs = []
        for name in sorted(dir_names):
            if name == ".git":
                continue
            full_path = os.path.join(current_path, name)
            try:
                is_repo = _probe_git_repo(full_path)
            except OSError as error:
                scan_errors.append((full_path, error))
                continue
            if is_repo:
                repos.append(full_path)
            elif can_descend:
                kept_dirs.append(name)
        dir_names[:] = kept_dirs

    unique_repos = {}
    ordered_repos = sorted(
        set(repos),
        key=lambda path: (
            os.path.normcase(os.path.abspath(path))
            != os.path.normcase(os.path.realpath(path)),
            path,
        ),
    )
    for repo_path in ordered_repos:
        try:
            identity = get_path_identity(repo_path)
        except OSError as error:
            scan_errors.append((repo_path, error))
            continue
        unique_repos.setdefault(identity, repo_path)
    return ScannedRepos(unique_repos.values(), errors=scan_errors)
