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


def git_run(directory: Path, args: list[str], check: bool = False) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(directory), *args],
        capture_output=True,
        text=True,
        check=check,
    )


def git_commit_with_fallback(
    directory: Path, message: str, paths: list[str] | None = None
) -> subprocess.CompletedProcess[str]:
    name_res = git_run(directory, ["config", "--get", "user.name"])
    email_res = git_run(directory, ["config", "--get", "user.email"])
    extra: list[str] = []
    if name_res.returncode != 0 or not name_res.stdout.strip():
        extra.extend(["-c", "user.name=garage"])
    if email_res.returncode != 0 or not email_res.stdout.strip():
        extra.extend(["-c", "user.email=garage@local"])
    cmd = [*extra, "commit", "-m", message]
    if paths:
        cmd.extend(["--only", "--", *paths])
    return git_run(directory, cmd)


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
    paths: list[str] | None = None
    if args.paths:
        paths = [p.strip() for raw in args.paths for p in raw.split(",") if p.strip()]
        add_res = git_run(home, ["add", "-A", "--", *paths])
    else:
        add_res = git_run(home, ["add", "-A"])
    if add_res.returncode != 0:
        raise SystemExit(f"git add failed: {add_res.stderr.strip()}")

    diff_args = ["diff", "--cached", "--quiet"]
    if paths:
        diff_args.extend(["--", *paths])
    diff_res = git_run(home, diff_args)
    if diff_res.returncode == 0:
        print("Nothing to commit in garage")
        return

    res = git_commit_with_fallback(home, args.message, paths=paths)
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
    git_run(home, ["add", "-A", "--", target], check=True)
    diff_res = git_run(home, ["diff", "--cached", "--quiet", "--", target])
    if diff_res.returncode == 0:
        return
    res = git_commit_with_fallback(home, msg, paths=[target])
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
    for w in read_wiring().get(skill, []):
        status, _ = wire_status(skill, w)
        if status != "ok":
            continue
        parent = str(expand_tilde(w["path"]).parent).replace("\\", "/").rstrip("/")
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
    else:
        for_harnesses = set()
    wired = wired_harnesses_for(parked_name) if parked_name else set()

    results: list[dict[str, Any]] = []
    for rel_path, owner in KNOWN_SIDECARS:
        if not (target_dir / rel_path).exists():
            continue
        used_by: list[str] = []
        if owner in for_harnesses:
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
MAX_FRONTMATTER_BYTES = 262144


def read_normalized_frontmatter(fh: Any) -> bytes | None:
    """Read opening YAML frontmatter (omitting name:) from a binary file handle.

    Leaves the file handle positioned at the start of the body. Returns None and
    rewinds to 0 if the file has no valid opening/closing '---' frontmatter within
    MAX_FRONTMATTER_BYTES.
    """
    first = fh.readline(STREAM_CHUNK_SIZE)
    if not re.match(rb"^---[ \t]*\r?\n?$", first):
        fh.seek(0)
        return None
    total = len(first)
    out = [first]
    while total < MAX_FRONTMATTER_BYTES:
        line = fh.readline(STREAM_CHUNK_SIZE)
        if not line or (len(line) == STREAM_CHUNK_SIZE and not line.endswith(b"\n")):
            fh.seek(0)
            return None
        total += len(line)
        if re.match(rb"^---[ \t]*\r?\n?$", line):
            out.append(line)
            return b"".join(out)
        if not re.match(rb"^name:(?:[ \t]|$|\r|\n)", line):
            out.append(line)
    fh.seek(0)
    return None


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
            fm1 = read_normalized_frontmatter(f1)
            fm2 = read_normalized_frontmatter(f2)
            if fm1 != fm2:
                return False
        return streams_equal(f1, f2)


