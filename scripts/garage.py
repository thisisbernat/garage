#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""garage helper CLI (Python 3.9+ stdlib only; macOS & Linux)."""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import os
import posixpath
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Iterable, Iterator

FIELD_ORDER = {
    "url": 1,
    "path": 2,
    "ref": 3,
    "sha": 4,
    "origin": 5,
    "license": 6,
    "licensePath": 7,
    "licenseDeclared": 8,
    "licenseDeclaredIn": 9,
    "state": 10,
    "forge": 11,
    "takenAt": 12,
    "companionsMissing": 13,
    "shellPointers": 14,
    "scope": 1,
}

# Values `tune-it --forge` accepts, and so the only ones an entry may record.
KNOWN_FORGES = ["gitlab"]

GARAGE_GITIGNORE_ENTRIES = [
    "wiring.json",
    "pruned.json",
    ".DS_Store",
    "*.tmp.*",
]

# Keep aligned with ## Foreign sidecars in skills/tune-it/references/harness-features.md.
KNOWN_SIDECARS: list[tuple[str, str]] = [
    ("agents/openai.yaml", "codex"),
]

SKILL_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def garage_home() -> Path:
    env = os.environ.get("GARAGE_HOME", "").strip()
    if env:
        return Path(os.path.expanduser(env)).resolve()
    return Path.home() / ".garage"


def expand_tilde(path_str: str) -> Path:
    return Path(os.path.expanduser(path_str))


def contract_tilde(path: Path | str) -> str:
    s = str(path)
    home = str(Path.home()).rstrip("/")
    if home and (s == home or s.startswith(home + "/")):
        return "~" + s[len(home):]
    return s


def provenance_path() -> Path:
    return garage_home() / "provenance.json"


def wiring_path() -> Path:
    return garage_home() / "wiring.json"


def format_json_value(val: Any, indent: int) -> str:
    pad = " " * indent
    if isinstance(val, list):
        if not val:
            return "[]"
        if all(not isinstance(item, (dict, list)) for item in val) and len(val) <= 12:
            inline = "[" + ", ".join(json.dumps(item, ensure_ascii=False) for item in val) + "]"
            if len(inline) <= 100:
                return inline
        items = [(" " * (indent + 2)) + format_json_value(item, indent + 2) for item in val]
        return "[\n" + ",\n".join(items) + f"\n{pad}]"
    if isinstance(val, dict):
        if not val:
            return "{}"
        keys = sorted(val.keys(), key=lambda k: (FIELD_ORDER.get(k, 100), k))
        if (
            "scope" in val
            and "path" in val
            and len(keys) <= 3
            and all(not isinstance(val[k], (dict, list)) for k in keys)
        ):
            inner = ", ".join(
                f"{json.dumps(k, ensure_ascii=False)}: {json.dumps(val[k], ensure_ascii=False)}"
                for k in keys
            )
            return "{ " + inner + " }"
        pairs = [
            (" " * (indent + 2))
            + json.dumps(k, ensure_ascii=False)
            + ": "
            + format_json_value(val[k], indent + 2)
            for k in keys
        ]
        return "{\n" + ",\n".join(pairs) + f"\n{pad}}}"
    return json.dumps(val, ensure_ascii=False)


def atomic_write_json(path: Path, data: dict[str, Any], shared_last: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if shared_last:
        keys = sorted(k for k in data if k != "sharedFiles")
        if "sharedFiles" in data:
            keys.append("sharedFiles")
    else:
        keys = sorted(data.keys())

    if not keys:
        out = "{}\n"
    else:
        entries = [
            "  " + json.dumps(k, ensure_ascii=False) + ": " + format_json_value(data[k], 2)
            for k in keys
        ]
        out = "{\n" + ",\n".join(entries) + "\n}\n"

    tmp = path.with_name(f"{path.name}.tmp.{os.getpid()}")
    tmp.write_text(out, encoding="utf-8")
    os.replace(tmp, path)


def read_json_object(path: Path, label: str) -> dict[str, Any]:
    if not path.is_file():
        return {}
    raw = path.read_text(encoding="utf-8")
    if not raw.strip():
        return {}
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise SystemExit(f"{label} root must be a JSON object")
    return data


def read_provenance() -> dict[str, Any]:
    return read_json_object(provenance_path(), "provenance.json")


def write_provenance(data: dict[str, Any]) -> None:
    # Keep provenance.json portable: strip legacy embedded mounts/wires if present
    cleaned: dict[str, Any] = {}
    for k, v in data.items():
        if k != "sharedFiles" and isinstance(v, dict) and ("mounts" in v or "wires" in v):
            v = {fk: fv for fk, fv in v.items() if fk not in ("mounts", "wires")}
        cleaned[k] = v
    atomic_write_json(provenance_path(), cleaned, shared_last=True)


def read_wiring() -> dict[str, list[dict[str, Any]]]:
    data = read_json_object(wiring_path(), "wiring.json")
    wiring: dict[str, list[dict[str, Any]]] = {}
    for k, v in data.items():
        if isinstance(v, list):
            wiring[k] = [item for item in v if isinstance(item, dict) and "path" in item]

    # Transparently pick up legacy mounts.json if present
    legacy_mounts = garage_home() / "mounts.json"
    if not wiring and legacy_mounts.is_file():
        legacy_data = read_json_object(legacy_mounts, "mounts.json")
        for k, v in legacy_data.items():
            if isinstance(v, list):
                wiring[k] = [item for item in v if isinstance(item, dict) and "path" in item]

    # Transparently pick up any legacy mounts still stored in provenance.json
    prov = read_provenance()
    for k, entry in prov.items():
        if k == "sharedFiles" or not isinstance(entry, dict):
            continue
        legacy = entry.get("mounts")
        if isinstance(legacy, list) and legacy and k not in wiring:
            wiring[k] = [item for item in legacy if isinstance(item, dict) and "path" in item]
    return wiring


def write_wiring(wiring: dict[str, list[dict[str, Any]]]) -> None:
    cleaned = {k: v for k, v in wiring.items() if v}
    atomic_write_json(wiring_path(), cleaned, shared_last=False)


def pruned_path() -> Path:
    return garage_home() / "pruned.json"


def read_pruned() -> dict[str, list[str]]:
    data = read_json_object(pruned_path(), "pruned.json")
    return {k: [p for p in v if isinstance(p, str)] for k, v in data.items() if isinstance(v, list)}


def write_pruned(pruned: dict[str, list[str]]) -> None:
    # A garage from before pruned.json doesn't ignore it yet
    upgrade_garage_gitignore(garage_home())
    atomic_write_json(pruned_path(), {k: v for k, v in pruned.items() if v})


def by_location(paths: Iterable[str]) -> dict[tuple[str, str, str], str]:
    return {wire_location(expand_tilde(p)): contract_tilde(expand_tilde(p)) for p in paths}


def update_pruned(skill: str, add: set[str], drop: set[str]) -> None:
    """Record the links a prune dropped, and forget the ones wired or unwired since.

    For pruning and unwiring, call before write_wiring so that whoever sees a
    link gone from wiring.json can already tell whether it was only pruned.
    For wiring, call after write_wiring so a restored link is never absent from
    both files at once.
    """
    pruned = read_pruned()
    old = by_location(pruned.get(skill, []))
    dropped = by_location(drop)
    new = {loc: p for loc, p in old.items() if loc not in dropped}
    new.update(by_location(add))
    if new == old:
        return
    pruned[skill] = sorted(new.values())
    write_pruned(pruned)


def rebadge_pruned(old: str, new: str, wired_new: set[str]) -> None:
    """Move prune records across a skill rename, omitting paths now wired under new.

    Call after write_wiring so any path wired under new is already recorded in
    wiring.json before its prune record is dropped.
    """
    pruned = read_pruned()
    old_entries = pruned.get(old, [])
    existing_new_entries = pruned.get(new, [])
    if old not in pruned and not existing_new_entries:
        return

    merged_new = by_location(str(expand_tilde(p).parent / new) for p in old_entries)
    merged_new.update(by_location(existing_new_entries))
    wired = by_location(wired_new)

    updated = {k: v for k, v in pruned.items() if k not in (old, new)}
    remaining = sorted(p for loc, p in merged_new.items() if loc not in wired)
    if remaining:
        updated[new] = remaining

    if updated == pruned:
        return
    write_pruned(updated)


def is_git_repo(directory: Path) -> bool:
    return (directory / ".git").exists()


def git_run(
    directory: Path,
    args: list[str],
    check: bool = False,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(directory), *args],
        capture_output=True,
        text=True,
        check=check,
        env=env,
    )


def git_bytes(directory: Path, args: list[str], env: dict[str, str] | None = None, stdin: bytes = b"") -> bytes:
    """Run a git command whose input or output holds file names, which need not be valid text."""
    res = subprocess.run(["git", "-C", str(directory), *args], input=stdin, capture_output=True, env=env)
    if res.returncode != 0:
        raise SystemExit(f"git {args[0]} failed: {res.stderr.decode(errors='replace').strip()}")
    return res.stdout


def _git_identity_args(directory: Path) -> list[str]:
    name_res = git_run(directory, ["config", "--get", "user.name"])
    email_res = git_run(directory, ["config", "--get", "user.email"])
    extra: list[str] = []
    if name_res.returncode != 0 or not name_res.stdout.strip():
        extra.extend(["-c", "user.name=garage"])
    if email_res.returncode != 0 or not email_res.stdout.strip():
        extra.extend(["-c", "user.email=garage@local"])
    return extra


def git_commit_with_fallback(directory: Path, message: str) -> subprocess.CompletedProcess[str]:
    return git_run(directory, [*_git_identity_args(directory), "commit", "-m", message])


def literal_pathspec(path: str) -> str:
    """Make git match a path as written, so that `n[1].md` does not also match `n1.md`."""
    return f":(literal){path}"


def refuse_commit_mid_operation(directory: Path) -> None:
    """Exit if a merge, cherry-pick, or revert is unfinished.

    A commit made from HEAD plus a few paths would conclude it while dropping
    every other change it brings in.
    """
    for ref, operation in (("MERGE_HEAD", "merge"), ("CHERRY_PICK_HEAD", "cherry-pick"), ("REVERT_HEAD", "revert")):
        if git_run(directory, ["rev-parse", "--quiet", "--verify", ref]).returncode == 0:
            raise SystemExit(f"Cannot commit only some paths during a {operation}: finish or abort it in {directory} first")
    if git_run(directory, ["ls-files", "--unmerged"]).stdout.strip():
        raise SystemExit(f"Cannot commit only some paths with unresolved git conflicts: resolve them in {directory} first")


@contextlib.contextmanager
def locked_index(directory: Path) -> Iterator[Path]:
    """Hold git's own index.lock, and yield the path of the index it protects.

    `git commit -- <path>` holds it the same way: until it is released, no other
    `git add`, `git commit`, or garage commit can change the index or build on
    the same HEAD.
    """
    res = git_run(directory, ["rev-parse", "--git-path", "index"])
    if res.returncode != 0 or not res.stdout.strip():
        raise SystemExit(f"git rev-parse --git-path index failed: {res.stderr.strip()}")
    index = directory / res.stdout.strip()
    lock = Path(f"{index}.lock")
    try:
        os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o666))
    except FileExistsError:
        raise SystemExit(
            f"Nothing was committed: another git process is using {directory}. Try again once it finishes, "
            f"or delete {lock} if none is running"
        )
    except OSError as exc:
        raise SystemExit(f"Nothing was committed: cannot lock the git index: {exc}")
    try:
        yield index
    finally:
        lock.unlink(missing_ok=True)


def seed_staged_entries(directory: Path, paths: list[str], env: dict[str, str]) -> set[bytes]:
    """Copy what the real index holds for `paths` into the one `env` names, and return the file names.

    A file staged despite .gitignore is only tracked there, and `git add -A` would skip it.
    """
    entries = git_bytes(directory, ["ls-files", "--stage", "-z", "--", *paths])
    git_bytes(directory, ["update-index", "-z", "--index-info"], env, entries)
    return {entry.split(b"\t", 1)[1] for entry in entries.split(b"\0") if entry}


def drop_unstaged_ignored(directory: Path, paths: list[str], staged: set[bytes], env: dict[str, str]) -> None:
    """Drop ignored files the user has untracked with `git rm --cached` from the index `env` names."""
    ignored = git_bytes(
        directory, ["ls-files", "--cached", "--ignored", "--exclude-standard", "-z", "--", *paths], env
    )
    gone = [name for name in ignored.split(b"\0") if name and name not in staged]
    git_bytes(directory, ["update-index", "--force-remove", "-z", "--stdin"], env, b"".join(n + b"\0" for n in gone))


def git_commit_scoped_paths(directory: Path, message: str, paths: list[str]) -> str | None:
    """Atomically stage and commit only `paths` using an isolated temporary index.

    Commits the exact snapshot verified by `diff --cached` via `git commit` so
    repository hooks and signing config are honored while leaving any unrelated
    staged entries in the repository's real index untouched. Returns the short
    commit SHA, or None if `paths` have no changes relative to HEAD.
    """
    with locked_index(directory) as index, tempfile.TemporaryDirectory(
        prefix="garage-index-", dir=str(index.parent)
    ) as tmp:
        refuse_commit_mid_operation(directory)
        head_res = git_run(directory, ["rev-parse", "--verify", "HEAD"])
        has_head = head_res.returncode == 0
        head_sha = head_res.stdout.strip() if has_head else ""

        scoped_env = {**os.environ, "GIT_INDEX_FILE": str(Path(tmp) / "scoped")}
        if has_head:
            rt = git_run(directory, ["read-tree", head_sha], env=scoped_env)
            if rt.returncode != 0:
                raise SystemExit(f"git read-tree failed: {rt.stderr.strip()}")
        staged = seed_staged_entries(directory, paths, scoped_env)
        add_res = git_run(directory, ["add", "-A", "--", *paths], env=scoped_env)
        if add_res.returncode != 0:
            raise SystemExit(f"git add failed: {add_res.stderr.strip()}")
        drop_unstaged_ignored(directory, paths, staged, scoped_env)
        diff_args = ["diff", "--cached", "--quiet", head_sha] if has_head else ["diff", "--cached", "--quiet"]
        diff_res = git_run(directory, diff_args, env=scoped_env)
        if diff_res.returncode == 0:
            return None
        extra = _git_identity_args(directory)
        res = git_run(directory, [*extra, "commit", "-m", message], env=scoped_env)
        if res.returncode != 0:
            err = (res.stderr or res.stdout).strip()
            raise SystemExit(f"git commit failed: {err}")
        new_sha = git_run(directory, ["rev-parse", "--short", "HEAD"]).stdout.strip()

        # Refresh only the committed paths in the real index without disturbing other staged files
        refreshed = Path(tmp) / "refreshed"
        try:
            if index.exists():
                # With its timestamp, which git needs to notice files edited in the second it was written
                shutil.copy2(index, refreshed)
            rst = git_run(
                directory, ["reset", "-q", "HEAD", "--", *paths], env={**os.environ, "GIT_INDEX_FILE": str(refreshed)}
            )
            failure = None if rst.returncode == 0 else rst.stderr.strip()
            if failure is None:
                os.replace(refreshed, index)
        except OSError as exc:
            failure = str(exc)
        if failure is not None:
            recovery = shlex.join(["git", "-C", str(directory), "reset", "-q", "HEAD", "--", *paths])
            raise SystemExit(
                f"Committed {new_sha}, but the index could not be refreshed: {failure}\n"
                f"The index still holds the old version of those paths. Fix the cause, then run: {recovery}"
            )
        return new_sha


def ensure_garage_gitignore(home: Path) -> None:
    gi = home / ".gitignore"
    existing = gi.read_text(encoding="utf-8").splitlines() if gi.is_file() else []
    changed = False
    for entry in GARAGE_GITIGNORE_ENTRIES:
        if entry not in existing:
            existing.append(entry)
            changed = True
    if changed or not gi.is_file():
        gi.write_text("\n".join(existing) + "\n", encoding="utf-8")


def upgrade_garage_gitignore(home: Path, commit: bool = True) -> None:
    """Add the entries an older garage lacks, and commit them so its working tree stays clean.

    They are left for the next commit to carry when commit is False, .gitignore
    already has uncommitted changes, or git refuses.
    """
    gi = home / ".gitignore"
    existing = gi.read_text(encoding="utf-8").splitlines() if gi.is_file() else []
    if all(entry in existing for entry in GARAGE_GITIGNORE_ENTRIES):
        return
    commit = commit and is_git_repo(home) and git_run(home, ["rev-parse", "--verify", "HEAD"]).returncode == 0
    if commit:
        status = git_run(home, ["status", "--porcelain", "--", ".gitignore"])
        commit = status.returncode == 0 and not status.stdout.strip()
    ensure_garage_gitignore(home)
    if commit:
        try:
            git_commit_scoped_paths(home, "init: update .gitignore", [literal_pathspec(".gitignore")])
        except SystemExit as exc:
            print(f"Warning: while committing the updated .gitignore: {exc}", file=sys.stderr)


