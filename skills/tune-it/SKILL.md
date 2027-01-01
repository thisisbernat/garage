---
name: tune-it
argument-hint: "[skill-or-dir] [--for claude|codex|antigravity|opencode|portable] [--detect | --remove]"
description: "Tune a skill written for one agent harness so it runs cleanly in Claude Code, Codex, Antigravity, OpenCode, or portably across all four: detect and substitute foreign agent parameters, model identifiers, tool names, MCP access conventions, misread frontmatter fields, and state paths, or remove unused foreign sidecars. Use when a skill fails or misfires in your current harness, when inspecting a parked skill for harness assumptions, or when asked to adapt, port, claudify, or tune a skill."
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
  - `--remove`: delete only foreign sidecar files that are unused by the target harness(es) and by any active wiring of the skill. Leaves foreign features untouched and leaves a parked skill's `state` unchanged.

`tune-it` never asks for confirmation on its own: when called by `park-it` or `service-it`, the caller holds the gate; when invoked directly by the user, the invocation is the gate.

## What counts as a foreign feature

Read [references/harness-features.md](./references/harness-features.md) for the full catalogue across six kinds:

1. **Agent-invocation parameters** (e.g., `subagent_type`, `readonly`, `run_in_background`, `isolation`, `effort`)
2. **Model identifiers** (e.g., `claude-fable-...`, `grok-...`, `gpt-...`, `gemini-...`, `sonnet`/`opus`/`haiku`)
3. **Tool names** (e.g., `Task` tool, `Agent` tool, `AskUserQuestion`, `ask_question`, `Skill` tool, harness-specific file/shell tools)
4. **MCP server discovery patterns** (e.g., Cursor's `mcps/` directory vs `mcp__<server>__<tool>` vs `call_mcp_tool` / `list_resources`)
5. **Frontmatter fields** that the target harness acts on with a different meaning than the source harness
6. **Hook, slash-command, and state-path conventions** (e.g., `~/.cursor/projects/...`, `~/.claude/projects/...`, `~/.codex/...`, `~/.gemini/config/...`)

The kinds are the rule and `references/harness-features.md` is the lookup table. If you spot a foreign feature not yet listed in a section, judge it against the target harness and include it in your report.

Three things are **never** foreign features:
- **Ordinary English words** that resemble a product name (e.g., "cursor location" in a text editor).
- **An MCP server that merely isn't configured on this machine** (leave it; the skill itself handles missing servers).
- **An inert frontmatter field** that the target harness ignores without side effects (report it as inert and leave it alone so upstream metadata survives).

## What counts as a foreign sidecar (harness-aware!)

A **foreign sidecar** is a whole file inside the skill directory that only another harness reads — for example `agents/openai.yaml` (used by Codex's skill picker).

Because `garage` supports Claude Code, Codex, Antigravity, and OpenCode together:
- A sidecar is **foreign ONLY if neither `--for` nor any active wiring of the skill uses the harness that reads it**.
- Never flag `agents/openai.yaml` as removable when `--for codex`, `--for portable`, or when the skill is wired into Codex (`~/.agents/skills/` or `<project>/.agents/skills/`).
- Only paths listed under `## Foreign sidecars` in [references/harness-features.md](./references/harness-features.md) may be removed by `--remove`.

## 1. Inspect the skill

Read `<dir>/SKILL.md` whole. Then sweep the rest of `<dir>` for common harness markers so supporting reference files are inspected proportionally:

```sh
grep -rniE "subagent_type|readonly|generalPurpose|AskUserQuestion|ask_question|invoke_subagent|call_mcp_tool|grok-|gpt-|claude-[a-z0-9-]+|gemini-[a-z0-9-]+|model:|Task (tool|subagent)|Skill tool|mcps/|~/.cursor|~/.claude|~/.codex|~/.gemini|~/.config/opencode" "<dir>"
```

Read around every hit, and read any reference file whole once a hit lands in it. Evaluate every finding against all six kinds for the chosen `--for` target.

Check for sidecars listed in [references/harness-features.md](./references/harness-features.md):

```sh
SIDECARS_FILE="<this-skill-base-dir>/references/harness-features.md"
sed -n '/^## Foreign sidecars/,/^## /s/^| `\([^`]*\)` | \([^|]*\) |.*/\1\t\2/p' "$SIDECARS_FILE" |
  while IFS=$(printf '\t') read -r p owner; do
    if [ -e "<dir>/$p" ]; then printf '%s\t%s\n' "$p" "$owner"; fi
  done
```

Filter out any sidecar whose owner harness is active in `--for` or in the skill's wiring.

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

If invoked directly on a parked skill inside `$GARAGE` (not called mid-flow by `park-it` or `service-it`), run `python3 "<this-skill-base-dir>/../../scripts/garage.py" checkpoint "<name>"` before editing so any prior manual tweaks are preserved as their own git commit.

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

Verify the skill still loads cleanly after edits:

```sh
python3 -c '
import sys
lines = open(sys.argv[1], encoding="utf-8").read().splitlines()
assert lines and lines[0].strip() == "---" and "---" in lines[1:], "Missing YAML frontmatter delimiters"
' "<dir>/SKILL.md"
grep -n "^name:" "<dir>/SKILL.md"
```

If `ruby` with `yaml` or `python3` with `yaml` is available, parse the YAML frontmatter strictly to confirm valid YAML syntax. Confirm `name:` still equals the skill directory name. For any misread frontmatter field marked in step 4, confirm the `# tune-it:` comment sits directly above it inside the frontmatter block.

## 7. Report

Summarize:
- Target harness (`claude`, `codex`, `antigravity`, `opencode`, or `portable`) and mode (`adapt`, `--detect`, or `--remove`).
- Changes made per file, shortfalls of any `approximate` substitutions, any prose dropped as dead, and any `none` features (including still-live misread frontmatter fields).
- Sidecars removed (on `--remove`) or left intact because an active harness uses them.
- If invoked directly on a parked skill in `$GARAGE` (not mid-flow inside `park-it` or `service-it`): when instructions changed, set `"state"` to `"forked"` in `provenance.json` for third-party skills while preserving `"state": "authored"` for authored skills (on `--remove`, leave `"state"` unchanged), and create a checkpoint commit (`python3 "<this-skill-base-dir>/../../scripts/garage.py" commit "tune: <name> for <target>"`, or `"tune: remove unused sidecars from <name>"` on `--remove`).
- Remind the user that passing static adaptation does not prove the skill works end-to-end — test it against real work.
