# How garage works

`garage` is a cross-harness plugin for **Claude Code**, **Codex**, **Antigravity**, and **OpenCode** that lets you park, wire, maintain, and drive out both third-party and locally authored agent skills from one local garage. See [GLOSSARY.md](../GLOSSARY.md) for the canonical definitions of the terms used below.

## One canonical store, wired by symlink

Parked skills always live inside one local directory — `~/.garage` by default, or `$GARAGE_HOME` when set:

```text
~/.garage/
├── .git/                        # Git history tracking every park, edit, service, tune, and rebadge
├── .gitignore                   # Ignores wiring.json, .DS_Store, *.tmp.*
├── provenance.json              # Portable record of every parked skill and sharedFiles (git-tracked)
├── wiring.json                  # Machine-local symlink wiring across harnesses/projects (gitignored)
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

## Tracked, forked, and authored

Every parked skill is in one of three states in `provenance.json`:

- **`tracked`**: third-party skill carrying no local edits to its instructions.
- **`forked`**: third-party skill carrying local edits to its instructions.
- **`authored`**: skill owned by you — either packaged from a conversation draft or adopted from a local directory — with no upstream pin and no forced upstream license. Authored skills can live permanently in `~/.garage` (synced via git) or be driven out later into a project or plugin repo.

Three garage-owned differences do **not** fork a third-party skill:

1. **Where it sits**: flattened to `~/.garage/skills/<name>/`.
2. **What it is called**: renamed at park time or later via `rebadge-it` (updating the directory and `name:` frontmatter together).
3. **Removed foreign sidecars**: deleting a harness-specific sidecar file (such as `agents/openai.yaml` when Codex is not wired) is not an edit to the instructions.

Adapting instructions with `tune-it` or rewriting mentions of a rebadged sibling marks third-party skills `forked` while keeping `authored` skills `authored`. `service-it` skips `authored` skills quietly on `--all`, and always merges third-party skills three ways (`git merge-file`) against the recorded base `sha` so local edits survive upstream updates.

### Adopting local skills safely

When `park-it` adopts an existing local skill (by filesystem path or by bare skill name searched across user and current-project harness directories), `scripts/garage.py inspect-local` inspects the candidate before anything is touched:

- **Authored vs. third-party**: skills kept in harness directories, or in folders without a remote, default to `authored`. Plugin caches, clones of a single skill, and checkouts with a remote (including ones a harness directory only links to) ask whether to adopt as `authored` or pin as third-party.
- **All or nothing**: `garage.py adopt` copies the whole skill into the garage without its `.git`, or parks nothing if any file cannot be read.
- **Pre-delete guardrails**: never follows or deletes a symlink's target silently; warns if the original is git-tracked (since deleting dirties that repo and `.git/info/exclude` cannot hide tracked deletions); and commits the copy into `~/.garage` before removing any approved original.
- **Sibling harness duplicates**: scans other harness skill directories for same-name copies or symlinks, offering to replace byte-identical copies and symlinks-to-original with garage symlinks while warning and leaving differing copies untouched.

## Git tracking and portable provenance

`garage.py init` initializes `~/.garage` as a git repository by default (opt out with `garage.py init --no-git`).

- **Machine-local wiring stays out of git**: symlink paths live in `~/.garage/wiring.json`, which is listed in `~/.garage/.gitignore`. Adding, moving, or removing links with `garage:wire-it` never dirties your git history, and you can safely push `~/.garage` to a private remote to sync or back up your parked skills across machines.
- **Automatic checkpoint commits**: each garage workflow creates a clean commit (`park:`, `service:`, `tune:`, `rebadge:`, `unpark:`, `drive-out:`). When parking a skill that also gets tuned, the raw upstream copy is committed first and the adaptation second so you can always inspect the exact diff.
- **Manual edits are never lost**: before `service-it` or `tune-it` mutates a skill, or `unpark-it` or `drive-it-out` deletes one, `garage.py checkpoint <skill>` snapshots any uncommitted local edits into their own `edit:` commit first. It prints a `not saved` line for each file git ignores, and `unpark-it` asks before deleting those. Inspect any skill's evolution with `garage.py history <skill>` or `git -C ~/.garage log`.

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
- Authored skills omit `url`/`path`/`ref`/`sha` and `license` (unless explicitly present), record `"state": "authored"` and `takenAt`, and optionally carry an `origin` note (such as where a local skill was adopted from).
- Third-party skills copied from unfetchable sources (gists, snippets, local directories) store `origin` in prose instead of `url`/`path`/`ref`/`sha`.
- Credentials or access tokens in marketplace URLs are never written into `provenance.json`.
- `companionsMissing` records sibling skills named in the body that are not parked in the garage. An empty array means checked and clean; an absent field means unchecked.
- `shellPointers` records relative script paths passed to a shell (`python3 scripts/foo.py`, `./run.sh`) that resolve against the user's current working directory instead of the skill directory. The garage reports them rather than silently rewriting upstream bugs.

## Licenses travel with the copy

`park-it` walks upward from the skill's upstream path to the repository root to find the nearest license file (supporting repositories that license per plugin as well as root-licensed repos) and stores it under `~/.garage/licenses/<owner>-<repo>/...`.

Repositories without a license file are recorded as `"license": "unstated"`, alongside `licenseDeclared` and `licenseDeclaredIn` when a license is mentioned in `README.md`, `package.json`, or `SKILL.md` frontmatter without a license file. When `drive-it-out` drives a skill out, the license file is copied directly into the driven-out skill directory.

## Shared files and sharing groups

Some upstream repositories place shared files outside individual skill directories (for example, `scripts/` beside `skills/`), reached by `{baseDir}/../../scripts/...`.

- `scripts/garage.py shared-files` derives escaping `../` pointers and verifies they stay inside the garage, were not shifted by flattening, and do not collide with another upstream.
- Shared directories are fetched whole into `~/.garage/<shared-dir>/` and tracked once under `sharedFiles[<url>]` with their own `state`.
- Servicing any member of a sharing group services every member and the shared directory together so instructions and scripts stay on the same commit.
- Note on symlinks: harnesses that do not canonicalize symlinked skill paths may resolve `../..` relative to the symlink's parent directory rather than `~/.garage/`. `park-it` calls this out whenever shared files are present.

## Cross-harness adaptation and sidecars

`tune-it` generalizes harness adaptation across Claude Code, Codex, Antigravity, and OpenCode (as well as a `portable` target when a skill is wired into multiple harnesses). It checks six kinds of foreign features — agent parameters, model identifiers, tool names, MCP discovery patterns, misread frontmatter fields, and state paths — and tiers each as `exact`, `approximate` (reporting the shortfall), or `none`.

Sidecars like `agents/openai.yaml` are handled with awareness of all active wiring: `tune-it --remove` never removes a Codex sidecar while Codex is targeted or wired.

## Driving a skill out of the garage

When a parked skill proves useful enough to keep permanently, `drive-it-out` moves it out into a target plugin, a project's committed skills directory, or a user's permanent skills directory. It cuts the copy loose from upstream, bundles the license file and any shared files inside the driven-out skill, fixes `shellPointers`, tunes it for the target harness(es), updates callers if requested, and cleans up the garage copy, symlinks, and any unused licenses or shared directories.
