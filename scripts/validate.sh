#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
GARAGE_PY="$ROOT/scripts/garage.py"

echo "==> Checking Python syntax"
python3 -B -c 'import ast, sys; ast.parse(open(sys.argv[1], encoding="utf-8").read(), filename=sys.argv[1])' "$GARAGE_PY"
if [ -x /usr/bin/python3 ]; then
  /usr/bin/python3 -B -c 'import ast, sys; ast.parse(open(sys.argv[1], encoding="utf-8").read(), filename=sys.argv[1])' "$GARAGE_PY"
  echo "  ok: syntax valid on python3 and /usr/bin/python3"
else
  echo "  ok: syntax valid on python3"
fi

echo "==> Checking JSON manifests"
for f in \
  "$ROOT/package.json" \
  "$ROOT/plugin.json" \
  "$ROOT/.claude-plugin/plugin.json" \
  "$ROOT/.claude-plugin/marketplace.json" \
  "$ROOT/.codex-plugin/plugin.json" \
  "$ROOT/.agents/plugins/marketplace.json"; do
  python3 -c 'import json, sys; json.load(open(sys.argv[1], encoding="utf-8"))' "$f"
  echo "  ok: ${f#"$ROOT"/}"
done

echo "==> Checking skill frontmatter and directory name alignment"
for skill_dir in "$ROOT"/skills/*; do
  [ -d "$skill_dir" ] || continue
  dir_name="$(basename "$skill_dir")"
  skill_md="$skill_dir/SKILL.md"
  [ -f "$skill_md" ] || { echo "Missing $skill_md" >&2; exit 1; }
  fm_name="$(awk 'NR==1 && /^---$/ {in_fm=1; next} in_fm && /^---$/ {exit} in_fm && /^name:/ {sub(/^name:[ \t]*/, ""); print; exit}' "$skill_md")"
  if [ "$fm_name" != "$dir_name" ]; then
    echo "Mismatch in $skill_md: name='$fm_name' != dir='$dir_name'" >&2
    exit 1
  fi
  echo "  ok: skills/$dir_name"
done

