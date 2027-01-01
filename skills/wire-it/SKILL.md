---
name: wire-it
argument-hint: "[skill] [--add | --remove | --move | --repair] [--scope user|project] [--harness claude,codex,antigravity,opencode|all]"
description: "Wires, unwires, inspects, moves, or repairs symlinks for a parked skill in ~/.garage at user or project scope. Use when asked to wire, unwire, link, unlink, expose, or move a parked skill."
---

# Wire it

Wiring is recorded in `$GARAGE/wiring.json`, and links dropped by a prune are listed in `$GARAGE/pruned.json` until they are wired again or unwired. Both files are gitignored, so adding, moving, or removing wires never dirties the garage's git history.

Locate the helper script from this skill's base directory:

```sh
GARAGE_PY="<this-skill-base-dir>/../../scripts/garage.py"
GARAGE="$(python3 "$GARAGE_PY" home)"
python3 "$GARAGE_PY" init
```

## 1. Inspect current wiring and harnesses

If no skill name was provided, list parked skills, all recorded wiring, and available harnesses first:

```sh
python3 "$GARAGE_PY" list
python3 "$GARAGE_PY" wires
python3 "$GARAGE_PY" detect-harnesses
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
  - **Add** wire(s) — expose `<skill>` in another project or additional user-level harness(es).
  - **Remove** wire(s) — unwire `<skill>` from specific harness(es) or project(s) while keeping it parked in `$GARAGE`.
  - **Move** — switch `<skill>` from project-scoped to user-level (or vice versa).
  - **Repair / prune** — recreate `missing`/`wrong-target` wires or prune stale entries for deleted projects.
- **Scope & harnesses** (for Add / Move):
  - **User-level** or **Project-scoped** for any of `claude`, `codex`, `antigravity`, `opencode` (using the live `user=` and `project=` directories printed by `detect-harnesses` in step 1). When wiring into a git repo at project scope, offer `--exclude` to add the wire path to `<project>/.git/info/exclude`.

## 3. Apply the wiring change

- **Add user-level wire(s)**:
  ```sh
  python3 "$GARAGE_PY" wire "<skill>" --scope user --harness "<harnesses>"
  ```
- **Add project-scoped wire(s)** (use `--exclude` when approved for a git repo):
  ```sh
  python3 "$GARAGE_PY" wire "<skill>" --scope project --harness "<harnesses>" --project "<project-dir>" --exclude
  ```
- **Remove specific wire(s)**:
  ```sh
  python3 "$GARAGE_PY" unwire "<skill>" --path "<wire-path>"
  ```
  (Or `--all` to unwire every symlink while keeping `<skill>` parked in `$GARAGE/skills/<skill>`.)
- **Move between scopes**: first compare the source and destination **link locations** (resolve each wire's parent directory and compare `<resolved-parent>/<skill>`, without dereferencing the final symlink — two distinct wires to the same parked skill always point to the same target in `$GARAGE`). If the link locations are identical (for example, Claude Code or Codex when `$HOME` is the project directory), run `wire` for the target scope (with `--exclude` if requested for project scope) so the symlink exists and `wiring.json` records the updated scope (ensuring a later `unwire` cleans up `.git/info/exclude`), skip `unwire --path`, and explain that user and project scopes share one path there. Otherwise, run `wire` for the new destination first and verify it succeeds before running `unwire --path` on the old wire(s), so a destination conflict never leaves the skill unwired everywhere.
- **Repair / prune**:
  - To prune `missing` / `dangling` records:
    ```sh
    python3 "$GARAGE_PY" unwire "<skill>" --prune
    ```
    A prune means "stale on this machine", and tools that sync wiring across machines may keep the link elsewhere. When the user wants the link gone for good, use `unwire --path` instead, even if it is already missing or pruned.
  - To recreate a missing/wrong-target wire: re-run `wire` with the target `--scope`, `--harness`, and `--project`. Never overwrite a `not-a-symlink` path automatically; report it so the user can move it aside.

## 4. Verify and report

Re-read the skill's wiring to confirm the final state:

```sh
python3 "$GARAGE_PY" wires "<skill>"
```

Report:
- Every wire created, rewired, unwired, or pruned (and any `.git/info/exclude` lines added or removed).
- Any `not-a-symlink` path left untouched for safety.
- When a new project link sits in a repository on GitLab (by the check under **Forge axis** in `<this-skill-base-dir>/../tune-it/SKILL.md`) and the skill's `provenance.json` entry records no `forge`: that the skill may still assume GitHub, and that `garage:tune-it <skill> --forge gitlab --detect` checks it.
- When the entry records `"forge": "gitlab"` and a new project link sits in a repository on GitHub: that the skill is adapted to GitLab and will run `glab` there.
- Reminder that wired harnesses pick up the wiring changes on next session or reload.