def tree_files(root: Path) -> dict[str, Path]:
    out: dict[str, Path] = {}

    def on_walk_error(exc: OSError) -> None:
        raise SystemExit(f"Cannot scan directory {exc.filename or root}: {exc.strerror or exc}")

    for dirpath, dirnames, filenames in os.walk(root, followlinks=False, onerror=on_walk_error):
        kept_dirs: list[str] = []
        for d in sorted(dirnames):
            if d == ".git":
                continue
            dpath = Path(dirpath) / d
            if dpath.is_symlink():
                rel = dpath.relative_to(root).as_posix()
                out[rel] = dpath
            else:
                kept_dirs.append(d)
        dirnames[:] = kept_dirs
        for fname in sorted(filenames):
            fpath = Path(dirpath) / fname
            rel = fpath.relative_to(root).as_posix()
            out[rel] = fpath
    return out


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

    local_files = tree_files(local_dir)
    base_files = tree_files(base_dir)
    sidecar_paths = {p for p, _ in KNOWN_SIDECARS}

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

    print("forked" if diffs else "tracked")
    if args.verbose and diffs:
        for d in diffs:
            print(f"  {d}", file=sys.stderr)


YAML_SIMPLE_ESCAPES: dict[str, str] = {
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
    "N": "\u0085",
    "_": "\u00a0",
    "L": "\u2028",
    "P": "\u2029",
}
YAML_HEX_ESCAPE_LEN: dict[str, int] = {"x": 2, "u": 4, "U": 8}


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


YAML_PLAIN_FORBIDDEN_LEAD = set(",]}&*!|>%@`")
YAML_FLOW_DELIMS = set(",[]{}")


def _skip_flow_ws(val: str, i: int) -> int:
    while i < len(val) and val[i] in (" ", "\t"):
        i += 1
    return i


def _parse_flow_quoted_double(val: str, i: int, skill_md: Path, lineno: int) -> tuple[str, int]:
    i += 1
    chars: list[str] = []
    while i < len(val):
        ch = val[i]
        if ch == "\\":
            if i + 1 >= len(val):
                raise SystemExit(f"{skill_md}:{lineno}: incomplete escape in flow collection")
            esc = val[i + 1]
            if esc in YAML_SIMPLE_ESCAPES:
                chars.append(YAML_SIMPLE_ESCAPES[esc])
                i += 2
                continue
            if esc in YAML_HEX_ESCAPE_LEN:
                width = YAML_HEX_ESCAPE_LEN[esc]
                hex_digits = val[i + 2 : i + 2 + width]
                if len(hex_digits) != width or not re.fullmatch(r"[0-9a-fA-F]+", hex_digits):
                    raise SystemExit(f"{skill_md}:{lineno}: invalid '\\{esc}' escape in flow collection")
                codepoint = int(hex_digits, 16)
                if codepoint > 0x10FFFF:
                    raise SystemExit(f"{skill_md}:{lineno}: Unicode escape out of range in flow collection")
                chars.append(chr(codepoint))
                i += 2 + width
                continue
            raise SystemExit(f"{skill_md}:{lineno}: invalid YAML escape '\\{esc}' in flow collection")
        if ch == '"':
            return "".join(chars), i + 1
        chars.append(ch)
        i += 1
    raise SystemExit(f"{skill_md}:{lineno}: unterminated double-quoted string in flow collection")


def _parse_flow_quoted_single(val: str, i: int, skill_md: Path, lineno: int) -> tuple[str, int]:
    i += 1
    chars: list[str] = []
    while i < len(val):
        if val[i] == "'":
            if i + 1 < len(val) and val[i + 1] == "'":
                chars.append("'")
                i += 2
                continue
            return "".join(chars), i + 1
        chars.append(val[i])
        i += 1
    raise SystemExit(f"{skill_md}:{lineno}: unterminated single-quoted string in flow collection")