run_smoke_tests() {
  local py_bin="$1"
  local label="$2"
  local tmp_dir
  tmp_dir="$(mktemp -d)"

  local fake_home="$tmp_dir/home"
  local fake_garage="$tmp_dir/garage"
  local fake_project="$tmp_dir/project"
  mkdir -p "$fake_home" "$fake_project"
  git -C "$fake_project" init -q

  (
    export HOME="$fake_home"
    export GARAGE_HOME="$fake_garage"

    "$py_bin" "$GARAGE_PY" init >/dev/null
    [ -f "$fake_garage/provenance.json" ]
    [ -f "$fake_garage/wiring.json" ]
    [ -d "$fake_garage/.git" ]
    grep -q "^wiring.json$" "$fake_garage/.gitignore"

    mkdir -p "$fake_garage/skills/alpha" "$fake_garage/skills/beta" "$fake_garage/scripts"
    cat > "$fake_garage/skills/alpha/SKILL.md" <<'EOF'
---
name: alpha
description: "Alpha test skill."
---

Run `python3 scripts/audit.py` or `{baseDir}/../../scripts/helper.sh`.
Also call `/old-beta` when needed.
EOF

    cat > "$fake_garage/skills/beta/SKILL.md" <<'EOF'
---
name: beta
description: "Beta test skill."
---

See `alpha` and `/alpha` for details.
EOF

    echo '#!/bin/sh' > "$fake_garage/scripts/helper.sh"

    cat <<'EOF' | "$py_bin" "$GARAGE_PY" provenance-set alpha
{
  "url": "https://github.com/example/skills",
  "path": "skills/alpha",
  "ref": "main",
  "sha": "1111111111111111111111111111111111111111",
  "license": "MIT",
  "licensePath": "example-skills/LICENSE",
  "state": "tracked",
  "takenAt": "2026-12-08",
  "companionsMissing": [],
  "shellPointers": []
}
EOF

    cat <<'EOF' | "$py_bin" "$GARAGE_PY" provenance-set beta
{
  "url": "https://github.com/example/skills",
  "path": "skills/old-beta",
  "ref": "main",
  "sha": "1111111111111111111111111111111111111111",
  "license": "MIT",
  "licensePath": "example-skills/LICENSE",
  "state": "tracked",
  "takenAt": "2026-12-08",
  "companionsMissing": [],
  "shellPointers": []
}
EOF

    # Test shell-pointers
    sp_out="$("$py_bin" "$GARAGE_PY" shell-pointers alpha)"
    echo "$sp_out" | grep -q "scripts/audit.py"

    # Test shared-files
    sf_out="$("$py_bin" "$GARAGE_PY" shared-files alpha)"
    echo "$sf_out" | grep -q -- "->  scripts"

    # Test stale-name detection and rewrite
    stale_out="$("$py_bin" "$GARAGE_PY" find-mentions)"
    echo "$stale_out" | grep -q "old-beta  (parked as beta)"
    echo "$stale_out" | "$py_bin" "$GARAGE_PY" rewrite-mentions
    grep -q "/beta" "$fake_garage/skills/alpha/SKILL.md"

    # Test commit + checkpoint + history + wiring.json gitignore isolation
    "$py_bin" "$GARAGE_PY" commit "park: alpha and beta" >/dev/null
    echo "local tweak" >> "$fake_garage/skills/alpha/SKILL.md"
    "$py_bin" "$GARAGE_PY" checkpoint alpha >/dev/null
    "$py_bin" "$GARAGE_PY" history alpha | grep -q "edit: local changes to alpha"

    # Test user + project wiring with --exclude (and confirm git status stays clean!)
    "$py_bin" "$GARAGE_PY" wire alpha --scope user --harness all >/dev/null
    "$py_bin" "$GARAGE_PY" wire alpha --scope project --harness all --project "$fake_project" --exclude >/dev/null
    [ -z "$(git -C "$fake_garage" status --porcelain)" ]
    "$py_bin" "$GARAGE_PY" wires alpha | grep -q "ok"
    [ -L "$fake_home/.claude/skills/alpha" ]
    [ -L "$fake_home/.agents/skills/alpha" ]
    [ -L "$fake_home/.gemini/config/skills/alpha" ]
    [ -L "$fake_home/.config/opencode/skills/alpha" ]
    [ -L "$fake_project/.claude/skills/alpha" ]
    [ -L "$fake_project/.agents/skills/alpha" ]
    [ -L "$fake_project/.opencode/skills/alpha" ]
    grep -q "^\.claude/skills/alpha$" "$fake_project/.git/info/exclude"
    grep -q "^\.agents/skills/alpha$" "$fake_project/.git/info/exclude"
    grep -q "^\.opencode/skills/alpha$" "$fake_project/.git/info/exclude"

    # Test missing-wire detection and --prune
    rm "$fake_project/.opencode/skills/alpha"
    "$py_bin" "$GARAGE_PY" wires alpha | grep -q "missing"
    "$py_bin" "$GARAGE_PY" unwire alpha --prune >/dev/null
    ! "$py_bin" "$GARAGE_PY" wires alpha | grep -q "\.opencode/skills/alpha"
    grep -q "project/\.opencode/skills/alpha" "$fake_garage/pruned.json"
    [ -z "$(git -C "$fake_garage" status --porcelain)" ]
    "$py_bin" "$GARAGE_PY" wire alpha --scope project --harness opencode --project "$fake_project" --exclude >/dev/null
    if grep -q "alpha" "$fake_garage/pruned.json"; then exit 1; fi

    # Test that unwiring a missing link explicitly doesn't count as pruning it
    rm "$fake_project/.opencode/skills/alpha"
    "$py_bin" "$GARAGE_PY" unwire alpha --path "$(cd "$fake_project" && pwd -P)/.opencode/skills/alpha" >/dev/null
    if grep -q "alpha" "$fake_garage/pruned.json"; then exit 1; fi
    "$py_bin" "$GARAGE_PY" wire alpha --scope project --harness opencode --project "$fake_project" --exclude >/dev/null

    # Test multi-target wire collision and partial failure consistency, plus explicit unwire clearing pruned.json
    rm "$fake_home/.claude/skills/alpha" "$fake_home/.agents/skills/alpha"
    "$py_bin" "$GARAGE_PY" unwire alpha --prune >/dev/null
    grep -q "\.claude/skills/alpha" "$fake_garage/pruned.json"
    grep -q "\.agents/skills/alpha" "$fake_garage/pruned.json"

    # Preflight collision rejects before mutating earlier targets
    touch "$fake_home/.agents/skills/alpha"
    if "$py_bin" "$GARAGE_PY" wire alpha --scope user --harness claude,codex >/dev/null 2>&1; then exit 1; fi
    [ -f "$fake_home/.agents/skills/alpha" ] && [ ! -L "$fake_home/.agents/skills/alpha" ]
    [ ! -e "$fake_home/.claude/skills/alpha" ] && [ ! -L "$fake_home/.claude/skills/alpha" ]
    grep -q "\.claude/skills/alpha" "$fake_garage/pruned.json"

    # Mid-loop failure persists targets already restored before failing
    rm "$fake_home/.agents/skills/alpha"
    rmdir "$fake_home/.agents/skills"
    touch "$fake_home/.agents/skills"
    if "$py_bin" "$GARAGE_PY" wire alpha --scope user --harness claude,codex >/dev/null 2>&1; then exit 1; fi
    [ -L "$fake_home/.claude/skills/alpha" ]
    "$py_bin" "$GARAGE_PY" wires alpha | grep -q "\.claude/skills/alpha"
    if grep -q "\.claude/skills/alpha" "$fake_garage/pruned.json"; then exit 1; fi
    grep -q "\.agents/skills/alpha" "$fake_garage/pruned.json"
    rm "$fake_home/.agents/skills"

    # Explicit unwire --path clears a prune record even after it left wiring.json
    "$py_bin" "$GARAGE_PY" unwire alpha --path "$fake_home/.agents/skills/alpha" >/dev/null
    if grep -q "alpha" "$fake_garage/pruned.json"; then exit 1; fi
    "$py_bin" "$GARAGE_PY" wire alpha --scope user --harness codex >/dev/null

    # Verify cmd_wire writes wiring.json before clearing pruned.json
    rm "$fake_home/.agents/skills/alpha"
    "$py_bin" "$GARAGE_PY" unwire alpha --prune >/dev/null
    "$py_bin" - "$GARAGE_PY" >/dev/null <<'PY'
import argparse, importlib.util, sys
from pathlib import Path

spec = importlib.util.spec_from_file_location("garage", sys.argv[1])
garage = importlib.util.module_from_spec(spec)
spec.loader.exec_module(garage)

seen_wiring_at_prune_update = []
orig_update_pruned = garage.update_pruned

def spy_update_pruned(skill, add, drop):
    wiring = garage.read_wiring()
    seen_wiring_at_prune_update.append([w["path"] for w in wiring.get(skill, [])])
    return orig_update_pruned(skill, add, drop)

garage.update_pruned = spy_update_pruned
garage.cmd_wire(argparse.Namespace(skill="alpha", scope="user", harness="codex", project=str(Path.cwd()), exclude=False))
assert seen_wiring_at_prune_update == [[w["path"] for w in garage.read_wiring().get("alpha", [])]]
assert any(p.endswith("/.agents/skills/alpha") for p in seen_wiring_at_prune_update[0])
assert "alpha" not in garage.read_pruned()
PY

    # Test rebadge-wires (including carrying prune records and omitting newly wired paths)
    rm "$fake_home/.agents/skills/alpha"
    "$py_bin" "$GARAGE_PY" unwire alpha --prune >/dev/null
    grep -q "\.agents/skills/alpha" "$fake_garage/pruned.json"
    "$py_bin" - "$fake_garage/pruned.json" <<'PY'
import json, sys
p = sys.argv[1]
with open(p, encoding="utf-8") as f:
    data = json.load(f)
data["alpha-two"] = ["~/.claude/skills/alpha-two", "/tmp/stale-project/.opencode/skills/alpha-two"]
with open(p, "w", encoding="utf-8") as f:
    json.dump(data, f, indent=2)
PY
    mv "$fake_garage/skills/alpha" "$fake_garage/skills/alpha-two"
    "$py_bin" "$GARAGE_PY" rebadge-wires alpha alpha-two >/dev/null
    [ ! -L "$fake_home/.claude/skills/alpha" ]
    [ -L "$fake_home/.claude/skills/alpha-two" ]
    [ -L "$fake_home/.config/opencode/skills/alpha-two" ]
    [ -L "$fake_project/.agents/skills/alpha-two" ]
    [ -L "$fake_project/.opencode/skills/alpha-two" ]
    grep -q "^\.agents/skills/alpha-two$" "$fake_project/.git/info/exclude"
    grep -q "^\.opencode/skills/alpha-two$" "$fake_project/.git/info/exclude"
    "$py_bin" - "$fake_garage/pruned.json" <<'PY'
import json, sys
with open(sys.argv[1], encoding="utf-8") as f:
    data = json.load(f)
assert "alpha" not in data, f"stale alpha key remained: {data}"
assert data.get("alpha-two") == [
    "/tmp/stale-project/.opencode/skills/alpha-two",
    "~/.agents/skills/alpha-two",
], f"unexpected alpha-two pruned entries: {data}"
PY
    "$py_bin" "$GARAGE_PY" wire alpha-two --scope user --harness codex >/dev/null
    "$py_bin" - "$fake_garage/pruned.json" <<'PY'
import json, sys
with open(sys.argv[1], encoding="utf-8") as f:
    data = json.load(f)
assert data.get("alpha-two") == [
    "/tmp/stale-project/.opencode/skills/alpha-two",
], f"rewired codex entry not cleared: {data}"
PY

    # Test unwire --all (including clearing pruned records) + provenance-delete
    rm "$fake_home/.claude/skills/alpha-two"
    "$py_bin" "$GARAGE_PY" unwire alpha-two --prune >/dev/null
    grep -q "\.claude/skills/alpha-two" "$fake_garage/pruned.json"
    "$py_bin" "$GARAGE_PY" unwire alpha-two --all >/dev/null
    if grep -q "alpha-two" "$fake_garage/pruned.json"; then exit 1; fi
    [ ! -L "$fake_home/.claude/skills/alpha-two" ]
    [ ! -L "$fake_home/.config/opencode/skills/alpha-two" ]
    [ ! -L "$fake_project/.agents/skills/alpha-two" ]
    [ ! -L "$fake_project/.opencode/skills/alpha-two" ]
    ! grep -q "alpha-two" "$fake_project/.git/info/exclude"
    "$py_bin" "$GARAGE_PY" provenance-delete alpha-two

    # Test the forge field: recorded, kept when left out, moved by a rebadge, cleared by null, limited to known forges
    echo '{"state": "forked", "forge": "gitlab"}' | "$py_bin" "$GARAGE_PY" provenance-set gamma
    echo '{"state": "forked", "takenAt": "2026-12-09"}' | "$py_bin" "$GARAGE_PY" provenance-set gamma 2>/dev/null
    grep -q '"forge": "gitlab"' "$fake_garage/provenance.json"
    grep -q '"takenAt": "2026-12-09"' "$fake_garage/provenance.json"
    "$py_bin" "$GARAGE_PY" list | grep -q "^gamma .*forge=gitlab$"
    "$py_bin" "$GARAGE_PY" rebadge-wires gamma gamma-two
    "$py_bin" "$GARAGE_PY" list | grep -q "^gamma-two .*forge=gitlab$"
    for bad in '"github"' '""' '["gitlab"]'; do
      if echo "{\"state\": \"tracked\", \"forge\": $bad}" | "$py_bin" "$GARAGE_PY" provenance-set gamma-two 2>/dev/null; then
        echo "provenance-set accepted forge $bad" >&2
        exit 1
      fi
    done
    "$py_bin" "$GARAGE_PY" list | grep -q "^gamma-two .*forked .*forge=gitlab$"
    echo '{"state": "forked", "forge": null}' | "$py_bin" "$GARAGE_PY" provenance-set gamma-two
    if grep -q '"forge"' "$fake_garage/provenance.json"; then
      echo "forge survived an explicit null" >&2
      exit 1
    fi
  )
  rm -rf "$tmp_dir"
  echo "  ok: smoke tests passed ($label)"
}

