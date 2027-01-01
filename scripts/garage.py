#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""garage helper CLI (Python 3.9+ stdlib only; macOS & Linux)."""
from __future__ import annotations

import argparse
import json
import os
import posixpath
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


def cmd_commit(args: argparse.Namespace) -> None:
    home = garage_home()
    if not is_git_repo(home):
        print("Skipped commit (garage is not a git repository)")
        return

    ensure_garage_gitignore(home)
    if args.paths:
        paths = [p.strip() for raw in args.paths for p in raw.split(",") if p.strip()]
        add_res = git_run(home, ["add", "-A", "--", *paths])
    else:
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
    git_run(home, ["add", "-A", "--", target], check=True)
    diff_res = git_run(home, ["diff", "--cached", "--quiet"])
    if diff_res.returncode == 0:
        return
    res = git_commit_with_fallback(home, msg)
    if res.returncode != 0:
        raise SystemExit(f"git checkpoint commit failed: {res.stderr.strip()}")
    sha = git_run(home, ["rev-parse", "--short", "HEAD"]).stdout.strip()
    print(f"checkpoint      {sha}  {msg}")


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
        "--config-settings-package",
        "--no-build-isolation-package",
        "--no-build-package",
        "--no-binary-package",
        "--refresh-package",
        "--python-platform",
        "--python-preference",
        "--python-fetch",
        "--allow-insecure-host",
        "--tls-ca-store",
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
            runner = _PLAIN_RUNNER_RE.match(line, cmd_start) if uv_dir else None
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
        part = line[:-1] + " " if continued else line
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


