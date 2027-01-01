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

# `! cmd` never trips `set -e`, so a check that something fails has to go through this
expect_failure() {
  if "$@" >/dev/null 2>&1; then
    echo "Expected to fail, but passed: $*" >&2
    return 1
  fi
}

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
    "$py_bin" "$GARAGE_PY" wire alpha --scope project --harness opencode --project "$fake_project" --exclude >/dev/null

    # Test rebadge-wires
    mv "$fake_garage/skills/alpha" "$fake_garage/skills/alpha-two"
    "$py_bin" "$GARAGE_PY" rebadge-wires alpha alpha-two >/dev/null
    [ ! -L "$fake_home/.claude/skills/alpha" ]
    [ -L "$fake_home/.claude/skills/alpha-two" ]
    [ -L "$fake_home/.config/opencode/skills/alpha-two" ]
    [ -L "$fake_project/.agents/skills/alpha-two" ]
    [ -L "$fake_project/.opencode/skills/alpha-two" ]
    grep -q "^\.agents/skills/alpha-two$" "$fake_project/.git/info/exclude"
    grep -q "^\.opencode/skills/alpha-two$" "$fake_project/.git/info/exclude"

    # Test unwire + provenance-delete
    "$py_bin" "$GARAGE_PY" unwire alpha-two --all >/dev/null
    [ ! -L "$fake_home/.claude/skills/alpha-two" ]
    [ ! -L "$fake_home/.config/opencode/skills/alpha-two" ]
    [ ! -L "$fake_project/.agents/skills/alpha-two" ]
    [ ! -L "$fake_project/.opencode/skills/alpha-two" ]
    ! grep -q "alpha-two" "$fake_project/.git/info/exclude"
    "$py_bin" "$GARAGE_PY" provenance-delete alpha-two

    # Test authored state in list and inspect-local (bare name, git-tracked, symlink, identical/differing siblings)
    mkdir -p "$fake_garage/skills/my-skill"
    cat > "$fake_garage/skills/my-skill/SKILL.md" <<'EOF'
---
name: my-skill
description: "Authored test skill."
---

Body.
EOF
    cat <<'EOF' | "$py_bin" "$GARAGE_PY" provenance-set my-skill
{
  "state": "authored",
  "takenAt": "2026-12-24",
  "companionsMissing": [],
  "shellPointers": []
}
EOF
    list_out="$("$py_bin" "$GARAGE_PY" list)"
    echo "$list_out" | grep -q "my-skill.*authored.*-.*local"
    expect_failure grep -q "my-skill.*unstated" <<<"$list_out"
    expect_failure grep -q "my-skill.*unpinned" <<<"$list_out"

    # Set up local skill in user claude dir, identical copy in user opencode dir,
    # symlink-to-original in user codex dir, and differing git-tracked copy in project claude dir
    mkdir -p "$fake_home/.claude/skills/local-one" "$fake_home/.config/opencode/skills/local-one" "$fake_home/.agents/skills" "$fake_project/.claude/skills/local-one"
    cat > "$fake_home/.claude/skills/local-one/SKILL.md" <<'EOF'
---
name: local-one
description: "Local skill."
---

Original body.
EOF
    cp "$fake_home/.claude/skills/local-one/SKILL.md" "$fake_home/.config/opencode/skills/local-one/SKILL.md"
    ln -s "$fake_home/.claude/skills/local-one" "$fake_home/.agents/skills/local-one"
    cat > "$fake_project/.claude/skills/local-one/SKILL.md" <<'EOF'
---
name: local-one
description: "Local skill."
---

Modified project body.
EOF
    git -C "$fake_project" -c user.name=test -c user.email=test@local add .claude/skills/local-one/SKILL.md
    git -C "$fake_project" -c user.name=test -c user.email=test@local commit -q -m "add local-one"

    insp_path="$("$py_bin" "$GARAGE_PY" inspect-local "$fake_home/.claude/skills/local-one" --project "$fake_project" --json)"
    "$py_bin" -c '
import json, sys
d = json.loads(sys.argv[1])
assert d["lookupMode"] == "path" and d["found"] == 1
c = d["candidates"][0]
assert c["suggestedKind"] == "authored" and c["inHarnessDir"] and not c["isSymlink"]
rels = {s["harness"] + ":" + s["scope"]: (s["relation"], s["gitTracked"]) for s in c["siblings"]}
assert rels["opencode:user"] == ("identical-copy", False), rels
assert rels["codex:user"] == ("symlink-to-original", False), rels
assert rels["claude:project"] == ("differing-copy", True), rels
' "$insp_path"

    insp_name="$("$py_bin" "$GARAGE_PY" inspect-local local-one --project "$fake_project" --json)"
    "$py_bin" -c '