run_prune_record_tests() {
  local py_bin="$1"
  local label="$2"
  local tmp_dir
  tmp_dir="$(cd "$(mktemp -d)" && pwd -P)"

  local fake_home="$tmp_dir/home"
  local fake_garage="$tmp_dir/garage"
  local fake_project="$tmp_dir/project"
  mkdir -p "$fake_home" "$fake_project"
  git -C "$fake_project" init -q

  (
    export HOME="$fake_home"
    export GARAGE_HOME="$fake_garage"
    local exclude="$fake_project/.git/info/exclude"
    garage() { "$py_bin" "$GARAGE_PY" "$@"; }

    garage init >/dev/null
    mkdir -p "$fake_garage/skills/alpha"
    echo "alpha" > "$fake_garage/skills/alpha/SKILL.md"
    echo '{}' | garage provenance-set alpha
    garage commit "park: alpha" >/dev/null

    # A garage from before pruned.json ignores it from its first prune or init,
    # and commits that so the working tree stays clean
    for upgrade in prune init; do
      rm -f "$fake_garage/pruned.json"
      printf 'wiring.json\n.DS_Store\n*.tmp.*\n' > "$fake_garage/.gitignore"
      git -C "$fake_garage" -c user.name=t -c user.email=t@t commit -qm "old .gitignore" -- .gitignore
      echo "pending" >> "$fake_garage/skills/alpha/SKILL.md"
      if [ "$upgrade" = prune ]; then
        garage wire alpha --scope user --harness claude >/dev/null
        rm "$fake_home/.claude/skills/alpha"
        garage unwire alpha --prune >/dev/null
        [ -f "$fake_garage/pruned.json" ]
      else
        garage init >/dev/null
      fi
      git -C "$fake_garage" check-ignore -q pruned.json
      [ "$(git -C "$fake_garage" status --porcelain)" = " M skills/alpha/SKILL.md" ]
      garage checkpoint alpha >/dev/null
    done

    # init --no-git adds the entry but never commits
    printf 'wiring.json\n.DS_Store\n*.tmp.*\n' > "$fake_garage/.gitignore"
    git -C "$fake_garage" -c user.name=t -c user.email=t@t commit -qm "old .gitignore" -- .gitignore
    local head
    head="$(git -C "$fake_garage" rev-parse HEAD)"
    garage init --no-git >/dev/null
    grep -q "^pruned.json$" "$fake_garage/.gitignore"
    [ "$(git -C "$fake_garage" rev-parse HEAD)" = "$head" ]
    garage commit "update .gitignore" >/dev/null

    # An edit of the user's to .gitignore is left for them to commit
    printf 'wiring.json\n' > "$fake_garage/.gitignore"
    garage init >/dev/null
    grep -q "^pruned.json$" "$fake_garage/.gitignore"
    [ "$(git -C "$fake_garage" status --porcelain)" = " M .gitignore" ]
    garage commit "edit: .gitignore" >/dev/null

    # Unwiring a pruned link whose project came back removes the link too, not only the record
    for flag in --all --path; do
      garage wire alpha --scope project --harness claude --project "$fake_project" --exclude >/dev/null
      mv "$fake_project" "$fake_project-away"
      garage unwire alpha --prune >/dev/null
      mv "$fake_project-away" "$fake_project"
      grep -q "project/.claude/skills/alpha" "$fake_garage/pruned.json"
      if [ "$flag" = --all ]; then
        garage unwire alpha --all >/dev/null
      else
        garage unwire alpha --path "$fake_project/.claude/skills/alpha" >/dev/null
      fi
      [ ! -L "$fake_project/.claude/skills/alpha" ]
      if grep -q "alpha" "$exclude" "$fake_garage/pruned.json"; then exit 1; fi
    done

    # but a link the user has since put there stays, even one to a skill of the same name
    mkdir -p "$tmp_dir/elsewhere/alpha"
    garage wire alpha --scope user --harness claude >/dev/null
    rm "$fake_home/.claude/skills/alpha"
    garage unwire alpha --prune >/dev/null
    ln -s "$tmp_dir/elsewhere/alpha" "$fake_home/.claude/skills/alpha"
    garage unwire alpha --all >/dev/null 2>&1
    [ "$(readlink "$fake_home/.claude/skills/alpha")" = "$tmp_dir/elsewhere/alpha" ]
    if grep -q "alpha" "$fake_garage/pruned.json"; then exit 1; fi
    rm "$fake_home/.claude/skills/alpha"

    # An unwire that fails midway records what it removed, so a later prune can't claim it,
    # and keeps the link whose exclude entry it couldn't remove, so a retry clears both
    garage wire alpha --scope user --harness claude >/dev/null
    garage wire alpha --scope project --harness claude,codex --project "$fake_project" --exclude >/dev/null
    cp "$exclude" "$tmp_dir/exclude"
    printf '\377\n' >> "$exclude"
    if garage unwire alpha --all >/dev/null 2>&1; then exit 1; fi
    [ ! -L "$fake_home/.claude/skills/alpha" ]
    [ -L "$fake_project/.claude/skills/alpha" ]
    cp "$tmp_dir/exclude" "$exclude"
    garage unwire alpha --prune >/dev/null
    if grep -q "alpha" "$fake_garage/pruned.json"; then exit 1; fi
    [ "$(garage wires alpha | grep -c " ok ")" = 2 ]
    garage unwire alpha --all >/dev/null
    [ ! -L "$fake_project/.claude/skills/alpha" ]
    [ ! -L "$fake_project/.agents/skills/alpha" ]
    if grep -q "alpha" "$exclude"; then exit 1; fi

    # A rebadge onto an occupied path changes nothing, so a later prune can't claim the moved links
    garage wire alpha --scope user --harness claude,codex >/dev/null
    touch "$fake_home/.agents/skills/beta"
    cp "$fake_garage/wiring.json" "$tmp_dir/wiring.json"
    if garage rebadge-wires alpha beta >/dev/null 2>&1; then exit 1; fi
    [ -L "$fake_home/.claude/skills/alpha" ]
    [ -L "$fake_home/.agents/skills/alpha" ]
    cmp "$tmp_dir/wiring.json" "$fake_garage/wiring.json"
    rm "$fake_home/.agents/skills/beta"

    # and one that died after moving a link can be run again
    mv "$fake_garage/skills/alpha" "$fake_garage/skills/beta"
    rm "$fake_home/.claude/skills/alpha"
    ln -s "$fake_garage/skills/beta" "$fake_home/.claude/skills/beta"
    garage rebadge-wires alpha beta >/dev/null
    [ "$(garage wires beta | grep -c " ok ")" = 2 ]
    [ "$(garage wires alpha)" = "alpha: not wired anywhere (parked in garage only)" ]
  )
  rm -rf "$tmp_dir"
  echo "  ok: prune record tests passed ($label)"
}

