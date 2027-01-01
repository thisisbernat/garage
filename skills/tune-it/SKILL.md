---
name: tune-it
argument-hint: "[skill-or-dir] [--for claude|codex|antigravity|opencode|portable] [--detect | --remove]"
description: "Tunes a skill for Claude Code, Codex, Antigravity, OpenCode, or portable use, or removes unused foreign sidecars. Use when a skill misfires in a harness, or asked to adapt, port, claudify, or tune a skill."
---

# Tune it for your harness

A skill written for one harness often carries that harness's tooling inside its instructions: Cursor's `subagent_type: generalPurpose` or `readonly: true`, Claude Code's `AskUserQuestion` or `model: sonnet`, hardcoded provider models, or frontmatter fields that another harness acts on differently.

`tune-it` adapts a skill to a target harness — or makes it portable across Claude Code, Codex, Antigravity, and OpenCode — while touching nothing else in the author's instructions.

## Target and modes

- **Target skill**: a parked skill name (resolved to `$GARAGE/skills/<name>`) or any directory holding a `SKILL.md`.
- **`--for <target>`**: one of `claude`, `codex`, `antigravity`, `opencode`, or `portable`.
  - If omitted: check the skill's recorded wiring via `python3 "<this-skill-base-dir>/../../scripts/garage.py" wires "<name>" --json` (if parked). If wired into multiple harnesses, default to `portable`; if wired into one harness, default to that harness; otherwise default to the harness currently running this session.
- **Modes**:
  - Default: adapt foreign features in place (exact & approximate tiers), follow affected prose, mark unsubstitutable misread frontmatter fields, and validate frontmatter.
  - `--detect`: report every finding and foreign sidecar without modifying any file.
  - `--remove`: delete only foreign sidecar files that are unused by the target harness(es) and by any active wiring of the skill. Leaves foreign features untouched and leaves a parked skill `tracked`.

`tune-it` never asks for confirmation on its own: when called mid-flow by another garage skill (`park-it`, `service-it`, or `drive-it-out`), the caller owns the gate, git checkpoints, and provenance updates; when invoked directly by the user, the invocation itself is the gate.

## What counts as a foreign feature

Read [references/harness-features.md](./references/harness-features.md) for the full catalogue across six kinds:

