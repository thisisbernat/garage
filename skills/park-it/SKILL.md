---
name: park-it
argument-hint: "[url | path | skill-name] [--scope user|project] [--as <name>]"
description: "Park a third-party or locally authored skill in ~/.garage: fetch an upstream skill at a pinned commit with its license, adopt a local skill from a path or harness directory with pre-delete guardrails and sibling duplicate checks, or package a skill drafted in the current conversation; check for shared files, foreign harness features, stale names, missing companions, and broken shell pointers, then symlink into Claude Code, Codex, Antigravity, or OpenCode. Use when trying a skill from a URL or repo, adopting a local skill, or parking a skill drafted in chat."
---

# Park it in the garage

The garage holds both third-party skills (pinned to upstream as `tracked`/`forked`) and your own `authored` skills in one local git-tracked directory (`~/.garage`, or `$GARAGE_HOME` when set), exposed to Claude Code, Codex, Antigravity, and OpenCode via symlinks recorded in gitignored `wiring.json`.

Locate the helper script once from this skill's base directory:

```sh
GARAGE_PY="<this-skill-base-dir>/../../scripts/garage.py"
GARAGE="$(python3 "$GARAGE_PY" home)"
python3 "$GARAGE_PY" init
```

For third-party skills, nothing is rewritten to satisfy local style rules: only adapting foreign harness features (`tune-it`) and rewriting stale names are ever offered (plus sidecar removal, which leaves the skill `tracked`). For `authored` skills, `park-it` also offers to fix broken `shellPointers` and missing/mismatched frontmatter `name:` at the gate.

If the same `url` and `path` are already recorded in `$GARAGE/provenance.json`, do not park a second copy. Offer `garage:service-it` (`<this-skill-base-dir>/../service-it/SKILL.md`) or `garage:wire-it` (`<this-skill-base-dir>/../wire-it/SKILL.md`).

## 1. Identify the source mode

Determine which of three branches applies:

### Branch A — Upstream third-party skill (URL, installed plugin, or third-party local repo)

Resolve a four-field pin (`url`, `path`, `ref`, `sha`) when fetchable:
- **Repository URL** (GitHub, GitLab, Codeberg, or any git remote): parse repo URL, ref (branch, tag, or commit), and `path` (the directory holding `SKILL.md`, never `SKILL.md` itself).
  - Branch or omitted ref -> resolve commit SHA with `git ls-remote <url> <branch-or-HEAD>`.
  - Tag -> run `git ls-remote --tags <url>` and take `refs/tags/<tag>^{}` when present (annotated tag), else `refs/tags/<tag>` (lightweight tag). `sha` always stores a commit SHA.
- **Installed plugin or third-party local repo**: check for a git remote and commit SHA; strip credentials or access tokens before writing `provenance.json`.
- **Unfetchable third-party source** (gist, snippet, pasted markdown): stage the files and record a prose `origin` string instead of `url`/`path`/`ref`/`sha`.

Proceed to step 2.

### Branch B — Adopt an existing local skill (local path or bare skill name)

When given a filesystem path or a bare skill name (not a URL), inspect it with:

```sh
python3 "$GARAGE_PY" inspect-local "<target>" --project "<cwd>" --json
```

Act on the JSON result before copying anything. Settle which candidate to adopt first, then apply the remaining rules to that one:
- **Not found (`found == 0`)**: stop and report that no matching local skill was found at that path or in user/project harness skill directories.
- **Multiple bare-name matches (`found > 1`)**: ignore the candidates with `inGarage == true` unless all of them are. If more than one is left, list each one's path, scope/harness, and whether copies differ, and ask the user which one to adopt.
- **Already parked (`inGarage == true`)**: stop and offer `garage:wire-it` instead of parking a second copy.
- **No `SKILL.md` (`hasSkillMd == false`, which covers a dangling symlink)**: stop and report that the path holds no skill.
- **Name already taken (`alreadyInProvenance == true`, and no `--as`)**: another parked skill has this name. Stop and ask for a new one to use as `--as`, or offer `garage:wire-it` if the user meant the parked skill.
- **Authored vs. third-party disambiguation**: take `suggestedKind == "authored"` as it is, except for a path inside an installed plugin cache (e.g. `plugins/cache`, `config/plugins`). For that, and for `suggestedKind == "ambiguous"` (the skill is a clone of its own, or its content sits outside the harness directories in a repo with a remote), ask whether to park it as `authored` or pin it as third-party. On third-party, switch to Branch A with the repo in `sourceGit` (`remoteUrl`, `headSha`, `repoRoot`).
- **Pre-delete & sibling facts to carry into step 5's gate**:
  - `isSymlink == true`: record `symlinkTarget`. Never follow or delete the symlink's target; only offer to remove/replace the symlink itself (or leave it untouched).
  - `git.tracked == true`: warn at the gate that deleting it dirties that git repo and wiring a symlink back in place will not hide a tracked deletion via `.git/info/exclude`.
  - `nestedGit` not empty (and `isSymlink == false`): the skill holds git history of its own, which the garage copy leaves out. Warn at the gate that deleting the original discards that history, and delete it only if the user explicitly approves that.
  - `siblings`: group non-garage siblings into actionable (`identical-copy` or `symlink-to-original` with `gitTracked == false`) and warning-only (`differing-copy`, `symlink-target`, `symlink-elsewhere`, `dangling-symlink`, `other`, or any `gitTracked == true` sibling, which must be reported and left untouched). Leave `already-garage-wire` siblings as they are.
  - Warn that deleting the original leaves every `symlink-to-original` sibling that isn't replaced dangling.