echo "==> Running isolated smoke tests for scripts/garage.py"
run_smoke_tests python3 "$(python3 --version)"
run_prune_record_tests python3 "$(python3 --version)"
if [ -x /usr/bin/python3 ] && [ "$(command -v python3)" != "/usr/bin/python3" ]; then
  run_smoke_tests /usr/bin/python3 "$(/usr/bin/python3 --version)"
  run_prune_record_tests /usr/bin/python3 "$(/usr/bin/python3 --version)"
fi

echo "==> Testing the forge marker sweep documented for tune-it"
SWEEP_TMP="$(mktemp -d)"
# Every line of hits.md must be found, and no line of misses.md.
cat > "$SWEEP_TMP/hits.md" <<'EOF'
gh pr merge 12
curl "$API/repos/acme/web/pulls/1"
  "repos/acme/web/pulls" \
on: pull_request
three PRs merged
see #123
see #100000
acme/web#45
fixes GH-123
wait for the check run
the check-runs and status checks
.statusCheckRollup
--json headRefName,baseRefName
.head.sha
.base.ref
the base branch
.html_url
.mergeable_state
.mergeStateStatus
.reviewDecision
.requested_reviewers
--state open
state: "open"
CHANGES_REQUESTED
a reviewer requested changes
runs-on: ubuntu-latest
- uses: vendor/publish@v1
${{ secrets.TOKEN }}
GITHUB_SHA
a merge queue
squash and merge
EOF
cat > "$SWEEP_TMP/misses.md" <<'EOF'
glab mr merge 12 --auto-merge=false --yes
glab mr list --all --source-branch topic
a merge request !12 against the target branch
state: "opened"
padding: #1a2b3c; background: #000000
src/actions/login.ts
src/transactions/index.ts
&#8212;
## 1. Open the merge request
run the checks
EOF
sweep_cmd="$(sed -n '/^## Marker sweep pattern/,/^## 1\./p' "$ROOT/skills/tune-it/references/forge-assumptions.md" | grep '^grep ')"
# shellcheck disable=SC2016
sweep_cmd="${sweep_cmd//<dir>/\$SWEEP_DIR}"
SWEEP_DIR="$SWEEP_TMP" bash -c "$sweep_cmd" > "$SWEEP_TMP.out"
expected="$(grep -c '' "$SWEEP_TMP/hits.md")"
found="$(grep -c '/hits\.md:' "$SWEEP_TMP.out" || true)"
noise="$(grep '/misses\.md:' "$SWEEP_TMP.out" || true)"
if [ "$found" != "$expected" ] || [ -n "$noise" ]; then
  echo "Marker sweep found $found of $expected expected lines; unwanted hits: ${noise:-none}" >&2
  cat "$SWEEP_TMP.out" >&2
  exit 1