import json, sys
d = json.loads(sys.argv[1])
assert d["lookupMode"] == "name" and d["found"] == 4
' "$insp_name"

    insp_sym="$("$py_bin" "$GARAGE_PY" inspect-local "$fake_home/.agents/skills/local-one" --project "$fake_project" --json)"
    "$py_bin" -c '
import json, sys
d = json.loads(sys.argv[1])
c = d["candidates"][0]
assert c["isSymlink"] and c["symlinkTarget"]
rels = {s["harness"] + ":" + s["scope"]: s["relation"] for s in c["siblings"]}
assert rels["claude:user"] == "symlink-target", rels
assert rels["opencode:user"] == "identical-copy", rels
' "$insp_sym"

    # Directory symlinks must not be silently skipped in sibling comparisons
    mkdir -p "$tmp_dir/scripts_a" "$tmp_dir/scripts_b"
    echo "a" > "$tmp_dir/scripts_a/run.sh"
    echo "b" > "$tmp_dir/scripts_b/run.sh"
    ln -s "$tmp_dir/scripts_a" "$fake_home/.claude/skills/local-one/scripts"
    ln -s "$tmp_dir/scripts_b" "$fake_home/.config/opencode/skills/local-one/scripts"
    insp_dirsym="$("$py_bin" "$GARAGE_PY" inspect-local "$fake_home/.claude/skills/local-one" --project "$fake_project" --json)"
    "$py_bin" -c '
import json, sys
c = json.loads(sys.argv[1])["candidates"][0]
rels = {s["harness"] + ":" + s["scope"]: s["relation"] for s in c["siblings"]}
assert rels["opencode:user"] == "differing-copy", rels
' "$insp_dirsym"
    rm "$fake_home/.claude/skills/local-one/scripts" "$fake_home/.config/opencode/skills/local-one/scripts"

    # Unreadable files (and dangling symlinks) must not compare equal to empty files
    : > "$fake_home/.claude/skills/local-one/note.txt"
    ln -s "$tmp_dir/does-not-exist" "$fake_home/.config/opencode/skills/local-one/note.txt"
    insp_dangling="$("$py_bin" "$GARAGE_PY" inspect-local "$fake_home/.claude/skills/local-one" --project "$fake_project" --json)"
    "$py_bin" -c '
import json, sys
c = json.loads(sys.argv[1])["candidates"][0]
rels = {s["harness"] + ":" + s["scope"]: s["relation"] for s in c["siblings"]}
assert rels["opencode:user"] == "differing-copy", rels
' "$insp_dangling"
    rm "$fake_home/.config/opencode/skills/local-one/note.txt"
    if [ "$(id -u)" -ne 0 ]; then
      echo "secret" > "$fake_home/.config/opencode/skills/local-one/note.txt"
      chmod 000 "$fake_home/.config/opencode/skills/local-one/note.txt"
      insp_unreadable="$("$py_bin" "$GARAGE_PY" inspect-local "$fake_home/.claude/skills/local-one" --project "$fake_project" --json)"
      "$py_bin" -c '
import json, sys
c = json.loads(sys.argv[1])["candidates"][0]
rels = {s["harness"] + ":" + s["scope"]: s["relation"] for s in c["siblings"]}
assert rels["opencode:user"] == "differing-copy", rels
' "$insp_unreadable"
      chmod 600 "$fake_home/.config/opencode/skills/local-one/note.txt"
      rm "$fake_home/.config/opencode/skills/local-one/note.txt"
    fi
    rm "$fake_home/.claude/skills/local-one/note.txt"

    # Nested .git metadata inside skills/ must be rejected before committing
    mkdir -p "$fake_garage/skills/nested-repo"
    cat > "$fake_garage/skills/nested-repo/SKILL.md" <<'EOF'
---
name: nested-repo
description: "Nested git repo test."
---

