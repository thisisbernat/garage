---
name: drive-it-out
argument-hint: "<skill> [destination-dir] [--as <new-name>]"
description: "Drives a parked skill out of ~/.garage into a permanent plugin, project, or user skills home, bundling its license and shared files. Use when keeping a skill permanently, or asked to graduate or drive it out."
---

# Drive it out

Driving a parked skill out moves it from `$GARAGE/skills/` into a permanent, self-contained home (a target plugin, a project's committed skills directory, or a permanent user skills directory). One skill per run.

Once driven out:
- Its entry leaves `$GARAGE/provenance.json` and `service-it` will no longer touch it.
- For third-party skills, it is **cut loose from upstream** and its license file travels inside the driven-out skill directory (honoring attribution and any change-notice obligations).
- Any shared directory it depends on is copied inside the driven-out skill directory so it is completely self-contained.
- Any broken `shellPointers` are fixed so commands resolve relative to the skill directory.

This skill stops at two gates: once over the evidence and destination before writing anything, and once over the driven-out copy and callers before removing anything from the garage.

Locate the helper script from this skill's base directory:

```sh
GARAGE_CLI="<this-skill-base-dir>/../../scripts/garage"
GARAGE="$("$GARAGE_CLI" home)"
```

## 1. Show the evidence and pick the destination

Read `<skill>`'s entry in `$GARAGE/provenance.json`, verify `$GARAGE/skills/<skill>` exists, and inspect its wiring and git history:

```sh
"$GARAGE_CLI" wires "<skill>"
"$GARAGE_CLI" history "<skill>"
```

If it is not parked, say so and stop.

Present the evidence to the user:
- **Source & state**: upstream `url`/`path`/`ref`/`sha` (or `origin`; an `authored` skill may have neither), `takenAt`, `state` (`tracked`, `forked`, or `authored`), `forge` if recorded (the forge its instructions were adapted to), and its commit history in `$GARAGE`.
- **Active wiring**: every user-level and project-scoped symlink currently pointing to `$GARAGE/skills/<skill>` (from `wiring.json`).
- **License** (third-party skills, or authored skills with a recorded `license`): `license` and `licensePath` (or `unstated` plus `licenseDeclared`/`licenseDeclaredIn` if present).
- **Dependencies & issues**: any `sharedFiles` group it belongs to (and other members still in the garage), `companionsMissing`, and `shellPointers`.

Ask the user (using your question tool if available, or directly in chat) to confirm driving it out and choose:
1. **Destination directory** (unless already given):
   - A target plugin's `skills/` directory (e.g., `<repo>/skills/` or `<repo>/plugins/<plugin>/skills/`).
   - A project's committed skills directory (`<project>/.claude/skills/`, `<project>/.agents/skills/`, or `<project>/.opencode/skills/`).
   - A user's permanent skills directory (`~/.claude/skills/`, `~/.agents/skills/`, `~/.gemini/config/skills/`, or `~/.config/opencode/skills/` — replacing the garage symlink with a standalone copy).
2. **Final skill name** (defaulting to `<skill>`, or `--as <new-name>`). Must match `^[a-z0-9][a-z0-9-]*$`.
3. **Target harness(es) (and forge, if relevant)** for `tune-it`: choose `claude`, `codex`, `antigravity`, `opencode`, or `portable`, and if the destination sits in a repository on GitLab (by the check under `tune-it`'s **Forge axis**), the entry records `"forge": "gitlab"`, or the user asks, whether to also adapt GitHub forge assumptions with `--forge gitlab`. If the entry records `"forge": "gitlab"` but the destination repository is on GitHub, warn that the copy runs `glab` and that `tune-it` cannot convert it back; the text from before the adaptation is in the skill's `park:` and `service:` commits.

Check that `<destination-dir>/<final-name>` does not already exist as a real (non-symlink) directory. (If `<destination-dir>/<final-name>` is currently one of this skill's own garage symlinks, note that step 3 will replace that symlink with the real driven-out directory.) On no, stop without writing anything.

## 2. Detect adaptations and inspect the body

Read `tune-it` (`<this-skill-base-dir>/../tune-it/SKILL.md` and the reference for each axis it runs) and run it in `--detect` mode for the chosen target harness(es) — and `--forge gitlab` if selected in step 1 — against `$GARAGE/skills/<skill>`. Pass `--ignore-wiring` to `garage sidecars` so active garage wiring does not retain foreign sidecars unused at the destination, and pass `--scope project` when driving out to a project's `.agents/skills/` directory for Antigravity (since Codex shares `.agents/skills/`). Review:
- Any foreign harness features or forge assumptions to adapt in step 3.
- Any foreign sidecars unused by the chosen target harness(es) to remove in step 3.
- Any hit from `"$GARAGE_CLI" shell-pointers "<skill>"` (run it even when the entry records none, since later edits can change them) to fix in step 3 so commands resolve relative to the skill's own directory rather than the user's working directory.

## 3. Write the driven-out copy

First save any uncommitted edits to `$GARAGE`'s git history, since this copy may end up adapted and step 5 may delete the parked one:

```sh
"$GARAGE_CLI" checkpoint "<skill>"
```

If this is the last member of its `sharedFiles` group (no other parked skill with the same `url` reaches `<shared-dir>` via `"$GARAGE_CLI" shared-files`), also checkpoint the shared directory:

```sh
"$GARAGE_CLI" checkpoint --shared "<shared-dir>"
```

- If either exits non-zero, stop and report the error.
- If either prints `not saved` lines with `(ignored by git)`, carry each `<path>=sha256:<hex>` token to step 4.
- If either prints `(garage is not a git repository)`, no history holds any file in the parked skill (or unused shared directory); carry that to step 4 so every parked file is compared with the driven-out copy before removal.

If `<destination-dir>/<final-name>` is a garage symlink for `<skill>`, unwire that symlink first (`"$GARAGE_CLI" unwire "<skill>" --path "<destination-dir>/<final-name>"`). `unwire` only removes links recorded in this machine's `wiring.json`, so check the path again: if the symlink is still there, remove it with `rm "<destination-dir>/<final-name>"` (no trailing slash). Copying through it would write into `$GARAGE` itself, and step 5 would then delete the only copy.

1. Copy the bundle whole into `<destination-dir>/<final-name>`:
   ```sh
   mkdir -p "<destination-dir>/<final-name>"
   cp -R "$GARAGE/skills/<skill>/." "<destination-dir>/<final-name>/"
   ```
2. If renamed (`<final-name>` != `<skill>`), update `name:` in `<destination-dir>/<final-name>/SKILL.md` frontmatter to match `<final-name>`.
3. **Carry the license inside the skill**:
   - If `licensePath` is recorded (regardless of `state`), copy `$GARAGE/licenses/<licensePath>` into `<destination-dir>/<final-name>/` (keeping its filename, e.g., `LICENSE`). For third-party skills, also read its terms and add a brief change notice if required (for example Apache-2.0 when modified).
   - Otherwise, for `authored` skills without `licensePath`, skip third-party license copying and `unstated` warnings (any `LICENSE` already inside `$GARAGE/skills/<skill>/` was copied in item 1).
   - Otherwise (third-party skills where `license` is `unstated`), warn clearly when the destination is a public repository or published plugin (mentioning `licenseDeclared`/`licenseDeclaredIn` if recorded).
4. **Copy shared files (do not move them)**:
   - If the skill uses a shared directory under `$GARAGE/<shared-dir>`, copy `$GARAGE/<shared-dir>` whole into `<destination-dir>/<final-name>/<shared-dir>` and update the escaping `../..` pointers inside `<destination-dir>/<final-name>/` to point to the local copy. Leave `$GARAGE/<shared-dir>` intact for any remaining group members until step 5 checks whether any remain.
5. **Fix shell pointers**: Anchor any broken relative script invocations step 2 found so they resolve reliably from the skill's base directory.
6. **Tune for target harness(es) and forge**: Run `tune-it` on `<destination-dir>/<final-name>` with the chosen `--for` and/or `--forge gitlab` flags if step 2 found findings, and run `tune-it --remove` (passing `--scope project` to `garage sidecars` when driving out to a project's `.agents/skills/` directory for Antigravity) if step 2 found unused foreign sidecars.

Validate the driven-out copy before continuing:

```sh
"$GARAGE_CLI" validate-skill "<destination-dir>/<final-name>" --expect-name "<final-name>"
```

If validation fails, fix the frontmatter issue and re-run until it exits 0.

## 4. Check callers and confirm garage removal

Find any remaining parked skills or shared files in `$GARAGE` that still mention `<skill>`:

```sh
"$GARAGE_CLI" find-mentions --old "<skill>"
```

Filter out hits inside `$GARAGE/skills/<skill>/` itself.

Present the driven-out copy summary (destination path, files added/modified, license placement, adaptations applied) and any parked callers found in `$GARAGE`. Ask the user to confirm:
- Remove the parked copy and all remaining symlinks from `$GARAGE`?
  - For each git-ignored `not saved` file from step 3, compare it with its counterpart in `<destination-dir>/<final-name>` (`cmp` or `diff -rq` for an ignored directory).
  - When `$GARAGE` has no git repository, compare every file in `$GARAGE/skills/<skill>` — and every file in an unused `<shared-dir>` to be pruned — with its counterpart in `<destination-dir>/<final-name>` (for example, `diff -rq`).
  - List every file that is missing from the driven-out copy (such as a removed sidecar) or differs (such as an adapted file): removing the parked copy (or shared directory) loses that version for good, so the user has to agree to lose each one or copy it elsewhere first (for an unused `<shared-dir>`, the user may also choose to keep `<shared-dir>`).
- If parked callers exist: for each caller, either rewrite its mentions to the driven-out skill name/prefix (which marks a third-party caller `forked`), or keep the parked copy in `$GARAGE` for that caller (in which case step 5 leaves the garage copy in place).

If the user cancels here, note that deleting `<destination-dir>/<final-name>` cleanly undoes the entire run.

## 5. Update callers and empty the garage space

1. For each approved caller rewrite, pipe its hit lines to:
   ```sh
   "$GARAGE_CLI" rewrite-mentions --new "<final-name>" --dir "<destination-dir>/<final-name>" [--prefix "<target-plugin>"]
   ```
   Set `state` to `"forked"` on any third-party parked caller (or `sharedFiles` record) whose files were rewritten, leave `"authored"` callers as they are, and update each rewritten caller's `shellPointers` from `"$GARAGE_CLI" shell-pointers "<caller>"`.
2. Unless the user chose to keep the parked copy for a remaining caller:
   - Remove the garage copy **first**, passing `--discard` once for each git-ignored `<path>=sha256:<hex>` token from step 3 that step 4 settled (identical in the driven-out copy, or agreed to). In a `--no-git` garage, re-run the comparison (`diff -rq`) immediately before removal and ask again if any parked file changed since step 4:
     ```sh
     "$GARAGE_CLI" remove-parked "<skill>" [--discard "<path>=sha256:<hex>"]
     ```
     Use it rather than `rm`: it commits any edit made since step 3 and verifies each `--discard` digest before deleting. If it exits non-zero, the skill stays parked and wired: report what it printed, compare any new or changed file with the driven-out copy again, ask the user before discarding any missing or differing file, and run it again with the updated `--discard` token before going on. If it prints a `checkpoint` line, the driven-out copy lacks the edit in that commit: tell the user.
   - Once `remove-parked` succeeds, unwire all remaining symlinks for `<skill>` (run it even when none are left, since it also clears the skill's records in `pruned.json`):
     ```sh
     "$GARAGE_CLI" unwire "<skill>" --all
     ```
     If `unwire` exits non-zero, fix the reported error, re-run `"$GARAGE_CLI" unwire "<skill>" --all` directly, and then continue with the remaining cleanup steps below (restarting `drive-it-out` from step 1 stops once the parked copy is gone).
   - Remove the provenance entry:
     ```sh
     "$GARAGE_CLI" provenance-delete "<skill>"
     ```
   - **Prune unused license**: If the driven-out entry carried `licensePath` and no remaining entry in `$GARAGE/provenance.json` (regardless of `state`) references the same `licensePath`, delete `$GARAGE/licenses/<licensePath>` and any empty parent directories.
   - **Prune unused shared directory**: If this was the last member of its `sharedFiles` group and the user agreed to remove `$GARAGE/<shared-dir>`, delete it through `remove-parked --shared` (passing `--discard "<path>=sha256:<hex>"` for each git-ignored token in `<shared-dir>` that step 4 settled; in a `--no-git` garage, re-run `diff -rq` first and ask again if any file changed), then run `"$GARAGE_CLI" provenance-delete-shared "<url>"`:
     ```sh
     "$GARAGE_CLI" remove-parked --shared "<shared-dir>" [--discard "<path>=sha256:<hex>"]
     "$GARAGE_CLI" provenance-delete-shared "<url>"
     ```
     If `remove-parked --shared` exits non-zero, `<shared-dir>` is still on disk: report what it printed, compare any new or changed file with `<destination-dir>/<final-name>/<shared-dir>`, ask the user, and either re-run with the updated `--discard` token or keep `$GARAGE/<shared-dir>` (skipping `provenance-delete-shared`). If it prints a `checkpoint` line, the driven-out copy lacks the edit in that commit: tell the user.
   - **Git checkpoint**: Commit the garage cleanup:
     ```sh
     "$GARAGE_CLI" commit "drive-out: <skill> -> <final-name>"
     ```

## 6. Report

Report:
1. **Where it landed**: `<destination-dir>/<final-name>`, final name, target harness(es), and adaptations/fixes applied.
2. **License & provenance pin**: where any carried license landed (and any change notice added), plus the original pin (`url`, `path`, `ref`, `sha`, and any `forge` or `licenseDeclared`) printed cleanly so the user can paste it into their git commit message now that the garage record is gone. An `authored` skill has no pin: print only its `forge`, if recorded.
3. **Garage cleanup**: symlinks removed, callers rewritten (and which were marked `forked`), and any pruned license or shared directory — or why the parked copy was kept.
4. **Next step**: if driven out into a git repo or plugin, run that repo's own validation (e.g., `claude plugin validate --strict` / `agy plugin validate --strict`) and commit the new skill.