fi
rm -rf "$SWEEP_TMP" "$SWEEP_TMP.out"
echo "  ok: sweep finds all $found sample lines and skips converted text"

if command -v claude >/dev/null 2>&1; then
  echo "==> Validating Claude Code plugin & marketplace"
  claude plugin validate --strict "$ROOT"
  claude plugin validate --strict "$ROOT/.claude-plugin/marketplace.json"
else
  echo "==> Skipping Claude Code validation (claude not on PATH)"
fi

if command -v agy >/dev/null 2>&1; then
  echo "==> Validating Antigravity plugin"
  agy_status=0
  agy_out="$(agy plugin validate --json "$ROOT")" || agy_status=$?
  python3 - "$agy_status" "$agy_out" <<'PY'
import json, sys

exit_code = int(sys.argv[1])
raw = sys.argv[2]
try:
    report = json.loads(raw)
except json.JSONDecodeError:
    if raw:
        print(raw, file=sys.stderr)
    sys.exit(exit_code or 1)

# Allow root AGENTS.md (repo contributor instructions, not a plugin rule).
unexpected = [
    f for f in report.get("findings", [])
    if f.get("severity") in ("error", "warning")
    and not (f.get("severity") == "warning" and f.get("file") == "AGENTS.md")
]
if exit_code != 0 or unexpected:
    for f in unexpected:
        sev = f.get("severity", "error")
        path = f.get("file", "")
        msg = f.get("message", "")
        print(f"  {sev}: {path}: {msg}", file=sys.stderr)
    sys.exit(exit_code or 1)