Body.
EOF
    git -C "$fake_garage/skills/nested-repo" init -q
    git -C "$fake_garage/skills/nested-repo" -c user.name=test -c user.email=test@local add SKILL.md
    git -C "$fake_garage/skills/nested-repo" -c user.name=test -c user.email=test@local commit -q -m "init nested"
    expect_failure "$py_bin" "$GARAGE_PY" commit "should fail with nested git"
    expect_failure "$py_bin" "$GARAGE_PY" commit "should fail with nested git" --paths skills/nested-repo
    expect_failure "$py_bin" "$GARAGE_PY" commit "should fail with nested git" --paths .
    expect_failure "$py_bin" "$GARAGE_PY" checkpoint nested-repo
    rm -rf "$fake_garage/skills/nested-repo/.git"
    "$py_bin" "$GARAGE_PY" commit "park: nested-repo (authored)" >/dev/null
    git -C "$fake_garage" ls-tree -r --name-only HEAD -- skills/nested-repo | grep -q "^skills/nested-repo/SKILL.md$"

    # Checkpoint must capture newly added files even with status.showUntrackedFiles=no
    git -C "$fake_garage" config status.showUntrackedFiles no
    echo "extra helper" > "$fake_garage/skills/nested-repo/notes.md"
    "$py_bin" "$GARAGE_PY" checkpoint nested-repo >/dev/null
    git -C "$fake_garage" ls-tree -r --name-only HEAD -- skills/nested-repo | grep -q "^skills/nested-repo/notes.md$"
    git -C "$fake_garage" config --unset status.showUntrackedFiles

    # Checkpoint must name the files git ignores, since a delete would lose them
    [ -z "$("$py_bin" "$GARAGE_PY" checkpoint nested-repo)" ]
    echo "*.log" > "$fake_garage/skills/nested-repo/.gitignore"
    echo "precious" > "$fake_garage/skills/nested-repo/run.log"
    touch "$fake_garage/skills/nested-repo/.DS_Store"
    cp_out="$("$py_bin" "$GARAGE_PY" checkpoint nested-repo)"
    grep -q "^not saved  *skills/nested-repo/run.log " <<<"$cp_out"
    expect_failure grep -q "DS_Store" <<<"$cp_out"
    grep -q "^not saved  *skills/nested-repo/run.log " <<<"$("$py_bin" "$GARAGE_PY" checkpoint nested-repo)"

    # A single-skill clone and a link into a checkout may be third-party; a link between harness dirs is not
    mkdir -p "$tmp_dir/checkout/skills/linked"
    printf -- '---\nname: linked\ndescription: "Linked."\n---\n' > "$tmp_dir/checkout/skills/linked/SKILL.md"
    git -C "$tmp_dir/checkout" init -q
    git -C "$tmp_dir/checkout" remote add origin "ssh://git@example.com:team/repo.git"
    ln -s "$tmp_dir/checkout/skills/linked" "$fake_home/.claude/skills/linked"
    cp -R "$tmp_dir/checkout/skills/linked" "$fake_home/.claude/skills/cloned"
    git -C "$fake_home/.claude/skills/cloned" init -q
    git -C "$fake_home/.claude/skills/cloned" remote add origin "https://user:token@example.com/cloned.git"
    cp -R "$fake_home/.claude/skills/cloned" "$fake_home/.agents/skills/cloned"
    "$py_bin" - "$("$py_bin" "$GARAGE_PY" inspect-local linked --project "$fake_project" --json)" \
      "$("$py_bin" "$GARAGE_PY" inspect-local "$fake_home/.claude/skills/cloned" --project "$fake_project" --json)" \
      "$insp_sym" <<'EOF'
import json, sys
linked, cloned, between = (json.loads(a)["candidates"][0] for a in sys.argv[1:])
assert linked["suggestedKind"] == "ambiguous" and linked["isSymlink"], linked
assert linked["git"]["remoteUrl"] is None, linked
assert linked["sourceGit"]["remoteUrl"] == "ssh://git@example.com:team/repo.git", linked
assert cloned["suggestedKind"] == "ambiguous" and cloned["nestedGit"] == [".git"], cloned
assert cloned["sourceGit"]["remoteUrl"] == "https://example.com/cloned.git", cloned
# The sibling clone has no tracked files, but its history still makes it more than a duplicate
assert [(s["relation"], s["gitTracked"]) for s in cloned["siblings"]] == [("differing-copy", False)], cloned
assert between["suggestedKind"] == "authored" and between["nestedGit"] == [], between
EOF

    # A bare name must not let a same-named skill in the current directory hide the harness one
    mkdir -p "$tmp_dir/cwd/linked"
    cp "$tmp_dir/checkout/skills/linked/SKILL.md" "$tmp_dir/cwd/linked/SKILL.md"
    insp_cwd="$(cd "$tmp_dir/cwd" && "$py_bin" "$GARAGE_PY" inspect-local linked --project "$fake_project" --json)"
    "$py_bin" -c '
