# AGENTS.md

`garage` is a cross-harness plugin (`garage:*`) for **Claude Code**, **Codex**, **Antigravity**, and **OpenCode**.

- Before writing or editing docs, skills, or CLI help text, read `GLOSSARY.md` for canonical domain vocabulary and `_Avoid_` synonym lists.
- Before changing provenance fields, license handling, shared-file rules, or skill workflows, read `docs/garage.md`.

## Invariants

- **Keep all 6 manifests in sync:** `version`, `description`, plugin name (`garage`), and marketplace name (`garage-marketplace`) must stay aligned across these files (`scripts/validate.sh` checks JSON validity, not cross-manifest alignment):
  - `package.json` (OpenCode / npm — also update `"files"` when adding runtime files or directories)
  - `plugin.json` (Antigravity)
  - `.claude-plugin/plugin.json` & `.claude-plugin/marketplace.json` (Claude Code)
  - `.codex-plugin/plugin.json` & `.agents/plugins/marketplace.json` (Codex)
- **POSIX `sh` hybrid runner in `scripts/garage`:** prefers `uv run --no-config --no-project --no-cache --script` (`uv >= 0.4.19`), falls back to `python3 >= 3.9`, or prints the `curl` install command for `uv`. Avoid here-documents (some shells require a writable temp dir).
- **Python 3.9+ stdlib only in `scripts/garage.py`:** must run with zero external dependencies via `uv run --script`, `python3`, and macOS system `/usr/bin/python3` (3.9). Keep PEP 723 inline script metadata (`requires-python = ">=3.9"`, `dependencies = []`), use `from __future__ import annotations`, and stay off Python 3.10+ runtime features (`match`/`case`, runtime `X | Y` unions).
- **Keep foreign sidecars in one canonical list:** keep `KNOWN_SIDECARS` in `scripts/garage.py` aligned with `## Foreign sidecars` in `skills/tune-it/references/harness-features.md`.
- **Skill frontmatter & portability:**
  - `skills/<name>/SKILL.md` must set `name: <name>` matching its directory name.
  - Keep frontmatter fields single-line `key: value` (no multiline YAML scalars) because `opencode/index.mjs` uses a minimal line-based frontmatter parser.
  - Keep skill instructions harness-agnostic: reference the helper via `<this-skill-base-dir>/../../scripts/garage` rather than single-harness variables (such as `$CLAUDE_SKILL_DIR`), because each harness supplies its own base-directory resolution.
  - If adding, removing, or renaming a skill, update the expected `garage:*` sets in `scripts/validate.sh`, `README.md`, and `docs/garage.md`.
- **Store & terminology boundaries:**
  - Store portable skill metadata in git-tracked `provenance.json`; store machine-local symlinks in gitignored `wiring.json`, and the ones a prune dropped in gitignored `pruned.json`.
  - Use the vocabulary in `GLOSSARY.md` throughout prose; its `_Avoid_` synonyms (such as `graduate`, `claudify`, `port`, `uninstall`) belong only inside `Use when` trigger clauses of skill descriptions.
  - Never record credentials or access tokens in `provenance.json`.

## Testing & verification

- **Never touch the real `~/.garage` or user harness directories** during manual or automated tests. Always isolate with temporary `HOME` and `GARAGE_HOME` environment variables.
- Run `./scripts/validate.sh` after any change to `scripts/garage`, `scripts/garage.py`, `skills/`, `opencode/index.mjs`, or manifests; fix any failure it reports and re-run until it exits 0.
