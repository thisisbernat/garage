---
name: wire-it
argument-hint: "[skill] [--add | --remove | --move | --repair] [--scope user|project] [--harness claude,codex,antigravity,opencode|all]"
description: "Wire a skill parked in ~/.garage into your harnesses and projects: inspect active symlinks and detect broken links, add new user-level or project-scoped symlinks across Claude Code, Codex, Antigravity, and OpenCode, remove specific links without unparking, move a skill between user and project scope, or repair/prune stale symlinks. Use when asked to wire, unwire, link, unlink, expose, or move a parked skill's symlinks."
---

# Wire it

Parked skills always live inside `$GARAGE/skills/` (`~/.garage` or `$GARAGE_HOME`), and are exposed to your harnesses via symlinks recorded in `$GARAGE/wiring.json`. Links dropped by a prune are listed in `$GARAGE/pruned.json` until they are wired again or unwired. Because both files are gitignored, adding, moving, or removing symlinks never dirties your garage's git history.

Locate the helper script from this skill's base directory:

```sh
GARAGE_PY="<this-skill-base-dir>/../../scripts/garage.py"
GARAGE="$(python3 "$GARAGE_PY" home)"
python3 "$GARAGE_PY" init
```

## 1. Inspect current wiring and harnesses

If no skill name was provided, list parked skills and all recorded wiring first:

```sh
python3 "$GARAGE_PY" list
python3 "$GARAGE_PY" wires
```

If a skill name was provided, verify `$GARAGE/skills/<skill>` exists (if not, offer `garage:park-it` instead), then inspect its wiring and available harnesses:

```sh
python3 "$GARAGE_PY" wires "<skill>"
python3 "$GARAGE_PY" detect-harnesses
```

Each line reports a live filesystem status:
- `ok` — symlink exists and points to `$GARAGE/skills/<skill>`.
- `missing` — symlink no longer exists on disk (e.g., deleted project folder).
- `dangling` — symlink exists but its target is missing.
- `wrong-target` — symlink points somewhere other than `$GARAGE/skills/<skill>`.
- `not-a-symlink` — a real file or directory occupies the path.

## 2. Clarify the change (if not already explicit)

If the user only asked to inspect wiring, stop after reporting step 1's results.

Otherwise, if the desired action, scope, or harnesses are not already specified, ask the user in one concise prompt (using your question tool if available, or directly in chat):

- **Action**:
  - **Add** symlink(s) — wire `<skill>` into another project or additional user-level harness(es).
  - **Remove** symlink(s) — unwire `<skill>` from specific harness(es) or project(s) while keeping it parked in `$GARAGE`.
  - **Move** — switch `<skill>` from project-scoped to user-level (or vice versa).
  - **Repair / prune** — recreate `missing`/`wrong-target` symlinks or prune stale entries for deleted projects.
- **Scope & harnesses** (for Add / Move):
  - **User-level**: `claude` (`~/.claude/skills/`), `codex` (`~/.agents/skills/`), `antigravity` (`~/.gemini/config/skills/`), `opencode` (`~/.config/opencode/skills/`).
  - **Project-scoped**: `<project>/.claude/skills/`, `<project>/.agents/skills/` (shared by Codex and Antigravity), `<project>/.opencode/skills/`. When wiring into a git repo, offer `--exclude` to add the symlink path to `<project>/.git/info/exclude`.

## 3. Apply the wiring change

- **Add user-level link(s)**:
  ```sh
  python3 "$GARAGE_PY" wire "<skill>" --scope user --harness "<harnesses>"
  ```
- **Add project-scoped link(s)** (use `--exclude` when approved for a git repo):
  ```sh
  python3 "$GARAGE_PY" wire "<skill>" --scope project --harness "<harnesses>" --project "<project-dir>" --exclude
  ```
- **Remove specific link(s)**:
  ```sh
  python3 "$GARAGE_PY" unwire "<skill>" --path "<symlink-path>"
  ```
  (Or `--all` to unwire every symlink while keeping `<skill>` parked in `$GARAGE/skills/<skill>`.)
- **Move between scopes**: run `wire` for the new destination first, then `unwire --path` for the old link(s).
- **Repair / prune**:
  - To prune `missing` / `dangling` records:
    ```sh
    python3 "$GARAGE_PY" unwire "<skill>" --prune
    ```
    A prune means "stale on this machine", and tools that sync wiring across machines may keep the link elsewhere. When the user wants the link gone for good, use `unwire --path` instead, even if it is already missing or pruned.
  - To recreate a missing/wrong-target link: re-run `wire` with the target `--scope`, `--harness`, and `--project`. Never overwrite a `not-a-symlink` path automatically; report it so the user can move it aside.

## 4. Verify and report

Re-read the skill's wiring to confirm the final state:

```sh
python3 "$GARAGE_PY" wires "<skill>"
```

Report:
- Every symlink created, rewired, unwired, or pruned (and any `.git/info/exclude` lines added or removed).
- Any `not-a-symlink` path left untouched for safety.
- When a new project link sits in a repository on GitLab (by the check under **Forge axis** in `<this-skill-base-dir>/../tune-it/SKILL.md`) and the skill's `provenance.json` entry records no `forge`: that the skill may still assume GitHub, and that `garage:tune-it <skill> --forge gitlab --detect` checks it.
- When the entry records `"forge": "gitlab"` and a new project link sits in a repository on GitHub: that the skill is adapted to GitLab and will run `glab` there.
- Reminder that wired harnesses pick up the new or removed symlinks on next session or reload.
