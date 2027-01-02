---
name: park-it
argument-hint: "[url | path | skill-name] [--scope user|project] [--as <name>]"
description: "Parks a skill in ~/.garage and wires it into harnesses at user or project scope: a third-party skill at a pinned commit, a local skill of the user's, or one drafted in chat. Use when trying a skill from a URL or repo, adopting a local skill, or asked to park a skill."
---

# Park it in the garage

The garage holds third-party skills, pinned to the upstream commit they came from, and the user's own `authored` skills in one local git-tracked workshop (`~/.garage`, or `$GARAGE_HOME` when set), wired into your agent harnesses via symlinks recorded in gitignored `wiring.json`. Parked skills are always stored in the garage and exposed to Claude Code, Codex, Antigravity, or OpenCode by symlinking into user-level or project-scoped skill directories.

Locate the helper script once from this skill's base directory:

```sh
GARAGE_PY="<this-skill-base-dir>/../../scripts/garage.py"
GARAGE="$(python3 "$GARAGE_PY" home)"
python3 "$GARAGE_PY" init
```

Leave parked instructions verbatim. Offer edits only for foreign harness features (`tune-it`), forge assumptions (`tune-it --forge`), and stale names pointing at a skill already rebadged in the garage, and apply none without asking. For an `authored` skill, which has no upstream to repair it, also offer to fix its broken shell pointers and frontmatter. Removing an unused foreign sidecar file is offered separately and leaves the skill's `state` as it is.

If the same `url` and `path` are already recorded in `$GARAGE/provenance.json`, do not park a second copy. Offer to update it with `garage:service-it` (`<this-skill-base-dir>/../service-it/SKILL.md`) or add/change its symlinks with `garage:wire-it` (`<this-skill-base-dir>/../wire-it/SKILL.md`).

## 1. Identify the source

One of three branches applies.

### Branch A: third-party skill (URL, installed plugin, or someone else's repo)

Resolve a pin. A pin is four fields: `url`, `path`, `ref`, and `sha` — enough to fetch the exact same directory again later. Three ways a source arrives:

- **A repository URL** (GitHub, GitLab, Codeberg, or any git remote). Parse the repo URL, the ref (branch, tag, or commit), and `path` (the directory holding `SKILL.md`, never `SKILL.md` itself).
  - If the URL names a branch or omits a ref, resolve it to a commit SHA first:
    ```sh
    git ls-remote <url> <branch-or-HEAD>
    ```
  - If the URL names a tag, resolve the underlying commit rather than the tag object:
    ```sh
    git ls-remote --tags <url>
    ```
    Take `refs/tags/<tag>^{}` when present (annotated tag); otherwise take `refs/tags/<tag>` (lightweight tag). `sha` always stores a commit SHA.