def _parse_flow_node(val: str, i: int, skill_md: Path, lineno: int) -> tuple[Any, int]:
    i = _skip_flow_ws(val, i)
    if i >= len(val):
        raise SystemExit(f"{skill_md}:{lineno}: unexpected end of YAML flow collection")
    ch = val[i]
    if ch == "[":
        i = _skip_flow_ws(val, i + 1)
        if i < len(val) and val[i] == "]":
            return [], i + 1
        while True:
            _, i = _parse_flow_node(val, i, skill_md, lineno)
            i = _skip_flow_ws(val, i)
            if i >= len(val):
                raise SystemExit(f"{skill_md}:{lineno}: unterminated YAML flow sequence")
            if val[i] == "]":
                return [], i + 1
            if val[i] == ",":
                i = _skip_flow_ws(val, i + 1)
                if i < len(val) and val[i] == "]":
                    return [], i + 1
                continue
            raise SystemExit(f"{skill_md}:{lineno}: expected ',' or ']' in YAML flow sequence")
    if ch == "{":
        i = _skip_flow_ws(val, i + 1)
        if i < len(val) and val[i] == "}":
            return {}, i + 1
        while True:
            i = _skip_flow_ws(val, i)
            key_was_json_like = i < len(val) and val[i] in ('"', "'", "[", "{")
            _, i = _parse_flow_node(val, i, skill_md, lineno)
            i = _skip_flow_ws(val, i)
            if i >= len(val) or val[i] != ":":
                raise SystemExit(f"{skill_md}:{lineno}: expected ':' after key in YAML flow mapping")
            if not key_was_json_like and i + 1 < len(val) and val[i + 1] not in (" ", "\t", ",", "}", "]"):
                raise SystemExit(f"{skill_md}:{lineno}: expected space or delimiter after ':' in YAML flow mapping")
            i = _skip_flow_ws(val, i + 1)
            if i < len(val) and val[i] not in (",", "}"):
                _, i = _parse_flow_node(val, i, skill_md, lineno)
                i = _skip_flow_ws(val, i)
            if i >= len(val):
                raise SystemExit(f"{skill_md}:{lineno}: unterminated YAML flow mapping")
            if val[i] == "}":
                return {}, i + 1
            if val[i] == ",":
                i = _skip_flow_ws(val, i + 1)
                if i < len(val) and val[i] == "}":
                    return {}, i + 1
                continue
            raise SystemExit(f"{skill_md}:{lineno}: expected ',' or '}}' in YAML flow mapping")
    if ch == '"':
        return _parse_flow_quoted_double(val, i, skill_md, lineno)
    if ch == "'":
        return _parse_flow_quoted_single(val, i, skill_md, lineno)
    if ch in YAML_PLAIN_FORBIDDEN_LEAD or ch in ("#", ","):
        raise SystemExit(f"{skill_md}:{lineno}: unexpected '{ch}' in YAML flow collection")
    if ch in ("-", "?", ":") and (i + 1 >= len(val) or val[i + 1] in (" ", "\t") or val[i + 1] in YAML_FLOW_DELIMS):
        raise SystemExit(f"{skill_md}:{lineno}: invalid plain scalar start '{ch}' in YAML flow collection")
    start = i
    while i < len(val):
        c = val[i]
        if c in YAML_FLOW_DELIMS:
            break
        if c == ":" and (i + 1 >= len(val) or val[i + 1] in (" ", "\t") or val[i + 1] in YAML_FLOW_DELIMS):
            break
        if c == "#" and i > start and val[i - 1] in (" ", "\t"):
            raise SystemExit(f"{skill_md}:{lineno}: unexpected comment inside single-line YAML flow collection")
        i += 1
    seg = val[start:i].strip()
    if not seg:
        raise SystemExit(f"{skill_md}:{lineno}: empty item in YAML flow collection")
    return seg, i


def validate_yaml_flow_collection(val: str, skill_md: Path, lineno: int) -> Any:
    """Validate a single-line YAML flow sequence [...] or mapping {...}."""
    result, end_i = _parse_flow_node(val, 0, skill_md, lineno)
    check_quoted_trailing(val[end_i:], skill_md, lineno)
    return result


def parse_plain_scalar_segment(raw: str, skill_md: Path, lineno: int, is_start: bool) -> str:
    val = raw.strip()
    if not val or val.startswith("#"):
        return ""
    if is_start:
        if val[0] in YAML_PLAIN_FORBIDDEN_LEAD:
            raise SystemExit(
                f"{skill_md}:{lineno}: invalid unquoted YAML indicator '{val[0]}' at start of plain scalar"
            )
        if val[0] in ("-", "?", ":") and (len(val) == 1 or val[1] in (" ", "\t")):
            raise SystemExit(
                f"{skill_md}:{lineno}: invalid unquoted YAML indicator '{val[0]}' at start of plain scalar"
            )
    unquoted = re.split(r"\s#", val, maxsplit=1)[0].rstrip()
    if re.search(r":(?:\s|$)", unquoted):
        raise SystemExit(
            f"{skill_md}:{lineno}: unquoted ':' in plain YAML scalar; quote the value"
        )
    return unquoted