Skip step 2 and proceed to step 3.

### Branch C — Package a skill drafted in the current conversation (no URL, path, or local name)

`park-it` packages and validates drafted files rather than authoring prose itself:
- Check whether `SKILL.md` (and any supporting scripts/references) is already drafted in the conversation.
- If no `SKILL.md` draft exists yet, stop immediately and tell the user no `SKILL.md` draft is ready, offering to draft it in chat first before running `park-it` again.
- Validate that the drafted `SKILL.md` has `---` YAML frontmatter delimiters, a single-line `name:` matching `^[a-z0-9][a-z0-9-]*$` (or use `--as <name>`), and a non-empty `description:`.

Skip step 2 and write the drafted files into `$GARAGE/skills/<name>/` in step 3.

## 2. Fetch third-party bundle and license (Branch A only)

Fetch the entire skill directory — never `SKILL.md` alone — so references, scripts, assets, and sidecars stay intact.

For GitHub repositories:

```sh
TMP="/tmp/park-<sha>"
rm -rf "$TMP" && mkdir -p "$TMP"
curl -fsSL "https://codeload.github.com/<owner>/<repo>/tar.gz/<sha>" -o "$TMP.tar.gz"
tar -xzf "$TMP.tar.gz" -C "$TMP" --strip-components=1 "<repo>-<sha>/<path>"
```

For non-GitHub git hosts (GitLab, Bitbucket, Codeberg, SSH URLs):

```sh
TMP="/tmp/park-<sha>"
rm -rf "$TMP"
git clone --filter=blob:none --no-checkout "<url>" "$TMP"
git -C "$TMP" sparse-checkout init --cone
git -C "$TMP" sparse-checkout set "<path>"
git -C "$TMP" checkout "<sha>"
```

Walk upward from `<path>` to the repository root at `<sha>` and take the first `LICENSE` (`LICENSE.md`, `LICENSE.txt`, `COPYING`) file found:
- GitHub tarball: check `<repo>-<sha>/${d:+$d/}LICENSE` (and variants) upward to `""`.
- Git checkout: check `git -C "$TMP" show "<sha>:${d:+$d/}LICENSE"` upward to `""`.

Record the repo-relative license path for step 4. If no license file exists, check `README.md`, `package.json`, and `SKILL.md` frontmatter for a declared license name.

## 3. Place it flat and check shared files

First check the name: if `$GARAGE/skills/<name>` or a `<name>` entry in `$GARAGE/provenance.json` already exists, or `<name>` doesn't match `^[a-z0-9][a-z0-9-]*$`, stop and ask for a new name before writing anything.

Place the bundle into `$GARAGE/skills/<name>/`, where `<name>` is `--as` if supplied, else the skill directory's leaf name (or the frontmatter `name:` for Branch C). Drop any upstream taxonomy buckets (for example, `skills/engineering/domain-modeling` becomes `$GARAGE/skills/domain-modeling/`).

For Branch B, pass the absolute `path` field returned by `inspect-local`:

```sh
python3 "$GARAGE_PY" adopt "<path>" "<name>"
```

It copies the files that symlinks point to rather than the links, and leaves out `.git`. It either copies the whole skill or parks nothing: if it exits non-zero, report what it printed and stop, leaving the original alone. Carry each `not saved` line it prints to step 5's gate: git ignores that file, so the garage's history won't have it.

When parking under a different name than the source directory, update `name:` in `SKILL.md` frontmatter to match `<name>` (leaves third-party skills `tracked`).

