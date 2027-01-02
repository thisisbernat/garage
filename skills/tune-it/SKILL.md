---
name: tune-it
argument-hint: "[skill-or-dir] [--for claude|codex|antigravity|opencode|portable] [--forge gitlab] [--detect | --remove]"
description: "Tunes a skill for Claude Code, Codex, Antigravity, OpenCode, or portable use, adapts GitHub forge assumptions for GitLab (--forge gitlab), or removes unused foreign sidecars. Use when a skill misfires in a harness or targets the wrong forge, or asked to adapt, port, claudify, gitlabify, or tune a skill."
---

# Tune it for your harness or forge

A skill written elsewhere often carries its author's harness (`subagent_type: generalPurpose`, `AskUserQuestion`, hardcoded models) or its author's forge (`gh pr merge`, GitHub API paths, `#123` pull request refs, GitHub Actions). `tune-it` adapts either or both while leaving the rest of the author's instructions untouched.

## Target, axes, and modes

- **Target skill**: a parked skill name (resolved to `$GARAGE/skills/<name>`) or any directory holding a `SKILL.md`.
- **Harness axis (`--for <target>`)**: one of `claude`, `codex`, `antigravity`, `opencode`, or `portable`.
  - If neither `--for` nor `--forge` is given: run the harness axis only. Check recorded wiring via `"<this-skill-base-dir>/../../scripts/garage" wires "<name>" --json` (if parked): default to `portable` when wired into multiple harnesses, that harness when wired into one, or the harness running this session otherwise.
  - If `--forge` is passed without `--for`: run the forge axis only so harness tuning does not run unasked. Pass both `--for` and `--forge` to run both axes in one pass.
- **Forge axis (`--forge <forge>`)**: `gitlab` is the only value (adapts GitHub forge assumptions to GitLab); stop and say so on any other. Opt-in because a user's machine may work against both GitHub and GitLab repositories.
  - **Is a repository on GitLab?** Take the host from `git -C "<repo>" remote get-url --push origin` (or the only remote, when it has another name). It is GitLab when the host contains `gitlab` or `glab auth status --hostname "<host>"` exits 0, and it is not when the host is `github.com`. If neither settles it, ask the user. `park-it`, `wire-it`, `service-it`, and `drive-it-out` use this same check.
- **Modes**:
  - Default: substitute `exact` and `approximate` findings in place, follow affected prose, mark silent-failure `none`s, and verify the result.
  - `--detect`: report every finding (and unused foreign sidecars when the harness axis is active) without writing any file.
  - `--remove`: harness axis only. Delete unused foreign sidecars, leave instructions untouched, and leave a parked skill's `state` as it is. Say that `--forge` has no effect if it was passed too.

`tune-it` never asks for confirmation on its own: when called mid-flow by another garage skill (`park-it`, `service-it`, or `drive-it-out`), the caller owns the gate, git checkpoints, and provenance updates (`state` and `forge`); when invoked directly by the user, the invocation itself is the gate (the only exception is deleting a foreign sidecar with no git history during direct `--remove`, which requires explicit agreement).

## Foreign features and sidecars (harness axis)

When the harness axis is active, read [references/harness-features.md](./references/harness-features.md) for mappings across six kinds:

1. **Agent-invocation parameters** (`subagent_type`, `readonly`, `run_in_background`, `isolation`, `effort`)
2. **Model identifiers** (`grok-...`, `gpt-...`, `o3`, `gemini-...`, `claude-...`, `sonnet`/`opus`/`haiku`)
3. **Tool names** (`Task` tool, `Agent` tool, `AskUserQuestion`, `ask_question`, `Skill` tool, harness-specific file/shell tools)
4. **MCP server discovery patterns** (Cursor's `mcps/` directory vs `mcp__<server>__<tool>` vs `call_mcp_tool` / `list_resources`)
5. **Misread frontmatter fields** that the target harness acts on with a different meaning than the source harness
6. **Hook, slash-command, and state-path conventions** (`~/.cursor/projects/...`, `~/.claude/projects/...`, `~/.codex/...`, `~/.gemini/config/...`)

The kinds are the rule and `references/harness-features.md` is the lookup table. If you spot a foreign feature not yet listed, judge it against the target harness and include it in your report.

Three things are never foreign features:
- **Ordinary English words** resembling a product name (for example, "cursor location" in a text editor).
- **An MCP server that is merely not connected on this machine** (leave it; the skill handles missing servers).
- **An inert frontmatter field** the target harness ignores without side effects (report as inert and leave intact so upstream metadata survives) — unless the skill relies on that field for safety or isolation, such as `disable-model-invocation: true` or `context: fork`. Then it is a finding of kind 5, tiered by **Frontmatter fields** in the reference.

**Foreign sidecars** are whole files inside the skill directory that only another harness reads (such as `agents/openai.yaml` for Codex):
- A sidecar is foreign only when neither `--for` nor any active wiring of the skill uses the harness that reads it.
- Keep `agents/openai.yaml` whenever `--for codex`, `--for portable`, the skill is wired into Codex (`~/.agents/skills/` or `<project>/.agents/skills/`), or a project-scoped Antigravity wire is planned (project-scoped Antigravity shares `<project>/.agents/skills/` with Codex).
- Only paths returned as `removable` by `scripts/garage sidecars` (aligned with `## Foreign sidecars` in [references/harness-features.md](./references/harness-features.md)) may be removed by `--remove`.

## Forge assumptions (`--forge` axis)

A foreign feature usually fails loudly when a harness rejects an unknown tool or parameter. A **forge assumption** fails silently: `gh` runs against the wrong host or auth, `#123` renders on GitLab as an issue instead of a merge request, and "pull request" runs with the wrong vocabulary. Because nothing refuses those lines, forge `none`s carry an inline stop-marker in step 4 and every edit ends with a residual sweep in step 6.

When `--forge gitlab` is active, read [references/forge-assumptions.md](./references/forge-assumptions.md) for seeded GitHub-to-GitLab mappings and shortfall notes across seven kinds:

1. **CLI invocations** (`gh` -> `glab`)
2. **API paths and fields** (`repos/{owner}/{repo}/...`, `number` vs `iid`, `state: "open"` vs `"opened"`, `mergeable` vs `detailed_merge_status`)
3. **Vocabulary** (pull request / PR, base/head branch, checks, review, organisation)
4. **Reference syntax** (`#123` issue vs `!123` merge request, `GH-123`)
5. **Review and approval model** (`CHANGES_REQUESTED`, `CODEOWNERS`, branch protection, merge queue)
6. **CI and checks** (`.github/workflows/`, `uses:`, `needs:`, `GITHUB_*` env vars)
7. **Repository conventions and URLs** (`/-/` route separator, `.github/` templates, GitHub-only features)

Three things are never forge assumptions:
- **GitHub as the subject rather than the forge**: a skill that *reads* upstream GitHub repos (like `park-it` fetching `codeload.github.com`) is doing its job; only a skill *shipping work to* the project's forge carries the assumption.
- **Ordinary English words** that overlap with GitHub nouns ("check", "action", "workflow").
- **Names identical on both forges** (`CODEOWNERS`, `needs:`, `Closes #123`, `@username`) — the token stays, though underlying semantics are still tiered.

## 1. Inspect the skill

Read `<dir>/SKILL.md` whole. Then sweep `<dir>` for the active axis's markers so supporting reference files are inspected proportionally; read around every hit, and read any reference file whole once a hit lands in it.

- **Harness axis grep**:
  ```sh
  grep -rniE "subagent_type|readonly|isolation|run_in_background|generalPurpose|AskUserQuestion|ask_question|invoke_subagent|call_mcp_tool|grok-|gpt-|\bo3\b|claude-[a-z0-9-]+|gemini-[a-z0-9-]+|\b(sonnet|opus|haiku)\b|model:|Task (tool|subagent)|Skill tool|mcps/|~/.cursor|~/.claude|~/.codex|~/.gemini|~/.config/opencode" "<dir>"
  ```
- **Harness sidecar check** (wiring-aware for parked skills; for a local non-parked directory, pass an explicit path such as `./<dir>` so a bare name is not resolved as a parked skill; pass `--scope project` when evaluating a planned project wire not yet in `wiring.json`; pass `--ignore-wiring` when evaluating a parked skill being driven out, so active garage wiring does not retain sidecars unused at the destination):
  ```sh
  "<this-skill-base-dir>/../../scripts/garage" sidecars "<skill-or-explicit-path>" --for "<target>" [--scope user|project] [--ignore-wiring]
  ```
  Treat only rows marked `removable` as removable foreign sidecars; report rows marked `kept` as in use by an active harness.
- **Forge axis grep** (`--forge gitlab`): run the sweep command under `## Marker sweep pattern` in [references/forge-assumptions.md](./references/forge-assumptions.md), and also read for review-model or CI assumptions that use none of those literal tokens. If the skill is parked and `"<this-skill-base-dir>/../../scripts/garage" shared-files "<name>"` prints a shared directory, sweep that directory too, and only report its hits: other skills run the same files, so changing them is the user's call.

Complete this step only once `SKILL.md`, every hit file, and (when `--forge` is active) any supporting file covering review, approval, or CI have been read whole and judged against every active kind.

## 2. Tier each finding

Assign one tier per feature (not per line — one line can carry two features of different tiers):

- **`exact`**: the target harness or forge has the same capability under another name (or portable wording preserves exact semantics). Nothing is lost.
- **`approximate`**: a substitute exists with a different boundary or trade-off. State the shortfall in one sentence.
- **`none`**: nothing in the target harness or forge does that job. For `--forge`, an ambiguous reference whose target cannot be determined from surrounding text (such as a bare `#123`) also tiers as `none` rather than guessing.

## 3. Report, and stop on `--detect` or execute `--remove`

List every finding with:
- File and line number
- Current text
- Axis, kind, tier, and proposed substitute (plus the one-sentence shortfall for `approximate`, and what happens at runtime or what marker step 4 will insert for `none`)

When the harness axis is active, list unused foreign sidecars in a separate section: path, owner harness, and why it is unused for the target and active wiring.

- **On `--detect`**: stop here and state explicitly that nothing on disk changed.
- **On `--remove`**: when invoked directly, check whether git history holds each listed sidecar before deleting it:
  - **Parked skill**: run step 4's `checkpoint`. If `checkpoint` exits non-zero, stop and report the error without deleting anything. Any sidecar covered by a `not saved` line (whether because the garage is not a git repository, or because git ignores the sidecar or a parent directory) has no git history.
  - **Local non-parked directory**: for each sidecar `<path>`, check that `git -C "<dir>" ls-files --error-unmatch -- "<path>"` exits 0 and `git -C "<dir>" status --porcelain -- "<path>"` prints nothing; otherwise that sidecar has no clean committed copy in git history.

  Leave any sidecar without git history in place and report it, or delete it only after the user explicitly agrees it cannot be recovered. Then delete the remaining listed unused foreign sidecars and prune any empty parent directory they leave behind (`rm "<dir>/<path>" && rmdir "$(dirname "<dir>/<path>")" 2>/dev/null || true`), then jump to step 6. Leave `SKILL.md` and all instructions untouched.

## 4. Substitute the lines

If invoked directly on a parked skill inside `$GARAGE` (not called mid-flow by another garage skill), run `"<this-skill-base-dir>/../../scripts/garage" checkpoint "<name>"` before editing so any prior manual tweaks are preserved as their own git commit.

- Rewrite every `exact` and `approximate` feature for the target harness (`--for`) or target forge (`--forge`).
- For `--forge`, rewrite **vocabulary** and **reference syntax** wherever they appear, prose and the frontmatter `description` included — for those two kinds, the prose *is* the feature. Keep `description` on one line, and never change `name:`.
- Handle `none` by failure mode, keeping the author's line intact so `service-it`'s three-way merge continues to apply upstream edits cleanly:
  - **Loud-failing harness `none` in body/commands**: leave untouched.
  - **Misread frontmatter field** tiered `none` (for one the target ignores, write "ignores `<field>`" in place of "reads … not as …"): add a YAML comment on the line directly above it (informs readers; note in step 7 that the field remains live because loaders ignore YAML comments):
    ```yaml
    # tune-it: <target> reads `<field>` as <target behavior>, not as <source behavior>. Left as written.
    <field>: <value>
    ```
  - **Forge `none` (silent failure)**: add an agent-stopping HTML comment on the line directly above it — or, when the `none` sits inside a fenced code block, immediately above the opening fence (naming the offending line or step) instead of inside the block so YAML or shell syntax stays valid:
    ```md
    <!-- tune-it: no <forge> equivalent. Do not run this step; say so instead. -->
    ```
    HTML comments only work in Markdown. In any other file (a script, a YAML template) and inside `SKILL.md` frontmatter, write the same text as a comment of that file type (`# tune-it: no <forge> equivalent. ...`). For a script, also put the HTML marker above the instruction in the Markdown file that runs it, because the agent may never open the script. A file format without comments (JSON) gets no marker of its own: leave the file as it is and put the HTML marker above the instruction that reads or runs it.
  - **Ambiguous reference tiered `none`** (a bare `#123` or `GH-123`): the step still works once the reference is known, so use this marker in the same position:
    ```md
    <!-- tune-it: <reference> may be an issue (#) or a merge request (!) on <forge>. Ask which before using it. -->
    ```
- When one line mixes tiers, rewrite the substitutable features and handle the `none` part by the rule above (mark it for forge; leave it untouched and report it for harness).
- Leave unrelated sections and author formatting untouched.

## 5. Follow the prose

If prose surrounding a substituted line defends or explains the old setting (for example, warning against Cursor's `readonly` stripping MCP access, or explaining why a step checks GitHub's boolean `mergeable`), rewrite it to argue for what the file now says while keeping the author's point.

Drop any dead warning whose hazard cannot occur after substitution (such as `gh` rejecting an unknown `--json` field), and name every dropped warning in the report. For `--forge`, this pass covers CLI, API, review model, CI, and repository conventions (vocabulary and reference syntax were already updated in step 4). Leave unrelated prose untouched.

## 6. Verify the converted skill

Run both checks below as applicable. Except on `--remove`, if either finds a defect, return to step 4 and fix it (at most 2 passes — if ambiguity remains, stop and report it rather than guessing).

1. **Frontmatter check** (always run after edits or `--remove`; pass an explicit path such as `./<dir>` for a local non-parked directory):
   ```sh
   "<this-skill-base-dir>/../../scripts/garage" validate-skill "<skill-or-explicit-path>"
   ```
   - In default adapt mode: a validation failure is a defect to fix, so finish only when it exits 0. For any misread frontmatter field marked in step 4, confirm the `# tune-it:` comment sits directly above it inside the frontmatter block.
   - In `--remove` mode: if validation fails on pre-existing frontmatter, do **not** edit `SKILL.md` (so `--remove` leaves instructions and `state` untouched) — report the validation error to the user and continue to step 7.
   - If `validate-skill` prints `partial:` (neither PyYAML nor `ruby` is available), only basic frontmatter checks ran — note in step 7 that full YAML validation could not be completed.
2. **Residual grep sweep** (always run when instructions changed): re-run step 1's grep for every active axis over `<dir>`. Every surviving hit must be one of:
   - a `none` carrying its `<!-- tune-it:` or `# tune-it:` marker (for JSON, on the instruction that reads or runs the file), or an explicitly reported loud-failing harness `none`,
   - one of the exclusions listed above (ordinary English, unconfigured MCP server, inert frontmatter, or GitHub-as-subject), or
   - a name or value GitLab uses too (`CODEOWNERS`, issue `#123`, the `mergeable` value of `detailed_merge_status`, `merge_commit_sha`).

   Any other surviving hit is an incomplete pass — return to step 4.

## 7. Report

Summarize:
- Active axes/targets (`--for` and/or `--forge`) and mode (`adapt`, `--detect`, or `--remove`).
- Changes per file, the one-sentence shortfall of every `approximate` substitution, any prose dropped as dead, and every `none` (including still-live misread frontmatter fields and placed `<!-- tune-it:` stop-markers).
- **Hollow-conversion check**: compare every `none` against the core job promised by `SKILL.md`'s `description`. If a `none` sits on that core job, state explicitly that the skill reads converted on paper while the main job it exists to do will not run.
- Sidecars removed (on `--remove`) or kept because an active harness uses them.
- Forge hits in a shared directory, which stay as written: the converted skill still runs those files.
- If invoked directly on a parked skill in `$GARAGE` (not called mid-flow by another garage skill): when instructions changed, update the skill's entry in `provenance.json` to set `"state": "forked"` (an `"authored"` skill stays `"authored"`) and, if `--forge <forge>` ran, record `"forge": "<forge>"` whatever the state, and update `shellPointers` from `scripts/garage shell-pointers "<name>"`, while preserving all other fields (leave `"state"` as it is on `--remove`), and create a checkpoint commit:
  - `"<this-skill-base-dir>/../../scripts/garage" commit "tune: <name> for <target-summary>"` (for example, `portable`, `gitlab`, or `codex+gitlab`), or
  - `"<this-skill-base-dir>/../../scripts/garage" commit "tune: remove unused sidecars from <name>" --path "skills/<name>"` on `--remove`, only when at least one sidecar was actually deleted.
- Remind the user that static adaptation does not prove the skill works end-to-end — test it against real work.