def skill_roots(skill: str | None) -> list[Path]:
    skills_dir = garage_home() / "skills"
    if skill:
        d = skills_dir / skill
        return [d] if d.is_dir() else []
    if not skills_dir.is_dir():
        return []
    return sorted(p for p in skills_dir.iterdir() if p.is_dir())


def md_files_under(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() == ".md")


def is_text_file(path: Path) -> bool:
    try:
        chunk = path.read_bytes()[:8192]
    except OSError:
        return False
    return b"\x00" not in chunk


def cmd_home(_args: argparse.Namespace) -> None:
    print(garage_home())


def cmd_init(args: argparse.Namespace) -> None:
    home = garage_home()
    (home / "skills").mkdir(parents=True, exist_ok=True)
    (home / "licenses").mkdir(parents=True, exist_ok=True)
    if not provenance_path().is_file():
        write_provenance({})
    if not wiring_path().is_file():
        write_wiring({})
    upgrade_garage_gitignore(home, commit=not args.no_git)

    git_note = "git disabled"
    if not args.no_git:
        if not is_git_repo(home):
            res = git_run(home, ["init"])
            if res.returncode != 0:
                raise SystemExit(f"git init failed: {res.stderr.strip()}")
        head_check = git_run(home, ["rev-parse", "--verify", "HEAD"])
        if head_check.returncode != 0:
            git_run(home, ["add", "-A"], check=True)
            commit_res = git_commit_with_fallback(home, "init: initialize garage")
            if commit_res.returncode != 0:
                raise SystemExit(f"Initial git commit failed: {commit_res.stderr.strip()}")
            git_note = "git initialized"
        else:
            git_note = "git ready"

    print(f"Initialized garage at {home} ({git_note})")


def nested_git_entries(root: Path) -> list[Path]:
    """Every .git directory or file inside root, without following directory symlinks."""
    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        if ".git" in dirnames:
            dirnames.remove(".git")
            found.append(Path(dirpath) / ".git")
        elif ".git" in filenames:
            found.append(Path(dirpath) / ".git")
    return sorted(found)


def ignored_files(home: Path, target: str) -> list[str]:
    """Paths under target that the garage's git history will not record (.DS_Store aside).

    A file staged despite .gitignore is not one of them: a scoped commit records it.
    """
    args = ["status", "--porcelain", "-z", "--ignored=matching", "--untracked-files=all", "--", literal_pathspec(target)]
    paths = [item[3:].decode(errors="replace") for item in git_bytes(home, args).split(b"\0") if item.startswith(b"!! ")]
    return sorted(p for p in paths if Path(p).name != ".DS_Store")


RESERVED_GARAGE_ENTRIES = {
    ".git",
    ".gitignore",
    "skills",
    "licenses",
    "provenance.json",
    "wiring.json",
    "pruned.json",
}


def path_digest(path: Path) -> str | None:
    """SHA-256 of a file, symlink, or directory tree without following symlinks, or None if unreadable."""
    h = hashlib.sha256()

    def hash_entry(rel: str, p: Path) -> bool:
        try:
            st = os.lstat(p)
        except OSError:
            return False
        mode = st.st_mode
        rel_b = os.fsencode(rel)
        h.update(f"{len(rel_b)}\0".encode() + rel_b + b"\0")
        if stat.S_ISLNK(mode):
            try:
                target_b = os.fsencode(os.readlink(p))
            except OSError:
                return False
            h.update(f"L\0{len(target_b)}\0".encode() + target_b + b"\0")
            return True
        if stat.S_ISREG(mode):
            kind = "X" if (mode & stat.S_IXUSR) else "F"
            h.update(f"{kind}\0{st.st_size}\0".encode())
            try:
                with open(p, "rb") as fh:
                    while True:
                        chunk = fh.read(STREAM_CHUNK_SIZE)
                        if not chunk:
                            break
                        h.update(chunk)
            except OSError:
                return False
            h.update(b"\0")
            return True
        if stat.S_ISDIR(mode):
            try:
                names = sorted(n for n in os.listdir(p) if n != ".DS_Store")
            except OSError:
                return False
            h.update(f"D\0{len(names)}\0".encode())
            for name in names:
                child_rel = f"{rel}/{name}" if rel else name
                if not hash_entry(child_rel, p / name):
                    return False
            return True
        return False

    return h.hexdigest() if hash_entry("", path) else None


def report_ignored_files(home: Path, target: str) -> None:
    for path in ignored_files(home, target):
        digest = path_digest(home / path.rstrip("/"))
        if digest is not None:
            print(f"not saved       {path}=sha256:{digest} (ignored by git)")
        else:
            print(f"not saved       {path}  unreadable (ignored by git)")


def shared_dir_names(prov: dict[str, Any]) -> set[str]:
    shared = prov.get("sharedFiles")
    if not isinstance(shared, dict):
        return set()
    names: set[str] = set()
    for entry in shared.values():
        if isinstance(entry, dict) and isinstance(entry.get("path"), str) and entry["path"].strip("/"):
            leaf = Path(entry["path"].rstrip("/")).name
            if leaf and leaf not in (".", "..") and leaf not in RESERVED_GARAGE_ENTRIES:
                names.add(leaf)
    return names


def resolve_shared_target(home: Path, name: str) -> str:
    clean = name.rstrip("/")
    if not clean or "/" in clean or "\\" in clean or clean in (".", "..") or clean in RESERVED_GARAGE_ENTRIES:
        raise SystemExit(f"Invalid shared directory name: {name!r}")
    if clean not in shared_dir_names(read_provenance()):
        raise SystemExit(f"Shared directory not recorded in provenance.json: {clean}")
    if not os.path.lexists(home / clean):
        raise SystemExit(f"Shared directory not found: {clean}")
    return clean


def check_no_nested_git_metadata(
    home: Path, paths: list[str] | None = None, pathspecs: list[str] | None = None
) -> None:
    """Exit if a commit of `paths` (names as written) and `pathspecs` would record a skill's own repository.

    With neither given, every skill is checked.
    """
    skills_dir = home / "skills"
    if not skills_dir.is_dir():
        return
    roots: list[Path] = []
    if paths or pathspecs:
        for raw in [*(paths or []), *(pathspecs or [])]:
            candidate = home / raw
            if not candidate.exists() and raw in (pathspecs or []) and (raw.startswith(":") or set(raw) & set("*?[\\")):
                # A glob or pathspec magic can match any skill; a plain missing path is a deletion
                roots.append(skills_dir)
                continue
            if candidate.exists() and is_within(candidate, skills_dir):
                roots.append(candidate)
            elif is_within(skills_dir, candidate):
                roots.append(skills_dir)
    else:
        roots.append(skills_dir)

    nested: set[str] = set()
    for root in roots:
        if not root.is_dir():
            continue
        nested.update(p.relative_to(home).as_posix() for p in nested_git_entries(root))
    if nested:
        joined = ", ".join(sorted(nested))
        raise SystemExit(
            f"Refusing to commit nested git metadata inside skills/: {joined}. "
            "Remove nested .git entries before committing."
        )


def cmd_commit(args: argparse.Namespace) -> None:
    home = garage_home()
    if not is_git_repo(home):
        print("Skipped commit (garage is not a git repository)")
        return

    ensure_garage_gitignore(home)
    if args.exact_paths or args.paths:
        exact = [p for p in args.exact_paths if p]
        pathspecs = [p.strip() for raw in args.paths for p in raw.split(",") if p.strip()]
        if not exact and not pathspecs:
            raise SystemExit("No non-empty paths provided to --path/--paths")
        # On the paths as given, since a literal_pathspec() names no file on disk
        check_no_nested_git_metadata(home, exact, pathspecs)
        sha = git_commit_scoped_paths(home, args.message, [*map(literal_pathspec, exact), *pathspecs])
        if sha is None:
            print("Nothing to commit in garage")
            return
        print(f"committed       {sha}  {args.message}")
        return

    check_no_nested_git_metadata(home)
    add_res = git_run(home, ["add", "-A"])
    if add_res.returncode != 0:
        raise SystemExit(f"git add failed: {add_res.stderr.strip()}")

    diff_res = git_run(home, ["diff", "--cached", "--quiet"])
    if diff_res.returncode == 0:
        print("Nothing to commit in garage")
        return

    res = git_commit_with_fallback(home, args.message)
    if res.returncode != 0:
        raise SystemExit(f"git commit failed: {res.stderr.strip()}")
    sha = git_run(home, ["rev-parse", "--short", "HEAD"]).stdout.strip()
    print(f"committed       {sha}  {args.message}")


def check_no_nested_git_in_target(home: Path, target: str) -> None:
    root = home / target
    if not root.is_dir():
        return
    nested = [p.relative_to(home).as_posix() for p in nested_git_entries(root)]
    if nested:
        joined = ", ".join(nested)
        raise SystemExit(
            f"Refusing to commit nested git metadata inside {target}/: {joined}. "
            "Remove nested .git entries before committing."
        )


def checkpoint_target(
    home: Path,
    target: str,
    label: str,
    message: str | None = None,
    report_ignored: bool = True,
) -> None:
    """Commit what the garage's history lacks under target, naming the files git ignores."""
    if target.startswith("skills/"):
        check_no_nested_git_metadata(home, [target])
    else:
        check_no_nested_git_in_target(home, target)
    if report_ignored:
        report_ignored_files(home, target)
    status = git_run(home, ["status", "--porcelain", "--untracked-files=all", "--", literal_pathspec(target)])
    if status.returncode != 0:
        raise SystemExit(f"git status failed: {status.stderr.strip() or 'unknown error'}")
    if not status.stdout.strip():
        return

    msg = message or f"edit: local changes to {label}"
    sha = git_commit_scoped_paths(home, msg, [literal_pathspec(target)])
    if sha is None:
        return
    print(f"checkpoint      {sha}  {msg}")


def parse_discard_specs(specs: list[str]) -> dict[str, str]:
    agreed: dict[str, str] = {}
    for spec in specs:
        if "=" not in spec:
            raise SystemExit(
                f"Invalid --discard value {spec!r}: pass <path>=sha256:<hex> from checkpoint or remove-parked output"
            )
        raw_path, raw_digest = spec.rsplit("=", 1)
        digest = raw_digest.lower()
        if digest.startswith("sha256:"):
            digest = digest[len("sha256:") :]
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise SystemExit(
                f"Invalid --discard digest in {spec!r}: pass <path>=sha256:<64-hex-chars> from checkpoint or remove-parked output"
            )
        agreed[raw_path.rstrip("/")] = digest
    return agreed


def cmd_checkpoint(args: argparse.Namespace) -> None:
    home = garage_home()
    target = resolve_shared_target(home, args.skill) if args.shared else f"skills/{args.skill}"
    if not is_git_repo(home):
        print(f"not saved       {target} (garage is not a git repository)")
        return
    if args.dry_run:
        if target.startswith("skills/"):
            check_no_nested_git_metadata(home, [target])
        else:
            check_no_nested_git_in_target(home, target)
        report_ignored_files(home, target)
        return
    checkpoint_target(home, target, args.skill, args.message)


def cmd_remove_parked(args: argparse.Namespace) -> None:
    home = garage_home()
    if args.shared:
        target = resolve_shared_target(home, args.skill)
    else:
        target = f"skills/{args.skill}"
        if not SKILL_NAME_RE.fullmatch(args.skill) or not os.path.lexists(home / target):
            raise SystemExit(f"Parked skill not found: {args.skill}")
    path = home / target
    agreed = parse_discard_specs(args.discard)
    if is_git_repo(home):
        # Here as well as earlier in the workflow, for edits made while the user was being asked
        checkpoint_target(home, target, args.skill, report_ignored=False)
        unapproved: list[str] = []
        changed: list[str] = []
        unreadable: list[str] = []
        for p in ignored_files(home, target):
            key = p.rstrip("/")
            digest = path_digest(home / key)
            if digest is None:
                unreadable.append(p)
                continue
            token = f"{key}=sha256:{digest}"
            if key not in agreed:
                unapproved.append(token)
            elif agreed[key] != digest:
                changed.append(token)
        problems: list[str] = []
        if unapproved:
            problems.append(f"unapproved: {', '.join(unapproved)}")
        if changed:
            problems.append(f"changed since approval: {', '.join(changed)}")
        if unreadable:
            problems.append(f"unreadable: {', '.join(unreadable)}")
        if problems:
            hint = (
                " (pass --discard <path>=sha256:<hex> for each one the user agrees to lose)"
                if (unapproved or changed)
                else " (inspect or remove unreadable ignored files manually)"
            )
            raise SystemExit(
                f"Kept {target}: git ignores these files, so deleting it would lose them — "
                f"{'; '.join(problems)}{hint}"
            )
    if path.is_symlink():
        path.unlink()
    else:
        shutil.rmtree(path)
    print(f"removed         {contract_tilde(path)}")


def cmd_history(args: argparse.Namespace) -> None:
    home = garage_home()
    if not is_git_repo(home):
        print(f"Garage at {home} is not a git repository (run 'garage init' to enable git tracking)")
        return
    git_args = ["log", f"-n{args.limit}", "--oneline"]
    if args.stat:
        git_args.append("--stat")
    if args.skill:
        git_args.extend(["--", f"skills/{args.skill}"])
    res = git_run(home, git_args)
    if res.returncode != 0:
        raise SystemExit(res.stderr.strip() or "git log failed")
    out = res.stdout.strip()
    print(out if out else "No commits yet")


def cmd_detect_harnesses(args: argparse.Namespace) -> None:
    user_home = Path.home()
    specs = [
        ("claude", "Claude Code", "claude", user_home / ".claude", None, user_home / ".claude/skills", ".claude/skills"),
        ("codex", "Codex", "codex", user_home / ".codex", user_home / ".agents", user_home / ".agents/skills", ".agents/skills"),
        ("antigravity", "Antigravity", "agy", user_home / ".gemini/config", None, user_home / ".gemini/config/skills", ".agents/skills"),
        ("opencode", "OpenCode", "opencode", user_home / ".config/opencode", user_home / ".opencode", user_home / ".config/opencode/skills", ".opencode/skills"),
    ]
    out = []
    for name, label, binary, cfg_dir, alt_dir, user_dir, project_rel in specs:
        cli = shutil.which(binary)
        detected = bool(cli or cfg_dir.is_dir() or (alt_dir and alt_dir.is_dir()))
        out.append(
            {
                "name": name,
                "label": label,
                "detected": detected,
                "cli": cli,
                "userDir": contract_tilde(user_dir),
                "projectDir": project_rel,
            }
        )
    if args.json:
        print(json.dumps(out, indent=2))
        return
    for h in out:
        status = "detected" if h["detected"] else "not detected"
        cli = h["cli"] or "no cli on PATH"
        print(
            f"{h['name']:<12} {status:<13} user={h['userDir']:<32} "
            f"project={h['projectDir']:<16} ({cli})"
        )


_UV_RUN_VALUE_OPTS = frozenset(
    {
        "-w",
        "--with",
        "--with-editable",
        "--with-requirements",
        "-p",
        "--python",
        "--group",
        "--no-group",
        "--only-group",
        "--extra",
        "--no-extra",
        "--from",
        "--package",
        "--no-editable-package",
        "--env-file",
        "--directory",
        "--project",
        "--cache-dir",
        "--config-file",
        "--index",
        "--default-index",
        "-i",
        "--index-url",
        "--extra-index-url",
        "-f",
        "--find-links",
        "--index-strategy",
        "--keyring-provider",
        "-P",
        "--upgrade-package",
        "--upgrade-group",
        "--resolution",
        "--prerelease",
        "--prerelease-package",
        "--fork-strategy",
        "--exclude-newer",
        "--exclude-newer-package",
        "--no-sources-package",
        "--reinstall-package",
        "--link-mode",
        "-C",
        "--config-setting",
        "--config-settings",
        "--config-settings-package",
        "--no-build-isolation-package",
        "--no-build-package",
        "--no-binary-package",
        "--refresh-package",
        "--python-platform",
        "--python-preference",
        "--python-fetch",
        "--allow-insecure-host",
        "--trusted-host",
        "--tls-ca-store",
        "--preview-features",
        "--color",
    }
)
_PLAIN_RUNNER_RE = re.compile(
    r"""(?<![\w./-])(?:python3|python|node|bash|sh|ruby|perl)[ \t]+([^\s`'";|&()\[\]]*/[^\s`'";|&()\[\]]*)"""
)
_UV_RE = re.compile(r"(?<![\w./-])uv(?=[ \t])")
_UV_EXTRAS_RE = re.compile(r"\[[\w.,-]*\]")
_URL_RE = re.compile(r"^[a-z][a-z0-9+.-]*://", re.IGNORECASE)
_UV_STOP_CHARS = frozenset("`';|&()[]\"")
_UV_OPT_PREFIX_RE = re.compile(r"^--?[A-Za-z0-9-]+$")
_UV_FLAG_RE = re.compile(r"^--?[A-Za-z0-9-]+(?:=.*)?$")
_ANCHOR_RE = re.compile(r"^[\$\{<~/]")