Check for escaping `../` pointers to shared directories:

```sh
python3 "$GARAGE_PY" shared-files "<name>"
```

If it prints escaping pointers, check four rules before placing anything:
1. **Inside the garage**: any pointer landing at `the garage root` or `above the garage root` is a defect — report it and do not fetch shared files.
2. **Flattening did not shift the target**: compare resolution from upstream `<path>` vs. `skills/<name>`; if dropping a bucket shifted the target, stop and ask.
3. **No collision with another upstream**: check `sharedFiles` in `$GARAGE/provenance.json`; refuse placement if another `url` owns `$GARAGE/<shared-dir>`.
4. **Group already present**: if `sharedFiles` already has a record under this skill's `url`, keep the existing shared directory untouched and park at that shared entry's `sha` (or ask the user to run `service-it` first).

For Branch A, fetch `<shared-path>` whole from `<sha>` into `$GARAGE/<shared-dir>/` and note that harnesses which do not canonicalize symlinked skill directories may not resolve `../..` back to `$GARAGE/<shared-dir>`. For Branch B/C, report any escaping `../` pointers so the user can move those files inside the skill directory. They don't resolve from the garage, so for Branch B say so at step 5's gate and recommend keeping the original until they are fixed.

## 4. Keep the license with the copy (Branch A only)

Skip this step for `authored` skills — if an authored skill already carries a `LICENSE` file inside its own directory, leave it in `$GARAGE/skills/<name>/` and omit `license`/`licensePath` from `provenance.json`.

For third-party skills:
- If step 2 found a license file, copy it to `$GARAGE/licenses/<owner>-<repo>/<relative-license-path>` and record `license` (SPDX or notice name) and `licensePath` (relative to `$GARAGE/licenses/`).
- If no license file exists upstream, set `"license": "unstated"` and omit `licensePath`; record `licenseDeclared` and `licenseDeclaredIn` if declared in `README.md`, `package.json`, or `SKILL.md` frontmatter (ask first if two files contradict).

## 5. Run detection passes and ask once

Run all checks before modifying or wiring anything:
1. **Harness compatibility & sidecars**: run `tune-it` (`<this-skill-base-dir>/../tune-it/SKILL.md`) in `--detect` mode against `$GARAGE/skills/<name>` for the target harness(es).
2. **Stale names**:
   ```sh
   python3 "$GARAGE_PY" find-mentions --in "$GARAGE/skills/<name>"
   ```
   (Add a second `--in` for any newly placed shared directory.)
3. **Broken shell pointers**:
   ```sh
   python3 "$GARAGE_PY" shell-pointers "<name>"
   ```
   Dismiss hits that clearly run a command in the user's own project (e.g. `node scripts/build.js`) rather than inside the skill bundle.
4. **Available harnesses**:
   ```sh
   python3 "$GARAGE_PY" detect-harnesses
   ```