import json, sys
d = json.loads(sys.argv[1])
assert d["lookupMode"] == "name" and d["found"] == 2, d
assert d["candidates"][0]["inHarnessDir"] and not d["candidates"][1]["inHarnessDir"], d
' "$insp_cwd"

    # adopt copies linked content, leaves out .git, and never touches the original
    ln -s "$tmp_dir/scripts_a" "$fake_home/.claude/skills/cloned/scripts"
    echo "x" > "$fake_home/.claude/skills/cloned/draft.tmp.md"
    ad_out="$("$py_bin" "$GARAGE_PY" adopt "$fake_home/.claude/skills/cloned" cloned)"
    grep -q "^not saved  *skills/cloned/draft.tmp.md " <<<"$ad_out"
    [ ! -L "$fake_garage/skills/cloned/scripts" ]
    cmp "$tmp_dir/scripts_a/run.sh" "$fake_garage/skills/cloned/scripts/run.sh"
    [ ! -e "$fake_garage/skills/cloned/.git" ]
    [ -d "$fake_home/.claude/skills/cloned/.git" ]
    [ -L "$fake_home/.claude/skills/cloned/scripts" ]
    "$py_bin" "$GARAGE_PY" adopt "$fake_home/.claude/skills/linked" linked-two >/dev/null
    [ ! -L "$fake_garage/skills/linked-two" ]

    # adopt refuses a taken or invalid name, a folder with no skill, and the garage's own skills
    echo "garage edit" >> "$fake_garage/skills/cloned/SKILL.md"
    expect_failure "$py_bin" "$GARAGE_PY" adopt "$fake_home/.claude/skills/cloned" cloned
    grep -q "garage edit" "$fake_garage/skills/cloned/SKILL.md"
    expect_failure "$py_bin" "$GARAGE_PY" adopt "$fake_home/.claude/skills/cloned" beta
    expect_failure "$py_bin" "$GARAGE_PY" adopt "$fake_home/.claude/skills/cloned" ../escape
    expect_failure "$py_bin" "$GARAGE_PY" adopt "$tmp_dir/scripts_a" no-skill
    expect_failure "$py_bin" "$GARAGE_PY" adopt "$fake_garage/skills/cloned" cloned-again

    # adopt parks nothing when it cannot copy every file
    ln -s "$tmp_dir/does-not-exist" "$fake_home/.claude/skills/cloned/missing.md"
    expect_failure "$py_bin" "$GARAGE_PY" adopt "$fake_home/.claude/skills/cloned" partial
    [ -z "$(find "$fake_garage/skills" -maxdepth 1 -name 'partial*')" ]

    # Checkpoint must exit non-zero if git status fails (e.g. corrupt index)
    broken_garage="$tmp_dir/broken-garage"
    GARAGE_HOME="$broken_garage" "$py_bin" "$GARAGE_PY" init >/dev/null
    mkdir -p "$broken_garage/skills/broken"
    echo "draft" > "$broken_garage/skills/broken/SKILL.md"
    printf 'not-a-valid-git-index' > "$broken_garage/.git/index"
    expect_failure env GARAGE_HOME="$broken_garage" "$py_bin" "$GARAGE_PY" checkpoint broken
  )
  rm -rf "$tmp_dir"
  echo "  ok: smoke tests passed ($label)"
}

echo "==> Running isolated smoke tests for scripts/garage.py"
run_smoke_tests python3 "$(python3 --version)"
if [ -x /usr/bin/python3 ] && [ "$(command -v python3)" != "/usr/bin/python3" ]; then
  run_smoke_tests /usr/bin/python3 "$(/usr/bin/python3 --version)"
fi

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
  mkdir -p "$OC_TMP/home" "$OC_TMP/config" "$OC_TMP/data" "$OC_TMP/cache"
  OC_PORT="$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1]); s.close()')"
  cat > "$OC_TMP/opencode.json" <<EOF
{
  "\$schema": "https://opencode.ai/config.json",
  "plugins": ["$ROOT"]
}
EOF
  HOME="$OC_TMP/home" XDG_CONFIG_HOME="$OC_TMP/config" XDG_DATA_HOME="$OC_TMP/data" XDG_CACHE_HOME="$OC_TMP/cache" \
    OPENCODE_SERVER_PASSWORD=validate-test OPENCODE_CONFIG="$OC_TMP/opencode.json" \
    opencode serve --port "$OC_PORT" >"$OC_TMP/server.log" 2>&1 &
  OC_PID=$!
  cleanup_oc() {
    kill "$OC_PID" 2>/dev/null || true
    wait "$OC_PID" 2>/dev/null || true
    rm -rf "$OC_TMP"
  }
  trap cleanup_oc EXIT
  for _ in $(seq 1 30); do
    oc_plugins="$(curl -sf -u opencode:validate-test "http://127.0.0.1:$OC_PORT/api/plugin" 2>/dev/null || true)"
    if echo "$oc_plugins" | grep -q '"id":"garage"'; then
      break
    fi
    sleep 0.2
  done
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