def _read_quoted_token(
    line: str, pos: int, unclosed_at: dict[str, int]
) -> tuple[str, int] | None:
    quote = line[pos]
    if pos >= unclosed_at[quote]:
        return None
    n = len(line)
    i = pos + 1
    if quote == "'":
        end = line.find("'", i)
        if end == -1:
            unclosed_at[quote] = pos
            return None
        return line[i:end], end + 1
    out: list[str] = []
    while i < n:
        ch = line[i]
        if ch == "\\" and i + 1 < n and line[i + 1] in ('"', "\\"):
            out.append(line[i + 1])
            i += 2
            continue
        if ch == '"':
            return "".join(out), i + 1
        out.append(ch)
        i += 1
    unclosed_at[quote] = pos
    return None


def _next_uv_token(
    line: str, pos: int, unclosed_at: dict[str, int]
) -> tuple[str, int, int, bool] | None:
    n = len(line)
    while pos < n and line[pos] in (" ", "\t"):
        pos += 1
    if pos >= n:
        return None
    ch = line[pos]
    if ch in ("'", '"'):
        quoted = _read_quoted_token(line, pos, unclosed_at)
        if quoted is None:
            return None
        text, end = quoted
        return text, pos, end, True
    if ch in _UV_STOP_CHARS:
        return None
    start = pos
    while pos < n and line[pos] not in (" ", "\t") and line[pos] not in _UV_STOP_CHARS:
        if (
            line[pos] == "="
            and pos + 1 < n
            and line[pos + 1] in ("'", '"')
            and _UV_OPT_PREFIX_RE.match(line[start:pos])
        ):
            quoted = _read_quoted_token(line, pos + 1, unclosed_at)
            if quoted is None:
                return None
            q_text, q_end = quoted
            return f"{line[start:pos + 1]}{q_text}", start, q_end, False
        pos += 1
        if pos < n and line[pos] == "[":
            extras = _UV_EXTRAS_RE.match(line, pos)
            if extras:
                pos = extras.end()
    return line[start:pos], start, pos, False


def _is_uv_script_path(path: str) -> bool:
    if "/" in path:
        return True
    low = path.lower()
    return (low.endswith(".py") and len(path) > 3) or (low.endswith(".pyw") and len(path) > 4)


def _find_uv_run_pointers(line: str) -> tuple[list[tuple[int, str]], list[tuple[int, int]]]:
    """Return the scripts `uv run` runs on a line, and the spans already accounted for."""
    matches: list[tuple[int, str]] = []
    consumed_spans: list[tuple[int, int]] = []
    unclosed_at = {"'": len(line), '"': len(line)}
    scan_pos = 0
    while True:
        m = _UV_RE.search(line, scan_pos)
        if m is None:
            break
        cur = m.end()
        in_run = False
        is_module = False
        explicit_script = False
        uv_dir: str | None = None
        cmd_tok: tuple[str, int, int, bool] | None = None
        # uv takes its global options on either side of `run`.
        while True:
            tok_info = _next_uv_token(line, cur, unclosed_at)
            if tok_info is None:
                break
            tok, _, tok_end, _ = tok_info
            if tok == "run" and not in_run:
                in_run = True
                cur = tok_end
                continue
            if tok == "--" and in_run:
                cur = tok_end
                cmd_tok = _next_uv_token(line, cur, unclosed_at)
                break
            if tok in _UV_RUN_VALUE_OPTS:
                cur = tok_end
                val_info = _next_uv_token(line, cur, unclosed_at)
                if val_info is None:
                    break
                if tok == "--directory":
                    uv_dir = val_info[0]
                cur = val_info[2]
                continue
            if len(tok) > 2 and tok[:2] in _UV_RUN_VALUE_OPTS:
                cur = tok_end
                continue
            if _UV_FLAG_RE.match(tok):
                if tok in ("-m", "--module"):
                    is_module = True
                elif tok in ("-s", "--script", "--gui-script"):
                    explicit_script = True
                elif tok.startswith("--directory="):
                    uv_dir = tok.split("=", 1)[1]
                cur = tok_end
                continue
            cmd_tok = tok_info
            break

        scan_pos = cur
        if not in_run:
            continue
        span_end = cur
        if cmd_tok is not None:
            path, cmd_start, cmd_end, is_quoted = cmd_tok
            if not is_quoted:
                path = path.rstrip(".,:;!?")
            # `uv run --directory X python scripts/a.py` resolves the script from X too.
            runner = _PLAIN_RUNNER_RE.match(line, cmd_start) if (uv_dir and not explicit_script) else None
            if runner is not None:
                path, cmd_end = runner.group(1), runner.end()
            if not is_module and not _URL_RE.match(path) and (
                _is_uv_script_path(path) or (explicit_script and path and path != "-")
            ):
                if not (uv_dir and _ANCHOR_RE.match(uv_dir)):
                    reported = (
                        posixpath.normpath(posixpath.join(uv_dir, path))
                        if uv_dir and not _ANCHOR_RE.match(path)
                        else path
                    )
                    matches.append((m.start(), reported))
                span_end = scan_pos = cmd_end
            elif is_quoted:
                scan_pos = cmd_end
        consumed_spans.append((m.start(), span_end))
    return matches, consumed_spans


def _join_continued_lines(lines: list[str]) -> list[tuple[str, list[tuple[int, int]]]]:
    """Join backslash-continued lines, each with (offset, line number) per source line."""
    joined: list[tuple[str, list[tuple[int, int]]]] = []
    parts: list[str] = []
    starts: list[tuple[int, int]] = []
    offset = 0
    for lineno, line in enumerate(lines, start=1):
        starts.append((offset, lineno))
        continued = line.endswith("\\") and lineno < len(lines)
        part = line[:-1] if continued else line
        parts.append(part)
        offset += len(part)
        if not continued:
            joined.append(("".join(parts), starts))
            parts, starts, offset = [], [], 0
    return joined


def cmd_shell_pointers(args: argparse.Namespace) -> None:
    home = garage_home()
    dotslash_re = re.compile(r"""(?<![\w./-])(\./[^\s`'";|&()\[\]]*/[^\s`'";|&()\[\]]*)""")
    dotslash_anchor_re = re.compile(r"^\./[\$\{<~/]")
    cmd_start_re = re.compile(r"^[\s>]*(?:[-*+]|\d+\.)?[ \t]*`?$")
    cmd_op_re = re.compile(r"(?:\||;|&&|\$\()[ \t]*`?$")

    for root in skill_roots(args.skill):
        for md in md_files_under(root):
            rel = md.relative_to(home).as_posix()
            try:
                lines = md.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            for command, starts in _join_continued_lines(lines):
                uv_matches, consumed_spans = _find_uv_run_pointers(command)
                runner_matches = list(uv_matches)
                span_idx = 0
                for m in _PLAIN_RUNNER_RE.finditer(command):
                    while span_idx < len(consumed_spans) and consumed_spans[span_idx][1] <= m.start():
                        span_idx += 1
                    if span_idx < len(consumed_spans) and consumed_spans[span_idx][0] <= m.start():
                        continue
                    runner_matches.append((m.start(), m.group(1)))
                runner_matches.sort(key=lambda item: item[0])
                next_match = 0
                for idx, (_, lineno) in enumerate(starts):
                    line_end = starts[idx + 1][0] if idx + 1 < len(starts) else len(command) + 1
                    while next_match < len(runner_matches) and runner_matches[next_match][0] < line_end:
                        path = runner_matches[next_match][1]
                        next_match += 1
                        if not _ANCHOR_RE.match(path):
                            print(f"{rel}:{lineno}  {path}")
                    line = lines[lineno - 1]
                    for m in dotslash_re.finditer(line):
                        path = m.group(1)
                        if dotslash_anchor_re.match(path):
                            continue
                        before = line[: m.start()]
                        if cmd_start_re.search(before) or cmd_op_re.search(before):
                            print(f"{rel}:{lineno}  {path}")


def cmd_shared_files(args: argparse.Namespace) -> None:
    home = garage_home()
    esc_re = re.compile(
        r"""(?<![\w./-])((\{[^{}\s]+\}|\$\w+|<[^<>\s]+>)?/?((?:\.\./)+[^\s`'";|&()\[\]]*))"""
    )
    for root in skill_roots(args.skill):
        rel_root = root.relative_to(home).as_posix()
        for md in md_files_under(root):
            rel_file = md.relative_to(home).as_posix()
            try:
                lines = md.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            for lineno, line in enumerate(lines, start=1):
                for m in esc_re.finditer(line):
                    full, anchored, rest = m.group(1), m.group(2), m.group(3)
                    depth = 0
                    while rest.startswith("../"):
                        depth += 1
                        rest = rest[3:]
                    base_str = rel_root if anchored else os.path.dirname(rel_file)
                    base = [seg for seg in base_str.split("/") if seg and seg != "."]
                    if depth > len(base):
                        print(f"{rel_file}:{lineno}  {full}  ->  above the garage root")
                        continue
                    segs = [seg for seg in rest.split("/") if seg and seg != "."]
                    target_parts = base[: len(base) - depth]
                    if segs:
                        target_parts.append(segs[0])
                    target_dir = "/".join(target_parts)
                    if f"{target_dir}/".startswith(f"{rel_root}/"):
                        continue
                    print(f"{rel_file}:{lineno}  {full}  ->  {target_dir or 'the garage root'}")


def garage_shared_dirs(prov: dict[str, Any]) -> list[Path]:
    home = garage_home()
    dirs: list[Path] = []
    shared = prov.get("sharedFiles")
    if isinstance(shared, dict):
        for url in sorted(shared):
            entry = shared[url]
            if isinstance(entry, dict) and entry.get("path"):
                candidate = home / Path(entry["path"]).name
                if candidate.is_dir():
                    dirs.append(candidate)
    return dirs


def cmd_find_mentions(args: argparse.Namespace) -> None:
    home = garage_home()
    prov = read_provenance()
    mapping: dict[str, str] = {}
    if args.old:
        mapping[args.old] = args.old
    else:
        for key, entry in prov.items():
            if key == "sharedFiles" or not isinstance(entry, dict) or not entry.get("path"):
                continue
            leaf = Path(str(entry["path"]).rstrip("/")).name
            if leaf and leaf not in prov:
                mapping[leaf] = key
    if not mapping:
        return

    roots: list[Path] = []
    if args.in_dirs:
        for raw in args.in_dirs:
            for part in raw.split(","):
                p = expand_tilde(part.strip())
                if p.exists():
                    roots.append(p)
    else:
        if (home / "skills").is_dir():
            roots.append(home / "skills")
        roots.extend(garage_shared_dirs(prov))

    files: list[Path] = []
    seen: set[Path] = set()
    for root in roots:
        if root.is_file():
            if root not in seen and is_text_file(root):
                seen.add(root)
                files.append(root)
        elif root.is_dir():
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [d for d in sorted(dirnames) if d != ".git"]
                for fname in sorted(filenames):
                    fpath = Path(dirpath) / fname
                    if fpath not in seen and fpath.is_file() and is_text_file(fpath):
                        seen.add(fpath)
                        files.append(fpath)

    patterns = {
        name: re.compile(
            rf"""(?:/|[\w-]:){re.escape(name)}(?![\w-]|\.\w)|`{re.escape(name)}`|"{re.escape(name)}"|^name:[ \t]*{re.escape(name)}[ \t]*$"""
        )
        for name in sorted(mapping)
    }

    for fpath in sorted(files):
        try:
            lines = fpath.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for lineno, line in enumerate(lines, start=1):
            for name, pat in patterns.items():
                if pat.search(line):
                    suffix = "" if args.old else f"  (parked as {mapping[name]})"
                    print(f"{fpath}:{lineno}  {name}{suffix}")


def cmd_rewrite_mentions(args: argparse.Namespace) -> None:
    line_re = re.compile(r"^(.+?):(\d+)\s+(\S+)(?:\s+\(parked as (\S+)\))?")
    edits: dict[str, list[tuple[int, str, str]]] = {}
    for raw in sys.stdin:
        m = line_re.match(raw)
        if not m:
            continue
        fpath, lineno_s, old, parked_as = m.groups()
        new = parked_as or args.new
        if not new:
            raise SystemExit(f"No new name for {fpath}:{lineno_s}")
        edits.setdefault(fpath, []).append((int(lineno_s), old, new))

    home_s = str(garage_home())
    for fpath in sorted(edits):
        p = Path(fpath)
        lines = p.read_text(encoding="utf-8").splitlines(keepends=True)
        for lineno, old, new in edits[fpath]:
            line = lines[lineno - 1]
            eo = re.escape(old)
            if args.prefix is not None or args.dir is not None:
                if args.dir is not None:
                    line = re.sub(
                        rf"(?:{re.escape(home_s)}|~/\.garage|garage)/skills/{eo}(?![\w-]|\.\w)",
                        lambda _: args.dir,
                        line,
                    )
                if args.prefix:
                    line = re.sub(
                        rf"(?<![\w-])[\w-]+:{eo}(?![\w-]|\.\w)",
                        lambda _: f"{args.prefix}:{new}",
                        line,
                    )
                    line = re.sub(
                        rf"(?<![\w/.-])/{eo}(?![\w-]|\.\w)",
                        lambda _: f"/{args.prefix}:{new}",
                        line,
                    )
                    line = re.sub(rf'"{eo}"', lambda _: f'"{args.prefix}:{new}"', line)
                else:
                    line = re.sub(
                        rf"(?<![\w-])[\w-]+:{eo}(?![\w-]|\.\w)",
                        lambda _: new,
                        line,
                    )
                    line = re.sub(
                        rf"(?<![\w/.-])/{eo}(?![\w-]|\.\w)",
                        lambda _: f"/{new}",
                        line,
                    )
                    line = re.sub(rf'"{eo}"', lambda _: f'"{new}"', line)
                line = re.sub(rf"`{eo}`", lambda _: f"`{new}`", line)
            else:
                line = re.sub(rf"(/|[\w-]:){eo}(?![\w-]|\.\w)", lambda m: f"{m.group(1)}{new}", line)
                line = re.sub(rf"`{eo}`", lambda _: f"`{new}`", line)
                line = re.sub(rf'"{eo}"', lambda _: f'"{new}"', line)
                line = re.sub(
                    rf"^(name:[ \t]*){eo}([ \t]*)$",
                    lambda m: f"{m.group(1)}{new}{m.group(2)}",
                    line,
                )
            lines[lineno - 1] = line
        p.write_text("".join(lines), encoding="utf-8")