skills = report.get("components", {}).get("skills", 0)
print(f"  ok: Antigravity plugin valid (skills: {skills})")
PY
else
  echo "==> Skipping Antigravity validation (agy not on PATH)"
fi

if command -v codex >/dev/null 2>&1; then
  echo "==> Validating Codex marketplace & plugin install (isolated CODEX_HOME)"
  CODEX_TMP="$(mktemp -d)"
  trap 'rm -rf "$CODEX_TMP"' EXIT
  CODEX_HOME="$CODEX_TMP" codex plugin marketplace add "$ROOT" >/dev/null
  CODEX_HOME="$CODEX_TMP" codex plugin list | grep -q "garage@garage-marketplace"
  CODEX_HOME="$CODEX_TMP" codex plugin add garage@garage-marketplace >/dev/null
  CODEX_HOME="$CODEX_TMP" codex plugin list | grep -q "installed"
  rm -rf "$CODEX_TMP"
  echo "  ok: Codex marketplace discovery and plugin install passed"
else
  echo "==> Skipping Codex validation (codex not on PATH)"
fi

if command -v opencode >/dev/null 2>&1; then
  echo "==> Validating OpenCode plugin loading (isolated server)"
  OC_TMP="$(mktemp -d)"
  OC_PORT="$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1]); s.close()')"
  cat > "$OC_TMP/opencode.json" <<EOF
{
  "\$schema": "https://opencode.ai/config.json",
  "plugins": ["$ROOT"]
}
EOF
  OPENCODE_SERVER_PASSWORD=validate-test OPENCODE_CONFIG="$OC_TMP/opencode.json" \
    opencode serve --port "$OC_PORT" >"$OC_TMP/server.log" 2>&1 &
  OC_PID=$!
  cleanup_oc() {
    kill "$OC_PID" 2>/dev/null || true
    wait "$OC_PID" 2>/dev/null || true
    rm -rf "$OC_TMP"
  }
  trap cleanup_oc EXIT
  for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do
    curl -sf -u opencode:validate-test "http://127.0.0.1:$OC_PORT/api/plugin" >/dev/null 2>&1 && break
    sleep 0.2
  done
  sleep 0.5
  curl -sf -u opencode:validate-test "http://127.0.0.1:$OC_PORT/api/plugin" | python3 -c '
