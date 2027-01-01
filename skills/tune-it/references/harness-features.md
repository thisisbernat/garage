# Harness feature catalogue

Reference mappings used by `tune-it` when adapting a skill for **Claude Code** (`claude`), **Codex** (`codex`), **Antigravity** (`antigravity`), **OpenCode** (`opencode`), or **portable** cross-harness use (`portable`).

Tiers:
- `exact` — substituted cleanly with no behavioral loss.
- `approximate` — substituted, and report the shortfall to the user.
- `none` — left as written and reported (and marked with `# tune-it:` above the line if it is a misread frontmatter field).

## Agent-invocation parameters

| Foreign | Source | Claude Code | Codex | Antigravity | OpenCode | Portable | Tier |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `subagent_type: generalPurpose` | Cursor | `subagent_type: general-purpose` | general subagent (`spawn_agent`) | `invoke_subagent` with `TypeName: self` | `task` tool with `subagent_type: general` | "spawn a general-purpose subagent" | exact |
| `readonly: true` | Cursor | `subagent_type: Explore` | read-only subagent | `invoke_subagent` with `TypeName: research` | `task` tool with `subagent_type: explore` | "spawn a read-only research subagent" | approximate |
| `readonly: false` | Cursor | drop the line (`general-purpose` keeps full tools) | drop the line | drop the line (`self` keeps full tools) | drop the line (`general` keeps full tools) | drop the line | exact |
| `isolation: worktree` | Claude Code | native (`isolation: worktree`) | `--worktree` / isolated workspace | `Workspace: branch` or `share` | separate git worktree / workspace | "run in an isolated workspace/worktree if supported" | approximate |
| `run_in_background: true` | Claude Code | native | async subagent | native (default for `invoke_subagent`) | background subagent/task | "run asynchronously in the background" | exact |

Notes on approximate boundaries:
- Claude Code's `Explore` keeps shell access (`Bash`) and MCP access, and drops `Agent` (no nested fan-out).
- Antigravity's `research` runs in a read-only sandbox with no network access and no write tools.
- OpenCode's `explore` agent is read-only according to configured agent permissions.

## Model identifiers

| Foreign | Source | Claude Code | Codex | Antigravity | OpenCode | Portable | Tier |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `claude-*-sonnet*` / `sonnet` | Any | `sonnet` | omit / default model | `inherit` (or `flash` for fast tasks) | `provider/model` or omit (configured default) | omit hardcoded model pin | exact (Claude) / approximate (other) |
| `claude-fable-*` / `fable` | Any | `fable` | omit / high-reasoning model | `pro` | `provider/model` or omit | omit hardcoded model pin | exact (Claude) / approximate (other) |
| `claude-*-opus*` / `opus` | Any | `opus` | omit / high-reasoning model | `pro` | `provider/model` or omit | omit hardcoded model pin | exact (Claude) / approximate (other) |
| `claude-*-haiku*` / `haiku` | Any | `haiku` | omit / fast model | `flash` or `flash_lite` | `small_model` or omit | omit hardcoded model pin | exact (Claude) / approximate (other) |
| `grok-*` / `o3` / `gpt-*` / `gemini-*` | Other provider | `sonnet` or `opus` (by tier) | native OpenAI model or omit | `inherit` / `pro` / `flash` (by tier) | `provider/model` or omit | omit hardcoded model pin | approximate |

Cross-provider model substitutions are always `approximate` because cost, latency, and capability tiers do not map 1:1.

## Tool names

| Foreign | Source | Claude Code | Codex | Antigravity | OpenCode | Portable | Tier |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `Task` tool / "spawn a Task subagent" | Cursor | `Agent` tool | subagent tool (`spawn_agent`) | `invoke_subagent` | `task` tool | "subagent tool" | exact |
| `AskUserQuestion` | Claude Code | native | ask the user directly in chat | `ask_question` | `question` tool (or directly in chat) | "ask the user (with your question tool if available, or directly in chat)" | exact (Claude/Antigravity/OpenCode) / approximate (Codex) |
| `ask_question` | Antigravity | `AskUserQuestion` | ask the user directly in chat | native | `question` tool (or directly in chat) | "ask the user (with your question tool if available, or directly in chat)" | exact (Claude/Antigravity/OpenCode) / approximate (Codex) |
| `Skill` tool | Claude Code | native | read and follow the skill's `SKILL.md` | read and follow the skill's `SKILL.md` | `skill` tool (or read `SKILL.md`) | "load and follow the skill's `SKILL.md`" | approximate |
| `Bash` / `run_command` / `shell` | Any | `Bash` | shell command tool | `run_command` | `bash` | "run in the shell" | exact |
| `Read` / `Edit` / `Write` | Claude Code | native | file read/edit tools | `read_file` / `edit_file` / `write_file` | `read` / `edit` / `write` | "read/edit/write the file" | exact |

