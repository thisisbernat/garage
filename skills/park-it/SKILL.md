---
name: park-it
argument-hint: "[url-or-path] [--scope user|project] [--as <name>]"
description: "Parks a third-party skill in ~/.garage at a pinned commit and wires it into harnesses at user or project scope. Use when trying a skill from a URL, repo, or local path, or when asked to park a skill."
---

# Park it in the garage

The garage holds third-party skills in one local git-tracked workshop (`~/.garage`, or `$GARAGE_HOME` when set), pinned to the upstream commit they came from and wired into your agent harnesses via symlinks recorded in gitignored `wiring.json`. Parked skills are always stored in the garage and exposed to Claude Code, Codex, Antigravity, or OpenCode by symlinking into user-level or project-scoped skill directories.

Locate the helper script once from this skill's base directory:

```sh
GARAGE_PY="<this-skill-base-dir>/../../scripts/garage.py"
GARAGE="$(python3 "$GARAGE_PY" home)"
python3 "$GARAGE_PY" init
```

Leave parked instructions verbatim. Offer edits only for foreign harness features (`tune-it`), forge assumptions (`tune-it --forge`), and stale names pointing at a skill already rebadged in the garage, and apply none without asking. Removing an unused foreign sidecar file is offered separately and leaves the skill `tracked`.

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

If `git ls-remote`, `curl`, or `git clone` fails (missing path, auth failure, or network error), stop and report the error rather than falling back to a partial `SKILL.md`-only fetch.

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

Ask the user in a single concise prompt (using your question tool if available, or directly in chat):

- **Where to wire the skill** (unless already specified via `--scope`):
  - **User-level** (available in every project) — specify which detected harnesses (`claude`, `codex`, `antigravity`, `opencode`, or all detected).
  - **Project-scoped** (wired into the current project's `.claude/skills/<name>`, `.agents/skills/<name>`, and/or `.opencode/skills/<name>`, with an option to add the wire path to `.git/info/exclude` so git ignores it locally).
  - **Both**, or **garage only** (park without wiring yet).
- **Only for passes that actually found something** (skip any pass that came back clean — never ask a question whose only answer is no):
  - Adapt foreign harness features with `tune-it`? (Explain that adapting instructions marks the skill `forked`.)
  - Adapt GitHub forge assumptions for GitLab with `tune-it --forge gitlab`? (Keep this separate from harness adaptation so the user can accept one without the other; marks the skill `forked` and records `"forge": "gitlab"` in `provenance.json`.)
  - Remove foreign sidecar files that are unused by the wired harness(es)? (Leaves the skill `tracked`; keep `agents/openai.yaml` whenever Codex is wired or targeted, or a project-scoped Antigravity wire is planned since project-scoped Antigravity shares `.agents/skills` with Codex.)
  - Rewrite stale names found by `find-mentions`? (Marks any edited skill `forked`, or marks the `sharedFiles` record `forked` if in a shared file.)

Hold the approved instruction edits for step 6 so the raw upstream copy is committed before any adaptation mutates it.

## 6. Record provenance, commit checkpoints, apply approved edits, and wire

Inspect `$GARAGE/skills/<name>` (`SKILL.md` and sibling `.md` files) for missing companions (other skills the body routes work to that are not in `$GARAGE/skills/` and were not matched as rebadged stale names) and run the shell-pointer check:

```sh
python3 "$GARAGE_PY" shell-pointers "<name>"
```

Dismiss any shell-pointer hit that clearly runs a command in the user's own project (e.g., `node scripts/build.js`) rather than inside the skill bundle. Keep the remaining relative paths for `shellPointers` — leave them as written, since repairing an upstream bug is the user's call and forks the copy.

Write the skill's portable entry to `$GARAGE/provenance.json` with `"state": "tracked"` using `python3 "$GARAGE_PY" provenance-set "<name>"` (piping the JSON object on stdin — machine-local wires live separately in gitignored `wiring.json`):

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
1. If step 5 approved no instruction edits (no harness or forge adaptation, no stale-name rewrites): run `tune-it --remove --for "<target>"` (with `--scope project` on `sidecars` when applicable) on `$GARAGE/skills/<name>` if removal was approved and removable sidecars remain, then commit once:
   ```sh
   python3 "$GARAGE_PY" commit "park: <name> @ <short-sha>"
   ```
   (Use `park: <name> (unpinned)` when there is no `sha`.)
2. If step 5 approved harness adaptation, forge adaptation, or stale-name rewrites:
   - Commit the unedited upstream copy **first** (`python3 "$GARAGE_PY" commit "park: <name> @ <short-sha>"`).
   - Apply the approved edits (one `tune-it` run with `--for "<target>"` if harness adaptation was approved and `--forge gitlab` if forge adaptation was, `tune-it --remove --for "<target>"` with `--scope project` on `sidecars` when applicable if approved and removable sidecars remain, and/or piping reviewed lines to `python3 "$GARAGE_PY" rewrite-mentions`).
   - Re-run `python3 "$GARAGE_PY" shell-pointers "<name>"` if the skill's instructions changed, and update `shellPointers` in its entry to match.
   - Update `"state"` to `"forked"` in `provenance.json` on every edited record (the parked skill if its instructions changed, and the `sharedFiles` record if a shared file was rewritten), add `"forge": "gitlab"` to the skill's entry if `tune-it --forge gitlab` edited it, and commit the adaptation separately (`tune: <name> for <target-summary>`, such as `portable`, `gitlab`, or `codex+gitlab`, or `park: rewrite stale names in <name>`). That keeps the exact diff between raw upstream and your adaptation in git history.

Create the requested wires with `garage.py wire` (recorded in gitignored `$GARAGE/wiring.json`):

```sh
# User-level example:
python3 "$GARAGE_PY" wire "<name>" --scope user --harness claude,codex,antigravity,opencode

# Project-scoped example (with local git exclude):
python3 "$GARAGE_PY" wire "<name>" --scope project --harness claude,codex,antigravity,opencode --project "<project-dir>" --exclude
```

Clean up temporary `/tmp/park-<sha>*` files.

## 7. Report

Report:
- What was parked (`$GARAGE/skills/<name>`), its pinned source (`url`, `ref`, `sha`, or `origin`), its license, its state (`tracked` or `forked`), and the git checkpoint commit(s) created in `$GARAGE`.
- Every wire created (and any `.git/info/exclude` entries added), plus when it becomes active (next session or skill reload) and that `garage:wire-it` can add, remove, or move wires anytime later.
- Which step 5 passes ran, which came back clean (named in one line so the user knows they were checked), and what changed.
- Any shared files placed and where they landed.
- Any `companionsMissing` and `shellPointers` found (or explicitly state that both checks were clean).
- How to invoke the skill (by its trigger description, or `/<name>` / `$<name>` depending on the harness).