import json, sys
plugins = {p["id"]: p["state"]["status"] for p in json.load(sys.stdin)["data"]}
status = plugins.get("garage")
assert status == "active", f"garage plugin not active: {status}"
'
  curl -sf -u opencode:validate-test "http://127.0.0.1:$OC_PORT/api/skill" | python3 -c '
import json, sys
names = {s["id"] for s in json.load(sys.stdin)["data"]}
expected = {"garage:park-it", "garage:wire-it", "garage:service-it", "garage:rebadge-it", "garage:unpark-it", "garage:tune-it", "garage:drive-it-out"}
missing = expected - names
assert not missing, f"Missing OpenCode skills: {missing}"
'
  curl -sf -u opencode:validate-test "http://127.0.0.1:$OC_PORT/api/command" | python3 -c '
import json, sys
names = {c["name"] for c in json.load(sys.stdin)["data"]}
expected = {"garage:park-it", "garage:wire-it", "garage:service-it", "garage:rebadge-it", "garage:unpark-it", "garage:tune-it", "garage:drive-it-out"}
missing = expected - names
assert not missing, f"Missing OpenCode commands: {missing}"
'
  cleanup_oc
  trap - EXIT
  echo "  ok: OpenCode plugin active with all 7 garage:* skills and commands"
else
  echo "==> Skipping OpenCode validation (opencode not on PATH)"
fi

echo "==> All checks passed!"
