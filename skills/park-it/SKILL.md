---
name: park-it
argument-hint: "[url-or-path] [--scope user|project] [--as <name>]"
description: "Park a third-party skill in the local garage (~/.garage): fetch it whole at a pinned upstream commit, keep its license beside it, check for shared files, foreign harness features, forge assumptions, stale names, missing companions and broken shell pointers, and symlink it into Claude Code, Codex, Antigravity, or OpenCode at user or project scope. Use when a user wants to try out a skill from a URL, repository, or local path, or when asked to park a skill in the garage."
---

# Park it in the garage

The garage holds third-party skills in one local git-tracked workshop (`~/.garage`, or `$GARAGE_HOME` when set), pinned to the upstream commit they came from and wired into your agent harnesses via symlinks recorded in gitignored `wiring.json`. Parked skills are always stored in the garage and exposed to Claude Code, Codex, Antigravity, or OpenCode by symlinking into user-level or project-scoped skill directories.

Locate the helper script once from this skill's base directory:

```sh
GARAGE_PY="<this-skill-base-dir>/../../scripts/garage.py"
GARAGE="$(python3 "$GARAGE_PY" home)"
python3 "$GARAGE_PY" init
```

Nothing in a parked skill is rewritten to satisfy local style rules. Only three edits to instructions are ever offered, and none is taken without asking: adapting foreign harness features (`tune-it`), adapting forge assumptions (`tune-it --forge`), and rewriting stale names that point at a skill already rebadged in the garage. Removing a foreign sidecar file is offered separately and leaves the skill `tracked`.

If the same `url` and `path` are already recorded in `$GARAGE/provenance.json`, do not park a second copy. Offer to update it with `garage:service-it` (`<this-skill-base-dir>/../service-it/SKILL.md`) or add/change its symlinks with `garage:wire-it` (`<this-skill-base-dir>/../wire-it/SKILL.md`).

## 1. Resolve the pin

A pin is four fields: `url`, `path`, `ref`, and `sha` — enough to fetch the exact same directory again later. Three ways a source arrives:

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
- **A skill inside an installed plugin or local repo.** Check whether a git remote and commit SHA are available. Never copy a marketplace URL that embeds credentials or access tokens into `provenance.json`; rebuild a clean repository URL instead.
- **Nowhere fetchable** (a gist, snippet, local folder without a remote, or pasted markdown). Skip the remote fetch, copy the files into a staging directory, and record an `origin` string in prose instead of `url`/`path`/`ref`/`sha`.

## 2. Fetch it whole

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

## 3. Place it flat and check shared files

Copy the fetched bundle into `$GARAGE/skills/<name>/`, where `<name>` is the last segment of `<path>` (or the `--as` name if supplied). Drop any upstream taxonomy buckets (for example, `skills/engineering/domain-modeling` becomes `$GARAGE/skills/domain-modeling/`).

If `$GARAGE/skills/<name>` already exists for a different skill, stop and ask the user for a new name (lowercase letters, digits, and hyphens). When parking under a different name than upstream's directory, update `name:` in `SKILL.md` frontmatter to match `<name>`. Renaming at park time leaves the skill `tracked`.

Next, check whether the parked bundle reaches shared files outside its own directory:

```sh
python3 "$GARAGE_PY" shared-files "<name>"
```

If it prints nothing, there are no shared files — move to step 4. If it prints escaping pointers, check four rules before placing anything:

1. **Inside the garage**: Any pointer landing at `the garage root` or `above the garage root` is a defect in the skill. Report it and do not fetch shared files.
2. **Flattening did not shift the target**: Compare what the pointer resolves to from upstream `<path>` versus from `skills/<name>`. If dropping an upstream bucket changed the resolved directory, stop and ask the user before proceeding.
3. **No collision with another upstream**: Check `sharedFiles` in `$GARAGE/provenance.json`. If a different `url` already owns `$GARAGE/<shared-dir>`, refuse the shared-file placement and name the owning upstream rather than interleaving two projects' files.
4. **Group already present**: If `sharedFiles` already has a record under this skill's `url`, keep the existing shared directory untouched and park this skill at the `sha` recorded on that shared entry (or stop and tell the user to run `service-it` first if they asked for a newer commit).

Otherwise, fetch the entire `<shared-path>` directory from the same commit into `$GARAGE/<shared-dir>/`. Note in your report that harnesses which do not canonicalize symlinked skill directories may not resolve `../..` back to `$GARAGE/<shared-dir>`.

## 4. Keep the license with the copy

If step 2 found a license file, copy it to `$GARAGE/licenses/<owner>-<repo>/<relative-license-path>` (for example, `mattpocock-skills/LICENSE` or `cursor-plugins/pstack/LICENSE`). Record `license` (SPDX or notice name) and `licensePath` (relative to `$GARAGE/licenses/`).

If no license file exists upstream:
- Set `"license": "unstated"` and omit `licensePath`.
- If `README.md`, `package.json`, or `SKILL.md` frontmatter declares a license without shipping a license file, also record `licenseDeclared` and `licenseDeclaredIn` (upstream repo-relative file paths). If two files contradict each other, ask the user before recording.

## 5. Run detection passes and ask once

Before wiring, check what arrived:

1. **Harness compatibility & sidecars**: Follow `tune-it` (`<this-skill-base-dir>/../tune-it/SKILL.md`) in `--detect` mode against `$GARAGE/skills/<name>` for the target harness(es). Nothing on disk changes yet.
2. **Forge assumptions (when relevant)**: Determine whether a GitLab project is in scope before deciding to skip:
   - Run `tune-it` with `--forge gitlab --detect` against `$GARAGE/skills/<name>` if the user asked to check forge compatibility, if `--scope project` (or `both`) targets a git repository whose remote is GitLab (`git -C "<project>" remote -v`), or if `--scope` was omitted and the current working directory is a git repository with a GitLab remote (since project-scoped wiring into it is an option in the prompt below).
   - Otherwise skip this pass for now (for `--scope user`, GitHub-hosted projects, or non-GitLab directories when `--scope` is omitted) and note in step 7 that it was skipped — unless the user's scope answer below selects a different project directory whose remote is GitLab, in which case run `tune-it` with `--forge gitlab --detect` then and ask before applying forge edits if it finds hits.