Ask the user in a single concise gate (only include items that apply — skip clean passes). If they call the whole thing off, remove what steps 3 and 4 placed in `$GARAGE` and stop; nothing outside it has changed yet.
- **Adopted original cleanup (Branch B only)**:
  - Delete the original at `<displayPath>` after committing to `$GARAGE`, or keep it? Surface any symlink warning (only the symlink would be unlinked, never its target), any `nestedGit` warning (deleting discards that commit history because `.git` is not copied into `$GARAGE`; keep it unless explicitly approved), any `git.tracked` warning, and any `not saved` file (once the original is gone, the garage's working copy is the only one) explicitly before asking.
  - If actionable siblings (`identical-copy` or `symlink-to-original`, not `gitTracked`) exist, offer to replace them with garage symlinks too. Always list the warning-only siblings, and say they will be left untouched.
- **Where to wire** (unless already specified via `--scope`):
  - **User-level** (specify harnesses: `claude`, `codex`, `antigravity`, `opencode`, or all detected), **project-scoped** (with optional `.git/info/exclude`), **both**, or **garage only**.
  - For Branch B: if deleting the original from a harness dir, default to re-wiring that harness/scope (plus any others requested); if keeping the original, note that its path cannot be wired with the same name unless parked with `--as <new-name>`. The same goes for the path of every sibling that stays.
- **Passes with hits only**:
  - Adapt foreign harness features with `tune-it`? (Marks third-party skills `forked`; keeps `authored` skills `authored`.)
  - Remove unused foreign sidecars? (Leaves third-party skills `tracked`; never remove `agents/openai.yaml` if Codex is wired or targeted.)
  - Rewrite stale names found by `find-mentions`? (Marks edited third-party skills or `sharedFiles` `forked`; keeps `authored` skills `authored`.)
  - **Authored skills only**: fix remaining broken `shellPointers` and any missing/mismatched frontmatter `name:`? (For third-party skills, record `shellPointers` without offering to rewrite upstream.)

## 6. Record provenance, commit checkpoints, clean up originals, and wire

Inspect `$GARAGE/skills/<name>/SKILL.md` for missing companions (other skills named in the body that are not in `$GARAGE/skills/` and were not matched as rebadged stale names).

Write the entry via `python3 "$GARAGE_PY" provenance-set "<name>"`:

- **Third-party entry**:
  ```json
  {
    "url": "https://github.com/owner/repo",
    "path": "skills/example",
    "ref": "main",
    "sha": "0123456789abcdef0123456789abcdef01234567",
    "license": "MIT",
    "licensePath": "owner-repo/LICENSE",
    "state": "tracked",
    "takenAt": "YYYY-MM-DD",
    "companionsMissing": [],
    "shellPointers": []
  }
  ```
- **Authored entry** (omit pin fields and `license`; include `"origin"` only when adopted from a local path, e.g. `"adopted from ~/.claude/skills/example"`):
  ```json
  {
    "state": "authored",
    "takenAt": "YYYY-MM-DD",
    "companionsMissing": [],
    "shellPointers": []
  }
  ```

If step 3 placed a new shared directory, record it with `python3 "$GARAGE_PY" provenance-set-shared "<url>"`.

**Apply approved edits and commit checkpoints**:
- If no edits to instructions were approved (or only sidecar removal):
  - Apply `--remove` if approved, then commit once:
    - Third-party: `python3 "$GARAGE_PY" commit "park: <name> @ <short-sha>"` (or `park: <name> (unpinned)`).
    - Authored: `python3 "$GARAGE_PY" commit "park: <name> (authored)"`.
- If instruction edits (`tune-it`, stale-name rewrites, or authored `shellPointers` fixes) were approved:
  - Commit the initial parked snapshot **first**, then apply the approved edits, update `provenance.json` (`state` -> `"forked"` for third-party, keep `"authored"` for authored; refresh `shellPointers` if fixed), and commit the adaptation separately (`tune: <name> for <target>` or `park: adapt <name>`).

**Clean up approved local originals (Branch B only — only after the garage commit succeeds and, when `$GARAGE` is a git repo, `git -C "$GARAGE" ls-tree -r --name-only HEAD -- "skills/<name>"` confirms `skills/<name>/SKILL.md` is recorded in `HEAD` rather than an embedded gitlink)**:
- If the user approved deleting the original:
  - If `isSymlink == true`, unlink only the symlink (`rm "<path>"`) — never delete `symlinkTarget`.
  - Otherwise remove the original directory (`rm -rf "<path>"`).
- For each approved non-git-tracked `identical-copy` or `symlink-to-original` sibling, remove it (`rm` for symlink, `rm -rf` for identical copy) so `wire` can link it cleanly. Never remove a warning-only sibling.

**Wire symlinks** (recorded in gitignored `$GARAGE/wiring.json`). For Branch B, pass only the harnesses whose `<name>` path is free or already a garage wire: `wire` stops partway at a real directory and silently replaces a symlink that points elsewhere, so leave out any harness where the original or a sibling stays.

```sh
python3 "$GARAGE_PY" wire "<name>" --scope user --harness claude,codex,antigravity,opencode
python3 "$GARAGE_PY" wire "<name>" --scope project --harness claude,codex,antigravity,opencode --project "<project-dir>" --exclude
```

Clean up any temporary `/tmp/park-<sha>*` files.

## 7. Report

Summarize clearly:
- What was parked (`$GARAGE/skills/<name>`), its state (`tracked`, `forked`, or `authored`), source (`url`/`ref`/`sha`, `origin`, or conversation draft), license (for third-party), and git checkpoint commit(s) created in `$GARAGE`.
- For Branch B: whether the original was deleted or kept, any sibling duplicates replaced with symlinks, any warning-only siblings left untouched, and any `not saved` files.
- Every symlink created (and `.git/info/exclude` entries added), when harnesses pick it up (next session/reload), and that `garage:wire-it` can adjust symlinks later.
- Passes run (naming clean ones in one line) and what changed.
- Any shared files placed, `companionsMissing`, and remaining `shellPointers`.
- How to invoke the skill (`/<name>`, `$<name>`, or by trigger description).
