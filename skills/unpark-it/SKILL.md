---
name: unpark-it
argument-hint: "<skill> [--unwire-only] [--scope user|project]"
description: "Unparks a skill from ~/.garage, removing its wires, garage copy, provenance, and unused licenses or shared files. Use when done trying a parked skill, or asked to remove, uninstall, or unpark it."
---

# Unpark it

Unparking cleanly removes a parked skill from the garage and unlinks every symlink pointing to it across Claude Code, Codex, Antigravity, and OpenCode — without ever deleting real, non-symlink directories outside `$GARAGE`.

Use `--unwire-only` (or `garage:wire-it`) when the user only wants to hide a parked skill from one project or harness while keeping it in `$GARAGE/skills/`.

Locate the helper script from this skill's base directory:

```sh
GARAGE_PY="<this-skill-base-dir>/../../scripts/garage.py"
GARAGE="$(python3 "$GARAGE_PY" home)"
```

## 1. Read the record

Read `<skill>`'s entry in `$GARAGE/provenance.json`, check `$GARAGE/skills/<skill>`, and inspect its active symlinks with `python3 "$GARAGE_PY" wires "<skill>"`. If it is not in the garage, say so and stop.

Note:
- Its recorded wiring in `wiring.json` (user-level and project-scoped symlinks).
- Its `state`. If `forked`, warn clearly that deleting it discards local edits. If `authored`, warn strongly that the garage holds the only live copy (afterwards it exists only in `git -C "$GARAGE" log`, or nowhere if the garage was initialized with `--no-git`), and mention `garage:drive-it-out` for moving it into a project or plugin instead.
- Its `licensePath` and upstream `url`.
- Whether it shares a directory under `sharedFiles`.

## 2. Check if anything else in the garage depends on it

Unless running `--unwire-only`, check whether any other parked skill or shared file mentions `<skill>`:

```sh
python3 "$GARAGE_PY" find-mentions --old "<skill>"
```

Filter out hits inside `$GARAGE/skills/<skill>/` itself. If other parked skills call `<skill>`, list those callers clearly so the user knows removing it will leave dangling references.

## 3. Confirm before deleting

Show a concise summary before making changes:
- Mode: **unwire only** (list the specific symlink(s) to unlink) OR **full unpark** (list every symlink to unlink, `$GARAGE/skills/<skill>` to delete, whether the copy is `forked` or `authored` with its warning, any other parked skills that call it, and any license or shared directory that will be pruned because this is its last user).

Ask the user to confirm (using your question tool if available, or directly in chat). On no, stop without changing anything.

## 4. Checkpoint, then unwire symlinks

Unless running `--unwire-only`, save any uncommitted edits to `$GARAGE`'s git history first, while nothing has been removed yet:

```sh
python3 "$GARAGE_PY" checkpoint "<skill>"
```

If this is the last member of its `sharedFiles` group (check whether any remaining parked skill with that `url` still reaches `<shared-dir>` via `python3 "$GARAGE_PY" shared-files`), also checkpoint the shared directory:

```sh
python3 "$GARAGE_PY" checkpoint --shared "<shared-dir>"
```

- If either exits non-zero, stop here and report the error: the skill stays parked and wired.
- If either prints `not saved` lines with `(ignored by git)`, no history holds those files. List them and continue only if the user agrees to lose them or has copied them elsewhere (for an unused `<shared-dir>`, the user may also choose to keep `<shared-dir>`). Carry each agreed `<path>=sha256:<hex>` pair to step 5.
- If either prints `(garage is not a git repository)`, no git history holds the files (already covered by step 3's confirmation; no `--discard` flag is needed in step 5).

Then unlink:

- To remove a single link (`--unwire-only` with a specific path):
  ```sh
  python3 "$GARAGE_PY" unwire "<skill>" --path "<symlink-path>"
  ```
- To remove all links (full unpark; run it even when `wires` lists none, since it also clears the skill's records in `pruned.json`):
  ```sh
  python3 "$GARAGE_PY" unwire "<skill>" --all
  ```

`garage.py unwire` verifies that each recorded link is actually a symlink pointing to `$GARAGE/skills/<skill>` before unlinking it, skips any non-symlink file or directory with a warning, and removes any matching entry from `<project>/.git/info/exclude`.

If `--unwire-only`, stop here and jump to step 6.

## 5. Remove the garage copy and clean up unused assets

1. Delete the parked bundle inside `$GARAGE`, passing `--discard` once for each git-ignored `not saved` path (with its `sha256:<hex>` from step 4) the user agreed to lose:
   ```sh
   python3 "$GARAGE_PY" remove-parked "<skill>" [--discard "<not-saved-path>=sha256:<hex>"]
   ```
   Use it rather than `rm`: it commits any edit made since step 4 and verifies each `--discard` digest before deleting. If it exits non-zero, the skill is still parked: report what it printed, ask about any new or changed file it names, and run it again with the updated `--discard` value before going on.
2. Remove the entry from `$GARAGE/provenance.json`:
   ```sh
   python3 "$GARAGE_PY" provenance-delete "<skill>"
   ```
3. **Prune unused license**: If the entry carried `licensePath`, check whether any remaining entry in `$GARAGE/provenance.json` still references the same `licensePath`. If none does, delete `$GARAGE/licenses/<licensePath>` and prune any empty parent directories under `$GARAGE/licenses/`.
4. **Prune unused shared directory**: If the skill belonged to a `sharedFiles` group under its `url`, check whether any remaining parked skill with that `url` still reaches that shared directory (via `python3 "$GARAGE_PY" shared-files`). If none does and the user agreed to remove `$GARAGE/<shared-dir>`, delete it through `remove-parked --shared` (passing `--discard "<not-saved-path>=sha256:<hex>"` for each git-ignored file in `<shared-dir>` the user agreed to lose), then delete the shared record:
   ```sh
   python3 "$GARAGE_PY" remove-parked --shared "<shared-dir>" [--discard "<not-saved-path>=sha256:<hex>"]
   python3 "$GARAGE_PY" provenance-delete-shared "<url>"
   ```
   If `remove-parked --shared` exits non-zero, `<shared-dir>` is still on disk: report what it printed, ask about any new or changed file it names, and either re-run with the updated `--discard` value or keep `$GARAGE/<shared-dir>` (skipping `provenance-delete-shared`).
5. **Git checkpoint**: Record the removal in `$GARAGE` (note: if the user ever wants it back, everything but the `not saved` files remains recoverable from `git -C "$GARAGE" log`):
   ```sh
   python3 "$GARAGE_PY" commit "unpark: <skill>"
   ```

## 6. Report

Report:
- Every wire removed (and any `.git/info/exclude` line removed), plus any non-symlink path skipped for safety.
- Whether the skill was only unwired (still parked in `$GARAGE/skills/<skill>`) or fully unparked.
- Any license file or shared directory pruned because no remaining parked skill used it.
- Any remaining parked skills whose mentions of `<skill>` are now dangling.
- Reminder that wired harnesses pick up the removal on next session or reload.
