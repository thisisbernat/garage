#!/usr/bin/env python3
"""garage helper CLI (Python 3.9+ stdlib only; macOS & Linux)."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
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


def git_run(directory: Path, args: list[str], check: bool = False) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(directory), *args],
        capture_output=True,
        text=True,
        check=check,
    )


def git_commit_with_fallback(directory: Path, message: str) -> subprocess.CompletedProcess[str]:
    name_res = git_run(directory, ["config", "--get", "user.name"])
    email_res = git_run(directory, ["config", "--get", "user.email"])
    extra: list[str] = []
    if name_res.returncode != 0 or not name_res.stdout.strip():
        extra.extend(["-c", "user.name=garage"])
    if email_res.returncode != 0 or not email_res.stdout.strip():
        extra.extend(["-c", "user.email=garage@local"])
    return git_run(directory, [*extra, "commit", "-m", message])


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
    """Paths under target that the garage's git history will not record (.DS_Store aside)."""
    res = git_run(home, ["status", "--porcelain", "-z", "--ignored=matching", "--untracked-files=all", "--", target])
    if res.returncode != 0:
        raise SystemExit(f"git status failed: {res.stderr.strip() or 'unknown error'}")
    paths = [item[3:] for item in res.stdout.split("\0") if item.startswith("!! ")]
    return sorted(p for p in paths if Path(p).name != ".DS_Store")


def report_ignored_files(home: Path, target: str) -> None:
    for path in ignored_files(home, target):
        print(f"not saved       {path} (ignored by git)")


def check_no_nested_git_metadata(home: Path, paths: list[str] | None = None) -> None:
    skills_dir = home / "skills"
    if not skills_dir.is_dir():
        return
    roots: list[Path] = []
    if paths:
        for raw in paths:
            candidate = home / raw
            if candidate.exists() and is_within(candidate, skills_dir):
                roots.append(candidate)
            elif is_within(skills_dir, candidate):
                roots.append(skills_dir)
    else:
        roots.append(skills_dir)

    nested: list[str] = []
    for root in roots:
        if not root.is_dir():
            continue
        nested.extend(p.relative_to(home).as_posix() for p in nested_git_entries(root))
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
    if args.paths:
        paths = [p.strip() for raw in args.paths for p in raw.split(",") if p.strip()]
        check_no_nested_git_metadata(home, paths)
        add_res = git_run(home, ["add", "-A", "--", *paths])
    else:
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


def cmd_checkpoint(args: argparse.Namespace) -> None:
    home = garage_home()
    if not is_git_repo(home):
        return

    target = f"skills/{args.skill}"
    check_no_nested_git_metadata(home, [target])
    report_ignored_files(home, target)
    status = git_run(home, ["status", "--porcelain", "--untracked-files=all", "--", target])
    if status.returncode != 0:
        raise SystemExit(f"git status failed: {status.stderr.strip() or 'unknown error'}")
    if not status.stdout.strip():
        return

    msg = args.message or f"edit: local changes to {args.skill}"
    add_res = git_run(home, ["add", "-A", "--", target])
    if add_res.returncode != 0:
        raise SystemExit(f"git add failed: {add_res.stderr.strip() or 'unknown error'}")
    diff_res = git_run(home, ["diff", "--cached", "--quiet", "--", target])
    if diff_res.returncode == 0:
        return
    if diff_res.returncode != 1:
        raise SystemExit(f"git diff failed: {diff_res.stderr.strip() or 'unknown error'}")
    res = git_commit_with_fallback(home, msg)
    if res.returncode != 0:
        raise SystemExit(f"git checkpoint commit failed: {res.stderr.strip()}")
    sha = git_run(home, ["rev-parse", "--short", "HEAD"]).stdout.strip()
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

        if args.scope == "project" and args.exclude:
            rel = dest.relative_to(project_dir).as_posix()
            if add_git_exclude(project_dir, rel):
                print(f"excluded        {rel} (in .git/info/exclude)")

        if str(dest) not in existing:
            wires.append(
                {
                    "scope": args.scope,
                    "path": contract_tilde(dest) if args.scope == "user" else str(dest),
                }
            )
            existing.add(str(dest))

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

        if w.get("scope") == "project":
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

        if w.get("scope") == "project":
            pm = proj_pat.match(str(abs_old))
            if pm:
                proj, rel_dir = Path(pm.group(1)), pm.group(2)
                if remove_git_exclude(proj, f"{rel_dir}/{old}"):
                    add_git_exclude(proj, f"{rel_dir}/{new}")

        new_wires.append(
            {
                "scope": w.get("scope"),
                "path": contract_tilde(abs_new) if w.get("scope") == "user" else str(abs_new),
            }
        )

    if new_wires:
        all_wiring[new] = new_wires
    write_wiring(all_wiring)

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


