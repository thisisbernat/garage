# AGENTS.md

`garage` is a cross-harness plugin (`garage:*`) for **Claude Code**, **Codex**, **Antigravity**, and **OpenCode**. See `README.md` for user-facing usage, `GLOSSARY.md` for domain vocabulary, and `docs/garage.md` for store layout, provenance schema, and workflow design.

## Repository layout

- `GLOSSARY.md` — canonical domain vocabulary and `_Avoid_` synonym lists for all garage concepts.
- `skills/<name>/SKILL.md` — the seven `garage:*` workflow skills (plus `skills/tune-it/references/harness-features.md`).
- `scripts/garage` — POSIX `sh` hybrid runner invoked by the skills (prefers `uv run --no-config --no-project --no-cache --script`, falls back to `python3 >= 3.9`, or prints the `curl` install command for `uv`).
- `scripts/garage.py` — PEP 723 Python helper CLI executed by `scripts/garage`.
- `opencode/index.mjs` — OpenCode ESM plugin entrypoint that discovers `skills/*/SKILL.md` and registers `garage:*` skills and slash commands.
- `scripts/validate.sh` — syntax checks, manifest checks, isolated smoke tests, and live harness validation.
- Plugin & marketplace manifests:
  - `package.json` (OpenCode / npm)
  - `plugin.json` (Antigravity)
  - `.claude-plugin/plugin.json` & `.claude-plugin/marketplace.json` (Claude Code)
  - `.codex-plugin/plugin.json` & `.agents/plugins/marketplace.json` (Codex)

## Invariants

- **Keep all 6 manifests in sync:** version, description, plugin name (`garage`), and marketplace name (`garage-marketplace`) must stay aligned across the manifests above. Update `package.json`'s `"files"` allowlist if adding new runtime directories or files needed by OpenCode.
- **Python 3.9+ stdlib only in `scripts/garage.py`:** must run with zero external dependencies via `uv run --script`, `python3`, and macOS system `/usr/bin/python3` (3.9). Keep PEP 723 inline script metadata (`requires-python = ">=3.9"`, `dependencies = []`) and avoid Python 3.10+ runtime features (e.g., `match`/`case`, runtime `X | Y` outside postponed annotations).
- **Skill frontmatter & portability:**
  - `skills/<name>/SKILL.md` must set `name: <name>` matching its directory name.
  - Keep frontmatter fields single-line `key: value` (no multiline YAML scalars) because `opencode/index.mjs` uses a minimal line-based frontmatter parser.
  - Keep skill instructions harness-agnostic: reference the helper via `<this-skill-base-dir>/../../scripts/garage` and avoid hardcoding paths or variables specific to a single harness.
  - If adding, removing, or renaming a skill, also update the expected `garage:*` sets in `scripts/validate.sh`, `README.md`, and `docs/garage.md`.
- **Store & terminology boundaries:**
  - Portable skill metadata belongs in git-tracked `provenance.json`; machine-local symlinks belong in gitignored `wiring.json`.
  - Follow the vocabulary in `GLOSSARY.md` (and avoid its `_Avoid_` synonyms in prose, e.g., use `wire`/`unwire`/`wiring.json` not `mount`, and `drive out` not `graduate` outside `Use when` trigger clauses).
  - Never record credentials or access tokens in `provenance.json`.

## Testing & verification

- **Never touch the real `~/.garage` or user harness directories** during manual or automated tests. Always isolate with temporary `HOME` and `GARAGE_HOME` environment variables.
- Run `./scripts/validate.sh` after any change to `scripts/garage`, `scripts/garage.py`, `skills/`, `opencode/index.mjs`, or manifests.