def git_exclude_file(project_dir: Path) -> Path | None:
    res = subprocess.run(
        ["git", "-C", str(project_dir), "rev-parse", "--git-dir"],
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0 or not res.stdout.strip():
        return None
    git_dir = Path(res.stdout.strip())
    if not git_dir.is_absolute():
        git_dir = (project_dir / git_dir).resolve()
    return git_dir / "info" / "exclude"


def has_git_exclude(project_dir: Path, rel_path: str) -> bool:
    exclude = git_exclude_file(project_dir)
    if exclude is None or not exclude.is_file():
        return False
    return rel_path in exclude.read_text(encoding="utf-8").splitlines()


def add_git_exclude(project_dir: Path, rel_path: str) -> bool:
    exclude = git_exclude_file(project_dir)
    if exclude is None:
        return False
    exclude.parent.mkdir(parents=True, exist_ok=True)
    existing = exclude.read_text(encoding="utf-8").splitlines() if exclude.is_file() else []
    if rel_path in existing:
        return True
    existing.append(rel_path)
    exclude.write_text("\n".join(existing) + "\n", encoding="utf-8")
    return True


def remove_git_exclude(project_dir: Path, rel_path: str) -> bool:
    exclude = git_exclude_file(project_dir)
    if exclude is None or not exclude.is_file():
        return False
    existing = exclude.read_text(encoding="utf-8").splitlines()
    kept = [line for line in existing if line != rel_path]
    if len(kept) == len(existing):
        return False
    exclude.write_text(("\n".join(kept) + "\n") if kept else "", encoding="utf-8")
    return True


def wire_targets_for(skill: str, scope: str, harnesses: list[str], project_dir: Path) -> list[Path]:
    user_home = Path.home()
    if not harnesses or "all" in harnesses:
        harnesses = ["claude", "codex", "antigravity", "opencode"]

    targets: list[Path] = []
    seen: set[Path] = set()
    for h in harnesses:
        if scope == "user":
            if h == "claude":
                dest = user_home / ".claude" / "skills" / skill
            elif h == "codex":
                dest = user_home / ".agents" / "skills" / skill
            elif h == "antigravity":
                dest = user_home / ".gemini" / "config" / "skills" / skill
            elif h == "opencode":
                dest = user_home / ".config" / "opencode" / "skills" / skill
            else:
                raise SystemExit(f"Unknown harness: {h}")
        elif scope == "project":
            if not project_dir.is_dir():
                raise SystemExit(f"Project directory does not exist: {project_dir}")
            abs_proj = project_dir.resolve()
            if h == "claude":
                dest = abs_proj / ".claude" / "skills" / skill
            elif h in ("codex", "antigravity"):
                dest = abs_proj / ".agents" / "skills" / skill
            elif h == "opencode":
                dest = abs_proj / ".opencode" / "skills" / skill
            else:
                raise SystemExit(f"Unknown harness: {h}")
        else:
            raise SystemExit(f"Unknown scope: {scope} (expected 'user' or 'project')")
        if dest not in seen:
            seen.add(dest)
            targets.append(dest)
    return targets


def wire_location(path: Path) -> tuple[str, str, str]:
    """Identify where a link sits, whether or not its path goes through a symlinked $HOME.

    The harness directory stays in the key because one harness's skills directory
    may link to another's, and each of them keeps its own record.
    """
    return os.path.realpath(path.parent), "/".join(path.parent.parts[-2:]), path.name


def wire_status(skill: str, wire_entry: dict[str, Any]) -> tuple[str, str | None]:
    expected = str(garage_home() / "skills" / skill)
    abs_w = expand_tilde(wire_entry["path"])
    if abs_w.is_symlink():
        cur = os.readlink(abs_w)
        if not abs_w.exists():
            return ("dangling", cur)
        if cur != expected:
            return ("wrong-target", cur)
        return ("ok", cur)
    if abs_w.exists():
        return ("not-a-symlink", None)
    return ("missing", None)


def cmd_wires(args: argparse.Namespace) -> None:
    all_wiring = read_wiring()
    prov = read_provenance()
    skills = [args.skill] if args.skill else sorted(set(k for k in prov if k != "sharedFiles") | set(all_wiring))

    report: dict[str, list[dict[str, Any]]] = {}
    for s in skills:
        entries = []
        for w in all_wiring.get(s, []):
            status, target = wire_status(s, w)
            entries.append(
                {
                    "scope": w.get("scope", "user"),
                    "path": w["path"],
                    "status": status,
                    "target": contract_tilde(target) if target else None,
                }
            )
        report[s] = entries

    if args.json:
        print(json.dumps(report, indent=2))
        return

    if not skills:
        print(f"No skills parked in {garage_home()}")
        return

    any_printed = False
    for s in skills:
        entries = report[s]
        if not entries:
            if args.skill:
                print(f"{s}: not wired anywhere (parked in garage only)")
                any_printed = True
            continue
        for e in entries:
            extra = f" -> {e['target']}" if e["status"] in ("wrong-target", "dangling") and e["target"] else ""
            print(f"{s:<24} {e['scope']:<8} {e['status']:<14} {e['path']}{extra}")
            any_printed = True

    if not any_printed:
        print("No active wiring recorded")


def cmd_wire(args: argparse.Namespace) -> None:
    home = garage_home()
    src = home / "skills" / args.skill
    if not src.is_dir():
        raise SystemExit(f"Skill not found in garage: {src}")

    harnesses = [h.strip() for h in args.harness.split(",") if h.strip()]
    if not harnesses:
        raise SystemExit("Specify --harness claude|codex|antigravity|opencode|all")

    project_dir = Path(args.project).resolve()
    targets = wire_targets_for(args.skill, args.scope, harnesses, project_dir)

    for dest in targets:
        if not dest.is_symlink() and dest.exists():
            raise SystemExit(f"Path already exists and is not a symlink: {dest}")

    all_wiring = read_wiring()
    wires = all_wiring.setdefault(args.skill, [])
    recorded: dict[tuple[str, str, str], dict[str, Any]] = {}
    for w in wires:
        recorded.setdefault(wire_location(expand_tilde(w["path"])), w)
    wired: set[str] = set()
    proj_pat = re.compile(rf"^(.+?)/(\.(?:claude|agents|opencode)/skills/{re.escape(args.skill)})$")

    try:
        for dest in targets:
            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.is_symlink():
                cur = os.readlink(dest)
                if cur == str(src):
                    print(f"already wired   {contract_tilde(dest)} -> {contract_tilde(src)}")
                else:
                    dest.unlink()
                    dest.symlink_to(src)
                    print(f"rewired         {contract_tilde(dest)} -> {contract_tilde(src)}")
            elif dest.exists():
                raise SystemExit(f"Path already exists and is not a symlink: {dest}")
            else:
                dest.symlink_to(src)
                print(f"wired           {contract_tilde(dest)} -> {contract_tilde(src)}")

            record_path = contract_tilde(dest) if args.scope == "user" else str(dest)
            entry = recorded.get(wire_location(dest))
            if entry is None:
                entry = {"scope": args.scope, "path": record_path}
                wires.append(entry)
                recorded[wire_location(dest)] = entry
            else:
                # A location that both scopes share (e.g. $HOME as the project) keeps one record. Unwiring
                # a user-level link leaves the exclude entry alone unless the record says garage owns it.
                if entry.get("scope") == "project" and not entry.get("excluded"):
                    pm = proj_pat.match(str(expand_tilde(entry["path"])))
                    if pm and has_git_exclude(Path(pm.group(1)), pm.group(2)):
                        entry["excluded"] = True
                entry["scope"] = args.scope
                entry["path"] = record_path
            wired.add(str(dest))

            if args.scope == "project" and args.exclude:
                rel = dest.relative_to(project_dir).as_posix()
                if add_git_exclude(project_dir, rel):
                    entry["excluded"] = True
                    print(f"excluded        {rel} (in .git/info/exclude)")
    finally:
        if wired:
            write_wiring(all_wiring)
            update_pruned(args.skill, add=set(), drop=wired)


def cmd_unwire(args: argparse.Namespace) -> None:
    all_flag = args.all or (args.path is None and not args.prune)
    home = garage_home()
    src = home / "skills" / args.skill
    all_wiring = read_wiring()
    wires = all_wiring.get(args.skill, [])

    target = wire_location(expand_tilde(args.path)) if args.path else None
    pruned: set[str] = set()
    unwired: set[str] = set()
    proj_pat = re.compile(rf"^(.+?)/(\.(?:claude|agents|opencode)/skills/{re.escape(args.skill)})$")

    def unexclude(link: Path) -> None:
        pm = proj_pat.match(str(link))
        if pm and remove_git_exclude(Path(pm.group(1)), pm.group(2)):
            print(f"unexcluded      {pm.group(2)} (from .git/info/exclude)")

    # A pruned link can be back on disk along with its project, so unwiring covers those too
    wired = by_location(w["path"] for w in wires)
    user_targets = by_location(str(t) for t in wire_targets_for(args.skill, "user", ["all"], Path.home()))
    only_pruned: list[dict[str, Any]] = []
    if not args.prune:
        for loc, p in by_location(read_pruned().get(args.skill, [])).items():
            if loc not in wired:
                only_pruned.append({"scope": "user" if loc in user_targets else "project", "path": p})

    try:
        for w in wires + only_pruned:
            abs_w = expand_tilde(w["path"])
            location = wire_location(abs_w)
            owns_exclude = w.get("scope") == "project" or bool(w.get("excluded"))
            if args.prune:
                status, _ = wire_status(args.skill, w)
                if status in ("missing", "dangling"):
                    # pruned.json keeps only the path, which at a user-level location can't tell a later
                    # unwire that garage owns the exclude entry
                    if owns_exclude and location in user_targets:
                        unexclude(abs_w)
                    if abs_w.is_symlink():
                        abs_w.unlink()
                    pruned.add(str(abs_w))
                    print(f"pruned          {contract_tilde(abs_w)} ({status})")
                continue

            if not all_flag and location != target:
                continue
            # First, since it can fail: the link and its record then stay for a retry to find
            if owns_exclude:
                unexclude(abs_w)
            if abs_w.is_symlink():
                cur = os.readlink(abs_w)
                # Since a prune, the path may hold a link of the user's to another skill of this name
                if cur == str(src) or (location in wired and Path(cur).name == args.skill):
                    abs_w.unlink()
                    print(f"unwired         {contract_tilde(abs_w)}")
                else:
                    print(f"Skipped {abs_w} (points to {cur}, not {src})", file=sys.stderr)
            elif abs_w.exists():
                print(f"Skipped {abs_w} (not a symlink; left untouched)", file=sys.stderr)
            else:
                print(f"missing         {contract_tilde(abs_w)} (dropped from record)")
            unwired.add(str(abs_w))
    finally:
        # Also after a failure, or a later prune would claim the links unwired before it
        done = by_location(pruned | unwired)
        all_wiring[args.skill] = [w for w in wires if wire_location(expand_tilde(w["path"])) not in done]
        update_pruned(args.skill, add=pruned, drop=unwired)
        write_wiring(all_wiring)


def cmd_rebadge_wires(args: argparse.Namespace) -> None:
    old, new = args.old, args.new
    home = garage_home()
    old_src = home / "skills" / old
    new_src = home / "skills" / new
    prov = read_provenance()
    if old not in prov:
        raise SystemExit(f"No provenance entry named {old}")
    if new in prov:
        raise SystemExit(f"Provenance entry already exists named {new}")

    all_wiring = read_wiring()
    old_wires = all_wiring.pop(old, [])
    new_wires = []
    proj_pat = re.compile(rf"^(.+?)/(\.(?:claude|agents|opencode)/skills)/{re.escape(old)}$")

    # Refuse before moving any link: wiring.json would still list the moved ones under their old paths
    for w in old_wires:
        abs_old = expand_tilde(w["path"])
        abs_new = abs_old.parent / new
        if abs_old.is_symlink() and os.readlink(abs_old) not in (str(old_src), str(new_src)):
            continue
        if abs_new.exists() and not abs_new.is_symlink():
            raise SystemExit(f"Target path exists and is not a symlink: {abs_new}")

    for w in old_wires:
        abs_old = expand_tilde(w["path"])
        abs_new = abs_old.parent / new

        if abs_old.is_symlink():
            cur = os.readlink(abs_old)
            if cur in (str(old_src), str(new_src)):
                abs_old.unlink()
                if abs_new.is_symlink():
                    abs_new.unlink()
                abs_new.symlink_to(new_src)
                print(f"rebadged wire   {contract_tilde(abs_old)} -> {contract_tilde(abs_new)}")
            else:
                print(f"Skipped {abs_old} (points to {cur})", file=sys.stderr)
                new_wires.append(w)
                continue
        else:
            print(f"missing wire    {contract_tilde(abs_old)} (creating {contract_tilde(abs_new)})")
            abs_new.parent.mkdir(parents=True, exist_ok=True)
            # A run that died midway had already made it
            if abs_new.is_symlink():
                abs_new.unlink()
            abs_new.symlink_to(new_src)

        if w.get("scope") == "project" or w.get("excluded"):
            pm = proj_pat.match(str(abs_old))
            if pm:
                proj, rel_dir = Path(pm.group(1)), pm.group(2)
                if remove_git_exclude(proj, f"{rel_dir}/{old}"):
                    add_git_exclude(proj, f"{rel_dir}/{new}")

        new_entry: dict[str, Any] = {
            "scope": w.get("scope"),
            "path": contract_tilde(abs_new) if w.get("scope") == "user" else str(abs_new),
        }
        if w.get("excluded"):
            new_entry["excluded"] = True
        new_wires.append(new_entry)

    if new_wires:
        all_wiring[new] = new_wires
    write_wiring(all_wiring)
    rebadge_pruned(old, new, {str(expand_tilde(w["path"])) for w in all_wiring.get(new, [])})

    entry = prov.pop(old)
    prov[new] = entry
    write_provenance(prov)


def harness_skill_dirs(project_dir: Path) -> list[tuple[str, str, Path]]:
    user_home = Path.home()
    dirs: list[tuple[str, str, Path]] = [
        ("user", "claude", user_home / ".claude" / "skills"),
        ("user", "codex", user_home / ".agents" / "skills"),
        ("user", "antigravity", user_home / ".gemini" / "config" / "skills"),
        ("user", "opencode", user_home / ".config" / "opencode" / "skills"),
    ]
    if project_dir.is_dir():
        abs_proj = project_dir.resolve()
        dirs.extend(
            [
                ("project", "claude", abs_proj / ".claude" / "skills"),
                ("project", "codex,antigravity", abs_proj / ".agents" / "skills"),
                ("project", "opencode", abs_proj / ".opencode" / "skills"),
            ]
        )
    return dirs


def sanitize_remote_url(url: str) -> str:
    scheme, sep, rest = url.partition("://")
    if not sep:
        return url
    authority, slash, tail = rest.partition("/")
    userinfo, at, host = authority.rpartition("@")
    if not at:
        return url
    # An SSH login name is part of the address; an HTTP one may be a token
    user = userinfo.partition(":")[0] + "@" if "ssh" in scheme.lower() else ""
    return f"{scheme}://{user}{host}{slash}{tail}"


def is_within(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def git_info_for(path: Path) -> dict[str, Any]:
    check_dir = path if (path.is_dir() and not path.is_symlink()) else path.parent
    if not check_dir.is_dir():
        return {"inGitRepo": False, "tracked": False, "dirty": False, "repoRoot": None, "remoteUrl": None, "headSha": None}

    top = git_run(check_dir, ["rev-parse", "--show-toplevel"])
    if top.returncode != 0 or not top.stdout.strip():
        return {"inGitRepo": False, "tracked": False, "dirty": False, "repoRoot": None, "remoteUrl": None, "headSha": None}

    repo_root = Path(top.stdout.strip()).resolve()
    abs_path = Path(os.path.abspath(str(path)))
    # Resolve parent symlinks (e.g. /var -> /private/var on macOS) without resolving final symlink
    real_parent = abs_path.parent.resolve()
    real_path = real_parent / abs_path.name
    try:
        rel = real_path.relative_to(repo_root).as_posix()
    except ValueError:
        return {"inGitRepo": False, "tracked": False, "dirty": False, "repoRoot": None, "remoteUrl": None, "headSha": None}

    if path.is_symlink() or path.is_file():
        ls_res = git_run(repo_root, ["ls-files", "--error-unmatch", "--", rel])
        tracked = ls_res.returncode == 0
    else:
        ls_res = git_run(repo_root, ["ls-files", "--", rel])
        tracked = ls_res.returncode == 0 and bool(ls_res.stdout.strip())

    status_res = git_run(repo_root, ["status", "--porcelain", "--", rel])
    dirty = status_res.returncode == 0 and bool(status_res.stdout.strip())

    remote_url: str | None = None
    rem_res = git_run(repo_root, ["remote", "get-url", "origin"])
    if rem_res.returncode == 0 and rem_res.stdout.strip():
        remote_url = sanitize_remote_url(rem_res.stdout.strip())
    else:
        rems = git_run(repo_root, ["remote"])
        if rems.returncode == 0 and rems.stdout.strip():
            first = rems.stdout.strip().splitlines()[0]
            r2 = git_run(repo_root, ["remote", "get-url", first])
            if r2.returncode == 0 and r2.stdout.strip():
                remote_url = sanitize_remote_url(r2.stdout.strip())

    sha_res = git_run(repo_root, ["rev-parse", "HEAD"])
    head_sha = sha_res.stdout.strip() if sha_res.returncode == 0 and sha_res.stdout.strip() else None

    return {
        "inGitRepo": True,
        "tracked": tracked,
        "dirty": dirty,
        "repoRoot": contract_tilde(repo_root),
        "remoteUrl": remote_url,
        "headSha": head_sha,
    }


def dir_snapshot(root: Path, follow_links: bool = False) -> dict[str, tuple[bytes, bool]] | None:
    """Each file's content and executable bit, or None when some of it can't be compared.

    With follow_links, a linked directory counts as its content, the way `adopt` copies it.
    """
    snap: dict[str, tuple[bytes, bool]] = {}
    walk_failed = False

    def on_error(_err: OSError) -> None:
        nonlocal walk_failed
        walk_failed = True

    for dirpath, dirnames, filenames in os.walk(root, onerror=on_error, followlinks=follow_links):
        if walk_failed:
            return None
        filtered = sorted(d for d in dirnames if d != ".git")
        for d in filtered:
            dpath = Path(dirpath) / d
            if dpath.is_symlink() and (not follow_links or is_within(Path(dirpath), dpath)):
                return None
        dirnames[:] = filtered
        for fname in sorted(filenames):
            if fname in (".DS_Store", ".git"):
                continue
            fpath = Path(dirpath) / fname
            rel = fpath.relative_to(root).as_posix()
            try:
                mode = fpath.stat().st_mode
                if not stat.S_ISREG(mode):
                    return None
                snap[rel] = (fpath.read_bytes(), bool(mode & stat.S_IXUSR))
            except OSError:
                return None
    return None if walk_failed else snap


def dirs_equal(a: Path, b: Path) -> bool:
    snap_a = dir_snapshot(a)
    if snap_a is None:
        return False
    snap_b = dir_snapshot(b)
    if snap_b is None:
        return False
    return snap_a == snap_b


def inspect_candidate(path: Path, hdirs: list[tuple[str, str, Path]]) -> dict[str, Any]:
    abs_p = Path(os.path.abspath(str(path)))
    is_sym = abs_p.is_symlink()
    sym_target = os.readlink(abs_p) if is_sym else None
    exists = abs_p.exists()
    resolved = abs_p.resolve() if exists else None
    garage_skills = garage_home() / "skills"
    in_garage = bool(resolved and is_within(resolved, garage_skills))

    scope: str | None = None
    harness: str | None = None
    for sc, h_label, hdir in hdirs:
        # Harness directories may link to one another, and `wire` keeps a record for each of them
        if abs_p.parent.resolve() == hdir.resolve() and scope in (None, sc):
            scope = sc
            harness = f"{harness},{h_label}" if harness else h_label

    git_info = git_info_for(abs_p)
    # For a symlink, git_info covers the link; the content may live in another repository
    source_git = git_info_for(resolved) if is_sym and resolved else git_info
    source_in_harness = bool(resolved and any(resolved.parent == hdir.resolve() for _sc, _h, hdir in hdirs))
    standalone = bool(resolved and source_git["repoRoot"] == contract_tilde(resolved))
    has_skill_md = bool(exists and (abs_p / "SKILL.md").is_file())

    if in_garage:
        suggested = "already-parked"
    elif source_git["remoteUrl"] and (standalone or not source_in_harness):
        suggested = "ambiguous"
    else:
        suggested = "authored"

    return {
        "name": abs_p.name,
        "path": str(abs_p),
        "displayPath": contract_tilde(abs_p),
        "scope": scope,
        "harness": harness,
        "inHarnessDir": scope is not None,
        "isSymlink": is_sym,
        "symlinkTarget": contract_tilde(sym_target) if sym_target else None,
        "resolvedPath": contract_tilde(resolved) if resolved else None,
        "inGarage": in_garage,
        "hasSkillMd": has_skill_md,
        "git": git_info,
        "sourceGit": source_git,
        "nestedGit": [p.relative_to(resolved).as_posix() for p in nested_git_entries(resolved)] if resolved else [],
        "suggestedKind": suggested,
    }


def find_siblings(primary: Path, skill_name: str, hdirs: list[tuple[str, str, Path]]) -> list[dict[str, Any]]:
    primary_abs = Path(os.path.abspath(str(primary)))
    primary_real_parent = primary_abs.parent.resolve() / primary_abs.name
    primary_resolved = primary_abs.resolve() if primary_abs.exists() else None
    garage_skill = (garage_home() / "skills" / skill_name).resolve()

    siblings: list[dict[str, Any]] = []
    seen: dict[Path, dict[str, Any]] = {}
    for sc, h_label, hdir in hdirs:
        sib = Path(os.path.abspath(str(hdir / skill_name)))
        sib_key = sib.parent.resolve() / sib.name
        if sib_key in seen and seen[sib_key]["scope"] == sc:
            seen[sib_key]["harness"] += f",{h_label}"
        if sib_key == primary_real_parent or sib_key in seen:
            continue
        if not (sib.exists() or sib.is_symlink()):
            continue

        is_sym = sib.is_symlink()
        sym_target = os.readlink(sib) if is_sym else None
        sib_exists = sib.exists()
        sib_resolved = sib.resolve() if sib_exists else None

        if is_sym:
            if os.path.realpath(sib) == str(garage_skill):
                # Even while it dangles: parking a skill of this name brings it back to life
                relation = "already-garage-wire"
            elif not sib_exists:
                relation = "dangling-symlink"
            elif primary_resolved is not None and sib_resolved == primary_resolved:
                relation = "symlink-to-original"
            else:
                relation = "symlink-elsewhere"
        elif primary_resolved is not None and sib_resolved == primary_resolved:
            relation = "symlink-target"
        elif primary_resolved is not None and primary_resolved.is_dir() and sib.is_dir():
            # A copy holding its own git history is never a plain duplicate
            same = not nested_git_entries(sib) and dirs_equal(primary_resolved, sib)
            relation = "identical-copy" if same else "differing-copy"
        else:
            relation = "other"

        seen[sib_key] = (
            {
                "scope": sc,
                "harness": h_label,
                "path": str(sib),
                "displayPath": contract_tilde(sib),
                "isSymlink": is_sym,
                "symlinkTarget": contract_tilde(sym_target) if sym_target else None,
                "relation": relation,
                "gitTracked": git_info_for(sib)["tracked"],
            }
        )
        siblings.append(seen[sib_key])
    return siblings


def cmd_inspect_local(args: argparse.Namespace) -> None:
    project_dir = Path(args.project).resolve()
    hdirs = harness_skill_dirs(project_dir)
    raw = args.target

    looks_like_path = "/" in raw or raw.startswith(("~", "."))
    direct = expand_tilde(raw)
    if direct.is_file() and direct.name == "SKILL.md":
        direct = direct.parent
        looks_like_path = True

    candidates: list[Path] = []
    mode = "path"
    if looks_like_path:
        if direct.exists() or direct.is_symlink():
            candidates = [Path(os.path.abspath(str(direct)))]
    else:
        mode = "name"
        seen: set[Path] = set()
        places = [hdir / raw for _sc, _h_label, hdir in hdirs]
        if (direct / "SKILL.md").is_file():
            places.append(direct)
        for place in places:
            cand = Path(os.path.abspath(str(place)))
            cand_key = cand.parent.resolve() / cand.name
            if (cand.exists() or cand.is_symlink()) and cand_key not in seen:
                seen.add(cand_key)
                candidates.append(cand)

    prov = read_provenance()
    inspected: list[dict[str, Any]] = []
    for c in candidates:
        info = inspect_candidate(c, hdirs)
        info["alreadyInProvenance"] = info["name"] in prov
        info["siblings"] = find_siblings(c, info["name"], hdirs)
        inspected.append(info)

    result = {
        "target": raw,
        "lookupMode": mode,
        "found": len(inspected),
        "candidates": inspected,
    }

    if args.json:
        print(json.dumps(result, indent=2))
        return

    if not inspected:
        print(f"No local skill found for {raw!r}")
        return

    for idx, info in enumerate(inspected):
        if idx > 0:
            print()
        loc = f"{info['scope']}:{info['harness']}" if info["inHarnessDir"] else "outside harness dirs"
        print(f"candidate       {info['displayPath']}  ({loc}, suggested={info['suggestedKind']})")
        if not info["hasSkillMd"]:
            print("  warning       missing SKILL.md")
        if info["isSymlink"]:
            print(f"  symlink       -> {info['symlinkTarget']} (resolved: {info['resolvedPath']})")
        if info["inGarage"]:
            print("  in-garage     points inside garage/skills/")
        for nested in info["nestedGit"]:
            print(f"  nested-git    {nested}")
        if info["sourceGit"]["inGitRepo"]:
            g = info["sourceGit"]
            flags = []
            flags.append("tracked" if g["tracked"] else "untracked")
            if g["dirty"]:
                flags.append("dirty")
            remote = f" remote={g['remoteUrl']}" if g["remoteUrl"] else ""
            print(f"  git           repo={g['repoRoot']} ({', '.join(flags)}){remote}")
        for sib in info["siblings"]:
            extra = f" -> {sib['symlinkTarget']}" if sib["isSymlink"] and sib["symlinkTarget"] else ""
            gt = " [git-tracked]" if sib["gitTracked"] else ""
            print(f"  sibling       {sib['relation']:<20} {sib['scope']}:{sib['harness']:<18} {sib['displayPath']}{extra}{gt}")


def cmd_adopt(args: argparse.Namespace) -> None:
    home = garage_home()
    src = Path(os.path.abspath(str(expand_tilde(args.path))))
    name = args.name
    if not SKILL_NAME_RE.fullmatch(name):
        raise SystemExit(f"Invalid skill name: {name!r} (use lowercase letters, digits, and hyphens)")
    if not (src / "SKILL.md").is_file():
        raise SystemExit(f"No SKILL.md in {src}")
    if is_within(src, home) or is_within(home, src):
        raise SystemExit(f"Cannot adopt {src}: it overlaps the garage at {home}")
    dest = home / "skills" / name
    if os.path.lexists(dest) or name in read_provenance():
        raise SystemExit(f"Already parked: {name} (choose another name)")

    # Copy beside the destination, so a failed copy never looks like a parked skill
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f"{name}.tmp.{os.getpid()}")
    try:
        shutil.copytree(src, tmp, ignore=shutil.ignore_patterns(".git"))
        os.replace(tmp, dest)
    except OSError as err:
        shutil.rmtree(tmp, ignore_errors=True)
        problems = err.args[0] if isinstance(err, shutil.Error) else [str(err)]
        detail = "\n".join(f"  {p[0]}: {p[2]}" if isinstance(p, tuple) else f"  {p}" for p in problems)
        raise SystemExit(f"Could not copy all of {src}; nothing was parked:\n{detail}")
    print(f"adopted         {contract_tilde(src)} -> {contract_tilde(dest)}")
    if is_git_repo(home):
        report_ignored_files(home, f"skills/{name}")


def without_frontmatter_name(data: bytes) -> bytes:
    fh = io.BytesIO(data)
    end = find_frontmatter_end(fh)
    return data if end is None else b"".join(iter_frontmatter_without_name(fh, end)) + data[end:]


def committed_versions(home: Path, target: str) -> set[tuple[str, bool, str]]:
    """(path, executable, blob) of every version of every file under target that the garage's history holds."""
    spec = literal_pathspec(target)
    commits = git_bytes(home, ["rev-list", "--full-history", "HEAD", "--", spec])
    raw = git_bytes(
        home,
        ["diff-tree", "--stdin", "--root", "-m", "-r", "-z", "--raw", "--no-abbrev", "--no-renames", "--no-commit-id", "--", spec],
        stdin=commits,
    )
    fields = raw.split(b"\0")
    versions: set[tuple[str, bool, str]] = set()
    for meta, name in zip(fields[::2], fields[1::2]):
        _old_mode, mode, _old_blob, blob, _status = meta.decode().split()
        if mode in ("100644", "100755"):
            versions.add((os.fsdecode(name), mode == "100755", blob))
    return versions


def _copy_depends_on(copy: Path, skill_root: Path, source: Path) -> bool:
    """True if copy resolves into source or traverses a symlink pointing inside source."""
    if is_within(copy, source):
        return True
    roots = {source.resolve(), source.parent.resolve() / source.name}
    cur = skill_root
    for part in copy.relative_to(skill_root).parts:
        cur = cur / part
        if cur.is_symlink():
            try:
                raw_target = os.readlink(cur)
            except OSError:
                return True
            link = Path(os.path.normpath(os.path.join(str(cur.parent.resolve()), raw_target)))
            if any(root == link or root in link.parents for root in roots):
                return True
    return False


def files_garage_lacks(home: Path, skill: str, source: Path) -> list[str] | None:
    """Files of a local skill whose current version the garage couldn't give back, or None if it can't be read.

    The garage's history has to hold each one. Its working copy is enough for a file git ignores, and for
    all of them in a garage without git, provided it lies outside source. The frontmatter name: is the
    garage's to change, so it doesn't count.
    """
    snap = dir_snapshot(source, follow_links=True)
    if snap is None:
        return None
    target = f"skills/{skill}"
    skill_root = home / target
    in_git = is_git_repo(home)
    versions = committed_versions(home, target) if in_git else set()
    ignored = ignored_files(home, target) if in_git else []
    skill_mds = [
        (git_bytes(home, ["cat-file", "blob", blob]), executable)
        for path, executable, blob in versions
        if path == f"{target}/SKILL.md"
    ]

    lacking: list[str] = []
    for rel, (data, executable) in snap.items():
        path = f"{target}/{rel}"
        if in_git:
            blob = git_bytes(home, ["hash-object", "--stdin", f"--path={path}"], stdin=data).decode().strip()
            if (path, executable, blob) in versions:
                continue
        copies = skill_mds if rel == "SKILL.md" else []
        if not in_git or any(path == p or (p.endswith("/") and path.startswith(p)) for p in ignored):
            copy = home / path
            if copy.is_file() and not _copy_depends_on(copy, skill_root, source):
                try:
                    copies = [*copies, (copy.read_bytes(), bool(copy.stat().st_mode & stat.S_IXUSR))]
                except OSError:
                    pass
        if (data, executable) in copies:
            continue
        if rel == "SKILL.md" and (without_frontmatter_name(data), executable) in [
            (without_frontmatter_name(d), x) for d, x in copies
        ]:
            continue
        lacking.append(rel)
    return lacking


def reason_to_keep(home: Path, skill: str, path: Path, git_tracked: bool, discard_git: bool) -> str | None:
    if is_within(path, home) or is_within(home, path):
        return f"it leads into the garage at {contract_tilde(home)} (`unwire` removes garage links)"
    if not path.is_dir():
        return "it is not a skill directory or a link to one"
    git = git_info_for(path)
    if git["tracked"] and git["repoRoot"] != contract_tilde(path.resolve()) and not git_tracked:
        return f"git tracks it in {git['repoRoot']} (--git-tracked once the user agrees)"
    if not path.is_symlink():
        nested = [p.relative_to(path).as_posix() for p in nested_git_entries(path)]
        if nested and not discard_git:
            return f"it holds git history of its own in {', '.join(nested)} (--discard-git once the user agrees)"
    lacking = files_garage_lacks(home, skill, path)
    if lacking is None:
        return "some of it can't be read"
    if lacking:
        return f"the garage has no saved copy of this version of {', '.join(lacking)}"
    return None


def cmd_remove_adopted(args: argparse.Namespace) -> None:
    home = garage_home()
    if not SKILL_NAME_RE.fullmatch(args.skill) or not (home / "skills" / args.skill / "SKILL.md").is_file():
        raise SystemExit(f"Parked skill not found: {args.skill}")
    kept = False
    # Links first: removing the directory they point to would leave them dangling, with nothing to compare
    for path in sorted((Path(os.path.abspath(str(expand_tilde(p)))) for p in args.paths), key=lambda p: not p.is_symlink()):
        if not os.path.lexists(path):
            print(f"already gone    {contract_tilde(path)}")
            continue
        reason = reason_to_keep(home, args.skill, path, args.git_tracked, args.discard_git)
        if reason is None:
            try:
                if path.is_symlink():
                    path.unlink()
                else:
                    shutil.rmtree(path)
                print(f"removed         {contract_tilde(path)}")
                continue
            except OSError as err:
                reason = f"could not remove all of it: {err}"
        kept = True
        print(f"kept            {contract_tilde(path)}: {reason}")
    if kept:
        raise SystemExit(1)


def cmd_list(args: argparse.Namespace) -> None:
    prov = read_provenance()
    all_wiring = read_wiring()
    if args.json:
        print(json.dumps({"provenance": prov, "wiring": all_wiring}, indent=2, sort_keys=True))
        return
    skills = sorted(k for k in prov if k != "sharedFiles")
    if not skills:
        print(f"No skills parked in {garage_home()}")
        return
    for s in skills:
        e = prov[s]
        state = e.get("state", "unknown")
        default_lic = "-" if state == "authored" else "unstated"
        lic = e.get("license") or default_lic
        sha = e.get("sha")
        if isinstance(sha, str) and sha:
            ref = sha[:7]
        elif state == "authored":
            ref = "local"
        else:
            ref = "unpinned"
        wires = len(all_wiring.get(s, []))
        forge = f" forge={e['forge']}" if e.get("forge") else ""
        print(f"{s:<28} {state:<9} {lic:<12} {ref:<10} wires={wires}{forge}")


def cmd_provenance_set(args: argparse.Namespace) -> None:
    obj = json.loads(sys.stdin.read())
    if not isinstance(obj, dict):
        raise SystemExit("Entry must be a JSON object")
    prov = read_provenance()
    previous = prov.get(args.skill)
    recorded = previous.get("forge") if isinstance(previous, dict) else None
    if "forge" not in obj:
        # Losing the field would silently stop service-it's forge checks.
        if recorded:
            obj["forge"] = recorded
            print(f"kept forge={recorded} for {args.skill} (pass null to clear it)", file=sys.stderr)
    elif obj["forge"] is None:
        del obj["forge"]
    elif obj["forge"] not in KNOWN_FORGES:
        raise SystemExit(f"Unknown forge: {obj['forge']!r} (expected {' or '.join(KNOWN_FORGES)}, or null to clear it)")
    was_authored = isinstance(previous, dict) and previous.get("state") == "authored"
    if was_authored and obj.get("state") != "authored" and not obj.get("url"):
        raise SystemExit(
            f"{args.skill} is authored and has no upstream to be {obj.get('state')!r} against: "
            'keep "state": "authored", or record a pin (url, path, ref, sha) if it is third-party after all'
        )
    prov[args.skill] = obj
    write_provenance(prov)


def cmd_provenance_delete(args: argparse.Namespace) -> None:
    prov = read_provenance()
    if args.skill not in prov:
        raise SystemExit(f"No provenance entry named {args.skill}")
    del prov[args.skill]
    write_provenance(prov)


def cmd_provenance_set_shared(args: argparse.Namespace) -> None:
    obj = json.loads(sys.stdin.read())
    if not isinstance(obj, dict):
        raise SystemExit("Shared record must be a JSON object")
    prov = read_provenance()
    shared = prov.setdefault("sharedFiles", {})
    shared[args.url] = obj
    write_provenance(prov)


def cmd_provenance_delete_shared(args: argparse.Namespace) -> None:
    prov = read_provenance()
    shared = prov.get("sharedFiles")
    if isinstance(shared, dict):
        shared.pop(args.url, None)
        if not shared:
            prov.pop("sharedFiles", None)
        write_provenance(prov)


def is_explicit_path(target: str) -> bool:
    return (
        target in (".", "..")
        or target.startswith(("~", "/", "./", "../"))
        or "/" in target
        or (os.sep != "/" and os.sep in target)
    )


def resolve_skill_dir(target: str) -> tuple[Path, str | None]:
    home_skills = (garage_home() / "skills").resolve()
    if is_explicit_path(target):
        as_path = expand_tilde(target)
        if not as_path.is_dir():
            raise SystemExit(f"Skill directory not found: {target}")
        resolved = as_path.resolve()
        parked_name: str | None = resolved.name if resolved.parent == home_skills else None
        return resolved, parked_name
    parked = home_skills / target
    if parked.is_dir():
        return parked.resolve(), target
    raise SystemExit(
        f"Parked skill not found: {target} (pass an explicit path like ./{target} for a local directory)"
    )


def wired_harnesses_for(skill: str) -> set[str]:
    harnesses: set[str] = set()
    expected = (garage_home() / "skills" / skill).resolve()
    for w in read_wiring().get(skill, []):
        abs_w = expand_tilde(w["path"])
        if not abs_w.is_symlink() or not abs_w.exists():
            continue
        try:
            if abs_w.resolve() != expected:
                continue
        except OSError:
            continue
        parent = str(abs_w.parent).replace("\\", "/").rstrip("/")
        scope = w.get("scope", "user")
        if parent.endswith("/.claude/skills"):
            harnesses.add("claude")
        elif parent.endswith("/.agents/skills"):
            harnesses.add("codex")
            if scope == "project":
                harnesses.add("antigravity")
        elif parent.endswith("/.gemini/config/skills"):
            harnesses.add("antigravity")
        elif parent.endswith("/.config/opencode/skills") or parent.endswith("/.opencode/skills"):
            harnesses.add("opencode")
    return harnesses


def cmd_sidecars(args: argparse.Namespace) -> None:
    target_dir, parked_name = resolve_skill_dir(args.target)
    if args.for_target == "portable":
        for_harnesses = {"claude", "codex", "antigravity", "opencode"}
    elif args.for_target:
        for_harnesses = {args.for_target}
        # Project-scoped Antigravity wires share <project>/.agents/skills/ with Codex.
        if args.scope == "project" and args.for_target == "antigravity":
            for_harnesses.add("codex")
    else:
        for_harnesses = set()
    wired = set() if args.ignore_wiring or not parked_name else wired_harnesses_for(parked_name)

    results: list[dict[str, Any]] = []
    for rel_path, owner in KNOWN_SIDECARS:
        if not (target_dir / rel_path).exists():
            continue
        used_by: list[str] = []
        if owner in for_harnesses:
            if args.for_target == "antigravity" and args.scope == "project" and owner == "codex":
                used_by.append("--for antigravity --scope project (.agents/skills)")
            else:
                used_by.append(f"--for {args.for_target}")
        if owner in wired:
            used_by.append("active wiring")
        removable = not used_by
        if args.removable_only and not removable:
            continue
        results.append(
            {
                "path": rel_path,
                "owner": owner,
                "removable": removable,
                "usedBy": used_by,
            }
        )

    if args.json:
        print(json.dumps(results, indent=2))
        return
    for item in results:
        status = "removable" if item["removable"] else f"kept ({', '.join(item['usedBy'])})"
        print(f"{item['path']}\t{item['owner']}\t{status}")


STREAM_CHUNK_SIZE = 65536


def _consume_line_is_delim(fh: Any) -> bool | None:
    """Read one line in bounded chunks and report whether it matches ^---[ \\t]*\\r?\\n?$.

    Returns None at EOF, True if the line is a '---' delimiter, or False otherwise.
    """
    chunk = fh.readline(STREAM_CHUNK_SIZE)
    if not chunk:
        return None
    if not chunk.startswith(b"---"):
        while not chunk.endswith(b"\n"):
            chunk = fh.readline(STREAM_CHUNK_SIZE)
            if not chunk:
                break
        return False

    rest = chunk[3:]
    valid = True
    while True:
        if chunk.endswith(b"\n"):
            body = rest[:-1]
            if body.endswith(b"\r"):
                body = body[:-1]
            if valid and body.strip(b" \t"):
                valid = False
            return valid
        if valid and rest.strip(b" \t"):
            valid = False
        nxt = fh.readline(STREAM_CHUNK_SIZE)
        if not nxt:
            # Final line without trailing newline may still end with '\r'
            if valid and rest.rstrip(b"\r").strip(b" \t"):
                valid = False
            return valid
        chunk = nxt
        rest = nxt


def find_frontmatter_end(fh: Any) -> int | None:
    """Return byte offset immediately after closing '---' frontmatter, or None.

    Streams in fixed-size chunks so arbitrarily long frontmatter lines or blocks
    do not exhaust memory or lose name: normalization. Leaves fh rewound to 0.
    """
    fh.seek(0)
    first = _consume_line_is_delim(fh)
    if first is not True:
        fh.seek(0)
        return None
    while True:
        res = _consume_line_is_delim(fh)
        if res is None:
            fh.seek(0)
            return None
        if res is True:
            end_offset = fh.tell()
            fh.seek(0)
            return end_offset


def iter_frontmatter_without_name(fh: Any, end_offset: int) -> Any:
    """Yield bytes of frontmatter [0, end_offset) omitting any top-level name: line."""
    fh.seek(0)
    while fh.tell() < end_offset:
        limit = min(STREAM_CHUNK_SIZE, end_offset - fh.tell())
        chunk = fh.readline(limit)
        if not chunk:
            break
        skip_line = bool(re.match(rb"^name:(?:[ \t]|$|\r|\n)", chunk))
        if not skip_line:
            yield chunk
        while not chunk.endswith(b"\n") and fh.tell() < end_offset:
            limit = min(STREAM_CHUNK_SIZE, end_offset - fh.tell())
            chunk = fh.readline(limit)
            if not chunk:
                break
            if not skip_line:
                yield chunk


def chunk_streams_equal(gen1: Any, gen2: Any) -> bool:
    b1 = b""
    b2 = b""
    done1 = False
    done2 = False
    while True:
        while not b1 and not done1:
            try:
                b1 = next(gen1)
            except StopIteration:
                done1 = True
        while not b2 and not done2:
            try:
                b2 = next(gen2)
            except StopIteration:
                done2 = True
        if not b1 and not b2:
            return True
        if not b1 or not b2:
            return False
        n = min(len(b1), len(b2))
        if b1[:n] != b2[:n]:
            return False
        b1 = b1[n:]
        b2 = b2[n:]


def streams_equal(fh1: Any, fh2: Any) -> bool:
    while True:
        c1 = fh1.read(STREAM_CHUNK_SIZE)
        c2 = fh2.read(STREAM_CHUNK_SIZE)
        if c1 != c2:
            return False
        if not c1:
            return True


def entries_equal(local_path: Path, base_path: Path, ignore_frontmatter_name: bool) -> bool:
    ls = os.lstat(local_path)
    bs = os.lstat(base_path)
    l_is_link = stat.S_ISLNK(ls.st_mode)
    b_is_link = stat.S_ISLNK(bs.st_mode)
    if l_is_link or b_is_link:
        return l_is_link and b_is_link and os.readlink(local_path) == os.readlink(base_path)

    if not stat.S_ISREG(ls.st_mode) or not stat.S_ISREG(bs.st_mode):
        return stat.S_IFMT(ls.st_mode) == stat.S_IFMT(bs.st_mode) and ls.st_rdev == bs.st_rdev

    if not ignore_frontmatter_name and ls.st_size != bs.st_size:
        return False

    with open(local_path, "rb") as f1, open(base_path, "rb") as f2:
        if ignore_frontmatter_name:
            end1 = find_frontmatter_end(f1)
            end2 = find_frontmatter_end(f2)
            if end1 is not None and end2 is not None:
                if (ls.st_size - end1) != (bs.st_size - end2):
                    return False
                if not chunk_streams_equal(
                    iter_frontmatter_without_name(f1, end1),
                    iter_frontmatter_without_name(f2, end2),
                ):
                    return False
                f1.seek(end1)
                f2.seek(end2)
                return streams_equal(f1, f2)
            if ls.st_size != bs.st_size:
                return False
        return streams_equal(f1, f2)


def tree_entries(root: Path) -> tuple[dict[str, Path], set[str]]:
    files: dict[str, Path] = {}
    dirs: set[str] = set()

    def on_walk_error(exc: OSError) -> None:
        raise SystemExit(f"Cannot scan directory {exc.filename or root}: {exc.strerror or exc}")

    for dirpath, dirnames, filenames in os.walk(root, followlinks=False, onerror=on_walk_error):
        kept_dirs: list[str] = []
        for d in sorted(dirnames):
            if d == ".git":
                continue
            dpath = Path(dirpath) / d
            rel = dpath.relative_to(root).as_posix()
            if dpath.is_symlink():
                files[rel] = dpath
            else:
                dirs.add(rel)
                kept_dirs.append(d)
        dirnames[:] = kept_dirs
        for fname in sorted(filenames):
            fpath = Path(dirpath) / fname
            rel = fpath.relative_to(root).as_posix()
            files[rel] = fpath
    return files, dirs


def sidecar_parent_dirs() -> set[str]:
    parents: set[str] = set()
    for rel_path, _ in KNOWN_SIDECARS:
        p = Path(rel_path).parent
        while str(p) not in ("", "."):
            parents.add(p.as_posix())
            p = p.parent
    return parents


def cmd_skill_state(args: argparse.Namespace) -> None:
    if args.raw:
        local_dir = expand_tilde(args.target).resolve()
        if not local_dir.is_dir():
            raise SystemExit(f"Directory not found: {local_dir}")
    else:
        local_dir, parked_name = resolve_skill_dir(args.target)
        entry = read_provenance().get(parked_name) if parked_name else None
        if isinstance(entry, dict) and entry.get("state") == "authored":
            # No upstream to differ from, so no comparison may turn it tracked or forked
            print("authored")
            return

    base_dir = expand_tilde(args.base_dir).resolve()
    if not base_dir.is_dir():
        raise SystemExit(f"Base directory not found: {base_dir}")

    local_files, local_dirs = tree_entries(local_dir)
    base_files, base_dirs = tree_entries(base_dir)
    sidecar_paths = {p for p, _ in KNOWN_SIDECARS}
    sidecar_parents = sidecar_parent_dirs()

    diffs: list[str] = []
    for rel in sorted(set(local_files) | set(base_files)):
        in_local = rel in local_files
        in_base = rel in base_files
        if in_base and not in_local:
            if not args.raw and rel in sidecar_paths:
                continue
            diffs.append(f"deleted: {rel}")
        elif in_local and not in_base:
            diffs.append(f"added: {rel}")
        else:
            ignore_name = not args.raw and rel == "SKILL.md"
            if not entries_equal(local_files[rel], base_files[rel], ignore_name):
                diffs.append(f"modified: {rel}")

    for rel_dir in sorted(local_dirs | base_dirs):
        if rel_dir in base_dirs and rel_dir not in local_dirs:
            if not args.raw and rel_dir in sidecar_parents:
                # Ignore empty parent dir pruned alongside a removed known sidecar
                prefix = rel_dir + "/"
                if any(sp.startswith(prefix) and sp in base_files and sp not in local_files for sp in sidecar_paths):
                    continue
            diffs.append(f"deleted dir: {rel_dir}")
        elif rel_dir in local_dirs and rel_dir not in base_dirs:
            diffs.append(f"added dir: {rel_dir}")

    print("forked" if diffs else "tracked")
    if args.verbose and diffs:
        for d in diffs:
            print(f"  {d}", file=sys.stderr)


def check_quoted_trailing(rest: str, skill_md: Path, lineno: int) -> None:
    if not rest:
        return
    if rest[0] not in (" ", "\t"):
        raise SystemExit(
            f"{skill_md}:{lineno}: unexpected trailing content after quoted string (comments require leading whitespace)"
        )
    stripped = rest.strip()
    if stripped and not stripped.startswith("#"):
        raise SystemExit(f"{skill_md}:{lineno}: unexpected trailing content after quoted string")


def check_quoted_comment_spacing(fm_lines: list[str], skill_md: Path) -> None:
    """Enforce YAML 1.2 whitespace before '#' after single-line quoted values."""
    for offset, line in enumerate(fm_lines, start=2):
        if not line.strip() or line.startswith((" ", "\t", "#")):
            continue
        m = re.match(r"^(?:[a-zA-Z0-9_-]+|\"[^\"]*\"|'[^']*'):\s+(.*)$", line)
        if not m:
            continue
        val = m.group(1).strip()
        if not val or val[0] not in ('"', "'"):
            continue
        quote = val[0]
        i = 1
        while i < len(val):
            ch = val[i]
            if quote == '"' and ch == "\\":
                i += 2
                continue
            if ch == quote:
                if quote == "'" and i + 1 < len(val) and val[i + 1] == "'":
                    i += 2
                    continue
                check_quoted_trailing(val[i + 1 :], skill_md, offset)
                break
            i += 1


RUBY_YAML_EVENTS = r"""
require "psych"
require "json"

class Events < Psych::Handler
  attr_reader :events
  def initialize; @events = []; end
  def start_document(*) ; @events << ["doc"]; end
  def scalar(value, anchor, tag, plain, quoted, style)
    @events << ["scalar", anchor, tag, style == Psych::Nodes::Scalar::PLAIN, value]
  end
  def alias(anchor); @events << ["alias", anchor]; end
  def start_mapping(anchor, *) ; @events << ["map", anchor]; end
  def start_sequence(anchor, *) ; @events << ["seq", anchor]; end
  def end_mapping; @events << ["end"]; end
  def end_sequence; @events << ["end"]; end
end

handler = Events.new
begin
  Psych::Parser.new(handler).parse(STDIN.binmode.read.force_encoding("UTF-8"))
  result = {"events" => handler.events}
rescue Psych::SyntaxError => e
  result = {"error" => "#{[e.problem, e.context].compact.join(" ")} (line #{e.line})"}
end
puts JSON.generate(result, ascii_only: true)
"""


class FrontmatterError(Exception):
    """Frontmatter that is not valid YAML."""


def _pyyaml_events(text: str) -> Any:
    """Yield parse events from PyYAML, or return None when it is not installed."""
    try:
        import yaml  # type: ignore

        stream = yaml.parse(text, Loader=yaml.SafeLoader)
    except (ImportError, AttributeError):
        return None

    def events() -> Any:
        try:
            for ev in stream:
                if isinstance(ev, yaml.DocumentStartEvent):
                    yield ["doc"]
                elif isinstance(ev, yaml.ScalarEvent):
                    yield ["scalar", ev.anchor, ev.tag, not ev.style, ev.value]
                elif isinstance(ev, yaml.AliasEvent):
                    yield ["alias", ev.anchor]
                elif isinstance(ev, yaml.MappingStartEvent):
                    yield ["map", ev.anchor]
                elif isinstance(ev, yaml.SequenceStartEvent):
                    yield ["seq", ev.anchor]
                elif isinstance(ev, yaml.CollectionEndEvent):
                    yield ["end"]
        except (yaml.YAMLError, ValueError, OverflowError) as exc:
            raise FrontmatterError(str(exc)) from exc

    return events()


def _ruby_events(text: str) -> Any:
    """Return parse events from Ruby Psych (libyaml), or None when Ruby is missing or cannot run."""
    ruby_bin = shutil.which("ruby")
    if not ruby_bin:
        return None
    try:
        res = subprocess.run(
            [ruby_bin, "-e", RUBY_YAML_EVENTS],
            input=text.encode("utf-8"),
            capture_output=True,
            check=False,
        )
        result = json.loads(res.stdout.decode("utf-8"))
    except (OSError, ValueError):
        # A version-manager shim with no Ruby selected says nothing about the YAML
        return None
    if "error" in result:
        raise FrontmatterError(result["error"])
    return result["events"]


_YAML_SIMPLE_ESCAPES: dict[str, str] = {
    "0": "\x00",
    "a": "\x07",
    "b": "\x08",
    "t": "\t",
    "\t": "\t",
    "n": "\n",
    "v": "\x0b",
    "f": "\x0c",
    "r": "\r",
    "e": "\x1b",
    " ": " ",
    '"': '"',
    "/": "/",
    "\\": "\\",
    "N": "\x85",
    "_": "\xa0",
    "L": "\u2028",
    "P": "\u2029",
}
_YAML_HEX_ESCAPES = {"x": 2, "u": 4, "U": 8}
_YAML_MAX_DEPTH = 100
_YAML_NON_PRINTABLE_RE = re.compile("[^\t\n\r\x20-\x7e\x85\xa0-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")
_YAML_BLOCK_HEADER_RE = re.compile(r"[|>](?:[+-]([1-9])?|([1-9])[+-]?)?(?=[ \t\n]|\Z)")
_YAML_BLOCK_PLAIN_END_RE = re.compile(r":(?=[ \t\n]|\Z)|[ \t]#|\n|\Z")
_YAML_FLOW_PLAIN_END_RE = re.compile(r"[,\[\]{}]|:(?=[ \t\n,\[\]{}]|\Z)|[ \t\n]#|\Z")
_YAML_PROPERTY_RE = re.compile(r"[&!][^ \t\n,\[\]{}]*")
_YAML_ALIAS_RE = re.compile(r"\*[^ \t\n,\[\]{}:]+")


class BasicYamlParser:
    """Stdlib parser for the YAML found in frontmatter, emitting the same events as PyYAML and Ruby.

    Scalar values are folded approximately (every line break becomes one space),
    which is enough to check names, duplicate keys, and empty descriptions.
    """

    def __init__(self, text: str) -> None:
        self.text = text
        self.size = len(text)
        self.pos = 0
        self.line_start = 0
        self.depth = 0
        self.events: list[list[Any]] = []

    def fail(self, message: str, pos: int | None = None) -> None:
        line = self.text.count("\n", 0, self.pos if pos is None else pos) + 1
        raise FrontmatterError(f"{message} (line {line})")

    def parse(self) -> list[list[Any]]:
        bad = _YAML_NON_PRINTABLE_RE.search(self.text)
        if bad:
            self.fail("control characters are not allowed", bad.start())
        self.events.append(["doc"])
        self.skip_to_content()
        if self.pos < self.size:
            self.node(-1, True)
            self.skip_to_content()
            if self.pos < self.size:
                self.fail("unexpected content or indentation")
        return self.events

    def peek(self, offset: int = 0) -> str:
        """Return the character at the cursor, with a newline standing in for the end of the text."""
        i = self.pos + offset
        return self.text[i] if i < self.size else "\n"

    def column(self) -> int:
        return self.pos - self.line_start

    def move_to(self, pos: int) -> bool:
        """Move the cursor forward and report whether it crossed a line break."""
        newline = self.text.rfind("\n", self.pos, pos)
        self.pos = pos
        if newline == -1:
            return False
        self.line_start = newline + 1
        return True

    def skip_to_content(self, in_flow: bool = False) -> bool:
        """Skip blanks, comments, and line breaks. Report whether a line break was crossed."""
        crossed = False
        indentation = self.pos == self.line_start
        tab = False
        while self.pos < self.size:
            ch = self.text[self.pos]
            if ch == "\n":
                self.pos += 1
                self.line_start = self.pos
                crossed = indentation = True
                tab = False
            elif ch in " \t":
                tab = tab or (ch == "\t" and indentation)
                self.pos += 1
            elif ch == "#" and (self.pos == self.line_start or self.text[self.pos - 1] in " \t"):
                end = self.text.find("\n", self.pos)
                self.pos = self.size if end == -1 else end
            else:
                break
        if tab and not in_flow and self.pos < self.size:
            self.fail("tabs are not allowed in indentation")
        return crossed

    def expect_line_end(self, strict_comment: bool = True) -> None:
        """Fail unless only blanks or a comment are left on the line."""
        end = self.pos
        while end < self.size and self.text[end] in " \t":
            end += 1
        if end < self.size and self.text[end] != "\n":
            if self.text[end] != "#" or (strict_comment and end == self.pos):
                self.fail("unexpected content after value")
            newline = self.text.find("\n", end)
            end = self.size if newline == -1 else newline
        self.pos = end

    def open(self, event: list[Any], index: int | None = None) -> None:
        self.events.insert(len(self.events) if index is None else index, event)
        self.depth += 1
        if self.depth > _YAML_MAX_DEPTH:
            self.fail("nested too deeply")

    def close(self) -> None:
        self.events.append(["end"])
        self.depth -= 1

    def emit_empty(self, anchor: str | None = None, tag: str | None = None) -> None:
        self.events.append(["scalar", anchor, tag, True, ""])

    def at_indicator(self, indicator: str) -> bool:
        return self.peek() == indicator and self.peek(1) in " \t\n"

    def properties(self) -> tuple[str | None, str | None]:
        """Read an anchor and a tag, leaving the cursor after the blanks that follow them."""
        anchor: str | None = None
        tag: str | None = None
        while self.peek() in "&!":
            m = _YAML_PROPERTY_RE.match(self.text, self.pos)
            assert m is not None
            word = m.group(0)
            if word[0] == "&":
                if anchor is not None or len(word) == 1:
                    self.fail("invalid anchor")
                anchor = word[1:]
            else:
                if tag is not None:
                    self.fail("a value cannot have two tags")
                tag = f"tag:yaml.org,2002:{word[2:]}" if word.startswith("!!") else word
            self.pos = m.end()
            if self.peek() not in " \t\n,[]{}":
                self.fail("invalid anchor or tag")
            while self.pos < self.size and self.peek() in " \t":
                self.pos += 1
        return anchor, tag

    # Block collections

    def value(self, indent: int, same_indent_seq: bool = False, compact: bool = False) -> None:
        """Parse the value after a ':', '-', or '?' that belongs to a collection at column `indent`."""
        crossed = self.skip_to_content()
        if crossed and not self.in_block(indent, same_indent_seq) or self.pos >= self.size:
            self.emit_empty()
            return
        self.node(indent, crossed or compact, same_indent_seq)

    def in_block(self, indent: int, same_indent_seq: bool) -> bool:
        if self.pos >= self.size:
            return False
        col = self.column()
        return col > indent or (same_indent_seq and col == indent and self.at_indicator("-"))

    def node(
        self,
        indent: int,
        block_ok: bool,
        same_indent_seq: bool = False,
        outer: tuple[str | None, str | None] = (None, None),
    ) -> None:
        """Parse one node. `block_ok` says whether a block collection may start here."""
        col = self.column()
        first_event = len(self.events)
        props = self.properties()
        if props != (None, None) and self.peek() in "\n#":
            if outer != (None, None):
                self.fail("a value cannot have two anchors or tags")
            self.skip_to_content()
            if self.in_block(indent, same_indent_seq):
                self.node(indent, True, same_indent_seq, props)
            else:
                self.emit_empty(*props)
            return
        if block_ok and self.at_indicator("-"):
            if props != (None, None):
                self.fail("a sequence cannot start on the line of its anchor or tag")
            self.block_seq(col, outer[0])
            return
        if block_ok and self.at_indicator("?"):
            self.open(["map", outer[0]])
            self.block_map(col, False)
            return
        crossed = self.atom(indent, *props)
        if self.at_key_colon():
            if crossed or not block_ok:
                self.fail("unexpected ':' (quote a value that contains ': ')")
            self.open(["map", outer[0]], first_event)
            self.block_map(col, True)
            return
        if outer != (None, None):
            event = self.events[first_event]
            if event[0] == "alias" or props != (None, None):
                self.fail("a value cannot have two anchors or tags")
            event[1] = outer[0]
            if event[0] == "scalar":
                event[2] = outer[1]
        self.expect_line_end(strict_comment=self.events[-1][0] != "end")

    def at_key_colon(self) -> bool:
        pos = self.pos
        while self.pos < self.size and self.peek() in " \t":
            self.pos += 1
        if self.at_indicator(":"):
            return True
        self.pos = pos
        return False

    def block_seq(self, col: int, anchor: str | None) -> None:
        self.open(["seq", anchor])
        while True:
            self.pos += 1
            self.value(col, compact=True)
            self.skip_to_content()
            if self.pos >= self.size or self.column() != col or not self.at_indicator("-"):
                break
        if self.pos < self.size and self.column() > col:
            self.fail("unexpected indentation in sequence")
        self.close()

    def block_map(self, col: int, at_colon: bool) -> None:
        while True:
            if not at_colon and self.at_indicator("?"):
                self.pos += 1
                self.value(col, same_indent_seq=True, compact=True)
                self.skip_to_content()
                at_colon = self.pos < self.size and self.column() == col and self.at_indicator(":")
                if not at_colon:
                    self.emit_empty()
            elif not at_colon:
                if col == 0 and self.text[self.pos : self.pos + 3] in ("---", "...") and self.peek(3) in " \t\n":
                    self.fail("only one YAML document is allowed")
                props = self.properties()
                if self.peek() == "\n":
                    self.fail("expected a key")
                if self.atom(col, *props) or not self.at_key_colon():
                    self.fail("expected 'key: value'")
                at_colon = True
            if at_colon:
                self.pos += 1
                self.value(col, same_indent_seq=True)
            at_colon = False
            self.skip_to_content()
            if self.pos >= self.size or self.column() < col:
                break
            if self.column() > col:
                self.fail("unexpected indentation in mapping")
        self.close()

    # Scalars and flow collections

    def atom(self, indent: int, anchor: str | None, tag: str | None) -> bool:
        """Parse an alias, scalar, or flow collection. Report whether it spans lines."""
        ch = self.peek()
        if ch in "[{":
            return self.flow(anchor)
        if ch in "|>":
            self.block_scalar(indent, anchor, tag)
            return True
        if ch in "*\"'":
            return self.alias_or_quoted(anchor, tag)
        self.check_plain_start("-?:")
        parts: list[str] = []
        crossed = False
        while True:
            m = _YAML_BLOCK_PLAIN_END_RE.search(self.text, self.pos)
            assert m is not None
            parts.append(self.text[self.pos : m.start()].strip(" \t"))
            self.pos = m.start()
            if self.peek() != "\n":
                break
            here, start = self.pos, self.line_start
            self.skip_to_content_line()
            if self.pos >= self.size or self.column() <= indent or self.peek() == "#":
                self.pos, self.line_start = here, start
                break
            crossed = True
        self.events.append(["scalar", anchor, tag, True, " ".join(p for p in parts if p)])
        return crossed

    def skip_to_content_line(self) -> None:
        """Move to the first nonblank character of the next nonblank line."""
        while self.pos < self.size and self.text[self.pos] in " \t\n":
            self.pos += 1
            if self.text[self.pos - 1] == "\n":
                self.line_start = self.pos
        # Stop at a tab in the indentation, which then counts as no deeper than it
        tab = self.text.find("\t", self.line_start, self.pos) if self.pos < self.size else -1
        if tab != -1:
            self.pos = tab

    def check_plain_start(self, blank_sensitive: str) -> None:
        ch = self.peek()
        if ch in "\n,[]{}#&*!|>'\"%@`" or (ch in blank_sensitive and self.peek(1) in " \t\n"):
            self.fail(f"an unquoted value cannot start with {ch!r}")

    def alias_or_quoted(self, anchor: str | None, tag: str | None) -> bool:
        if self.peek() == "*":
            m = _YAML_ALIAS_RE.match(self.text, self.pos)
            if m is None or anchor is not None or tag is not None:
                self.fail("invalid alias")
            assert m is not None
            self.events.append(["alias", m.group(0)[1:]])
            self.pos = m.end()
            return False
        quote = self.peek()
        out: list[str] = []
        start = i = self.pos + 1
        while True:
            end = self.text.find(quote, i)
            if end == -1:
                self.fail("unterminated quoted string")
            if quote == "'":
                out.append(self.text[i:end])
                i = end + 1
                if self.text[i : i + 1] != "'":
                    break
                out.append("'")
                i += 1
                continue
            slash = self.text.find("\\", i, end)
            if slash == -1:
                out.append(self.text[i:end])
                i = end + 1
                break
            out.append(self.text[i:slash])
            i = self.unescape(slash + 1, out)
        crossed = self.move_to(i)
        value = "".join(out)
        if crossed:
            value = " ".join(line.strip(" \t") for line in value.split("\n"))
        self.events.append(["scalar", anchor, tag, False, value])
        return crossed

    def unescape(self, i: int, out: list[str]) -> int:
        """Decode the escape whose letter is at `i`, and return the index after it."""
        esc = self.text[i]
        if esc == "\n":
            return i + 1
        if esc in _YAML_SIMPLE_ESCAPES:
            out.append(_YAML_SIMPLE_ESCAPES[esc])
            return i + 1
        width = _YAML_HEX_ESCAPES.get(esc, 0)
        digits = self.text[i + 1 : i + 1 + width]
        if (
            not width
            or not re.fullmatch(f"[0-9a-fA-F]{{{width}}}", digits)
            or int(digits, 16) > 0x10FFFF
            or 0xD800 <= int(digits, 16) <= 0xDFFF
        ):
            self.fail(f"invalid escape '\\{esc}' in double-quoted string", i)
        out.append(chr(int(digits, 16)))
        return i + 1 + width

    def block_scalar(self, indent: int, anchor: str | None, tag: str | None) -> None:
        header = _YAML_BLOCK_HEADER_RE.match(self.text, self.pos)
        if header is None:
            self.fail("invalid block scalar header")
        assert header is not None
        self.pos = header.end()
        self.expect_line_end()
        explicit = header.group(1) or header.group(2)
        width = max(indent, 0) + int(explicit) if explicit else 0
        leading = 0
        lines: list[str] = []
        next_line = self.text.find("\n", self.pos)
        while next_line != -1 and next_line + 1 < self.size:
            start = next_line + 1
            next_line = self.text.find("\n", start)
            end = self.size if next_line == -1 else next_line
            line = self.text[start:end]
            spaces = len(line) - len(line.lstrip(" "))
            if spaces < len(line):
                width = width or max(leading, spaces, indent + 1)
                if spaces < width:
                    break
            else:
                leading = max(leading, spaces)
            lines.append(line[width:])
            self.pos = end
            self.line_start = start
        self.events.append(["scalar", anchor, tag, False, "\n".join(lines)])

    def flow(self, anchor: str | None) -> bool:
        """Parse a flow collection with an explicit stack. Report whether it spans lines."""
        first_line = self.line_start
        # Each frame: closing bracket, phase, event index of the current item, whether the
        # item is a 'key: value' pair inside a sequence, whether its key may have ':' attached
        stack: list[list[Any]] = []

        def finish_item(frame: list[Any]) -> None:
            if frame[1] == "value" or (frame[1] == "after" and frame[0] == "}"):
                self.emit_empty()
            if frame[3]:
                self.close()
            frame[3] = False

        def node_done(attached_colon: bool) -> None:
            stack[-1][1] = "after" if stack[-1][1] == "item" else "done"
            stack[-1][4] = attached_colon

        def push(node_anchor: str | None) -> None:
            is_map = self.peek() == "{"
            self.open(["map" if is_map else "seq", node_anchor])
            stack.append(["}" if is_map else "]", "item", 0, False, False])
            self.pos += 1

        push(anchor)
        while True:
            self.skip_to_content(in_flow=True)
            if self.pos >= self.size:
                self.fail("unclosed '[' or '{'")
            ch = self.peek()
            frame = stack[-1]
            if ch in "]}":
                if ch != frame[0]:
                    self.fail(f"mismatched {ch!r}")
                finish_item(frame)
                self.close()
                stack.pop()
                self.pos += 1
                if not stack:
                    return self.line_start != first_line
                node_done(True)
            elif ch == ",":
                if frame[1] == "item":
                    self.fail("empty item in flow collection")
                finish_item(frame)
                frame[1] = "item"
                self.pos += 1
            elif ch == ":" and (self.peek(1) in " \t\n,[]{}" or (frame[1] == "after" and frame[4])):
                if frame[1] != "after":
                    self.fail("unexpected ':' in flow collection")
                if frame[0] == "]":
                    self.open(["map", None], frame[2])
                    frame[3] = True
                frame[1] = "value"
                self.pos += 1
            elif frame[1] not in ("item", "value"):
                self.fail("expected ',' in flow collection")
            elif frame[1] == "item" and self.at_indicator("?"):
                self.pos += 1
            else:
                if frame[1] == "item":
                    frame[2] = len(self.events)
                node_anchor, tag = self.properties()
                self.skip_to_content(in_flow=True)
                ch = self.peek()
                if (node_anchor is not None or tag is not None) and ch in ",]}":
                    self.emit_empty(node_anchor, tag)
                    node_done(False)
                elif ch in "[{":
                    push(node_anchor)
                elif ch in "*\"'":
                    self.alias_or_quoted(node_anchor, tag)
                    node_done(ch != "*")
                else:
                    self.check_plain_start("-")
                    m = _YAML_FLOW_PLAIN_END_RE.search(self.text, self.pos)
                    assert m is not None
                    words = self.text[self.pos : m.start()].split()
                    self.move_to(m.start())
                    self.events.append(["scalar", node_anchor, tag, True, " ".join(words)])
                    node_done(False)


# Unquoted scalars that YAML 1.1 or 1.2 parsers load as something other than a string
_YAML_NON_STRING_RE = re.compile(
    r"""~?|null|Null|NULL
    |yes|Yes|YES|no|No|NO|on|On|ON|off|Off|OFF|true|True|TRUE|false|False|FALSE
    |[-+]?0b[01_]+|[-+]?0o[0-7_]+|[-+]?0x[0-9a-fA-F_]+
    |[-+]?[0-9][0-9_]*(?::[0-5]?[0-9])+(?:\.[0-9_]*)?
    |[-+]?(?:\.[0-9][0-9_]*|[0-9][0-9_]*(?:\.[0-9_]*)?)(?:[eE][-+]?[0-9]+)?
    |[-+]?\.(?:inf|Inf|INF)|\.(?:nan|NaN|NAN)
    |[0-9]{4}-[0-9]{1,2}-[0-9]{1,2}
     (?:(?:[Tt]|[ \t]+)[0-9]{1,2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]*)?[ \t]*(?:Z|[-+][0-9]{1,2}(?::?[0-9]{2})?)?)?
    """,
    re.VERBOSE,
)


def _scalar_identity(tag: str | None, plain: bool, value: str) -> tuple[str, str]:
    """Return ('str', value) for a string, or a pair naming its tag for any other scalar."""
    if tag in ("!", "tag:yaml.org,2002:str") or (tag is None and not plain):
        return "str", value
    if tag is not None:
        return tag, value
    if value == "<<":
        return "merge", value
    return ("other", value) if _YAML_NON_STRING_RE.fullmatch(value) else ("str", value)


def frontmatter_fields(events: Any) -> dict[str, str | None]:
    """Check the events of a frontmatter document and return its top-level `name` and `description`.

    Every parser goes through these checks, so which one is installed does not
    change what counts as a duplicate key or a string. Non-string values come
    back as None.
    """
    fields: dict[str, str | None] = {}
    anchors: dict[str, tuple[str, str] | None] = {}
    # Each frame: keys seen (None for a sequence), whether a key comes next, the last key
    stack: list[list[Any]] = []
    documents = 0
    for event in events:
        kind = event[0]
        if kind == "doc":
            documents += 1
            if documents > 1:
                raise FrontmatterError("only one YAML document is allowed")
            continue
        if kind == "end":
            stack.pop()
            continue

        identity: tuple[str, str] | None = None
        if kind == "alias":
            if event[1] not in anchors:
                raise FrontmatterError(f"unknown alias '*{event[1]}'")
            identity = anchors[event[1]]
        else:
            if kind == "scalar":
                identity = _scalar_identity(*event[2:5])
            if event[1] is not None:
                anchors[event[1]] = identity

        if not stack:
            if kind != "map":
                raise FrontmatterError("frontmatter must be a mapping")
        elif stack[-1][0] is not None:
            frame = stack[-1]
            if frame[1]:
                if identity is not None:
                    if identity in frame[0]:
                        raise FrontmatterError(f"duplicate key {identity[1]!r}")
                    frame[0].add(identity)
                frame[2] = identity
            elif len(stack) == 1 and frame[2] in (("str", "name"), ("str", "description")):
                fields[frame[2][1]] = identity[1] if identity and identity[0] == "str" else None
            frame[1] = not frame[1]

        if kind in ("map", "seq"):
            stack.append([set() if kind == "map" else None, True, None])
            if len(stack) > _YAML_MAX_DEPTH:
                raise FrontmatterError("nested too deeply")
    if not documents:
        raise FrontmatterError("frontmatter must be a mapping")
    return fields


def parse_yaml_frontmatter(fm_lines: list[str], skill_md: Path) -> tuple[dict[str, str | None], bool]:
    """Parse YAML frontmatter with PyYAML or Ruby Psych, or with the stdlib parser without them.

    Returns (fields, is_full_validation), which is False for the stdlib parser.
    """
    # The first line stands in for the opening '---', so that line numbers match the file
    text = "\n" + "\n".join(fm_lines)
    try:
        events = _pyyaml_events(text)
        if events is None:
            events = _ruby_events(text)
        if events is not None:
            return frontmatter_fields(events), True
        print(
            f"Warning: neither PyYAML nor ruby is available; full YAML validation could not be completed on {skill_md} (basic checks only)",
            file=sys.stderr,
        )
        return frontmatter_fields(BasicYamlParser(text).parse()), False
    except FrontmatterError as exc:
        raise SystemExit(f"{skill_md}: invalid YAML frontmatter: {exc}")


def cmd_validate_skill(args: argparse.Namespace) -> None:
    target_dir, _ = resolve_skill_dir(args.target)
    skill_md = target_dir / "SKILL.md"
    if not skill_md.is_file():
        raise SystemExit(f"Missing SKILL.md in {target_dir}")

    try:
        # Not splitlines(), which also breaks lines at characters that YAML allows inside one
        lines = skill_md.read_text(encoding="utf-8").split("\n")
    except UnicodeDecodeError as exc:
        raise SystemExit(f"{skill_md}: not valid UTF-8: {exc}")
    if not re.match(r"^---[ \t]*$", lines[0]):
        raise SystemExit(f"{skill_md}: missing opening '---' YAML frontmatter delimiter")
    end_idx: int | None = None
    for idx, line in enumerate(lines[1:], start=1):
        if re.match(r"^---[ \t]*$", line):
            end_idx = idx
            break
    if end_idx is None:
        raise SystemExit(f"{skill_md}: missing closing '---' YAML frontmatter delimiter")
    fm_lines = lines[1:end_idx]
    check_quoted_comment_spacing(fm_lines, skill_md)
    parsed, is_full = parse_yaml_frontmatter(fm_lines, skill_md)

    raw_name = parsed.get("name")
    raw_desc = parsed.get("description")
    if not isinstance(raw_name, str) or not raw_name:
        raise SystemExit(f"{skill_md}: missing string 'name:' in frontmatter")
    if not SKILL_NAME_RE.fullmatch(raw_name):
        raise SystemExit(f"{skill_md}: invalid skill name '{raw_name}' (expected ^[a-z0-9][a-z0-9-]*$)")
    expected = args.expect_name or target_dir.name
    if raw_name != expected:
        raise SystemExit(f"{skill_md}: frontmatter name '{raw_name}' does not match expected '{expected}'")
    if not isinstance(raw_desc, str) or not raw_desc.strip():
        raise SystemExit(f"{skill_md}: missing non-empty string 'description:' in frontmatter")

    if is_full:
        print(f"ok: {contract_tilde(target_dir)} (name={raw_name})")
    else:
        print(
            f"partial: {contract_tilde(target_dir)} (name={raw_name}; basic checks passed, install PyYAML or ruby for full YAML validation)"
        )


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="garage", description="garage helper CLI")
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("home", help="Print the garage home directory").set_defaults(func=cmd_home)

    init_p = sub.add_parser("init", help="Initialize the garage directory, provenance, wiring, and git repo")
    init_p.add_argument("--no-git", action="store_true", help="Skip initializing a git repository")
    init_p.set_defaults(func=cmd_init)

    cm = sub.add_parser("commit", help="Create a git checkpoint commit in the garage repository")
    cm.add_argument("message")
    cm.add_argument(
        "--path",
        dest="exact_paths",
        action="append",
        default=[],
        help="Repeatable verbatim pathspec to stage and commit (preserves commas in filenames)",
    )
    cm.add_argument(
        "--paths",
        action="append",
        default=[],
        help="Comma-separated pathspecs to stage and commit (legacy; prefer repeatable --path)",
    )
    cm.set_defaults(func=cmd_commit)

    cp = sub.add_parser("checkpoint", help="Commit pending manual edits to a parked skill or shared directory before mutating it")
    cp.add_argument("skill", metavar="name")
    cp.add_argument("message", nargs="?")
    cp.add_argument(
        "--shared",
        action="store_true",
        help="Target a recorded shared directory at the garage root instead of skills/<name>",
    )
    cp.add_argument(
        "--dry-run",
        action="store_true",
        help="Check for nested git metadata and report git-ignored 'not saved' files without committing",
    )
    cp.set_defaults(func=cmd_checkpoint)

    hi = sub.add_parser("history", help="Show git commit history for the garage or one parked skill")
    hi.add_argument("skill", nargs="?")
    hi.add_argument("-n", "--limit", type=int, default=20)
    hi.add_argument("--stat", action="store_true")
    hi.set_defaults(func=cmd_history)

    dh = sub.add_parser("detect-harnesses", help="Detect Claude Code, Codex, Antigravity, and OpenCode")
    dh.add_argument("--json", action="store_true")
    dh.set_defaults(func=cmd_detect_harnesses)

    ls = sub.add_parser("list", help="List parked skills from provenance.json")
    ls.add_argument("--json", action="store_true")
    ls.set_defaults(func=cmd_list)

    il = sub.add_parser("inspect-local", help="Locate and inspect a local skill path or bare skill name")
    il.add_argument("target", help="Filesystem path to a skill directory or a bare skill name")
    il.add_argument("--project", default=os.getcwd())
    il.add_argument("--json", action="store_true")
    il.set_defaults(func=cmd_inspect_local)

    ad = sub.add_parser("adopt", help="Copy a whole local skill into the garage, without its .git")
    ad.add_argument("path", help="Skill directory to copy (left untouched)")
    ad.add_argument("name", help="Name to park it under")
    ad.set_defaults(func=cmd_adopt)

    ra = sub.add_parser("remove-adopted", help="Delete local copies of (or links to) an adopted skill, keeping any the garage could not give back")
    ra.add_argument("skill", help="Name it is parked under")
    ra.add_argument("paths", nargs="+", metavar="path", help="Skill directory, or symlink to one (only the link is removed)")
    ra.add_argument("--git-tracked", action="store_true", help="Also delete a path that a git repository tracks")
    ra.add_argument("--discard-git", action="store_true", help="Also delete a directory holding git history of its own")
    ra.set_defaults(func=cmd_remove_adopted)

    rp = sub.add_parser("remove-parked", help="Checkpoint a parked skill or shared directory, then delete it from the garage")
    rp.add_argument("skill", metavar="name")
    rp.add_argument(
        "--shared",
        action="store_true",
        help="Target a recorded shared directory at the garage root instead of skills/<name>",
    )
    rp.add_argument(
        "--discard",
        action="append",
        default=[],
        metavar="PATH=sha256:HEX",
        help="A `not saved` path and its sha256 digest that may be lost (repeatable)",
    )
    rp.set_defaults(func=cmd_remove_parked)

    ws = sub.add_parser("wires", help="List recorded symlink wiring and verify live status")
    ws.add_argument("skill", nargs="?")
    ws.add_argument("--json", action="store_true")
    ws.set_defaults(func=cmd_wires)

    sp = sub.add_parser("shell-pointers", help="Find relative paths handed to a shell")
    sp.add_argument("skill", nargs="?")
    sp.set_defaults(func=cmd_shell_pointers)

    sf = sub.add_parser("shared-files", help="Derive escaping ../ pointers and target dirs")
    sf.add_argument("skill", nargs="?")
    sf.set_defaults(func=cmd_shared_files)

    fm = sub.add_parser("find-mentions", help="Find stale upstream names or skill mentions")
    fm.add_argument("--old")
    fm.add_argument("--in", dest="in_dirs", action="append", default=[])
    fm.set_defaults(func=cmd_find_mentions)

    rw = sub.add_parser("rewrite-mentions", help="Rewrite matched lines piped on STDIN")
    rw.add_argument("--new")
    rw.add_argument("--prefix")
    rw.add_argument("--dir")
    rw.set_defaults(func=cmd_rewrite_mentions)

    wr = sub.add_parser("wire", help="Symlink a parked skill into harness skill directories")
    wr.add_argument("skill")
    wr.add_argument("--scope", choices=["user", "project"], default="user")
    wr.add_argument("--harness", required=True)
    wr.add_argument("--project", default=os.getcwd())
    wr.add_argument("--exclude", action="store_true")
    wr.set_defaults(func=cmd_wire)

    uw = sub.add_parser("unwire", help="Remove or prune recorded symlink wiring")
    uw.add_argument("skill")
    uw.add_argument("--all", action="store_true")
    uw.add_argument("--path")
    uw.add_argument("--prune", action="store_true")
    uw.set_defaults(func=cmd_unwire)

    rb = sub.add_parser("rebadge-wires", help="Move recorded symlinks, wiring.json, and provenance entry")
    rb.add_argument("old")
    rb.add_argument("new")
    rb.set_defaults(func=cmd_rebadge_wires)

    ps = sub.add_parser("provenance-set", help="Write a skill provenance JSON object from STDIN")
    ps.add_argument("skill")
    ps.set_defaults(func=cmd_provenance_set)

    pd = sub.add_parser("provenance-delete", help="Remove a skill provenance entry")
    pd.add_argument("skill")
    pd.set_defaults(func=cmd_provenance_delete)

    pss = sub.add_parser("provenance-set-shared", help="Write a sharedFiles entry from STDIN")
    pss.add_argument("url")
    pss.set_defaults(func=cmd_provenance_set_shared)

    pds = sub.add_parser("provenance-delete-shared", help="Remove a sharedFiles entry")
    pds.add_argument("url")
    pds.set_defaults(func=cmd_provenance_delete_shared)

    sc = sub.add_parser("sidecars", help="List known foreign sidecars and whether they are removable")
    sc.add_argument("target", help="Parked skill name or directory path")
    sc.add_argument("--for", dest="for_target", choices=["claude", "codex", "antigravity", "opencode", "portable"])
    sc.add_argument(
        "--scope",
        choices=["user", "project"],
        help="Planned wire scope (project-scoped Antigravity shares .agents/skills with Codex)",
    )
    sc.add_argument(
        "--ignore-wiring",
        action="store_true",
        help="Evaluate --for and --scope alone, ignoring active garage wiring (for drive-it-out)",
    )
    sc.add_argument("--removable-only", action="store_true")
    sc.add_argument("--json", action="store_true")
    sc.set_defaults(func=cmd_sidecars)

    ss = sub.add_parser("skill-state", help="Compare a skill (or --raw directory) against a base tree: tracked or forked (authored skills stay authored)")
    ss.add_argument("target", help="Parked skill name or directory path")
    ss.add_argument("base_dir", help="Upstream base directory to compare against")
    ss.add_argument("--raw", action="store_true", help="Compare verbatim without ignoring frontmatter name: or removed sidecars")
    ss.add_argument("--verbose", action="store_true", help="Print differing paths to stderr")
    ss.set_defaults(func=cmd_skill_state)

    vs = sub.add_parser("validate-skill", help="Verify SKILL.md frontmatter delimiters, YAML syntax, name, and description")
    vs.add_argument("target", help="Parked skill name or directory path")
    vs.add_argument("--expect-name", help="Expected name: value (defaults to directory basename)")
    vs.set_defaults(func=cmd_validate_skill)

    return p


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