def dir_snapshot(root: Path) -> dict[str, bytes] | None:
    snap: dict[str, bytes] = {}
    walk_failed = False

    def on_error(_err: OSError) -> None:
        nonlocal walk_failed
        walk_failed = True

    for dirpath, dirnames, filenames in os.walk(root, onerror=on_error):
        if walk_failed:
            return None
        filtered = sorted(d for d in dirnames if d != ".git")
        for d in filtered:
            if (Path(dirpath) / d).is_symlink():
                return None
        dirnames[:] = filtered
        for fname in sorted(filenames):
            if fname == ".DS_Store":
                continue
            fpath = Path(dirpath) / fname
            rel = fpath.relative_to(root).as_posix()
            try:
                snap[rel] = fpath.read_bytes()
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
        if abs_p.parent.resolve() == hdir.resolve():
            scope = sc
            harness = h_label
            break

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
    seen: set[Path] = set()
    for sc, h_label, hdir in hdirs:
        sib = Path(os.path.abspath(str(hdir / skill_name)))
        sib_key = sib.parent.resolve() / sib.name
        if sib_key == primary_real_parent or sib_key in seen:
            continue
        if not (sib.exists() or sib.is_symlink()):
            continue
        seen.add(sib_key)

        is_sym = sib.is_symlink()
        sym_target = os.readlink(sib) if is_sym else None
        sib_exists = sib.exists()
        sib_resolved = sib.resolve() if sib_exists else None

        if is_sym:
            if not sib_exists:
                relation = "dangling-symlink"
            elif sib_resolved == garage_skill:
                relation = "already-garage-wire"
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

        siblings.append(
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
    if not re.match(r"^[a-z0-9][a-z0-9-]*\Z", name):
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
        print(f"{s:<28} {state:<9} {lic:<12} {ref:<10} wires={wires}")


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


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="garage.py", description="garage helper CLI")
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("home", help="Print the garage home directory").set_defaults(func=cmd_home)

    init_p = sub.add_parser("init", help="Initialize the garage directory, provenance, wiring, and git repo")
    init_p.add_argument("--no-git", action="store_true", help="Skip initializing a git repository")
    init_p.set_defaults(func=cmd_init)

    cm = sub.add_parser("commit", help="Create a git checkpoint commit in the garage repository")
    cm.add_argument("message")
    cm.add_argument("--paths", action="append", default=[])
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

    il = sub.add_parser("inspect-local", help="Locate and inspect a local skill path or bare skill name")
    il.add_argument("target", help="Filesystem path to a skill directory or a bare skill name")
    il.add_argument("--project", default=os.getcwd())
    il.add_argument("--json", action="store_true")
    il.set_defaults(func=cmd_inspect_local)

    ad = sub.add_parser("adopt", help="Copy a whole local skill into the garage, without its .git")
    ad.add_argument("path", help="Skill directory to copy (left untouched)")
    ad.add_argument("name", help="Name to park it under")
    ad.set_defaults(func=cmd_adopt)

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

    return p


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
