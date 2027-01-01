#!/usr/bin/env python3
"""garage helper CLI (Python 3.9+ stdlib only; macOS & Linux)."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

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
    "takenAt": 11,
    "companionsMissing": 12,
    "shellPointers": 13,
    "scope": 1,
}

GARAGE_GITIGNORE_ENTRIES = [
    "wiring.json",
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


def _git_identity_args(directory: Path) -> list[str]:
    name_res = git_run(directory, ["config", "--get", "user.name"])
    email_res = git_run(directory, ["config", "--get", "user.email"])
    extra: list[str] = []
    if name_res.returncode != 0 or not name_res.stdout.strip():
        extra.extend(["-c", "user.name=garage"])
    if email_res.returncode != 0 or not email_res.stdout.strip():
        extra.extend(["-c", "user.email=garage@local"])
    return extra


def git_commit_with_fallback(
    directory: Path, message: str, paths: list[str] | None = None
) -> subprocess.CompletedProcess[str]:
    extra = _git_identity_args(directory)
    cmd = [*extra, "commit", "-m", message]
    if paths:
        cmd.extend(["--only", "--", *paths])
    return git_run(directory, cmd)


def git_commit_scoped_paths(directory: Path, message: str, paths: list[str]) -> str | None:
    """Atomically stage and commit only `paths` using an isolated temporary index.

    Commits the exact snapshot verified by `diff --cached` via `git commit` so
    repository hooks and signing config are honored while leaving any unrelated
    staged entries in the repository's real index untouched. Returns the short
    commit SHA, or None if `paths` have no changes relative to HEAD.
    """
    head_res = git_run(directory, ["rev-parse", "--verify", "HEAD"])
    has_head = head_res.returncode == 0
    head_sha = head_res.stdout.strip() if has_head else ""

    git_dir_res = git_run(directory, ["rev-parse", "--git-dir"])
    if git_dir_res.returncode != 0 or not git_dir_res.stdout.strip():
        raise SystemExit(f"git rev-parse --git-dir failed: {git_dir_res.stderr.strip()}")
    git_dir = Path(git_dir_res.stdout.strip())
    if not git_dir.is_absolute():
        git_dir = (directory / git_dir).resolve()

    fd, tmp_index_path = tempfile.mkstemp(prefix="garage-index-", dir=str(git_dir))
    os.close(fd)
    os.unlink(tmp_index_path)
    scoped_env = os.environ.copy()
    scoped_env["GIT_INDEX_FILE"] = tmp_index_path
    try:
        if has_head:
            rt = git_run(directory, ["read-tree", head_sha], env=scoped_env)
            if rt.returncode != 0:
                raise SystemExit(f"git read-tree failed: {rt.stderr.strip()}")
        add_res = git_run(directory, ["add", "-A", "--", *paths], env=scoped_env)
        if add_res.returncode != 0:
            raise SystemExit(f"git add failed: {add_res.stderr.strip()}")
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
        rst = git_run(directory, ["reset", "-q", "HEAD", "--", *paths])
        if rst.returncode != 0:
            raise SystemExit(f"git reset failed after commit {new_sha}: {rst.stderr.strip()}")
        return new_sha
    finally:
        if os.path.exists(tmp_index_path):
            os.unlink(tmp_index_path)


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
    ensure_garage_gitignore(home)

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


def cmd_commit(args: argparse.Namespace) -> None:
    home = garage_home()
    if not is_git_repo(home):
        print("Skipped commit (garage is not a git repository)")
        return

    ensure_garage_gitignore(home)
    if args.exact_paths or args.paths:
        paths: list[str] = [p for p in args.exact_paths if p]
        paths.extend(p.strip() for raw in args.paths for p in raw.split(",") if p.strip())
        if not paths:
            raise SystemExit("No non-empty paths provided to --path/--paths")
        sha = git_commit_scoped_paths(home, args.message, paths)
        if sha is None:
            print("Nothing to commit in garage")
            return
        print(f"committed       {sha}  {args.message}")
        return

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


def cmd_checkpoint(args: argparse.Namespace) -> None:
    home = garage_home()
    if not is_git_repo(home):
        return

    target = f"skills/{args.skill}"
    status = git_run(home, ["status", "--porcelain", "--", target])
    if status.returncode != 0 or not status.stdout.strip():
        return

    msg = args.message or f"edit: local changes to {args.skill}"
    sha = git_commit_scoped_paths(home, msg, [target])
    if sha is None:
        return
    print(f"checkpoint      {sha}  {msg}")


def cmd_history(args: argparse.Namespace) -> None:
    home = garage_home()
    if not is_git_repo(home):
        print(f"Garage at {home} is not a git repository (run 'garage.py init' to enable git tracking)")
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


def cmd_shell_pointers(args: argparse.Namespace) -> None:
    home = garage_home()
    runner_re = re.compile(
        r"""(?<![\w./-])(?:python3|python|node|bash|sh|ruby|perl)[ \t]+([^\s`'";|&()\[\]]*/[^\s`'";|&()\[\]]*)"""
    )
    dotslash_re = re.compile(r"""(?<![\w./-])(\./[^\s`'";|&()\[\]]*/[^\s`'";|&()\[\]]*)""")
    anchor_re = re.compile(r"^[\$\{<~/]")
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
            for lineno, line in enumerate(lines, start=1):
                for m in runner_re.finditer(line):
                    path = m.group(1)
                    if not anchor_re.match(path):
                        print(f"{rel}:{lineno}  {path}")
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

    all_wiring = read_wiring()
    wires = all_wiring.setdefault(args.skill, [])
    existing = {str(expand_tilde(w["path"])) for w in wires}
    proj_pat = re.compile(rf"^(.+?)/(\.(?:claude|agents|opencode)/skills/{re.escape(args.skill)})$")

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

        excluded = False
        if args.scope == "project" and args.exclude:
            rel = dest.relative_to(project_dir).as_posix()
            if add_git_exclude(project_dir, rel):
                excluded = True
                print(f"excluded        {rel} (in .git/info/exclude)")

        record_path = contract_tilde(dest) if args.scope == "user" else str(dest)
        if str(dest) not in existing:
            entry: dict[str, Any] = {"scope": args.scope, "path": record_path}
            if excluded:
                entry["excluded"] = True
            wires.append(entry)
            existing.add(str(dest))
        else:
            # Update existing record's scope when a shared location (e.g. $HOME project) changes scope,
            # preserving exclude cleanup ownership across the scope change.
            for w in wires:
                if str(expand_tilde(w["path"])) == str(dest):
                    prev_scope = w.get("scope")
                    was_excluded = bool(w.get("excluded"))
                    if not was_excluded and prev_scope == "project":
                        pm = proj_pat.match(str(dest))
                        if pm and has_git_exclude(Path(pm.group(1)), pm.group(2)):
                            was_excluded = True
                    w["scope"] = args.scope
                    w["path"] = record_path
                    if excluded or was_excluded:
                        w["excluded"] = True
                    break

    write_wiring(all_wiring)


def cmd_unwire(args: argparse.Namespace) -> None:
    all_flag = args.all or (args.path is None and not args.prune)
    home = garage_home()
    src = home / "skills" / args.skill
    all_wiring = read_wiring()
    wires = all_wiring.get(args.skill, [])

    target_abs = str(expand_tilde(args.path)) if args.path else None
    remaining = []
    proj_pat = re.compile(rf"^(.+?)/(\.(?:claude|agents|opencode)/skills/{re.escape(args.skill)})$")

    for w in wires:
        abs_w = expand_tilde(w["path"])
        if args.prune:
            status, _ = wire_status(args.skill, w)
            if status in ("missing", "dangling"):
                if abs_w.is_symlink():
                    abs_w.unlink()
                print(f"pruned          {contract_tilde(abs_w)} ({status})")
                continue
            remaining.append(w)
            continue

        want = all_flag or (target_abs is not None and str(abs_w) == target_abs)
        if not want:
            remaining.append(w)
            continue
        if abs_w.is_symlink():
            cur = os.readlink(abs_w)
            if cur == str(src) or Path(cur).name == args.skill:
                abs_w.unlink()
                print(f"unwired         {contract_tilde(abs_w)}")
            else:
                print(f"Skipped {abs_w} (points to {cur}, not {src})", file=sys.stderr)
        elif abs_w.exists():
            print(f"Skipped {abs_w} (not a symlink; left untouched)", file=sys.stderr)
        else:
            print(f"missing         {contract_tilde(abs_w)} (dropped from record)")

        if w.get("scope") == "project" or w.get("excluded"):
            pm = proj_pat.match(str(abs_w))
            if pm and remove_git_exclude(Path(pm.group(1)), pm.group(2)):
                print(f"unexcluded      {pm.group(2)} (from .git/info/exclude)")

    if remaining:
        all_wiring[args.skill] = remaining
    else:
        all_wiring.pop(args.skill, None)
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

    for w in old_wires:
        abs_old = expand_tilde(w["path"])
        abs_new = abs_old.parent / new

        if abs_old.is_symlink():
            cur = os.readlink(abs_old)
            if cur in (str(old_src), str(new_src)):
                abs_old.unlink()
                if abs_new.exists() and not abs_new.is_symlink():
                    raise SystemExit(f"Target path exists and is not a symlink: {abs_new}")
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

    entry = prov.pop(old)
    prov[new] = entry
    write_provenance(prov)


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
        lic = e.get("license", "unstated")
        sha = e.get("sha")
        ref = sha[:7] if isinstance(sha, str) and sha else "unpinned"
        wires = len(all_wiring.get(s, []))
        print(f"{s:<28} {state:<8} {lic:<12} {ref:<10} wires={wires}")


def cmd_provenance_set(args: argparse.Namespace) -> None:
    obj = json.loads(sys.stdin.read())
    if not isinstance(obj, dict):
        raise SystemExit("Entry must be a JSON object")
    prov = read_provenance()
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
    wired = wired_harnesses_for(parked_name) if parked_name else set()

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
        local_dir, _ = resolve_skill_dir(args.target)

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


RUBY_YAML_VALIDATOR = r"""
require "psych"
require "json"
require "date"
require "time"

text = STDIN.read
loaded = Psych.safe_load(text, permitted_classes: [Date, Time], aliases: true)
unless loaded.is_a?(Hash)
  STDERR.puts "YAML frontmatter must be a mapping"
  exit 1
end

doc = Psych.parse(text)
cl = Psych::ClassLoader::Restricted.new(["Date", "Time"], [])
visitor = Psych::Visitors::ToRuby.new(Psych::ScalarScanner.new(cl), cl)
visitor.accept(doc) if doc
def check_dups(node, visitor)
  case node
  when Psych::Nodes::Mapping
    seen = {}
    seen_merge = false
    node.children.each_slice(2) do |k_node, v_node|
      is_merge = k_node.is_a?(Psych::Nodes::Scalar) && !k_node.quoted && k_node.value == "<<" && k_node.tag != "tag:yaml.org,2002:str"
      if is_merge
        if seen_merge
          STDERR.puts "duplicate YAML merge key: << "
          exit 1
        end
        seen_merge = true
      else
        k = visitor.accept(k_node)
        if seen.key?(k)
          STDERR.puts "duplicate YAML key: #{k.inspect}"
          exit 1
        end
        seen[k] = true
        check_dups(k_node, visitor)
      end
      check_dups(v_node, visitor)
    end
  when Psych::Nodes::Sequence
    node.children.each { |c| check_dups(c, visitor) }
  end
end
check_dups(doc.root, visitor) if doc && doc.root

puts JSON.generate({"name" => loaded["name"], "description" => loaded["description"]})
"""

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
_YAML_BOOL_LITERALS = {"true", "false"}
_YAML_NULL_LITERALS = {"null", "~"}


def _strip_plain_comment(text: str) -> str:
    for idx, ch in enumerate(text):
        if ch == "#" and (idx == 0 or text[idx - 1] in (" ", "\t")):
            return text[:idx].rstrip(" \t")
    return text.rstrip(" \t")


def _scan_double_quoted(
    text: str, start: int, skill_md: Path, lineno: int, allow_eof: bool = False
) -> tuple[str | None, int]:
    """Scan a double-quoted YAML scalar starting at the opening quote.

    Returns (decoded, next_index) when closed on this line, or (None, len(text))
    when `allow_eof` is True and the quote continues onto a subsequent line.
    """
    out: list[str] = []
    i = start + 1
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\\":
            if i + 1 >= n:
                if allow_eof:
                    return None, n
                raise SystemExit(f"{skill_md}:{lineno}: unterminated escape in double-quoted string")
            esc = text[i + 1]
            if esc in _YAML_SIMPLE_ESCAPES:
                out.append(_YAML_SIMPLE_ESCAPES[esc])
                i += 2
            elif esc in _YAML_HEX_ESCAPES:
                width = _YAML_HEX_ESCAPES[esc]
                hex_part = text[i + 2 : i + 2 + width]
                if len(hex_part) != width or not re.fullmatch(r"[0-9a-fA-F]+", hex_part):
                    raise SystemExit(f"{skill_md}:{lineno}: invalid '\\{esc}' escape in double-quoted string")
                out.append(chr(int(hex_part, 16)))
                i += 2 + width
            else:
                raise SystemExit(f"{skill_md}:{lineno}: invalid escape '\\{esc}' in double-quoted string")
            continue
        if ch == '"':
            return "".join(out), i + 1
        out.append(ch)
        i += 1
    if allow_eof:
        return None, n
    raise SystemExit(f"{skill_md}:{lineno}: unterminated double-quoted string")


def _scan_single_quoted(
    text: str, start: int, skill_md: Path, lineno: int, allow_eof: bool = False
) -> tuple[str | None, int]:
    out: list[str] = []
    i = start + 1
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "'":
            if i + 1 < n and text[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            return "".join(out), i + 1
        out.append(ch)
        i += 1
    if allow_eof:
        return None, n
    raise SystemExit(f"{skill_md}:{lineno}: unterminated single-quoted string")


def _validate_flow_collection(text: str, skill_md: Path, lineno: int) -> list[Any] | dict[str, Any]:
    """Validate basic YAML flow sequence/mapping syntax and return its container type."""
    stack: list[str] = []
    expect_item: list[bool] = []
    in_map_val: list[bool] = []
    i = 0
    n = len(text)
    root_is_seq = text[0] == "["
    while i < n:
        ch = text[i]
        if ch in (" ", "\t", "\n"):
            i += 1
            continue
        if ch == '"':
            _, i = _scan_double_quoted(text, i, skill_md, lineno)
            if expect_item:
                expect_item[-1] = False
            continue
        if ch == "'":
            _, i = _scan_single_quoted(text, i, skill_md, lineno)
            if expect_item:
                expect_item[-1] = False
            continue
        if ch == "[":
            if expect_item:
                expect_item[-1] = False
            stack.append("]")
            expect_item.append(False)
            in_map_val.append(False)
            i += 1
            continue
        if ch == "{":
            if expect_item:
                expect_item[-1] = False
            stack.append("}")
            expect_item.append(False)
            in_map_val.append(False)
            i += 1
            continue
        if ch in ("]", "}"):
            if not stack or stack[-1] != ch:
                raise SystemExit(f"{skill_md}:{lineno}: mismatched '{ch}' in YAML flow collection")
            stack.pop()
            expect_item.pop()
            in_map_val.pop()
            i += 1
            if not stack:
                rest = text[i:]
                if rest.strip() and not rest.lstrip(" \t").startswith("#"):
                    raise SystemExit(f"{skill_md}:{lineno}: unexpected trailing content after flow collection")
                return [] if root_is_seq else {}
            continue
        if ch == ",":
            if not stack or expect_item[-1]:
                raise SystemExit(f"{skill_md}:{lineno}: empty item in YAML flow collection")
            expect_item[-1] = True
            in_map_val[-1] = False
            i += 1
            continue
        if ch == ":" and (i + 1 >= n or text[i + 1] in (" ", "\t", "\n", ",", "]", "}")):
            if stack and in_map_val[-1]:
                raise SystemExit(f"{skill_md}:{lineno}: unexpected unquoted ':' in YAML flow mapping value")
            if stack:
                in_map_val[-1] = True
                expect_item[-1] = False
            i += 1
            continue
        if ch == "#" and (i == 0 or text[i - 1] in (" ", "\t", "\n")):
            nl = text.find("\n", i)
            if nl == -1:
                break
            i = nl + 1
            continue
        if expect_item:
            expect_item[-1] = False
        i += 1
    raise SystemExit(f"{skill_md}:{lineno}: unclosed YAML flow collection")


def _parse_fallback_key(line: str, skill_md: Path, lineno: int) -> tuple[str, str]:
    if line.startswith('"'):
        key, end = _scan_double_quoted(line, 0, skill_md, lineno)
        assert key is not None
        rest = line[end:].lstrip(" \t")
        if not rest.startswith(":"):
            raise SystemExit(f"{skill_md}:{lineno}: expected ':' after quoted YAML key")
        after = rest[1:]
        if after and after[0] not in (" ", "\t"):
            raise SystemExit(f"{skill_md}:{lineno}: expected whitespace after ':' in YAML mapping")
        return key, after.lstrip(" \t")
    if line.startswith("'"):
        key, end = _scan_single_quoted(line, 0, skill_md, lineno)
        assert key is not None
        rest = line[end:].lstrip(" \t")
        if not rest.startswith(":"):
            raise SystemExit(f"{skill_md}:{lineno}: expected ':' after quoted YAML key")
        after = rest[1:]
        if after and after[0] not in (" ", "\t"):
            raise SystemExit(f"{skill_md}:{lineno}: expected whitespace after ':' in YAML mapping")
        return key, after.lstrip(" \t")
    m = re.match(r"^([^:\s][^:]*):(?:([ \t]+)(.*)|[ \t]*)$", line)
    if not m:
        raise SystemExit(f"{skill_md}:{lineno}: invalid YAML mapping line")
    return m.group(1).rstrip(" \t"), (m.group(3) or "").lstrip(" \t")


def _parse_yaml_frontmatter_fallback(fm_lines: list[str], skill_md: Path) -> dict[str, Any]:
    """Basic stdlib frontmatter check used only when neither PyYAML nor Ruby is installed."""
    parsed: dict[str, Any] = {}
    anchors: dict[str, Any] = {}
    i = 0
    total = len(fm_lines)

    while i < total:
        line = fm_lines[i]
        lineno = i + 2
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            i += 1
            continue
        if line[0] in (" ", "\t"):
            raise SystemExit(f"{skill_md}:{lineno}: unexpected indentation at top level of YAML frontmatter")

        key, val_raw = _parse_fallback_key(line, skill_md, lineno)
        if key in parsed:
            raise SystemExit(f"{skill_md}:{lineno}: duplicate YAML key {key!r}")

        anchor_name: str | None = None
        if val_raw.startswith("&"):
            am = re.match(r"^&([^\s\[\]{},]+)(?:[ \t]+(.*)|[ \t]*)$", val_raw)
            if not am:
                raise SystemExit(f"{skill_md}:{lineno}: invalid YAML anchor")
            anchor_name = am.group(1)
            val_raw = (am.group(2) or "").lstrip(" \t")

        val: Any
        if val_raw.startswith("*"):
            alm = re.match(r"^\*([^\s\[\]{},]+)(.*)$", val_raw)
            if not alm:
                raise SystemExit(f"{skill_md}:{lineno}: invalid YAML alias")
            trailing = alm.group(2)
            if trailing.strip() and not trailing.lstrip(" \t").startswith("#"):
                raise SystemExit(f"{skill_md}:{lineno}: unexpected trailing content after YAML alias")
            alias_name = alm.group(1)
            if alias_name not in anchors:
                raise SystemExit(f"{skill_md}:{lineno}: unknown YAML alias '*{alias_name}'")
            val = anchors[alias_name]
            i += 1
        elif re.match(r"^[|>][+-]?[1-9]?(?:[ \t]+#.*|[ \t]*)$", val_raw):
            block_lines: list[str] = []
            i += 1
            while i < total:
                nxt = fm_lines[i]
                if not nxt.strip():
                    block_lines.append("")
                    i += 1
                    continue
                if nxt[0] in (" ", "\t"):
                    block_lines.append(nxt.lstrip(" \t"))
                    i += 1
                    continue
                break
            val = "\n".join(block_lines).strip()
        elif not val_raw or val_raw.startswith("#"):
            nested_lines: list[tuple[int, str]] = []
            i += 1
            while i < total:
                nxt = fm_lines[i]
                if not nxt.strip():
                    i += 1
                    continue
                if nxt[0] in (" ", "\t"):
                    nested_lines.append((i + 2, nxt))
                    i += 1
                    continue
                break
            if not nested_lines:
                val = None
            else:
                first_lno, first_txt = nested_lines[0]
                first_stripped = first_txt.lstrip(" \t")
                if first_stripped == "-" or first_stripped.startswith("- "):
                    val = []
                elif re.match(r"^(?:<<|\"[^\"]*\"|'[^']*'|[^:\s][^:]*):(?:[ \t]|$)", first_stripped):
                    # Validate nested mapping values for basic syntax issues (e.g. unclosed quotes/brackets)
                    for nlno, ntxt in nested_lines:
                        ns = ntxt.lstrip(" \t")
                        if not ns or ns.startswith("#") or ns == "-" or ns.startswith("- "):
                            continue
                        nm = re.match(r"^(?:<<|\"[^\"]*\"|'[^']*'|[^:\s][^:]*):(?:[ \t]+(.*)|[ \t]*)$", ns)
                        if nm:
                            nval = (nm.group(1) or "").lstrip(" \t")
                            if nval.startswith("[") or nval.startswith("{"):
                                _validate_flow_collection(nval, skill_md, nlno)
                            elif nval.startswith('"'):
                                _, end = _scan_double_quoted(nval, 0, skill_md, nlno)
                                check_quoted_trailing(nval[end:], skill_md, nlno)
                            elif nval.startswith("'"):
                                _, end = _scan_single_quoted(nval, 0, skill_md, nlno)
                                check_quoted_trailing(nval[end:], skill_md, nlno)
                    val = {}
                elif first_stripped.startswith('"') or first_stripped.startswith("'"):
                    joined = "\n".join(t.lstrip(" \t") for _, t in nested_lines)
                    if first_stripped.startswith('"'):
                        decoded, end = _scan_double_quoted(joined, 0, skill_md, first_lno)
                    else:
                        decoded, end = _scan_single_quoted(joined, 0, skill_md, first_lno)
                    check_quoted_trailing(joined[end:], skill_md, first_lno)
                    val = decoded
                else:
                    parts: list[str] = []
                    for nlno, ntxt in nested_lines:
                        ns = _strip_plain_comment(ntxt.lstrip(" \t"))
                        if ": " in ns or ns.endswith(":"):
                            raise SystemExit(f"{skill_md}:{nlno}: unquoted ':' in plain YAML scalar")
                        if ns:
                            parts.append(ns)
                    val = " ".join(parts)
        elif val_raw.startswith('"'):
            decoded, end = _scan_double_quoted(val_raw, 0, skill_md, lineno, allow_eof=True)
            if decoded is not None:
                check_quoted_trailing(val_raw[end:], skill_md, lineno)
                val = decoded
                i += 1
            else:
                chunks = [val_raw]
                i += 1
                closed = False
                while i < total:
                    nxt = fm_lines[i]
                    if nxt.strip() and nxt[0] not in (" ", "\t"):
                        break
                    chunks.append(nxt.lstrip(" \t"))
                    joined = " ".join(chunks)
                    decoded, end = _scan_double_quoted(joined, 0, skill_md, i + 2, allow_eof=True)
                    i += 1
                    if decoded is not None:
                        check_quoted_trailing(joined[end:], skill_md, i + 1)
                        val = decoded
                        closed = True
                        break
                if not closed:
                    raise SystemExit(f"{skill_md}:{lineno}: unterminated double-quoted string")
        elif val_raw.startswith("'"):
            decoded, end = _scan_single_quoted(val_raw, 0, skill_md, lineno, allow_eof=True)
            if decoded is not None:
                check_quoted_trailing(val_raw[end:], skill_md, lineno)
                val = decoded
                i += 1
            else:
                chunks = [val_raw]
                i += 1
                closed = False
                while i < total:
                    nxt = fm_lines[i]
                    if nxt.strip() and nxt[0] not in (" ", "\t"):
                        break
                    chunks.append(nxt.lstrip(" \t"))
                    joined = " ".join(chunks)
                    decoded, end = _scan_single_quoted(joined, 0, skill_md, i + 2, allow_eof=True)
                    i += 1
                    if decoded is not None:
                        check_quoted_trailing(joined[end:], skill_md, i + 1)
                        val = decoded
                        closed = True
                        break
                if not closed:
                    raise SystemExit(f"{skill_md}:{lineno}: unterminated single-quoted string")
        elif val_raw.startswith("[") or val_raw.startswith("{"):
            flow_chunks = [val_raw]
            i += 1
            while i < total:
                nxt = fm_lines[i]
                if not nxt.strip() or nxt[0] in (" ", "\t"):
                    flow_chunks.append(nxt)
                    i += 1
                    continue
                break
            val = _validate_flow_collection("\n".join(flow_chunks), skill_md, lineno)
        else:
            plain = _strip_plain_comment(val_raw)
            if ": " in plain or plain.endswith(":"):
                raise SystemExit(f"{skill_md}:{lineno}: unquoted ':' in plain YAML scalar")
            parts = [plain] if plain else []
            i += 1
            while i < total:
                nxt = fm_lines[i]
                if not nxt.strip():
                    i += 1
                    continue
                if nxt[0] in (" ", "\t"):
                    cont = _strip_plain_comment(nxt.lstrip(" \t"))
                    if ": " in cont or cont.endswith(":"):
                        raise SystemExit(f"{skill_md}:{i + 2}: unquoted ':' in plain YAML scalar")
                    if cont:
                        parts.append(cont)
                    i += 1
                    continue
                break
            joined_plain = " ".join(parts)
            low = joined_plain.lower()
            if len(parts) == 1 and low in _YAML_BOOL_LITERALS:
                val = low == "true"
            elif len(parts) == 1 and low in _YAML_NULL_LITERALS:
                val = None
            else:
                val = joined_plain

        if anchor_name is not None:
            anchors[anchor_name] = val
        parsed[key] = val

    return {"name": parsed.get("name"), "description": parsed.get("description")}


def parse_yaml_frontmatter(fm_lines: list[str], skill_md: Path) -> tuple[dict[str, Any], bool]:
    """Parse YAML frontmatter strictly using PyYAML or Ruby Psych (libyaml).

    Returns (fields, is_full_validation). When neither PyYAML nor Ruby is
    available, runs basic stdlib syntax checks and sets is_full_validation=False.
    """
    fm_text = "\n".join(fm_lines)
    try:
        import yaml  # type: ignore
    except ImportError:
        yaml = None

    if yaml is not None:
        class UniqueKeySafeLoader(yaml.SafeLoader):
            def construct_mapping(self, node: Any, deep: bool = False) -> dict[Any, Any]:
                if not isinstance(node, yaml.MappingNode):
                    raise yaml.constructor.ConstructorError(
                        None,
                        None,
                        f"expected a mapping node, but found {node.id}",
                        node.start_mark,
                    )
                seen_explicit: set[Any] = set()
                seen_merge = False
                for key_node, _value_node in node.value:
                    if key_node.tag == "tag:yaml.org,2002:merge":
                        if seen_merge:
                            raise yaml.constructor.ConstructorError(
                                "while constructing a mapping",
                                node.start_mark,
                                "found duplicate merge key '<<'",
                                key_node.start_mark,
                            )
                        seen_merge = True
                        continue
                    if key_node.tag == "tag:yaml.org,2002:value":
                        key_node.tag = "tag:yaml.org,2002:str"
                    key = self.construct_object(key_node, deep=deep)
                    try:
                        is_dup = key in seen_explicit
                    except TypeError as exc:
                        raise yaml.constructor.ConstructorError(
                            "while constructing a mapping",
                            node.start_mark,
                            "found unhashable key",
                            key_node.start_mark,
                        ) from exc
                    if is_dup:
                        raise yaml.constructor.ConstructorError(
                            "while constructing a mapping",
                            node.start_mark,
                            f"found duplicate key {key!r}",
                            key_node.start_mark,
                        )
                    seen_explicit.add(key)
                return super().construct_mapping(node, deep=deep)

        try:
            loaded = yaml.load(fm_text, Loader=UniqueKeySafeLoader)
        except Exception as exc:
            raise SystemExit(f"{skill_md}: invalid YAML frontmatter: {exc}")
        if not isinstance(loaded, dict):
            raise SystemExit(f"{skill_md}: YAML frontmatter must be a mapping")
        return {"name": loaded.get("name"), "description": loaded.get("description")}, True

    ruby_bin = shutil.which("ruby")
    if ruby_bin:
        res = subprocess.run(
            [ruby_bin, "-e", RUBY_YAML_VALIDATOR],
            input=fm_text,
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode != 0:
            err = (res.stderr or res.stdout).strip() or "invalid YAML frontmatter"
            raise SystemExit(f"{skill_md}: invalid YAML frontmatter: {err}")
        try:
            parsed = json.loads(res.stdout)
        except json.JSONDecodeError as exc:
            raise SystemExit(f"{skill_md}: failed to decode YAML parser output: {exc}")
        if not isinstance(parsed, dict):
            raise SystemExit(f"{skill_md}: YAML frontmatter must be a mapping")
        return parsed, True

    print(
        f"Warning: neither PyYAML nor ruby is available; full YAML validation could not be completed on {skill_md} (basic checks only)",
        file=sys.stderr,
    )
    return _parse_yaml_frontmatter_fallback(fm_lines, skill_md), False


def cmd_validate_skill(args: argparse.Namespace) -> None:
    target_dir, _ = resolve_skill_dir(args.target)
    skill_md = target_dir / "SKILL.md"
    if not skill_md.is_file():
        raise SystemExit(f"Missing SKILL.md in {target_dir}")

    lines = skill_md.read_text(encoding="utf-8").splitlines()
    if not lines or not re.match(r"^---[ \t]*$", lines[0]):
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
    if not SKILL_NAME_RE.match(raw_name):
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
    p = argparse.ArgumentParser(prog="garage.py", description="garage helper CLI")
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

    cp = sub.add_parser("checkpoint", help="Commit pending manual edits to a parked skill before mutating it")
    cp.add_argument("skill")
    cp.add_argument("message", nargs="?")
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
    sc.add_argument("--removable-only", action="store_true")
    sc.add_argument("--json", action="store_true")
    sc.set_defaults(func=cmd_sidecars)

    ss = sub.add_parser("skill-state", help="Compare a skill (or --raw directory) against a base tree: tracked or forked")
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