def parse_yaml_scalar(raw: str, skill_md: Path, lineno: int) -> Any:
    val = raw.strip()
    if not val or val.startswith("#"):
        return ""
    if val[0] in ("[", "{"):
        return validate_yaml_flow_collection(val, skill_md, lineno)
    if val[0] == '"':
        i = 1
        chars: list[str] = []
        closed = False
        while i < len(val):
            ch = val[i]
            if ch == "\\":
                if i + 1 >= len(val):
                    raise SystemExit(f"{skill_md}:{lineno}: incomplete escape in double-quoted string")
                esc = val[i + 1]
                if esc in YAML_SIMPLE_ESCAPES:
                    chars.append(YAML_SIMPLE_ESCAPES[esc])
                    i += 2
                    continue
                if esc in YAML_HEX_ESCAPE_LEN:
                    width = YAML_HEX_ESCAPE_LEN[esc]
                    hex_digits = val[i + 2 : i + 2 + width]
                    if len(hex_digits) != width or not re.fullmatch(r"[0-9a-fA-F]+", hex_digits):
                        raise SystemExit(f"{skill_md}:{lineno}: invalid '\\{esc}' escape in double-quoted string")
                    codepoint = int(hex_digits, 16)
                    if codepoint > 0x10FFFF:
                        raise SystemExit(f"{skill_md}:{lineno}: Unicode escape out of range in double-quoted string")
                    chars.append(chr(codepoint))
                    i += 2 + width
                    continue
                raise SystemExit(f"{skill_md}:{lineno}: invalid YAML escape '\\{esc}' in double-quoted string")
            if ch == '"':
                closed = True
                i += 1
                break
            chars.append(ch)
            i += 1
        if not closed:
            raise SystemExit(f"{skill_md}:{lineno}: unterminated double-quoted string in frontmatter")
        check_quoted_trailing(val[i:], skill_md, lineno)
        return "".join(chars)
    if val[0] == "'":
        i = 1
        chars = []
        closed = False
        while i < len(val):
            ch = val[i]
            if ch == "'":
                if i + 1 < len(val) and val[i + 1] == "'":
                    chars.append("'")
                    i += 2
                    continue
                closed = True
                i += 1
                break
            chars.append(ch)
            i += 1
        if not closed:
            raise SystemExit(f"{skill_md}:{lineno}: unterminated single-quoted string in frontmatter")
        check_quoted_trailing(val[i:], skill_md, lineno)
        return "".join(chars)
    return parse_plain_scalar_segment(val, skill_md, lineno, is_start=True)


def check_quoted_comment_spacing(fm_lines: list[str], skill_md: Path) -> None:
    """Enforce YAML 1.2 whitespace before '#' after single-line quoted values (even with PyYAML 6)."""
    for offset, line in enumerate(fm_lines, start=2):
        if not line.strip() or line.startswith((" ", "\t", "#")):
            continue
        m = re.match(r"^[a-zA-Z0-9_-]+:\s+(.*)$", line)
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


def check_duplicate_top_level_keys(fm_lines: list[str], skill_md: Path) -> None:
    seen: set[str] = set()
    for offset, line in enumerate(fm_lines, start=2):
        if not line.strip() or line.startswith((" ", "\t", "#")):
            continue
        m = re.match(r"^([a-zA-Z0-9_-]+):(?:\s|$)", line)
        if m:
            key = m.group(1)
            if key in seen:
                raise SystemExit(f"{skill_md}:{offset}: duplicate frontmatter key '{key}'")
            seen.add(key)