## MCP server discovery

| Foreign | Source | Claude Code | Codex | Antigravity | OpenCode | Portable | Tier |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `mcps/` directory / available-tools map | Cursor | inspect `mcp__<server>__<tool>` tools in scope | inspect configured MCP tools in scope | inspect declared MCP servers and `call_mcp_tool` / `list_resources` | inspect connected MCP tools in scope | "inspect the MCP tools currently connected in this session" | approximate |

Approximate because an on-disk config directory lists configured servers while session tools reflect currently connected servers. A missing MCP server is never a foreign feature; leave it alone.

## Frontmatter fields

Core Agent Skills fields shared identically across Claude Code, Codex, Antigravity, and OpenCode:
- `name`, `description` (required everywhere)
- `license`, `compatibility`, `metadata` (accepted/inert metadata everywhere)

Harness-specific frontmatter behavior:

- **Claude Code**: acts on `name`, `description`, `when_to_use`, `argument-hint`, `arguments`, `disable-model-invocation`, `user-invocable`, `allowed-tools`, `disallowed-tools`, `model`, `effort`, `context`, `agent`, `background`, `hooks`, `paths`, `shell`.
- **OpenCode**: acts on `name`, `description`, and `disable-model-invocation`; ignores Claude-only execution fields (`context`, `agent`, `hooks`, `paths`, `allowed-tools`, etc.).
- **Codex**: acts on `name` and `description` (plus `agents/openai.yaml`, where `policy.allow_implicit_invocation: false` is an `approximate` substitute for `disable-model-invocation: true`); ignores Claude-only execution fields (`context`, `agent`, `hooks`, `paths`, `disable-model-invocation`).
- **Antigravity**: acts on `name` and `description`; has no implicit-invocation switch and ignores Claude-only execution fields (`context`, `agent`, `hooks`, `paths`, `disable-model-invocation`).

When a skill relies on a Claude-only safety or isolation field (such as `context: fork` outside Claude Code, or `disable-model-invocation: true` on Antigravity or `portable`), tier it as `approximate` (where a substitute such as Codex's `agents/openai.yaml` exists: add it, and keep the field as written) or `none`, and warn clearly unless reinforced in the description and body instructions.

## Hook, slash-command, and state-path conventions

| Foreign | Source | Claude Code | Codex | Antigravity | OpenCode | Portable | Tier |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `~/.cursor/projects/<slug>/agent-transcripts/<uuid>/<uuid>.jsonl` | Cursor | `~/.claude/projects/<slug>/<uuid>.jsonl` | `~/.codex/sessions/...` | `<appDataDir>/brain/<conversation-id>/.system_generated/logs/transcript.jsonl` | `~/.local/share/opencode/opencode.db` (`opencode session`) | harness transcript location | approximate |
| `~/.claude/skills/` (as sole skill root) | Claude Code | `~/.claude/skills/` | `~/.agents/skills/` | `~/.gemini/config/skills/` | `~/.config/opencode/skills/` (also scans `~/.agents/skills/` and `~/.claude/skills/`) | user skill root for active harness | approximate |
| `.claude/skills/` (project skill root) | Claude Code | `.claude/skills/` | `.agents/skills/` | `.agents/skills/` | `.opencode/skills/` (also scans `.agents/skills/` and `.claude/skills/`) | `.claude/skills/`, `.agents/skills/`, or `.opencode/skills/` | approximate |

## Foreign sidecars

Whole files inside a skill directory that only one harness reads. `scripts/garage.py sidecars` and `scripts/garage.py skill-state` enforce this same list (`KNOWN_SIDECARS`): `tune-it --remove` deletes only rows whose owner harness is not targeted by `--for` and not wired in `wiring.json`, and `service-it` keeps removed sidecars from flipping a skill to `forked`.

| Path | Source |
| --- | --- |
| `agents/openai.yaml` | codex |
