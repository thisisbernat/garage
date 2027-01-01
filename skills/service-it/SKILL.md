---
name: service-it
argument-hint: "[skill | --all]"
description: "Service one or more parked skills in ~/.garage: fetch upstream's latest commit, three-way merge upstream changes so local edits survive, update shared-file groups together, recompute tracked/forked state, and check new arrivals for foreign harness features, forge assumptions, stale names, missing companions and broken shell pointers. Use when a parked skill should catch up with upstream, or when asked to update or service parked skills."
---

# Service it

Servicing a parked skill brings upstream's latest changes into the copy in `$GARAGE/skills/` while keeping any local edits. Merges are always three-way (`git merge-file`) against the recorded base `sha` — never a blind overwrite.

Locate the helper script from this skill's base directory:

```sh
GARAGE_PY="<this-skill-base-dir>/../../scripts/garage.py"
GARAGE="$(python3 "$GARAGE_PY" home)"
```

If the requested skill is not in `$GARAGE/provenance.json`, there is nothing to service. Offer to park it via `park-it` (`<this-skill-base-dir>/../park-it/SKILL.md`).

If `--all` is passed (or the user asks to service everything), list all parked skills with `python3 "$GARAGE_PY" list`, group them by upstream `url` / sharing group, and run the steps below per group.

## 1. Read the record and sharing group

Read the skill's entry in `$GARAGE/provenance.json`. The `sha` field is the merge base — the commit last reconciled against.

If the entry carries `origin` and no `sha`, it has no upstream pin. Report its `origin`, note that its state cannot be checked against upstream, and stop.

Check whether the skill belongs to a **sharing group**:
- Inspect `sharedFiles` under the entry's `url`.
- Run `python3 "$GARAGE_PY" shared-files "<member>"` for every entry sharing that `url` to find all skills whose bodies reach that shared directory.
- Every skill in that sharing group MUST service together along with the shared directory so their instructions and shared scripts never drift out of sync.
- Tell the user which skills are in the group before fetching anything.

If no `sharedFiles` record exists under that `url` yet, run `python3 "$GARAGE_PY" shared-files "<name>"` to confirm none is needed. If a shared directory exists on disk without a record and all group members share the same `sha` and `ref`, adopt that common commit as the shared directory's base; if they disagree, stop and report the mismatch.

Before fetching or merging, snapshot any uncommitted manual edits to each member skill so local experiments stay preserved as their own git commit:

```sh
python3 "$GARAGE_PY" checkpoint "<member>"
```

## 2. Resolve what upstream has now

- If the recorded `ref` is a tag (check `git ls-remote --tags <url>`), find the newest tag and resolve its commit SHA via the peeled `refs/tags/<tag>^{}` line (or the unpeeled line for a lightweight tag). Never pass `--refs` to `git ls-remote --tags`, as it strips the `^{}` commit lines.
- Otherwise resolve the recorded branch (or `HEAD`):
  ```sh
  git ls-remote <url> <ref>
  ```

If the resolved commit equals the recorded `sha`, upstream has not moved. Say so and stop before fetching anything.

## 3. Fetch base and upstream trees

Fetch both `<base-sha>` and `<new-sha>` into `/tmp/service-<sha>` — once per commit for the entire sharing group, naming every member's `<path>` and the `<shared-path>` (if any) together:

For GitHub repositories:

```sh
for s in "<base-sha>" "<new-sha>"; do
  rm -rf "/tmp/service-$s" && mkdir -p "/tmp/service-$s"
  curl -fsSL "https://codeload.github.com/<owner>/<repo>/tar.gz/$s" -o "/tmp/service-$s.tar.gz"
  tar -xzf "/tmp/service-$s.tar.gz" -C "/tmp/service-$s" --strip-components=1 \
    "<repo>-$s/<path>" # plus any other group paths and <shared-path>
done
```

For non-GitHub git hosts:

```sh
rm -rf /tmp/service-repo
git clone --filter=blob:none --no-checkout "<url>" /tmp/service-repo
for s in "<base-sha>" "<new-sha>"; do
  rm -rf "/tmp/service-$s" && mkdir -p "/tmp/service-$s"
  git -C /tmp/service-repo archive "$s" "<path>" | tar -x -C "/tmp/service-$s"
done
```

(If `git archive` is unsupported by the host/shallow setup, use a sparse worktree or checkout per commit.)

## 4. Recompute tracked vs forked state (before merging)

Compare each member in `$GARAGE/skills/<name>` against its base tree in `/tmp/service-<base-sha>/<path>`, ignoring:
1. The `name:` line in `SKILL.md` frontmatter (owned by the garage for rebadging).
2. Known foreign sidecars from `<this-skill-base-dir>/../tune-it/references/harness-features.md` (`## Foreign sidecars`) that the base carried and the local copy deliberately removed.

