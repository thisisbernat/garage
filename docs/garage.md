# How garage works

`garage` is a cross-harness plugin for **Claude Code**, **Codex**, **Antigravity**, and **OpenCode** that lets you try out third-party agent skills safely from one local garage. See [GLOSSARY.md](../GLOSSARY.md) for the canonical definitions of the terms used below.

## Contents

- [One canonical store, wired by symlink](#one-canonical-store-wired-by-symlink)
- [Tracked and forked](#tracked-and-forked)
- [Git tracking and portable provenance](#git-tracking-and-portable-provenance)
- [Pinned provenance](#pinned-provenance)
- [Licenses travel with the copy](#licenses-travel-with-the-copy)
- [Shared files and sharing groups](#shared-files-and-sharing-groups)
- [Cross-harness adaptation, forge adaptation, and sidecars](#cross-harness-adaptation-forge-adaptation-and-sidecars)
- [Driving a skill out of the garage](#driving-a-skill-out-of-the-garage)

## One canonical store, wired by symlink

Parked skills always live inside one local directory — `~/.garage` by default, or `$GARAGE_HOME` when set:

```text
~/.garage/
├── .git/                        # Git history tracking every park, edit, service, tune, and rebadge
├── .gitignore                   # Ignores wiring.json, pruned.json, .DS_Store, *.tmp.*
├── provenance.json              # Portable record of every parked skill and sharedFiles (git-tracked)
├── wiring.json                  # Machine-local symlink wiring across harnesses/projects (gitignored)
├── pruned.json                  # Links dropped by a prune rather than unwired (gitignored)
├── licenses/                    # Upstream license notices keyed by <owner>-<repo>/<optional-path>
│   └── <owner>-<repo>/LICENSE
├── skills/                      # Flat parked skills (upstream taxonomy buckets dropped)
│   └── <name>/
│       └── SKILL.md
└── <shared-dir>/                # Shared directories (e.g., scripts/) reached via ../.. pointers
```

Nothing is copied into harness directories while you are trying it out. Instead, `park-it` (and `wire-it` anytime afterwards) exposes a parked skill to whichever harness and scope you choose via **symlinks**:

| Harness | User-level wire | Project-scoped wire |
| --- | --- | --- |
| Claude Code | `~/.claude/skills/<name>` | `<project>/.claude/skills/<name>` |
| Codex | `~/.agents/skills/<name>` | `<project>/.agents/skills/<name>` |
| Antigravity | `~/.gemini/config/skills/<name>` | `<project>/.agents/skills/<name>` |
| OpenCode | `~/.config/opencode/skills/<name>` | `<project>/.opencode/skills/<name>` |

Because Codex and Antigravity share `<project>/.agents/skills/<name>` at project scope, a single symlink serves both (and OpenCode also scans `~/.agents/skills/`, `~/.claude/skills/`, `.agents/skills/`, and `.claude/skills/`). When wiring into a git repository, `park-it` and `wire-it` can also add the symlink's relative path to `<project>/.git/info/exclude` so trial skills never dirty `git status` or risk committing a home-directory symlink.

## Tracked and forked

Every parked skill is in one of two states in `provenance.json`:

- **`tracked`**: carries no local edits to its instructions.
- **`forked`**: carries local edits to its instructions.

Three garage-owned differences do **not** fork a skill:

1. **Where it sits**: flattened to `~/.garage/skills/<name>/`.
2. **What it is called**: renamed at park time or later via `rebadge-it` (updating the directory and `name:` frontmatter together).
3. **Removed foreign sidecars**: deleting a harness-specific sidecar file (such as `agents/openai.yaml` when Codex is not wired) is not an edit to the instructions.

Adapting instructions with `tune-it` or rewriting mentions of a rebadged sibling edits the instructions, so either marks the skill `forked`. `service-it` always merges three ways (`git merge-file`) against the recorded base `sha` so local edits survive upstream updates, and recomputes `state` before each merge.

## Git tracking and portable provenance

`scripts/garage init` initializes `~/.garage` as a git repository by default (opt out with `scripts/garage init --no-git`).

- **Machine-local wiring stays out of git**: symlink paths live in `~/.garage/wiring.json`, which is listed in `~/.garage/.gitignore`. Adding, moving, or removing links with `garage:wire-it` never dirties your git history, and you can safely push `~/.garage` to a private remote to sync or back up your parked skills across machines.
- **Prunes are told apart from unwires**: `unwire --prune` lists the links it drops in `pruned.json`, also gitignored, until they are wired again or unwired explicitly. Rebadging carries those records to the new name. Tools that sync wiring across machines can then tell "this link is stale here" from "remove this link"; a link listed in both files is wired. An explicit `unwire` also removes a pruned link that is back on disk, for example because its project was restored.
- **Automatic checkpoint commits**: each garage workflow creates a clean commit (`park:`, `service:`, `tune:`, `rebadge:`, `unpark:`, `drive-out:`). When parking a skill that also gets tuned, the raw upstream copy is committed first and the adaptation second so you can always inspect the exact diff.
- **Manual edits are never lost**: before `service-it` or `tune-it` mutates a skill, `scripts/garage checkpoint <skill>` commits any uncommitted local edits into their own `edit:` commit first. Inspect any skill's evolution with `scripts/garage history <skill>` or `git -C ~/.garage log`.

## Pinned provenance

Each entry in `~/.garage/provenance.json` records:

```json
{
  "domain-modeling": {
    "url": "https://github.com/mattpocock/skills",
    "path": "skills/engineering/domain-modeling",
    "ref": "main",
    "sha": "6fd947921b935b7e1e69293a200400f0fdd5c15f",
    "license": "MIT",
    "licensePath": "mattpocock-skills/LICENSE",
    "state": "tracked",
    "takenAt": "2026-12-08",
    "companionsMissing": [],
    "shellPointers": []
  }
}
```

- `sha` is always a commit SHA (for annotated tags, the peeled `refs/tags/<tag>^{}` commit) and serves as the three-way merge base for `service-it`.
- Skills copied from unfetchable sources (gists, snippets, local directories) store `origin` in prose instead of `url`/`path`/`ref`/`sha`.
- Credentials or access tokens in marketplace URLs are never written into `provenance.json`.
- `companionsMissing` records sibling skills named in the body that are not parked in the garage. An empty array means checked and clean; an absent field means unchecked.
- `shellPointers` records relative script paths passed to a shell (`python3 scripts/foo.py`, `uv run scripts/foo.py`, `./run.sh`) that resolve against the user's current working directory instead of the skill directory. The garage reports them rather than silently rewriting upstream bugs.
- Optional `forge` (for example, `"gitlab"`) is recorded when a parked skill is adapted with `tune-it --forge`, so `service-it` keeps checking new upstream arrivals for forge assumptions even on user-scoped skills with no `none` markers. `scripts/garage` refuses any other value, keeps the recorded one when a later `provenance-set` leaves it out (`"forge": null` clears it), and shows it in `scripts/garage list`.

## Licenses travel with the copy

`park-it` walks upward from the skill's upstream path to the repository root to find the nearest license file (supporting repositories that license per plugin as well as root-licensed repos) and stores it under `~/.garage/licenses/<owner>-<repo>/...`.

Repositories without a license file are recorded as `"license": "unstated"`, alongside `licenseDeclared` and `licenseDeclaredIn` when a license is mentioned in `README.md`, `package.json`, or `SKILL.md` frontmatter without a license file. When `drive-it-out` drives a skill out, the license file is copied directly into the driven-out skill directory.

## Shared files and sharing groups

Some upstream repositories place shared files outside individual skill directories (for example, `scripts/` beside `skills/`), reached by `{baseDir}/../../scripts/...`.

- `scripts/garage shared-files` derives escaping `../` pointers and verifies they stay inside the garage, were not shifted by flattening, and do not collide with another upstream.
- Shared directories are fetched whole into `~/.garage/<shared-dir>/` and tracked once under `sharedFiles[<url>]` with their own `state`:
  ```json
  {
    "path": "scripts",
    "ref": "main",
    "sha": "6fd947921b935b7e1e69293a200400f0fdd5c15f",
    "state": "tracked"
  }
  ```
  (`path` is the upstream repo-relative directory whose leaf name matches `~/.garage/<shared-dir>/`; `scripts/garage find-mentions` uses `path` to locate shared directories.)
- Servicing any member of a sharing group services every member and the shared directory together so instructions and scripts stay on the same commit.
- Note on symlinks: harnesses that do not canonicalize symlinked skill paths may resolve `../..` relative to the symlink's parent directory rather than `~/.garage/`. `park-it` calls this out whenever shared files are present.

## Cross-harness adaptation, forge adaptation, and sidecars

`tune-it` adapts parked skills across two independent axes:

- **Harness axis (`--for`)**: targets Claude Code, Codex, Antigravity, OpenCode, or `portable` use across six kinds of **Foreign features** (agent parameters, model identifiers, tool names, MCP discovery patterns, misread frontmatter fields, and state paths), tiering each as `exact`, `approximate` (reporting the shortfall), or `none`.
- **Forge axis (`--forge gitlab`)**: opt-in adaptation for **Forge assumptions** across seven kinds (CLI invocations, API paths and fields, vocabulary, reference syntax, review and approval model, CI and checks, and repository conventions and URLs) backed by `skills/tune-it/references/forge-assumptions.md`. Because forge assumptions fail silently rather than being rejected by a harness, every forge `none` leaves the unsupported fragment intact for `service-it`'s three-way merge (rewriting any substitutable features on a mixed-tier line) and places an agent-stopping `<!-- tune-it: ... -->` HTML comment directly above it — or immediately above the opening fence when inside a fenced code block, in the file's own comment syntax outside Markdown, as a YAML `#` comment inside `SKILL.md` frontmatter, and, for a format without comments such as JSON, above the instruction that reads or runs the file.

Every edit pass checks frontmatter delimiters and `name:` (with strict YAML parsing when Python's `yaml` or Ruby is available), runs a residual grep sweep to confirm no unconverted markers slipped through, and flags a hollow conversion whenever a `none` sits on the core job promised by the skill's `description`. Sidecars like `agents/openai.yaml` are handled with awareness of all active wiring: `tune-it --remove` never removes a Codex sidecar while Codex is targeted or wired.

## Driving a skill out of the garage

When a parked skill proves useful enough to keep permanently, `drive-it-out` moves it out into a target plugin, a project's committed skills directory, or a user's permanent skills directory. It cuts the copy loose from upstream, bundles the license file and any shared files inside the driven-out skill, fixes `shellPointers`, tunes it for the target harness(es), updates callers if requested, and cleans up the garage copy, symlinks, and any unused licenses or shared directories.