1. **Agent-invocation parameters** (e.g., `subagent_type`, `readonly`, `run_in_background`, `isolation`, `effort`)
2. **Model identifiers** (e.g., `grok-...`, `gpt-...`, `o3`, `gemini-...`, `claude-...`, `sonnet`/`opus`/`haiku`)
3. **Tool names** (e.g., `Task` tool, `Agent` tool, `AskUserQuestion`, `ask_question`, `Skill` tool, harness-specific file/shell tools)
4. **MCP server discovery patterns** (e.g., Cursor's `mcps/` directory vs `mcp__<server>__<tool>` vs `call_mcp_tool` / `list_resources`)
5. **Frontmatter fields** that the target harness acts on with a different meaning than the source harness
6. **Hook, slash-command, and state-path conventions** (e.g., `~/.cursor/projects/...`, `~/.claude/projects/...`, `~/.codex/...`, `~/.gemini/config/...`)

The kinds are the rule and `references/harness-features.md` is the lookup table. If you spot a foreign feature not yet listed in a section, judge it against the target harness and include it in your report.

Three things are **never** foreign features:
- **Ordinary English words** that resemble a product name (e.g., "cursor location" in a text editor).
- **An MCP server that merely isn't configured on this machine** (leave it; the skill itself handles missing servers).
- **An inert frontmatter field** that the target harness ignores without side effects (report it as inert and leave it alone so upstream metadata survives).

## What counts as a foreign sidecar

A **foreign sidecar** is a whole file inside the skill directory that only another harness reads — for example `agents/openai.yaml` (used by Codex).

Because `garage` supports Claude Code, Codex, Antigravity, and OpenCode together:
- A sidecar is foreign only when neither `--for` nor any active wiring of the skill uses the harness that reads it.
- Keep `agents/openai.yaml` whenever `--for codex`, `--for portable`, the skill is wired into Codex (`~/.agents/skills/` or `<project>/.agents/skills/`), or a project-scoped Antigravity wire is planned (project-scoped Antigravity shares `<project>/.agents/skills/` with Codex).
- Only paths returned as `removable` by `scripts/garage.py sidecars` (aligned with `## Foreign sidecars` in [references/harness-features.md](./references/harness-features.md)) may be removed by `--remove`.

## 1. Inspect the skill

Read `<dir>/SKILL.md` whole. Then run a triage sweep across supporting reference files in `<dir>` for common harness markers (this grep is a triage pass for sibling files, not an exhaustive detector — read any file whole once a hit lands in it):

```sh
grep -rniE "subagent_type|readonly|isolation|run_in_background|generalPurpose|AskUserQuestion|ask_question|invoke_subagent|call_mcp_tool|grok-|gpt-|\bo3\b|claude-[a-z0-9-]+|gemini-[a-z0-9-]+|\b(sonnet|opus|haiku)\b|model:|Task (tool|subagent)|Skill tool|mcps/|~/.cursor|~/.claude|~/.codex|~/.gemini|~/.config/opencode" "<dir>"
```

Evaluate every finding against all six kinds in [references/harness-features.md](./references/harness-features.md) for the chosen `--for` target.

Check for foreign sidecars (wiring-aware for parked skills; for a local non-parked directory, pass an explicit path such as `./<dir>` so a bare name is not resolved as a parked skill; pass `--scope project` when evaluating a planned project wire not yet in `wiring.json`):

```sh
python3 "<this-skill-base-dir>/../../scripts/garage.py" sidecars "<skill-or-explicit-path>" --for "<target>" [--scope user|project]
```

Treat only rows marked `removable` as removable foreign sidecars; report rows marked `kept` as in use by an active harness.

## 2. Tier each finding

Assign one of three tiers per feature (not per line — one line can carry two features of different tiers):

- **`exact`**: The target harness has an equivalent feature under another name (or portable wording preserves the exact semantics). Nothing is lost.
- **`approximate`**: A substitute exists with a different boundary or trade-off. State the shortfall in one sentence.
- **`none`**: Nothing in the target harness does that job.

## 3. Report, and stop on `--detect` or execute `--remove`

List every finding with:
- File and line number
- Original text
- Kind, tier, and proposed substitute (plus the shortfall for `approximate`, or what happens at runtime for `none`)

Then list foreign sidecars in a separate section: path, owner harness, and why it is unused for the target.

- **On `--detect`**: stop here and state explicitly that nothing on disk was changed.
- **On `--remove`**: delete only the listed unused foreign sidecars and prune any empty parent directory they leave behind (`rm "<dir>/<path>" && rmdir "$(dirname "<dir>/<path>")" 2>/dev/null || true`), then jump to step 6. Do not modify `SKILL.md` or any instructions.

## 4. Substitute the lines

If invoked directly on a parked skill inside `$GARAGE` (not called mid-flow by another garage skill), run `python3 "<this-skill-base-dir>/../../scripts/garage.py" checkpoint "<name>"` before editing so any prior manual tweaks are preserved as their own git commit.

- Rewrite every `exact` and `approximate` feature for the target harness (or neutral cross-harness phrasing when `--for portable`).
- Leave `none` features untouched in prose/commands.
- For a **misread frontmatter field** tiered `none` (a field the target harness acts on differently from what the author intended), leave the field line intact for clean three-way merges and add a comment on the line directly above it:
  ```yaml
  # tune-it: <target> reads `<field>` as <target behavior>, not as <source behavior>. Left as written.
  <field>: <value>
  ```
- Touch nothing else: do not reformat unrelated sections, descriptions, or author conventions.

## 5. Follow the prose

If prose immediately surrounding a substituted line defends or explains the old harness setting (for example, warning against Cursor's `readonly` mode stripping MCP access when the substituted option preserves MCP), update that prose to match what the file now says — or drop a dead warning whose hazard cannot occur in the target harness, noting the drop in the report. Leave unrelated prose untouched.

## 6. Validate frontmatter

Verify the skill still loads cleanly after edits (pass an explicit path such as `./<dir>` for a local non-parked directory):

```sh
python3 "<this-skill-base-dir>/../../scripts/garage.py" validate-skill "<skill-or-explicit-path>"
```

- In default adapt mode: if validation fails, return to step 4, fix the frontmatter issue, and re-run until it exits 0. For any misread frontmatter field marked in step 4, confirm the `# tune-it:` comment sits directly above it inside the frontmatter block.
- In `--remove` mode: if validation fails on pre-existing frontmatter, do **not** edit `SKILL.md` (so `--remove` leaves instructions untouched and the skill `tracked`) — report the validation error to the user and continue to step 7.
- If `validate-skill` prints `partial:` (neither PyYAML nor `ruby` is available), only basic frontmatter checks ran — note in step 7 that full YAML validation could not be completed.

## 7. Report

Report:
- Target harness (`claude`, `codex`, `antigravity`, `opencode`, or `portable`) and mode (`adapt`, `--detect`, or `--remove`).
- Changes made per file, shortfalls of any `approximate` substitutions, any prose dropped as dead, and any `none` features (including still-live misread frontmatter fields).
- Sidecars removed (on `--remove`) or left intact because an active harness uses them.
- If invoked directly on a parked skill in `$GARAGE` (not called mid-flow by another garage skill): update `"state"` to `"forked"` in `provenance.json` when instructions changed (leave `"tracked"` on `--remove`), and create a checkpoint commit (`python3 "<this-skill-base-dir>/../../scripts/garage.py" commit "tune: <name> for <target>"`, or `"tune: remove unused sidecars from <name>"` on `--remove`).
- Remind the user that passing static adaptation does not prove the skill works end-to-end — test it against real work.