```sh
SIDECARS_FILE="<this-skill-base-dir>/../tune-it/references/harness-features.md"
rm -rf "/tmp/service-state-<name>"
cp -R "/tmp/service-<base-sha>/<path>" "/tmp/service-state-<name>"
sed -n '/^## Foreign sidecars/,/^## /s/^| `\([^`]*\)` |.*/\1/p' "$SIDECARS_FILE" |
  while read -r p; do
    [ -e "$GARAGE/skills/<name>/$p" ] && continue
    rm -f "/tmp/service-state-<name>/$p"
    rmdir "$(dirname "/tmp/service-state-<name>/$p")" 2>/dev/null || true
  done
diff -rq -I '^name: ' "$GARAGE/skills/<name>" "/tmp/service-state-<name>"
```

- Silence means `tracked`.
- Any diff means `forked`.

For a shared directory, diff `$GARAGE/<shared-dir>` against `/tmp/service-<base-sha>/<shared-path>` without `-I` to derive the `sharedFiles` record's own `state` (`tracked` or `forked`). A local edit to a shared file flips only the shared record's `state`, not individual skills.

## 5. Three-way merge

For every file in each member skill (and in the shared directory, if any):

- **Present in local, base, and new**: run `git merge-file "$LOCAL" "$BASE" "$NEW"`.
  - Exit `0`: clean merge.
  - Exit `> 0`: conflict markers (`<<<<<<<`) were written in place; record the file for the user to resolve.
- **Added in new (absent in base)**:
  - Copy it into the local skill directory.
  - Exception: if it is a known foreign sidecar that was already in base and absent locally (previously removed by the user), skip it — do not restore it. If it is a brand-new sidecar absent from base, copy it in so step 6 can offer to remove it.
- **Deleted in new (present in base, absent in new)**:
  - Leave the local file in place and report it. Never silently delete a file the user's local edits or another script might rely on.

## 6. Check what arrived (clean merges only)

Skip this step for any skill that still has `<<<<<<<` conflict markers — report that detection was deferred until conflicts are resolved.

For every member merged cleanly:
1. Run `tune-it` (`<this-skill-base-dir>/../tune-it/SKILL.md`) with `--detect` for the skill's active harness(es).
2. If the entry in `provenance.json` records `"forge": "gitlab"`, if any active project wire in `wiring.json` sits in a repository on GitLab (by the check under `tune-it`'s **Forge axis**), if `$GARAGE/skills/<name>` already carries `<!-- tune-it:` forge markers, or if the user asked, also run `tune-it` with `--forge gitlab --detect`.
3. Run `python3 "$GARAGE_PY" find-mentions --in "$GARAGE/skills/<name>"` (and the shared directory if present) to catch any newly added references to rebadged siblings.

Put only the passes that found hits to the user in one concise prompt (report clean or skipped passes in step 8 without asking):
- Adapt new foreign harness features with `tune-it`? (Marks the skill `forked`.)
- Adapt new GitHub forge assumptions for GitLab with `tune-it --forge gitlab`? (Separate from harness adaptation; marks the skill `forked` and records `"forge": "gitlab"` in `provenance.json`.)
- Remove newly arrived or remaining foreign sidecars unused by wired harnesses? (Leaves the skill `tracked`.)
- Rewrite newly arrived stale names? (Marks edited skills or the `sharedFiles` record `forked`.)

Apply whichever options the user approves (passing both `--for` and `--forge gitlab` to `tune-it` when both are approved).

## 7. Update records and re-check invariants

1. Update each group member in `$GARAGE/provenance.json` via `python3 "$GARAGE_PY" provenance-set "<name>"`:
   - `sha` and `ref` to the newly fetched commit/ref.
   - `takenAt` to today (`YYYY-MM-DD`).
   - `state` to step 4's result — or `"forked"` if step 6 adapted instructions or rewrote stale names inside that skill.
   - Preserve any existing `forge` field (`provenance-set` replaces the rest of the entry but keeps a recorded `forge` you leave out; pass `"forge": null` to clear it), and set `"forge": "gitlab"` if step 6 adapted forge assumptions with `tune-it --forge gitlab`.
   - Symlink wiring lives in gitignored `wiring.json` and automatically reflects the updated files in `$GARAGE/skills/<name>`.
2. Update the `sharedFiles` record under `<url>` (if any) with the new `sha`, `ref`, and derived `state`.
3. Re-run `python3 "$GARAGE_PY" shared-files "<name>"` on cleanly merged bodies. If upstream introduced a new escaping pointer to a shared directory not yet tracked, report it clearly.
4. Check upstream's license file at `<new-sha>`:
   - Refresh `$GARAGE/licenses/<licensePath>` if the license text or path changed, and call out any license change in the report.
   - If previously `unstated` and upstream now ships a license file, copy it in, set `license` and `licensePath`, and drop `licenseDeclared`/`licenseDeclaredIn`. Otherwise re-check declared licenses.
5. Re-check `companionsMissing` and `shellPointers` (skipping `shellPointers` if conflict markers remain) and write the refreshed arrays back to the entry.
6. **Git checkpoint**:
   - If every file merged cleanly (no `<<<<<<<` conflict markers), commit the service update:
     ```sh
     python3 "$GARAGE_PY" commit "service: <name> <base-short>..<new-short>"
     ```
     (If step 6 also ran `tune-it` or stale-name rewrites, commit the upstream merge first and the adaptation second so the two diffs stay separate.)
   - If any file carries `<<<<<<<` conflict markers, do **not** commit yet — tell the user to resolve the conflicts and run `python3 "$GARAGE_PY" commit "service: <name> <base-short>..<new-short>"`.

Clean up temporary `/tmp/service-*` files.

## 8. Report

Report clearly:
- Every skill and shared directory serviced, with `base-sha -> new-sha` (and `ref` change if any), plus any checkpoint/service commits created in `$GARAGE`.
- Files merged cleanly, files with conflict markers needing manual resolution, and upstream-deleted files left in place.
- State changes (`tracked` <-> `forked`), and any foreign sidecars skipped or removed.
- Results of `tune-it --detect`, stale-name search, companion check, and shell-pointer check (naming clean passes in one line, or explaining why they were skipped).
- Any license updates or newly discovered shared directories.
