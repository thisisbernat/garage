---
name: rebadge-it
argument-hint: "<skill> <new-name>"
description: "Rebadges a parked skill in ~/.garage, updating its name, provenance, wires, and optional mentions in other parked files. Use when renaming a parked skill or resolving a name clash."
---

# Rebadge it

Rebadging gives a parked skill a new name inside `$GARAGE`, updates its `name:` frontmatter, repoints all its symlinks across harnesses and projects, and offers to update mentions of the old name in other parked files. One skill per run.

Renaming leaves third-party skills `tracked` (and `authored` skills `authored`) because where a skill sits and what it is called belong to the garage, not upstream. Rewriting mentions of the old name inside skill instructions is different — that edits instructions, so step 5 asks first and marks any rewritten third-party skill `forked` (while keeping `authored` skills `authored`).

Locate the helper script from this skill's base directory:

```sh
GARAGE_PY="<this-skill-base-dir>/../../scripts/garage.py"
GARAGE="$(python3 "$GARAGE_PY" home)"
```

## 1. Read the record

Check that `<skill>` exists in `$GARAGE/provenance.json` and `$GARAGE/skills/<skill>/SKILL.md`. If it is not parked, say so and stop.

If the entry has `"state": "authored"` or carries `origin` with no upstream `path`, note that once renamed, future stale-name checks will no longer know its original name — so step 4 is the one pass that finds its old mentions.

## 2. Validate the new name

`<new-name>` must contain only lowercase letters, digits, and hyphens (`^[a-z0-9][a-z0-9-]*$`), and must differ from `<skill>`. Refuse anything else.

1. **Collision in the garage (refusal)**: If `$GARAGE/skills/<new-name>` already exists, refuse and stop.
2. **Existing parked mentions (confirm before proceeding)**: Check whether other parked files already refer to `<new-name>` (for example, as a missing companion or another skill's upstream name):
   ```sh
   python3 "$GARAGE_PY" find-mentions --old "<new-name>"
   ```
   If hits appear, show them and ask the user whether to proceed under `<new-name>`, because renaming onto it will route those mentions to this skill. On no, stop.
3. **Collision in target wire directories (refusal)**: Run `python3 "$GARAGE_PY" wires "<skill>"` and check the parent directory of every recorded wire. If a non-symlink file or directory already exists at `<parent>/<new-name>`, stop and report it rather than overwriting it.

## 3. Rename the bundle, frontmatter, wires, and record

1. Update the `name:` line in `$GARAGE/skills/<skill>/SKILL.md` frontmatter to `<new-name>`, and validate **before** moving the directory or touching wires:
   ```sh
   python3 "$GARAGE_PY" validate-skill "<skill>" --expect-name "<new-name>"
   ```
   If validation fails, fix the frontmatter error and re-run until it exits 0 before continuing — or if the user stops/aborts here, restore `name:` back to `<skill>` in `$GARAGE/skills/<skill>/SKILL.md` so the live wired bundle stays consistent, and undo any other repair made here (or, if the user wants to keep it, set the `state` of a third-party `<skill>` entry to `"forked"`). On a run that continues, a repair to anything but the `name:` line is a local edit: tell the user, and for a third-party skill, once the provenance entry has moved below, set its `state` to `"forked"` before the rename commit. An `authored` skill stays `authored` after any repair.
2. Rename the directory inside the garage:
   ```sh
   mv "$GARAGE/skills/<skill>" "$GARAGE/skills/<new-name>"
   ```
3. Repoint all recorded wires in `wiring.json`, update any `.git/info/exclude` lines for project wires, and move the provenance entry atomically:
   ```sh
   python3 "$GARAGE_PY" rebadge-wires "<skill>" "<new-name>"
   ```

Apart from `state` after a repair, nothing else in the provenance entry changes. Its upstream `path` still ends with the original upstream directory name, which is how future `park-it` and `service-it` runs know this skill was rebadged.

## 4. Find mentions of the old name

Search all parked skills and shared directories for name-shaped mentions of `<skill>`:

```sh
python3 "$GARAGE_PY" find-mentions --old "<skill>"
```

Read every hit before proposing a rewrite:
- **Keep as-is**: Mentions referring to upstream's own directory path, a repository URL, or an ordinary word that happens to match.
- **Candidate rewrites**: `/<skill>`, `<prefix>:<skill>`, `` `<skill>` ``, `"<skill>"` (skill invocations), and paths into `$GARAGE/skills/<skill>`.

Sort candidate rewrites into:
- Parked skill bundles (including the renamed skill's own body if it names itself).
- Shared files under `$GARAGE/<shared-dir>`.

## 5. Offer to rewrite mentions

If step 4 found no mentions that should move, commit the rename scoped to the renamed skill and provenance (`python3 "$GARAGE_PY" commit "rebadge: <skill> -> <new-name>" --path "skills/<skill>" --path "skills/<new-name>" --path "provenance.json"`) so unrelated uncommitted edits in other parked skills stay out of the rename commit, and skip straight to step 6.

Otherwise, present the affected files and hit counts to the user in one concise question, stating the cost clearly:
- Rewriting mentions inside a third-party parked skill turns that skill `forked` (`authored` skills stay `authored`).
- Rewriting mentions inside a shared file turns its `sharedFiles` record `forked` (leaving individual skills' states untouched).

Commit the rename first (scoped to the rename paths so unrelated edits and instruction rewrites stay separate):

```sh
python3 "$GARAGE_PY" commit "rebadge: <skill> -> <new-name>" --path "skills/<skill>" --path "skills/<new-name>" --path "provenance.json"
```

On yes:
- Pipe only the approved hit lines to:
  ```sh
  python3 "$GARAGE_PY" rewrite-mentions --new "<new-name>"
  ```
- Update `state` to `"forked"` in `$GARAGE/provenance.json` for every third-party parked skill bundle modified (and on the `sharedFiles` record if a shared file was modified), leaving `"authored"` entries as they are, and update each modified skill's `shellPointers` from `python3 "$GARAGE_PY" shell-pointers "<name>"`.
- Commit the mention rewrites separately, passing one `--path` per rewritten path plus `provenance.json` (so commas in filenames stay intact):
  ```sh
  python3 "$GARAGE_PY" commit "rebadge: rewrite mentions of <skill> -> <new-name>" --path "<rewritten-path>" --path "provenance.json"
  ```

On no: leave the mentions untouched as stale names and list them in the report.

## 6. Report

Report:
- Old name -> new name, the git commit(s) created in `$GARAGE`, and every wire repointed (by scope and path).
- Any warnings raised in step 2.
- Which parked skills and shared files had mentions rewritten, and which entries turned `forked`.
- Any mentions intentionally left unchanged (upstream paths/URLs) or declined by the user (by file and line).
- Reminder to reload or start a new session in wired harnesses so `/<new-name>` takes effect and `/<skill>` stops resolving.
