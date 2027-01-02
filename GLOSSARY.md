# Garage

A cross-harness plugin (`garage:*`) for **Claude Code**, **Codex**, **Antigravity**, and **OpenCode** that holds third-party and locally authored skills in one local, git-tracked garage (`~/.garage`) and exposes them to your harnesses via symlinks so they can be tried, maintained, updated, adapted, or driven out.

## Contents

- [Store & wiring](#store--wiring)
- [Parked skills & provenance](#parked-skills--provenance)
- [Adaptation & lifecycle](#adaptation--lifecycle)
- [Workflow mechanics](#workflow-mechanics)

## Language

### Store & wiring

**Garage**:
The canonical local directory (`~/.garage` by default, or `$GARAGE_HOME` when set) holding `skills/`, `licenses/`, git-tracked `provenance.json`, gitignored `wiring.json` and `pruned.json`, and any shared directories. Initialized as a git repository by default so every park, manual edit, service, tune, rebadge, unpark, and drive-out is recorded in history.
_Avoid_: skill cache, local registry, plugin store

**Harness**:
An agent runtime that discovers and loads skills: Claude Code (`claude`), Codex (`codex`), Antigravity (`antigravity`), or OpenCode (`opencode`). Each harness reads its own user-level and project-scoped skill directories and acts on its own subset of tools, models, and frontmatter fields.
_Avoid_: client, IDE, agent platform

**Scope**:
Where a wire exposes a parked skill: `user` scope makes it available in every project for the chosen harness(es) (`~/.claude/skills/`, `~/.agents/skills/`, `~/.gemini/config/skills/`, `~/.config/opencode/skills/`), while `project` scope exposes it only inside one project directory (`<project>/.claude/skills/`, `<project>/.agents/skills/`, `<project>/.opencode/skills/`), with an option to hide the symlink via `<project>/.git/info/exclude`.
_Avoid_: level, target dir, visibility

**Wire**:
A symlink from a harness's user-level or project-scoped skill directory to `$GARAGE/skills/<name>`, and the act of creating or updating one (`garage:wire-it`, `scripts/garage wire`). Nothing is copied into harness directories while a skill is parked.
_Avoid_: mount, install, link copy

**Unwire**:
Remove one or more symlinks pointing to a parked skill (and any matching `.git/info/exclude` lines) while leaving the skill parked in `$GARAGE/skills/` and tracked in `provenance.json`. Distinct from a prune (`unwire --prune`), which drops only links that are missing or dangling and records them in `pruned.json`, and from **Unpark**, which deletes the parked skill from the garage altogether.
_Avoid_: unmount, uninstall, remove skill

**Wiring**:
The machine-local record in gitignored `$GARAGE/wiring.json` listing every symlink path and scope currently exposing each parked skill. Kept out of git so adding, moving, or pruning symlinks never dirties the garage's history or leaks host-specific paths when syncing the garage across machines. Links dropped by `unwire --prune` are listed beside it in gitignored `pruned.json`, so a stale link can be told apart from an unwired one.
_Avoid_: mounts, `mounts.json`, link table

**Provenance**:
The portable, git-tracked record in `$GARAGE/provenance.json` storing each parked skill's **Pin** (or `origin` string), license metadata, `state`, optional `forge`, `takenAt`, `companionsMissing`, `shellPointers`, and any `sharedFiles` records. Never stores machine-local symlink paths, credentials, or access tokens.
_Avoid_: manifest, lockfile, metadata file

**Checkpoint**:
A git commit in the garage repository that records a workflow action (`park:`, `service:`, `tune:`, `rebadge:`, `unpark:`, `drive-out:`) or commits uncommitted local tweaks (`edit:`) via `scripts/garage checkpoint` before `service-it` or `tune-it` mutates a skill, or `unpark-it` or `drive-it-out` deletes one. Keeping raw upstream copies and local adaptations in separate commits makes diffs and reverts clean.
_Avoid_: backup commit, autosave, snapshot

### Parked skills & provenance

**Parked skill**:
A skill stored in `$GARAGE/skills/<name>/` and reaching harnesses only through **Wiring**. A third-party parked skill carries its upstream license in `$GARAGE/licenses/` and is **Tracked** or **Forked**; a user-owned parked skill is **Authored** and may live in the **Garage** permanently or be driven out later. See [docs/garage.md](docs/garage.md).
_Avoid_: vendored skill, borrowed skill, garage skill

**Authored**:
The state of a **Parked skill** owned by the user — packaged from a conversation draft or adopted from a local directory — with no upstream **Pin** and no forced upstream license. **Tune** and **Rebadge** preserve `authored`, **Service** skips it, and **Drive out** moves it into a permanent home when it belongs in a project or plugin.
_Avoid_: own skill, personal skill, custom skill, local-only

**Tracked**:
The state of a parked skill carrying no local edits to its instructions. Where it sits, what it is called, and which unused foreign sidecars it drops belong to the garage rather than upstream — so flattening it out of an upstream bucket, rebadging it, and removing a foreign sidecar all leave it `tracked`. `Tracked` therefore does not mean byte-identical to upstream, and `service-it` recomputes the state on every run against the recorded base `sha`.
_Avoid_: original, unmodified, verbatim, pristine

**Forked**:
The state of a parked skill carrying local edits to its instructions — whether made by hand, by `tune-it` adapting **Foreign features** or **Forge assumptions**, or by rewriting stale names. Upstream stays a source rather than history: `service-it` merges upstream updates three ways (`git merge-file`) with the recorded `sha` as the merge base so local work survives. A `sharedFiles` record carries its own `tracked`/`forked` state independently of the skills that use it.
_Avoid_: modified, adapted, adopted, diverged

**Pin**:
The four upstream coordinates — `url`, `path`, `ref`, and `sha` — recorded on a parked skill, enough to fetch that exact directory again later. `sha` is always a commit SHA (for annotated tags, the peeled `refs/tags/<tag>^{}` commit) and is the commit last reconciled against, serving as the three-way merge base for `service-it`. A skill copied from somewhere with no repository behind it has no pin and carries an `origin` string in prose instead, so `service-it` can neither update it nor check its state.
_Avoid_: coordinate, upstream reference, version lock

**Stale name**:
A mention, in a parked skill or shared file, of the name another parked skill had upstream before the garage rebadged it, so the invocation reaches nothing even though the intended skill is parked. It is not a missing **Companion**, since parking the old name would bring in a second copy of a skill already here, and the fix is rewriting the mention rather than fetching anything. Rewriting one edits the file's instructions and marks the edited skill (or `sharedFiles` record) `forked`. It is derived from entries whose key differs from the last segment of `path` rather than stored.
_Avoid_: dangling reference, stale reference, broken mention

**Companion**:
Another skill that a parked skill's body routes work to. When that skill is not present in `$GARAGE/skills/` and is not a **Stale name** for a rebadged skill, it is recorded in `companionsMissing` (an empty list means checked and clean; an absent field means unchecked). Kept distinct from a **Foreign sidecar**, which is a file inside the skill's own directory.
_Avoid_: dependency skill, sibling file, sidecar

**Shared file**:
A file a parked skill runs that sits outside its own directory, beside `skills/` (for example, `$GARAGE/scripts/`), because several skills from the same upstream run it. Where it lands is forced rather than chosen: escaping `../` pointer arithmetic resolves to one directory and no other. Shared directories are fetched whole, tracked once under `sharedFiles[<url>]` with their own `state`, and copied inside the skill when driven out.
_Avoid_: helper, resource, shared helper

**Sharing group**:
The set of parked skills carrying the same upstream `url` whose bodies reach the shared directory recorded under `sharedFiles[<url>]`. Servicing any member of a sharing group services every member and the shared directory together so instructions and shared files stay on the same commit.
_Avoid_: skill bundle, upstream group, linked group

**Pointer**:
A relative path in a skill body to a file the agent opens itself. The harness announces the skill's base directory on load and the agent resolves against it, so a bare relative reference in prose reaches what it names. A **Shell pointer** is the other half of the pair, and which side resolves the path is what keeps them apart.
_Avoid_: link, citation

**Shell pointer**:
A relative path a skill hands to a shell to run rather than opening itself (for example `python3 scripts/audit.py`, `uv run scripts/audit.py`, or `./run.sh`), so the shell resolves it against the user's current working directory instead of the skill's own directory. An anchor on the skill's base directory (`$SKILL_DIR`, `{baseDir}`, `<skill-path>`) is what makes it resolve. `park-it` and `service-it` record unanchored ones in `shellPointers` and report them rather than silently repairing upstream bugs; `drive-it-out` fixes them when the skill becomes yours.
_Avoid_: command path, script path, unanchored path

### Adaptation & lifecycle

**Foreign feature**:
A line in a skill assuming a harness other than the target: an agent-invocation parameter, model identifier, tool name, MCP discovery pattern, misread frontmatter field, or hook/slash-command/state-path convention that the target harness rejects or acts on differently. `tune-it` checks all six kinds and tiers each substitute as `exact`, `approximate` (stating the shortfall), or `none`. Ordinary English words, an MCP server that is merely not connected, and an inert frontmatter field the target harness ignores are never foreign features, except a field the skill relies on for safety or isolation.
_Avoid_: incompatibility, harness mismatch, unsupported feature

**Forge assumption**:
A line in a skill assuming GitHub is the project's code forge when the work happens on another forge (such as GitLab), so the step runs silently against the wrong host, auth, API, reference syntax, or vocabulary. `tune-it --forge gitlab` checks seven kinds (CLI invocations, API paths and fields, vocabulary, reference syntax, review and approval model, CI and checks, and repository conventions and URLs) using [skills/tune-it/references/forge-assumptions.md](skills/tune-it/references/forge-assumptions.md). Because forge assumptions fail silently rather than being rejected by a harness, every `none` keeps its line intact for three-way merges and gains a `<!-- tune-it: ... -->` stop-marker above it (in files other than Markdown and in `SKILL.md` frontmatter, the same text in that file's comment syntax; for JSON, above the instruction that reads the file), and the run closes with a residual grep sweep. A skill reading GitHub as its subject (like `park-it`), ordinary English words, and names identical on both forges are not forge assumptions (though differing semantics behind shared names are still tiered).
_Avoid_: GitHub dependency, forge mismatch, host bug

**Foreign sidecar**:
A whole file inside a skill's directory that only another harness reads, so nothing breaks on it and nothing in the active harness uses it (`agents/openai.yaml` for Codex is the known entry). Recognized strictly by path from the table in [skills/tune-it/references/harness-features.md](skills/tune-it/references/harness-features.md), never by judgement. In `garage`, a sidecar is foreign only when neither `--for` nor any active wire in `wiring.json` uses the harness that owns it. Removing one via `tune-it --remove` is not an edit to instructions and leaves a parked skill's `state` as it is; once removed, `service-it` keeps it absent unless upstream adds a new sidecar later.
_Avoid_: companion, foreign file, provider file, harness file

**Rebadge**:
Rename a parked skill inside the garage (`garage:rebadge-it`): move `$GARAGE/skills/<skill>` to `$GARAGE/skills/<new-name>`, update `name:` in `SKILL.md` frontmatter, move its key in `provenance.json`, and repoint all recorded symlinks (and project `.git/info/exclude` entries) in `wiring.json`, carrying any `pruned.json` records to the new name. Rebadging leaves the skill's `state` as it is; rewriting mentions of the old name in other parked skills or shared files is offered separately and marks any edited entry `forked`, except an **Authored** one.
_Avoid_: move skill, alias skill

**Service**:
Catch up a third-party parked skill (and its **Sharing group**, if any) with upstream's latest commit (`garage:service-it`): checkpoint pending local edits, recompute `tracked`/`forked` state against the base `sha`, three-way merge (`git merge-file`) so local edits survive, check new arrivals for foreign features, stale names, missing companions, and shell pointers, refresh licenses, and commit the update. **Authored** skills have no upstream and are skipped cleanly.
_Avoid_: upgrade, pull, sync overwrite

**Tune**:
Adapt a skill for a target harness (`--for claude|codex|antigravity|opencode|portable`) and/or code forge (`--forge gitlab`) via `garage:tune-it`: substitute `exact` and `approximate` **Foreign features** or **Forge assumptions**, follow surrounding prose, mark silent-failure `none`s (YAML `# tune-it:` comments on misread frontmatter fields; HTML `<!-- tune-it: ... -->` stop-markers on forge `none`s), run frontmatter validation and a residual grep sweep, and flag hollow conversions when a `none` hits the core job in `description`; or remove unused **Foreign sidecars** with `--remove`. Adapting instructions marks a third-party parked skill `forked` and leaves an **Authored** one `authored`; `--remove` leaves `state` as it is.
_Avoid_: claudify, gitlabify, port, reformat

**Unpark**:
Remove a parked skill from the garage completely (`garage:unpark-it`): unwire all recorded symlinks, delete `$GARAGE/skills/<name>` and its entry in `provenance.json`, prune any license or shared directory no longer used by another parked skill, and commit the removal. Distinct from **Unwire** (which leaves the skill parked) and **Drive out** (which moves a settled skill into a permanent home).
_Avoid_: uninstall, eject, drop

**Drive out**:
Move a settled parked skill out of the garage into a permanent home — a target plugin's `skills/`, a project's committed skills directory, or a permanent user skills directory (`garage:drive-it-out`). The copy is cut loose from upstream: its entry leaves `provenance.json`, `service-it` never touches it again, its license and any shared files are copied inside the skill directory, broken **Shell pointers** are fixed, and the garage copy and symlinks are cleaned up unless a parked caller still needs them.
_Avoid_: graduate, unpark, eject

### Workflow mechanics

**Gate**:
A decision point where a skill stops and asks the user before performing a write it will not make unasked (for example, `drive-it-out` confirming destination and cleanup, `unpark-it` confirming deletion, or `park-it`/`service-it` asking before applying optional `tune-it` adaptations or stale-name rewrites). That guarded write does not happen until the user approves. When `tune-it` is called mid-flow by another garage skill, the caller holds the gate so the user is asked once; when invoked directly, the invocation itself is the gate.
_Avoid_: confirmation dialog, confirmation prompt, checkpoint, are-you-sure

**Pass**:
One inspection over a skill or set of skills — such as `tune-it --detect`, `find-mentions`, or `shell-pointers`. In `park-it` and `service-it`, only a pass that found something is put to the user at a **Gate**; a pass that came back clean is named in the report instead.
_Avoid_: scan stage, audit phase