_YAML_SIMPLE_ESCAPES = {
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
_YAML_HEX_ESCAPES = {"x": 2, "u": 4, "U": 8}
_YAML_BLOCK_HEADER_RE = re.compile(
    r"^[ \t]*([|>])([+-]?[1-9]?|[1-9]?[+-]?)(?:[ \t]+#.*|[ \t]*)$"
)


def _parse_yaml_block_scalar(
    header_raw: str, lines: list[str], start_idx: int, end_idx: int
) -> tuple[str | None, int]:
    """Parse a YAML 1.2 block scalar starting after `start_idx` within frontmatter."""
    m = _YAML_BLOCK_HEADER_RE.match(header_raw)
    if not m:
        return None, start_idx + 1
    style = m.group(1)
    mods = m.group(2)
    chomp = ""
    explicit_indent: int | None = None
    for ch in mods:
        if ch in ("-", "+"):
            chomp = ch
        else:
            explicit_indent = int(ch)

    block_indent = explicit_indent
    leading_blank_max = 0
    raw_block: list[str] = []
    idx = start_idx + 1
    while idx < end_idx:
        line = lines[idx]
        if not line.strip(" "):
            if block_indent is None:
                leading_blank_max = max(leading_blank_max, len(line))
            raw_block.append(line)
            idx += 1
            continue
        indent = len(line) - len(line.lstrip(" "))
        if indent == 0:
            break
        if line[indent] == "\t" and block_indent is None:
            return None, idx
        if block_indent is None:
            if leading_blank_max > indent:
                return None, idx
            block_indent = indent
        elif indent < block_indent:
            if line[indent] == "#":
                break
            return None, idx
        raw_block.append(line)
        idx += 1

    if block_indent is None:
        return ("\n" * len(raw_block) if chomp == "+" else ""), idx

    stripped: list[str] = []
    for b_line in raw_block:
        if not b_line.strip(" ") and len(b_line) <= block_indent:
            stripped.append("")
        else:
            stripped.append(b_line[block_indent:])

    trailing_empty = 0
    while stripped and stripped[-1] == "":
        stripped.pop()
        trailing_empty += 1

    if not stripped:
        return ("\n" * trailing_empty if chomp == "+" else ""), idx

    if style == "|":
        body = "\n".join(stripped)
    else:
        parts: list[str] = []
        i = 0
        n = len(stripped)
        while i < n:
            cur = stripped[i]
            if cur == "":
                parts.append("\n")
                i += 1
                continue
            cur_more = cur[0] in (" ", "\t")
            parts.append(cur)
            if i + 1 < n:
                nxt = stripped[i + 1]
                if nxt == "":
                    j = i + 1
                    while j < n and stripped[j] == "":
                        j += 1
                    empty_count = j - (i + 1)
                    nxt_more = j < n and stripped[j][0] in (" ", "\t")
                    if cur_more or nxt_more:
                        parts.append("\n" * (1 + empty_count))
                    else:
                        parts.append("\n" * empty_count)
                    i = j
                    continue
                nxt_more = nxt[0] in (" ", "\t")
                if cur_more or nxt_more:
                    parts.append("\n")
                else:
                    parts.append(" ")
            i += 1
        body = "".join(parts)

    if chomp == "-":
        return body, idx
    if chomp == "+":
        return body + "\n" + ("\n" * trailing_empty), idx
    return body + "\n", idx


def _parse_yaml_scalar(raw: str) -> str:
    s = raw.strip(" \t")
    if not s or s.startswith("#"):
        return ""
    if s[0] == "'":
        out: list[str] = []
        i = 1
        n = len(s)
        while i < n:
            if s[i] == "'":
                if i + 1 < n and s[i + 1] == "'":
                    out.append("'")
                    i += 2
                    continue
                rest = s[i + 1 :]
                if rest and not (
                    rest[0] in (" ", "\t")
                    and (not rest.lstrip(" \t") or rest.lstrip(" \t").startswith("#"))
                ):
                    return ""
                return "".join(out)
            out.append(s[i])
            i += 1
        return ""
    if s[0] == '"':
        out = []
        i = 1
        n = len(s)
        while i < n:
            ch = s[i]
            if ch == "\\":
                if i + 1 >= n:
                    return ""
                nxt = s[i + 1]
                if nxt in _YAML_SIMPLE_ESCAPES:
                    out.append(_YAML_SIMPLE_ESCAPES[nxt])
                    i += 2
                    continue
                if nxt in _YAML_HEX_ESCAPES:
                    width = _YAML_HEX_ESCAPES[nxt]
                    hex_str = s[i + 2 : i + 2 + width]
                    if len(hex_str) != width or any(
                        c not in "0123456789abcdefABCDEF" for c in hex_str
                    ):
                        return ""
                    cp = int(hex_str, 16)
                    if cp > 0x10FFFF or 0xD800 <= cp <= 0xDFFF:
                        return ""
                    out.append(chr(cp))
                    i += 2 + width
                    continue
                return ""
            if ch == '"':
                rest = s[i + 1 :]
                if rest and not (
                    rest[0] in (" ", "\t")
                    and (not rest.lstrip(" \t") or rest.lstrip(" \t").startswith("#"))
                ):
                    return ""
                return "".join(out)
            out.append(ch)
            i += 1
        return ""
    for idx, ch in enumerate(s):
        if ch == "#" and idx > 0 and s[idx - 1] in (" ", "\t"):
            return s[:idx].rstrip(" \t")
    return s


def cmd_check_frontmatter(args: argparse.Namespace) -> None:
    target = Path(os.path.expanduser(args.path))
    skill_md = target / "SKILL.md" if target.is_dir() else target
    if not skill_md.is_file():
        raise SystemExit(f"Not found: {skill_md}")
    # Not splitlines(): YAML and opencode/index.mjs break lines on newlines only.
    lines = skill_md.read_text(encoding="utf-8").split("\n")
    if not lines or lines[0] != "---":
        raise SystemExit(f"{skill_md}: missing opening '---' YAML frontmatter delimiter")
    end_idx = None
    for idx in range(1, len(lines)):
        if lines[idx] == "---":
            end_idx = idx
            break
    if end_idx is None:
        raise SystemExit(f"{skill_md}: missing closing '---' YAML frontmatter delimiter")
    fm_name = None
    idx = 1
    while idx < end_idx:
        line = lines[idx]
        if line.startswith(("name: ", "name:\t")) or line == "name:":
            if fm_name is not None:
                raise SystemExit(f"{skill_md}: duplicate 'name:' field in frontmatter")
            raw_val = line.split(":", 1)[1]
            if _YAML_BLOCK_HEADER_RE.match(raw_val):
                parsed, next_idx = _parse_yaml_block_scalar(raw_val, lines, idx, end_idx)
                if parsed is None:
                    raise SystemExit(f"{skill_md}: invalid block scalar for 'name:' in frontmatter")
                fm_name = parsed
                idx = next_idx
                continue
            for next_idx in range(idx + 1, end_idx):
                nxt = lines[next_idx]
                if not nxt.strip() or nxt.lstrip(" \t").startswith("#"):
                    continue
                if nxt[0] in (" ", "\t"):
                    raise SystemExit(
                        f"{skill_md}: multiline 'name:' value in frontmatter is not supported"
                    )
                break
            fm_name = _parse_yaml_scalar(raw_val)
        idx += 1
    if not fm_name:
        raise SystemExit(f"{skill_md}: missing 'name:' field in frontmatter")
    dir_name = Path(os.path.abspath(skill_md)).parent.name
    if fm_name != dir_name:
        raise SystemExit(f"{skill_md}: frontmatter name '{fm_name}' != directory name '{dir_name}'")
    print(f"ok: {skill_md} (name: {fm_name})")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="garage", description="garage helper CLI")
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

    cf = sub.add_parser("check-frontmatter", help="Verify SKILL.md frontmatter delimiters and name alignment")
    cf.add_argument("path", help="Path to a skill directory or SKILL.md file")
    cf.set_defaults(func=cmd_check_frontmatter)

    return p


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