- **A skill inside an installed plugin or a local checkout of someone else's repo.** Check whether a git remote and commit SHA are available. Never copy a marketplace URL that embeds credentials or access tokens into `provenance.json`; rebuild a clean repository URL instead.
- **Nowhere fetchable** (someone else's gist, snippet, folder without a remote, or pasted markdown). Skip the remote fetch, copy the files into a staging directory, and record an `origin` string in prose instead of `url`/`path`/`ref`/`sha`.

### Branch B: local skill (a path or a bare skill name)

Inspect it before copying anything:

```sh
python3 "$GARAGE_PY" inspect-local "<path-or-name>" --project "<cwd>" --json
```

Settle which candidate to adopt, then apply the remaining rules to that one:

- **Not found (`found == 0`)**: stop and report that nothing was found at that path or in the user and project harness skill directories.
- **Several matches (`found > 1`)**: set aside the candidates with `inGarage == true` or `hasSkillMd == false`, unless that leaves none. If more than one is left, list each one's path, scope and harness, and whether the copies differ, and ask the user which one to adopt.
- **Already parked (`inGarage == true`)**: stop and offer `garage:wire-it`.
- **No `SKILL.md` (`hasSkillMd == false`, which covers a dangling symlink)**: stop and report that the path holds no skill.
- **Whose skill it is**: take `suggestedKind == "authored"` as it is, except for a path inside an installed plugin cache (for example, `plugins/cache` or `config/plugins`). For that, and for `suggestedKind == "ambiguous"` (the skill is a clone of its own, or its content sits outside the harness directories in a repo with a remote), ask whether to park it as `authored` or pin it as third-party. On third-party, switch to Branch A with the repo in `sourceGit` (`remoteUrl`, `headSha`, `repoRoot`); the original then stays where it is, so its own path can't be wired until the user moves it.

Carry these facts to step 5's prompt:

- `isSymlink == true`: only the link itself may be removed, never its target.
- `git.tracked == true`: deleting the original leaves a deletion to commit in that repo, which `.git/info/exclude` cannot hide.
- `nestedGit` not empty and `isSymlink == false`: the skill holds git history of its own, which the garage copy leaves out. Deleting the original discards that history, so it needs the user's explicit approval.
- `siblings`, the same name in other harness directories:
  - **Replaceable**: `identical-copy` and `symlink-to-original`, when `gitTracked == false`.
  - **Already wired**: `already-garage-wire`. Leave it as it is; the adopted skill answers through it from now on.
  - **Left alone**: every other relation (`differing-copy`, `symlink-target`, `symlink-elsewhere`, `dangling-symlink`, `other`), and any sibling with `gitTracked == true`. Report these and never touch them.
  - Deleting the original leaves every `symlink-to-original` that isn't replaced dangling.

Skip step 2.

### Branch C: skill drafted in this conversation (no URL, path, or name given)

`park-it` packages a draft; it does not write one. If the conversation holds no drafted `SKILL.md`, stop, say so, and offer to draft it in chat first. Otherwise check that the draft has `---` frontmatter delimiters, a single-line `name:`, and a non-empty `description:`.

Skip step 2.

## 2. Fetch it whole (Branch A)

Fetch the entire skill directory — never `SKILL.md` alone — so sibling references, scripts, assets, and sidecars stay intact.

For GitHub repositories, use a direct tarball fetch:

```sh
TMP="/tmp/park-<sha>"
rm -rf "$TMP" && mkdir -p "$TMP"
curl -fsSL "https://codeload.github.com/<owner>/<repo>/tar.gz/<sha>" -o "$TMP.tar.gz"
tar -xzf "$TMP.tar.gz" -C "$TMP" --strip-components=1 "<repo>-<sha>/<path>"
```

For non-GitHub git hosts (GitLab, Bitbucket, Codeberg, SSH URLs), use a shallow blobless sparse checkout:

```sh
TMP="/tmp/park-<sha>"
rm -rf "$TMP"
git clone --filter=blob:none --no-checkout "<url>" "$TMP"
git -C "$TMP" sparse-checkout init --cone
git -C "$TMP" sparse-checkout set "<path>"
git -C "$TMP" checkout "<sha>"
```

Fetch the license from the same commit by walking upward from `<path>` to the repository root and taking the first `LICENSE` (or `LICENSE.md` / `LICENSE.txt` / `COPYING`) file found:

- From a GitHub tarball: try `<repo>-<sha>/${d:+$d/}LICENSE` (and `.md`/`.txt` variants) while walking `d` upward to `""`.
- From a git checkout: check `git -C "$TMP" show "<sha>:${d:+$d/}LICENSE"` while walking `d` upward to `""`.

Note the exact repo-relative path where the license was found for step 4. If none exists anywhere in the walk, check `README.md`, `package.json`, and `SKILL.md` frontmatter for a declared license name.

If `git ls-remote`, `curl`, or `git clone` fails (missing path, auth failure, or network error), stop and report the error rather than falling back to a partial `SKILL.md`-only fetch.

## 3. Place it flat and check shared files

`<name>` is the `--as` name if supplied, otherwise the last segment of `<path>` (Branch A), the directory's name (Branch B), or the frontmatter `name:` (Branch C). If `$GARAGE/skills/<name>` or a `<name>` entry in `$GARAGE/provenance.json` already exists, or the name isn't made of lowercase letters, digits, and hyphens, stop and ask the user for a new name before writing anything.

- **Branch A**: copy the fetched bundle into `$GARAGE/skills/<name>/`. Drop any upstream taxonomy buckets (for example, `skills/engineering/domain-modeling` becomes `$GARAGE/skills/domain-modeling/`).
- **Branch B**: pass the candidate's absolute `path`:
  ```sh
  python3 "$GARAGE_PY" adopt "<path>" "<name>"
  ```
  It copies the files that symlinks point to rather than the links, leaves out `.git`, and parks nothing unless it could copy everything. If it exits non-zero, report what it printed and stop, leaving the original alone. Carry each `not saved` line to step 5's prompt: git ignores that file, so the garage's history won't hold it.
- **Branch C**: write the drafted files into `$GARAGE/skills/<name>/`.

When parking under a different name than the source directory, update `name:` in `SKILL.md` frontmatter to match `<name>`. Renaming at park time doesn't change a skill's `state`.

Next, check whether the parked bundle reaches shared files outside its own directory:

```sh
python3 "$GARAGE_PY" shared-files "<name>"
```

If it prints nothing, there are no shared files — move to step 4. For Branch B or C, an escaping pointer doesn't resolve from the garage: report it so the user can move those files inside the skill, recommend in step 5's prompt keeping a Branch B original until that is fixed, and move to step 4. For Branch A, check four rules before placing anything:

1. **Inside the garage**: Any pointer landing at `the garage root` or `above the garage root` is a defect in the skill. Report it and do not fetch shared files.
2. **Flattening did not shift the target**: Compare what the pointer resolves to from upstream `<path>` versus from `skills/<name>`. If dropping an upstream bucket changed the resolved directory, stop and ask the user before proceeding.
3. **No collision with another upstream**: Check `sharedFiles` in `$GARAGE/provenance.json`. If a different `url` already owns `$GARAGE/<shared-dir>`, refuse the shared-file placement and name the owning upstream rather than interleaving two projects' files.
4. **Group already present**: If `sharedFiles` already has a record under this skill's `url`, keep the existing shared directory untouched and park this skill at the `sha` recorded on that shared entry (or stop and tell the user to run `service-it` first if they asked for a newer commit).

Otherwise, fetch the entire `<shared-path>` directory from the same commit into `$GARAGE/<shared-dir>/`. Note in your report that harnesses which do not canonicalize symlinked skill directories may not resolve `../..` back to `$GARAGE/<shared-dir>`.

## 4. Keep the license with the copy (Branch A)

An `authored` skill needs no license record: a `LICENSE` inside its directory stays there.

If step 2 found a license file, copy it to `$GARAGE/licenses/<owner>-<repo>/<relative-license-path>` (for example, `mattpocock-skills/LICENSE` or `cursor-plugins/pstack/LICENSE`). Record `license` (SPDX or notice name) and `licensePath` (relative to `$GARAGE/licenses/`).

If no license file exists upstream:
- Set `"license": "unstated"` and omit `licensePath`.
- If `README.md`, `package.json`, or `SKILL.md` frontmatter declares a license without shipping a license file, also record `licenseDeclared` and `licenseDeclaredIn` (upstream repo-relative file paths). If two files contradict each other, ask the user before recording.

## 5. Run detection passes and ask once

Before wiring or editing, inspect what arrived:

1. **Detect available harnesses on this machine**:
   ```sh
   python3 "$GARAGE_PY" detect-harnesses
   ```
2. **Harness compatibility & sidecars**: Read `tune-it` (`<this-skill-base-dir>/../tune-it/SKILL.md` and its `references/harness-features.md`) and run it in `--detect` mode against `$GARAGE/skills/<name>`. If target harnesses were not specified up front, default `--for` to `portable` when multiple harnesses were detected, or to the single detected/active harness. When `--scope project` is already selected for Antigravity, pass `--scope project` to `garage.py sidecars` because project-scoped Antigravity wires share `.agents/skills` with Codex. Nothing on disk changes yet.
3. **Forge assumptions (when relevant)**: Determine whether a GitLab project is in scope before deciding to skip:
   - Run `tune-it` with `--forge gitlab --detect` against `$GARAGE/skills/<name>` if the user asked to check forge compatibility, if `--scope project` (or `both`) targets a repository on GitLab (by the check under `tune-it`'s **Forge axis**), or if `--scope` was omitted and the current working directory is a repository on GitLab (since project-scoped wiring into it is an option in the prompt below).
   - Otherwise skip this pass for now (for `--scope user`, GitHub-hosted projects, or non-GitLab directories when `--scope` is omitted) and note in step 7 that it was skipped — unless the user's scope answer below selects a different project directory that is on GitLab, in which case run `tune-it` with `--forge gitlab --detect` then and ask before applying forge edits if it finds hits.
4. **Stale names**: Check whether the newly parked skill (and any newly placed shared directory) references a sibling that has been rebadged in the garage:
   ```sh
   python3 "$GARAGE_PY" find-mentions --in "$GARAGE/skills/<name>"
   ```
   (Include the shared directory with a second `--in` if step 3 placed one.)
5. **Authored skills only**: check the frontmatter and shell pointers now, since fixing them is on offer. Dismiss the shell-pointer hits that step 6 says to dismiss.
   ```sh
   python3 "$GARAGE_PY" validate-skill "<name>"
   python3 "$GARAGE_PY" shell-pointers "<name>"
   ```

Ask the user in a single concise prompt (using your question tool if available, or directly in chat). If they call the park off, remove what steps 3 and 4 placed in `$GARAGE` and stop; nothing outside it has changed yet.

- **What to do with the original (Branch B only)**:
  - Delete `<displayPath>` once the garage has committed its copy, or keep it? State every fact from step 1 that applies, and any `not saved` file (without the original, the garage's working copy is the only one).
  - Replace the **Replaceable** siblings with garage wires too? List the **Left alone** ones as staying untouched.
- **Where to wire the skill** (unless already specified via `--scope`):
  - **User-level** (available in every project) — specify which detected harnesses (`claude`, `codex`, `antigravity`, `opencode`, or all detected).
  - **Project-scoped** (wired into the current project's `.claude/skills/<name>`, `.agents/skills/<name>`, and/or `.opencode/skills/<name>`, with an option to add the wire path to `.git/info/exclude` so git ignores it locally).
  - **Both**, or **garage only** (park without wiring yet).
  - For Branch B, default to the scope and every harness the candidate's `harness` lists when its original goes, plus the scope and harness of each **Replaceable** sibling being replaced. A path where the original or a sibling stays can't be wired under the same name, only after parking with `--as <new-name>`.
- **Only for passes that actually found something** (skip any pass that came back clean — never ask a question whose only answer is no):
  - Adapt foreign harness features with `tune-it`? (Explain that adapting instructions marks a third-party skill `forked`; an `authored` one stays `authored`.)
  - Adapt GitHub forge assumptions for GitLab with `tune-it --forge gitlab`? (Keep this separate from harness adaptation so the user can accept one without the other; changes `state` the same way and records `"forge": "gitlab"` in `provenance.json`.)
  - Remove foreign sidecar files that are unused by the wired harness(es)? (Leaves `state` as it is; keep `agents/openai.yaml` whenever Codex is wired or targeted, or a project-scoped Antigravity wire is planned since project-scoped Antigravity shares `.agents/skills` with Codex.)
  - Rewrite stale names found by `find-mentions`? (Marks any edited third-party skill `forked`, or marks the `sharedFiles` record `forked` if in a shared file.)
  - Fix the broken shell pointers or frontmatter of an `authored` skill?

Hold the approved instruction edits for step 6 so the raw copy is committed before any adaptation mutates it.

## 6. Record provenance, commit checkpoints, apply approved edits, and wire

Inspect `$GARAGE/skills/<name>` (`SKILL.md` and sibling `.md` files) for missing companions (other skills the body routes work to that are not in `$GARAGE/skills/` and were not matched as rebadged stale names) and run the shell-pointer check (skip if step 5 already ran it on an `authored` skill):

```sh
python3 "$GARAGE_PY" shell-pointers "<name>"
```

Dismiss any shell-pointer hit that clearly runs a command in the user's own project (e.g., `node scripts/build.js`) rather than inside the skill bundle. Keep the remaining relative paths for `shellPointers` — leave them as written, since repairing an upstream bug is the user's call and forks the copy (for an `authored` skill, step 5 already asked).

Write the skill's portable entry to `$GARAGE/provenance.json` using `python3 "$GARAGE_PY" provenance-set "<name>"` (piping the JSON object on stdin — machine-local wires live separately in gitignored `wiring.json`).

For a third-party skill:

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

For an `authored` skill, leave out the pin and license fields, and add `origin` only for Branch B:

```json
{
  "origin": "adopted from ~/.claude/skills/example",
  "state": "authored",
  "takenAt": "YYYY-MM-DD",
  "companionsMissing": [],
  "shellPointers": []
}
```

If step 3 placed a new shared directory, record it with `python3 "$GARAGE_PY" provenance-set-shared "<url>"`, piping:

```json
{
  "path": "<upstream-shared-path>",
  "ref": "<ref>",
  "sha": "<sha>",
  "state": "tracked"
}
```

(`path` is the upstream repo-relative directory whose leaf name matches `$GARAGE/<shared-dir>` — `find-mentions` reads `path` to locate shared directories.)

**Commit the raw park first, then apply approved adaptations**:
Determine the selected `--for <target>` from the user's wiring choice in step 5 (`portable` when multiple harnesses were selected, that single harness when one was selected, or the active harness if parked in the garage only). Whenever the planned wires include a project-scoped Antigravity wire, pass `--scope project` to `garage.py sidecars` so `agents/openai.yaml` stays preserved for Codex through `<project>/.agents/skills/<name>`. If that target or planned project scope differs from step 5's `--detect` pass, re-run `tune-it --detect --for "<target>"` (passing `--scope project` to `sidecars` when applicable); if the findings or removable sidecars differ from what the user already approved in step 5, show the delta and confirm before applying.
1. If step 5 approved no instruction edits (no harness or forge adaptation, no stale-name rewrites, no fixes to an `authored` skill), and no sidecar removal from an `authored` skill (no upstream keeps that file, so item 2 commits it first): run `tune-it --remove --for "<target>"` (with `--scope project` on `sidecars` when applicable) on `$GARAGE/skills/<name>` if removal was approved and removable sidecars remain, then commit once:
   ```sh
   python3 "$GARAGE_PY" commit "park: <name> @ <short-sha>"
   ```
   (Use `park: <name> (authored)` for an `authored` skill, or `park: <name> (unpinned)` for a third-party one with no `sha`.)
2. If step 5 approved any instruction edit, or a sidecar removal from an `authored` skill:
   - Commit the unedited copy **first**, with the same message as in item 1.
   - Apply the approved edits (one `tune-it` run with `--for "<target>"` if harness adaptation was approved and `--forge gitlab` if forge adaptation was, `tune-it --remove --for "<target>"` with `--scope project` on `sidecars` when applicable if approved and removable sidecars remain, piping reviewed lines to `python3 "$GARAGE_PY" rewrite-mentions`, and/or the fixes to an `authored` skill, which end with `python3 "$GARAGE_PY" validate-skill "<name>"` exiting 0).
   - Re-run `python3 "$GARAGE_PY" shell-pointers "<name>"` if the skill's instructions changed, and update `shellPointers` in its entry to match.
   - Update `"state"` to `"forked"` in `provenance.json` on every edited record (a third-party skill if its instructions changed — an `authored` one stays `"authored"` — and the `sharedFiles` record if a shared file was rewritten), add `"forge": "gitlab"` to the skill's entry if `tune-it --forge gitlab` edited it, and commit the adaptation separately (`tune: <name> for <target-summary>`, such as `portable`, `gitlab`, or `codex+gitlab`, `tune: remove unused sidecars from <name>`, `park: rewrite stale names in <name>`, or `park: fix <name>`). That keeps the exact diff between the raw copy and your adaptation in git history.

**Remove the approved originals (Branch B only)**, once the park is committed. Use `remove-adopted` rather than `rm`: any of them may have changed while the user was answering, and it compares each one with what the garage saved right before deleting it. For a symlink, it removes only the link.

```sh
# The approved Replaceable siblings, and no other sibling:
python3 "$GARAGE_PY" remove-adopted "<name>" "<sibling-path>" ["<sibling-path>"...]
# The original, if its removal was approved:
python3 "$GARAGE_PY" remove-adopted "<name>" "<path>" [--git-tracked] [--discard-git]
```

Pass `--git-tracked` only if step 5's prompt said that git tracks the original, and `--discard-git` only if it said that the original holds git history of its own.

It exits non-zero and prints a `kept` line for each path it left in place, with the reason. Don't delete those another way: report the reason, ask the user again, and until that is settled treat the path as one the original or a sibling keeps.

Create the requested wires with `garage.py wire` (recorded in gitignored `$GARAGE/wiring.json`). For Branch B, leave out every harness whose `<name>` path the original or a sibling keeps: `wire` refuses the whole call over a real file or directory, and silently replaces a symlink that points elsewhere.

```sh
# User-level example:
python3 "$GARAGE_PY" wire "<name>" --scope user --harness claude,codex,antigravity,opencode

# Project-scoped example (with local git exclude):
python3 "$GARAGE_PY" wire "<name>" --scope project --harness claude,codex,antigravity,opencode --project "<project-dir>" --exclude
```

Clean up temporary `/tmp/park-<sha>*` files.

## 7. Report

Report:
- What was parked (`$GARAGE/skills/<name>`), its source (`url`, `ref`, `sha`, or `origin`, or the conversation draft), its license if third-party, its state (`tracked`, `forked`, or `authored`), and the git checkpoint commit(s) created in `$GARAGE`.
- Every wire created (and any `.git/info/exclude` entries added), plus when it becomes active (next session or skill reload) and that `garage:wire-it` can add, remove, or move wires anytime later.
- For Branch B: whether the original was deleted or kept, which siblings were replaced, which were left alone, and any `not saved` files.
- Which step 5 passes ran, which came back clean (named in one line so the user knows they were checked), and what changed.
- Any shared files placed and where they landed.
- Any `companionsMissing` and `shellPointers` found (or explicitly state that both checks were clean).
- How to invoke the skill (by its trigger description, or `/<name>` / `$<name>` depending on the harness).
