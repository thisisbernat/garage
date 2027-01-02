# garage

A local workshop for parking, wiring, and maintaining third-party and locally authored agent skills across **Claude Code**, **Codex**, **Antigravity**, and **OpenCode**.

`garage` installs as a native plugin in all four harnesses and gives you seven workflows (`garage:*`) to park, wire, service, rebadge, tune, unpark, and drive out skills from one git-tracked local garage (`~/.garage`) exposed via symlinks at user or project scope.

## Installation

### Claude Code

Install directly from this repository's marketplace:

```text
/plugin install garage --marketplace thisisbernat/garage
```

Or via the CLI:

```sh
claude plugin marketplace add thisisbernat/garage
claude plugin install garage@garage-marketplace
```

### Codex

Add this repository as a Codex plugin marketplace and install the plugin:

```sh
codex plugin marketplace add thisisbernat/garage
codex plugin add garage@garage-marketplace
```

### Antigravity

Install the plugin directly with `agy`:

```sh
agy plugin install https://github.com/thisisbernat/garage
```

(Or clone the repository and run `agy plugin install ./garage`.)

### OpenCode

Install via `opencode plugin add`:

```sh
opencode plugin add git+https://github.com/thisisbernat/garage.git
```

Or add a local checkout to `opencode.json`:

```json
{
  "$schema": "https://opencode.ai/config.json",
  "plugins": ["/path/to/garage"]
}
```

OpenCode registers all seven workflows under `garage:*` as both skills and slash commands.

## Skills included

| Skill | What it does |
| --- | --- |
| `garage:park-it` | Park a third-party skill whole at a pinned commit with its license, adopt a local skill from a path or harness directory (without losing the original or its duplicates), or package a skill drafted in chat; check for shared files, foreign features, stale names, missing companions and broken shell pointers (and for forge assumptions when the skill is headed for a GitLab project or you ask), commit a git checkpoint, and symlink it into Claude Code, Codex, Antigravity, or OpenCode (user-level or project-scoped). |
| `garage:wire-it` | Inspect active symlinks (and spot broken ones), wire an already-parked skill into other projects or harnesses, remove specific symlinks without unparking, move links between user and project scope, or prune/repair stale links. |
| `garage:service-it` | Catch up one parked skill (or `--all`) with upstream using three-way `git merge-file` so local edits survive, checkpointing pending local tweaks first, servicing shared-file groups together, and recomputing `tracked`/`forked` state. |
| `garage:rebadge-it` | Rename a parked skill inside `~/.garage`, update its `name:` frontmatter, repoint all user and project symlinks, and offer to rewrite mentions in other parked skills. |
| `garage:unpark-it` | Unwire a parked skill from a single harness/project or remove it completely from `~/.garage`, safely unlinking symlinks and pruning unused licenses and shared directories. |
| `garage:tune-it` | Detect and adapt harness-specific features (agent parameters, models, tools, MCP conventions, frontmatter fields, state paths) for `claude`, `codex`, `antigravity`, `opencode`, or `portable` use; adapt GitHub forge assumptions for GitLab (`--forge gitlab`); or remove unused foreign sidecars (`--remove`). |
| `garage:drive-it-out` | Drive a settled parked skill out of `~/.garage` into a permanent plugin, project skills folder, or user skills folder — bundling its license and shared files, fixing shell pointers, and cleaning up the garage. |

## How it works

1. **Always stored in `~/.garage`** (overridable via `GARAGE_HOME`), initialized as a git repo by default with `provenance.json`, `licenses/`, and `skills/` tracked cleanly in git and machine-local symlinks kept in gitignored `wiring.json`.
2. **Wired via symlinks** wherever you want to try a skill (and easily updated anytime with `garage:wire-it`):
   - **User-level**: `~/.claude/skills/<name>` (Claude Code), `~/.agents/skills/<name>` (Codex), `~/.gemini/config/skills/<name>` (Antigravity), `~/.config/opencode/skills/<name>` (OpenCode).
   - **Project-scoped**: `<project>/.claude/skills/<name>` (Claude Code), `<project>/.agents/skills/<name>` (Codex & Antigravity), `<project>/.opencode/skills/<name>` (OpenCode), with optional `.git/info/exclude` entries so trial symlinks stay untracked.
3. **Tracks your evolution automatically**: every park, manual edit checkpoint, service, tune, rebadge, unpark, and drive-out records a clean git commit in `~/.garage` — so you can diff experiments, revert mistakes, or push `~/.garage` to a private remote to sync across machines.

See [GLOSSARY.md](GLOSSARY.md) for the domain vocabulary and [docs/garage.md](docs/garage.md) for the full design, provenance schema, license handling, and shared-file rules.

## Requirements

- `uv` 0.4.19 or later (recommended — works with any Python, no system `python3` needed; install with `curl -LsSf https://astral.sh/uv/install.sh | sh`) **or** `python3` (Python 3.9+ standard library only)
- `git` and `curl` (for resolving pins, fetching upstream skills, and three-way merges)

## Developing and validating

Running the validation script requires `python3` (3.9+) to check `scripts/garage` and `scripts/garage.py`, execute isolated end-to-end smoke tests (via `uv`, `python3` fallback, and direct Python), and validate manifests with whichever of `claude`, `codex`, `agy`, and `opencode` are installed locally:

```sh
./scripts/validate.sh
```
