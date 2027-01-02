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
GARAGE_CLI="<this-skill-base-dir>/../../scripts/garage"
GARAGE="$("$GARAGE_CLI" home)"
```

## 1. Read the record

Read `<skill>`'s entry in `$GARAGE/provenance.json`, check `$GARAGE/skills/<skill>`, and inspect its active symlinks with `"$GARAGE_CLI" wires "<skill>"`. If it is not in the garage, say so and stop.

Note:
- Its recorded wiring in `wiring.json` (user-level and project-scoped symlinks).
- Its `state`. If `forked`, warn clearly that deleting it discards local edits. If `authored`, warn strongly that the garage holds the only live copy (afterwards it exists only in `git -C "$GARAGE" log`, or nowhere if the garage was initialized with `--no-git`), and mention `garage:drive-it-out` for moving it into a project or plugin instead.
- Its `licensePath` and upstream `url`.
- Whether it shares a directory under `sharedFiles`.

## 2. Check dependencies and unsaved files

Unless running `--unwire-only`:

1. Check whether any other parked skill or shared file mentions `<skill>`:
   ```sh
   "$GARAGE_CLI" find-mentions --old "<skill>"
   ```
   Filter out hits inside `$GARAGE/skills/<skill>/` itself. If other parked skills call `<skill>`, list those callers clearly so the user knows removing it will leave dangling references.
2. Check for git-ignored files or nested `.git` blockers without modifying git history:
   ```sh
   "$GARAGE_CLI" checkpoint --dry-run "<skill>"
   ```
   If this is the last member of its `sharedFiles` group (check whether any remaining parked skill with that `url` still reaches `<shared-dir>` via `"$GARAGE_CLI" shared-files`), also run:
   ```sh
   "$GARAGE_CLI" checkpoint --dry-run --shared "<shared-dir>"
   ```
   - If either exits non-zero, stop and report the error: the skill stays parked and wired.
   - If either prints `not saved` lines with `(ignored by git)`, carry each `<path>=sha256:<hex>` token to step 3 so the user can agree to lose them (or keep an unused `<shared-dir>`) in the same gate.
   - If either prints `(garage is not a git repository)`, no git history holds the files (covered by step 3's confirmation; no `--discard` flag is needed in step 4).

## 3. Confirm before deleting

Show a concise summary before making changes:
- Mode: **unwire only** (list the specific symlink(s) to unlink) OR **full unpark** (list every symlink to unlink, `$GARAGE/skills/<skill>` to delete, whether the copy is `forked` or `authored` with its warning, any other parked skills that call it, any license or shared directory that will be pruned because this is its last user, and any git-ignored `not saved` files from step 2 that no git history holds — noting that the user may copy them elsewhere first or keep an unused `<shared-dir>`).

Ask the user to confirm (using your question tool if available, or directly in chat). On no, stop without changing anything.

## 4. Unwire or remove the garage copy

If `--unwire-only`, unlink only the requested symlink(s) and jump to step 5:

```sh
"$GARAGE_CLI" unwire "<skill>" --path "<symlink-path>"
# Or all links while keeping the skill parked:
"$GARAGE_CLI" unwire "<skill>" --all
```

Otherwise (full unpark):

1. Delete the parked bundle inside `$GARAGE` **first**, passing `--discard` once for each git-ignored `<path>=sha256:<hex>` token from step 2 that the user agreed to lose:
   ```sh
   "$GARAGE_CLI" remove-parked "<skill>" [--discard "<path>=sha256:<hex>"]
   ```
   Use it rather than `rm`: it commits any pending local edits to git history and verifies each `--discard` digest before deleting. If it exits non-zero, the skill stays parked and wired: report what it printed, ask about any new or changed file it names, and run it again with the updated `--discard` token before going on.
2. Once `remove-parked` succeeds, unlink every recorded symlink (run it even when `wires` lists none, since it also clears the skill's records in `pruned.json`):
   ```sh
   "$GARAGE_CLI" unwire "<skill>" --all
   ```
   `garage unwire` verifies that each recorded link is actually a symlink pointing to `$GARAGE/skills/<skill>` before unlinking it, skips any non-symlink file or directory with a warning, and removes any matching entry from `<project>/.git/info/exclude`. If `unwire` exits non-zero, fix the reported error, re-run `"$GARAGE_CLI" unwire "<skill>" --all` directly, and finish the remaining cleanup steps below (restarting `unpark-it` from step 1 stops once the parked copy is gone).
3. Remove the entry from `$GARAGE/provenance.json`:
   ```sh
   "$GARAGE_CLI" provenance-delete "<skill>"
   ```
4. **Prune unused license**: If the entry carried `licensePath`, check whether any remaining entry in `$GARAGE/provenance.json` still references the same `licensePath`. If none does, delete `$GARAGE/licenses/<licensePath>` and prune any empty parent directories under `$GARAGE/licenses/`.
5. **Prune unused shared directory**: If the skill belonged to a `sharedFiles` group under its `url`, check whether any remaining parked skill with that `url` still reaches that shared directory (via `"$GARAGE_CLI" shared-files`). If none does and the user agreed to remove `$GARAGE/<shared-dir>`, delete it through `remove-parked --shared` (passing `--discard "<path>=sha256:<hex>"` for each git-ignored token in `<shared-dir>` the user agreed to lose), then delete the shared record:
   ```sh
   "$GARAGE_CLI" remove-parked --shared "<shared-dir>" [--discard "<path>=sha256:<hex>"]
   "$GARAGE_CLI" provenance-delete-shared "<url>"
   ```
   If `remove-parked --shared` exits non-zero, `<shared-dir>` is still on disk: report what it printed, ask about any new or changed file it names, and either re-run with the updated `--discard` token or keep `$GARAGE/<shared-dir>` (skipping `provenance-delete-shared`).
6. **Git checkpoint**: Record the removal in `$GARAGE` (note: if the user ever wants it back, everything but the `not saved` files remains recoverable from `git -C "$GARAGE" log`):
   ```sh
   "$GARAGE_CLI" commit "unpark: <skill>"
   ```

## 5. Report

Report:
- Every wire removed (and any `.git/info/exclude` line removed), plus any non-symlink path skipped for safety.
- Whether the skill was only unwired (still parked in `$GARAGE/skills/<skill>`) or fully unparked.
- Any license file or shared directory pruned because no remaining parked skill used it.
- Any remaining parked skills whose mentions of `<skill>` are now dangling.
- Reminder that wired harnesses pick up the removal on next session or reload.