def parse_frontmatter_strict(fm_lines: list[str], skill_md: Path) -> dict[str, Any]:
    parsed_fields: dict[str, Any] = {}
    current_mode: tuple[str, str] | None = None  # (key, "block_scalar" | "nested" | "plain")
    block_lines: dict[str, list[str]] = {}
    block_scalar_re = re.compile(r"^[|>][+-]?[1-9]?(\s+#.*)?$")

    for offset, line in enumerate(fm_lines, start=2):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if line.startswith("\t"):
            raise SystemExit(f"{skill_md}:{offset}: tabs are not allowed for YAML indentation")
        if line[0] == " ":
            if current_mode is None:
                raise SystemExit(f"{skill_md}:{offset}: unexpected indented line in frontmatter")
            key, mode = current_mode
            if mode == "plain":
                cont = parse_plain_scalar_segment(stripped, skill_md, offset, is_start=False)
                if cont:
                    prev = parsed_fields.get(key, "")
                    parsed_fields[key] = f"{prev} {cont}".strip() if isinstance(prev, str) else cont
            elif mode == "block_scalar":
                block_lines.setdefault(key, []).append(stripped)
            else:
                # Nested block sequence or mapping (non-string value)
                if stripped.startswith("- ") or stripped == "-":
                    parsed_fields[key] = []
                else:
                    parsed_fields[key] = {}
            continue
        m = re.match(r"^([a-zA-Z0-9_-]+):(?:\s+(.*)|\s*)$", line)
        if not m:
            raise SystemExit(f"{skill_md}:{offset}: invalid YAML frontmatter line: {line}")
        key = m.group(1)
        if key in parsed_fields:
            raise SystemExit(f"{skill_md}:{offset}: duplicate frontmatter key '{key}'")
        raw_val = (m.group(2) or "").strip()
        if block_scalar_re.match(raw_val):
            parsed_fields[key] = ""
            current_mode = (key, "block_scalar")
        elif not raw_val or raw_val.startswith("#"):
            parsed_fields[key] = ""
            current_mode = (key, "nested")
        else:
            parsed = parse_yaml_scalar(raw_val, skill_md, offset)
            parsed_fields[key] = parsed
            # Plain unquoted scalars may wrap onto indented continuation lines in YAML 1.2
            if isinstance(parsed, str) and raw_val[0] not in ('"', "'"):
                current_mode = (key, "plain")
            else:
                current_mode = None

    for key, lines_list in block_lines.items():
        if not parsed_fields.get(key):
            parsed_fields[key] = "\n".join(lines_list)
    return parsed_fields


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
    fm_text = "\n".join(fm_lines)
    check_duplicate_top_level_keys(fm_lines, skill_md)
    check_quoted_comment_spacing(fm_lines, skill_md)

    try:
        import yaml  # type: ignore
    except ImportError:
        yaml = None

    if yaml is not None:
        try:
            loaded = yaml.safe_load(fm_text)
        except Exception as exc:
            raise SystemExit(f"{skill_md}: invalid YAML frontmatter: {exc}")
        if not isinstance(loaded, dict):
            raise SystemExit(f"{skill_md}: YAML frontmatter must be a mapping")
        raw_name = loaded.get("name")
        raw_desc = loaded.get("description")
    else:
        parsed_fields = parse_frontmatter_strict(fm_lines, skill_md)
        raw_name = parsed_fields.get("name")
        raw_desc = parsed_fields.get("description")

    name = raw_name.strip() if isinstance(raw_name, str) else ""
    desc = raw_desc.strip() if isinstance(raw_desc, str) else ""

    if not name:
        raise SystemExit(f"{skill_md}: missing 'name:' in frontmatter")
    if not SKILL_NAME_RE.match(name):
        raise SystemExit(f"{skill_md}: invalid skill name '{name}' (expected ^[a-z0-9][a-z0-9-]*$)")
    expected = args.expect_name or target_dir.name
    if name != expected:
        raise SystemExit(f"{skill_md}: frontmatter name '{name}' does not match expected '{expected}'")
    if not desc:
        raise SystemExit(f"{skill_md}: missing non-empty 'description:' in frontmatter")

    print(f"ok: {contract_tilde(target_dir)} (name={name})")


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