3. **Stale names**: Check whether the newly parked skill (and any newly placed shared directory) references a sibling that has been rebadged in the garage:
   ```sh
   python3 "$GARAGE_PY" find-mentions --in "$GARAGE/skills/<name>"
   ```
   (Include the shared directory with a second `--in` if step 3 placed one.)
4. **Detect available harnesses on this machine**:
   ```sh
   python3 "$GARAGE_PY" detect-harnesses
   ```

Ask the user in a single concise prompt (using your question tool if available, or directly in chat):

- **Where to wire the skill** (unless already specified via `--scope`):
  - **User-level** (available in every project) — specify which detected harnesses (`claude`, `codex`, `antigravity`, `opencode`, or all detected).
  - **Project-scoped** (symlinked into the current project's `.claude/skills/<name>`, `.agents/skills/<name>`, and/or `.opencode/skills/<name>`, with an option to add the symlink path to `.git/info/exclude` so git ignores it locally).
  - **Both**, or **garage only** (park without symlinking yet).
- **Only for passes that actually found something** (skip any pass that came back clean — never ask a question whose only answer is no):
  - Adapt foreign harness features with `tune-it`? (Explain that adapting instructions marks the skill `forked`.)
  - Adapt GitHub forge assumptions for GitLab with `tune-it --forge gitlab`? (Keep this separate from harness adaptation so the user can accept one without the other; marks the skill `forked` and records `"forge": "gitlab"` in `provenance.json`.)
  - Remove foreign sidecar files that are unused by the wired harness(es)? (Leaves the skill `tracked`; never offer to remove `agents/openai.yaml` if Codex is wired or targeted.)
  - Rewrite stale names found by `find-mentions`? (Marks any edited skill `forked`, or marks the `sharedFiles` record `forked` if in a shared file.)

Apply only what the user approved:
- Harness and/or forge adaptation yes -> run `tune-it` on `$GARAGE/skills/<name>` with the approved `--for <target>` and/or `--forge gitlab` flag(s).
- Sidecar removal yes -> run `tune-it --remove` on `$GARAGE/skills/<name>`.
- Stale-name rewrite yes -> pipe the reviewed lines to `python3 "$GARAGE_PY" rewrite-mentions`.

## 6. Record provenance, commit checkpoints, and create symlinks

Inspect `$GARAGE/skills/<name>/SKILL.md` for missing companions (other skills named in the body that are not in `$GARAGE/skills/` and were not already matched as rebadged stale names) and run the shell-pointer check:

```sh
python3 "$GARAGE_PY" shell-pointers "<name>"
```

Dismiss any shell-pointer hit that clearly runs a command in the user's own project (e.g., `node scripts/build.js`) rather than inside the skill bundle. Keep the remaining relative paths for `shellPointers` — do not fix them automatically, as repairing an upstream bug is the user's call and forks the copy.

Write the skill's portable entry to `$GARAGE/provenance.json` using `python3 "$GARAGE_PY" provenance-set "<name>"` (piping the JSON object on stdin — symlink wiring is stored separately in `wiring.json` so `provenance.json` stays clean in git):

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

If step 3 placed a new shared directory, record it with `python3 "$GARAGE_PY" provenance-set-shared "<url>"`.

**Git checkpointing**:
- If step 5 made no edits to the skill instructions (or only removed sidecars), commit once:
  ```sh
  python3 "$GARAGE_PY" commit "park: <name> @ <short-sha>"
  ```
  (Use `park: <name> (unpinned)` when there is no `sha`.)
- If step 5 is going to run `tune-it` or stale-name rewrites, commit the unedited upstream snapshot **before** applying those edits (`park: <name> @ <short-sha>`), then apply the approved adaptations, set `"state": "forked"` in `provenance.json` (plus `"forge": "gitlab"` when `tune-it --forge gitlab` ran), and commit the adaptation separately (`tune: <name> for <target>` or `park: rewrite stale names in <name>`). That keeps the exact diff between raw upstream and your adaptation in git history.

Create the requested symlink(s) with `garage.py wire` (recorded in gitignored `$GARAGE/wiring.json`):

```sh
# User-level example:
python3 "$GARAGE_PY" wire "<name>" --scope user --harness claude,codex,antigravity,opencode

# Project-scoped example (with local git exclude):
python3 "$GARAGE_PY" wire "<name>" --scope project --harness claude,codex,antigravity,opencode --project "<project-dir>" --exclude
```

Clean up temporary `/tmp/park-<sha>*` files.

## 7. Report

Summarize clearly:
- What was parked (`$GARAGE/skills/<name>`), its pinned source (`url`, `ref`, `sha`, or `origin`), its license, its state (`tracked` or `forked`), and the git checkpoint commit(s) created in `$GARAGE`.
- Every symlink created (and any `.git/info/exclude` entries added), plus when it becomes active (next session or skill reload) and that `garage:wire-it` can add, remove, or move symlinks anytime later.
- Which step 5 passes ran, which came back clean (named in one line so the user knows they were checked), and what changed.
- Any shared files placed and where they landed.
- Any `companionsMissing` and `shellPointers` found (or explicitly state that both checks were clean).
- How to invoke the skill (by its trigger description, or `/<name>` / `$<name>` depending on the harness).
