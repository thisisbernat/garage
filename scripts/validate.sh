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

# Every YAML parser behind validate-skill must reach the same verdict on the same frontmatter
check_yaml_parsers() {
  "$1" -B - "$GARAGE_PY" <<'PY'
import importlib.util, sys, time
from concurrent.futures import ThreadPoolExecutor

spec = importlib.util.spec_from_file_location("garage", sys.argv[1])
garage = importlib.util.module_from_spec(spec)
sys.modules["garage"] = garage
spec.loader.exec_module(garage)

# Frontmatter after "name: x" -> expected description, None for a non-string one
VALID = {
    "description: a\nallowed-tools:\n- Read\n- \"Bash(git:*)\"": "a",
    "description: a\nhooks:\n  PreToolUse:\n    - matcher: Bash\n      hooks:\n        - type: command": "a",
    "description: a\nm:\n  k: |\n    \"unclosed\n    k: [x\nb: c": "a",
    "description: a\nm:\n  k: [x,\n    y]\n  q: \"x\n    y\"": "a",
    "description: a\nm: [\n  a,\n  b\n]": "a",
    "description: a\nm: [it's, a\"b, http://a.b/c]": "a",
    "description: a\nm: {a: [1, {b: c}], \"d\":1}": "a",
    "description: a\nm:\n  k: &q 1\nb: *q": "a",
    "description: a\n? k\n: v\na:b: x": "a",
    "description: a\n1: b\n\"1\": c": "a",
    "description: a\nd: 2020-13-45\nn: " + "9" * 5000: "a",
    "description: a\nd: :symbol\ns: !!set {a, b}": "a",
    "description: a\nm: {[a]: b}": "a",
    "description: >-\n  a\n  b: c": "a",
    "description: it's \"ok\" & a * b [c] {d} x#y": "a",
    "description: &d text\nother: *d": "a",
    "description: !!str 123": "a",
    "description: '123'": "a",
    "description: 1.2.3": "a",
    "description: 123": None,
    "description: 2020-01-01": None,
    "description: yes": None,
    "description: 0x1f": None,
    "description: .inf": None,
    "description: !!binary aGk=": None,
    "description: !custom text": None,
    "description: [a] #c": None,
}
INVALID = [
    "description: - foo", "description: ? foo", "description: @foo", "description: `foo` bar",
    "description: %foo", "description: ]foo", "description: |x", "description: a # c\n  b",
    "description: a\n\tb", "description: |\n    a\n  b", "description: a\x01b", 'description: "\\U00110000"',
    "description: a\nm:\n  a: 1\n   b: 2", "description: a\nm:\n    a: 1\n  b: 2",
    "description: a\nm:\n  a: 1\n  a: 2", "description: a\nm:\n  a: b: c", "description: a\nm:\n  a: 1\n  junk",
    "description: a\nm:\n  - [a\n  - b", 'description: a\nm:\n  - "a', "description: a\nm:\n\ta: 1",
    "description: a\nm: [,a]", 'description: a\nm: ["a" "b"]', "description: a\nm: {a: 1, a: 2}",
    "description: a\nm: [*.py]", "description: a\nm: [`a`]", "description: a\nargument-hint: [a] [b]",
    "description: a\n...\nb: c", "description: a\nb: *missing", "description: a\n <<: x",
    "description: a\nm:\n  <<: {a: 1}\n  <<: {b: 1}", "description: a\nm: " + "[" * 5000 + "]" * 5000,
]

PARSERS = {
    "PyYAML": garage._pyyaml_events,
    "Ruby": garage._ruby_events,
    "stdlib": lambda text: garage.BasicYamlParser(text).parse(),
}


def verdict(job):
    parser, source = job
    try:
        events = PARSERS[parser]("\nname: x\n" + source)
        return "skipped" if events is None else garage.frontmatter_fields(events)
    except garage.FrontmatterError:
        return "invalid"


jobs = [(parser, source) for source in [*VALID, *INVALID] for parser in PARSERS]
failures = []
with ThreadPoolExecutor(4) as pool:
    for (parser, source), got in zip(jobs, pool.map(verdict, jobs)):
        if got == "skipped":
            continue
        if source in VALID:
            ok = got != "invalid" and got["name"] == "x" and bool(got["description"]) == bool(VALID[source])
        else:
            ok = got == "invalid"
        if not ok:
            failures.append(f"{parser}: {source[:80]!r} gave {str(got)[:120]}")

# Each of these took time quadratic in its length, or recursed once per level
start = time.monotonic()
for source in ('d: "a\n' + "  x\n" * 30000 + '  "', "d: a" + " " * 200000 + "b", "d: a\n" + "\n" * 30000 + "e: b"):
    if verdict(("stdlib", source)) == "invalid":
        failures.append(f"stdlib: rejected {source[:20]!r}...")
if time.monotonic() - start > 10:
    failures.append("stdlib: parsing time is not linear in the frontmatter's length")
if failures:
    sys.exit("\n".join(["YAML parsers gave unexpected verdicts:", *failures]))
PY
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
    # Rejecting pre-commit hook must block both checkpoint and scoped commit
    cat > "$fake_garage/.git/hooks/pre-commit" <<'HOOK'
#!/bin/sh
echo "blocked by pre-commit" >&2
exit 1
HOOK
    chmod +x "$fake_garage/.git/hooks/pre-commit"
    local pre_hook_head
    pre_hook_head="$(git -C "$fake_garage" rev-parse HEAD)"
    echo "staged shared edit" >> "$fake_garage/scripts/helper.sh"
    git -C "$fake_garage" add scripts/helper.sh
    echo "local tweak" >> "$fake_garage/skills/alpha/SKILL.md"
    if "$py_bin" "$GARAGE_PY" checkpoint alpha >/dev/null 2>&1; then
      echo "Expected checkpoint to fail when pre-commit hook rejects" >&2
      exit 1
    fi
    [ "$(git -C "$fake_garage" rev-parse HEAD)" = "$pre_hook_head" ]
    if "$py_bin" "$GARAGE_PY" commit "edit: local changes to scripts" --path "scripts" >/dev/null 2>&1; then
      echo "Expected commit --path to fail when pre-commit hook rejects" >&2
      exit 1
    fi
    [ "$(git -C "$fake_garage" rev-parse HEAD)" = "$pre_hook_head" ]
    rm "$fake_garage/.git/hooks/pre-commit"

    # Pre-staged unrelated file must NOT be swept into checkpoint or commit --path/--paths
    "$py_bin" "$GARAGE_PY" checkpoint alpha >/dev/null
    "$py_bin" "$GARAGE_PY" history alpha | grep -q "edit: local changes to alpha"
    if git -C "$fake_garage" show --name-only --pretty="" HEAD | grep -q "^scripts/helper.sh$"; then
      echo "Expected checkpoint to exclude pre-staged unrelated scripts/helper.sh" >&2
      exit 1
    fi
    # Repeatable --path preserves commas in filenames without sweeping pre-staged unrelated files
    echo "comma notes" > "$fake_garage/skills/alpha/notes,examples.md"
    "$py_bin" "$GARAGE_PY" commit "edit: comma filename" --path "skills/alpha/notes,examples.md" >/dev/null
    git -C "$fake_garage" show --name-only --pretty="" HEAD | grep -qxF "skills/alpha/notes,examples.md"
    if git -C "$fake_garage" show --name-only --pretty="" HEAD | grep -q "^scripts/helper.sh$"; then
      echo "Expected commit --path to exclude pre-staged unrelated scripts/helper.sh" >&2
      exit 1
    fi
    git -C "$fake_garage" diff --cached --name-only | grep -qxF "scripts/helper.sh"
    rm "$fake_garage/skills/alpha/notes,examples.md"
    "$py_bin" "$GARAGE_PY" commit "cleanup: comma filename" --path "skills/alpha/notes,examples.md" >/dev/null
    "$py_bin" "$GARAGE_PY" commit "edit: local changes to scripts" --paths "scripts" >/dev/null
    git -C "$fake_garage" show --name-only --pretty="" HEAD | grep -q "^scripts/helper.sh$"

    # --path takes the name as written, not as a glob that also matches a sibling
    echo "literal" > "$fake_garage/skills/alpha/n[1].md"
    echo "sibling" > "$fake_garage/skills/alpha/n1.md"
    "$py_bin" "$GARAGE_PY" commit "edit: bracket filename" --path "skills/alpha/n[1].md" >/dev/null
    [ "$(git -C "$fake_garage" show --name-only --pretty="" HEAD)" = "skills/alpha/n[1].md" ]
    rm "$fake_garage/skills/alpha/n[1].md" "$fake_garage/skills/alpha/n1.md"
    "$py_bin" "$GARAGE_PY" commit "cleanup: bracket filename" >/dev/null

    # A failed index refresh must name the commit and say how to recover
    printf '#!/bin/sh\n: > "$(git rev-parse --git-dir)/index.lock"\n' > "$fake_garage/.git/hooks/post-commit"
    chmod +x "$fake_garage/.git/hooks/post-commit"
    cp "$fake_garage/skills/alpha/SKILL.md" "$tmp_dir/alpha-before.md"
    echo "lock tweak" >> "$fake_garage/skills/alpha/SKILL.md"
    local lock_out
    if lock_out="$("$py_bin" "$GARAGE_PY" checkpoint alpha 2>&1)"; then
      echo "Expected checkpoint to report the locked index" >&2
      exit 1
    fi
    echo "$lock_out" | grep -q "^Committed $(git -C "$fake_garage" rev-parse --short HEAD), but"
    rm "$fake_garage/.git/hooks/post-commit" "$fake_garage/.git/index.lock"
    eval "${lock_out##*then run: }"
    [ -z "$(git -C "$fake_garage" status --porcelain)" ]
    cp "$tmp_dir/alpha-before.md" "$fake_garage/skills/alpha/SKILL.md"
    "$py_bin" "$GARAGE_PY" commit "cleanup: lock tweak" >/dev/null

    # A scoped commit during a merge would conclude it without the other side's changes
    local merge_garage="$tmp_dir/merge-garage"
    (
      export GARAGE_HOME="$merge_garage"
      git_m() { git -C "$merge_garage" -c user.name=t -c user.email=t@example.com "$@"; }
      "$py_bin" "$GARAGE_PY" init >/dev/null
      mkdir -p "$merge_garage/skills/one"
      echo "one" > "$merge_garage/skills/one/SKILL.md"
      "$py_bin" "$GARAGE_PY" commit "park: one" >/dev/null
      git_m switch -qc other
      echo "theirs" > "$merge_garage/skills/one/theirs.md"
      "$py_bin" "$GARAGE_PY" commit "edit: theirs" >/dev/null
      git_m switch -q -
      git_m merge -q --no-ff --no-commit other >/dev/null 2>&1
      echo "tweak" >> "$merge_garage/skills/one/SKILL.md"
      merge_head="$(git_m rev-parse HEAD)"
      if "$py_bin" "$GARAGE_PY" checkpoint one >/dev/null 2>&1; then
        echo "Expected checkpoint to refuse during a merge" >&2
        exit 1
      fi
      [ "$(git_m rev-parse HEAD)" = "$merge_head" ]
      git_m rev-parse -q --verify MERGE_HEAD >/dev/null
    )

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
    if "$py_bin" "$GARAGE_PY" wires alpha | grep -q "\.opencode/skills/alpha"; then
      echo "Expected pruned opencode wire to be absent" >&2
      exit 1
    fi
    "$py_bin" "$GARAGE_PY" wire alpha --scope project --harness opencode --project "$fake_project" --exclude >/dev/null

    # Test same-location scope change ($HOME as git repo): exclude cleanup must survive project -> user
    local home_git="$tmp_dir/home-git"
    mkdir -p "$home_git"
    git -C "$home_git" init -q
    (
      export HOME="$home_git"
      "$py_bin" "$GARAGE_PY" wire alpha --scope project --harness claude --project "$home_git" --exclude >/dev/null
      grep -q "^\.claude/skills/alpha$" "$home_git/.git/info/exclude"
      "$py_bin" "$GARAGE_PY" wire alpha --scope user --harness claude >/dev/null
      "$py_bin" "$GARAGE_PY" unwire alpha --path "$home_git/.claude/skills/alpha" >/dev/null
      if grep -q "^\.claude/skills/alpha$" "$home_git/.git/info/exclude"; then
        echo "Expected .claude/skills/alpha to be removed from .git/info/exclude after scope change" >&2
        exit 1
      fi
    )

    # The same move when $HOME is a symlink to the project must update the record, not add a second one
    ln -s "$home_git" "$tmp_dir/home-link"
    (
      export HOME="$tmp_dir/home-link"
      "$py_bin" "$GARAGE_PY" wire beta --scope project --harness claude --project "$home_git" --exclude >/dev/null
      "$py_bin" "$GARAGE_PY" wire beta --scope user --harness claude >/dev/null
      [ "$("$py_bin" "$GARAGE_PY" wires beta | grep -c .)" = "1" ]
      "$py_bin" "$GARAGE_PY" wires beta | grep -q "user .*ok"
      "$py_bin" "$GARAGE_PY" unwire beta --path "$home_git/.claude/skills/beta" >/dev/null
      [ ! -L "$home_git/.claude/skills/beta" ]
      "$py_bin" "$GARAGE_PY" wires beta | grep -q "not wired anywhere"
      if grep -q "^\.claude/skills/beta$" "$home_git/.git/info/exclude"; then
        echo "Expected .claude/skills/beta to be removed from .git/info/exclude" >&2
        exit 1
      fi
    )

    # Test validate-skill, sidecars, and skill-state
    "$py_bin" "$GARAGE_PY" validate-skill alpha >/dev/null

    # Malformed frontmatter must fail validation across PyYAML, Ruby Psych (-E -S), and no-YAML/no-Ruby fallback
    local py_abs
    py_abs="$(command -v "$py_bin")"
    local bad_skill="$tmp_dir/bad-skill"
    mkdir -p "$bad_skill"
    expect_validate_fail() {
      local case_label="$1"
      if "$py_bin" "$GARAGE_PY" validate-skill "$bad_skill" >/dev/null 2>&1; then
        echo "Expected validate-skill to fail ($case_label), but it succeeded" >&2
        exit 1
      fi
      if "$py_bin" -E -S "$GARAGE_PY" validate-skill "$bad_skill" >/dev/null 2>&1; then
        echo "Expected validate-skill (-E -S) to fail ($case_label), but it succeeded" >&2
        exit 1
      fi
      if PATH="/nonexistent" "$py_abs" -E -S "$GARAGE_PY" validate-skill "$bad_skill" >/dev/null 2>&1; then
        echo "Expected validate-skill (fallback) to fail ($case_label), but it succeeded" >&2
        exit 1
      fi
    }
    printf -- '---\nname: bad-skill\ndescription: "unterminated\n---\n' > "$bad_skill/SKILL.md"
    expect_validate_fail "unterminated double quote"
    printf -- "---\nname: bad-skill\ndescription: 'unterminated\n---\n" > "$bad_skill/SKILL.md"
    expect_validate_fail "unterminated single quote"
    printf -- '---\nname: bad-skill\ndescription: "ok"\nnot valid yaml line\n---\n' > "$bad_skill/SKILL.md"
    expect_validate_fail "invalid top-level line"
    printf -- '---\nname: bad-skill\nname: bad-skill\ndescription: "ok"\n---\n' > "$bad_skill/SKILL.md"
    expect_validate_fail "duplicate key"
    printf -- '---\nname: bad-skill\ndescription: First\n"description": Second\n---\n' > "$bad_skill/SKILL.md"
    expect_validate_fail "duplicate decoded quoted key"
    printf -- '---\nname: "bad-skill "\ndescription: valid\n---\n' > "$bad_skill/SKILL.md"
    expect_validate_fail "trailing whitespace in skill name"
    printf -- '---\nname: bad-skill\ndescription: false\n---\n' > "$bad_skill/SKILL.md"
    expect_validate_fail "boolean description"
    printf -- '---\nname: bad-skill\ndescription: Use when: requested\n---\n' > "$bad_skill/SKILL.md"
    expect_validate_fail "unquoted colon in plain scalar"
    printf -- "---\nname: bad-skill\ndescription: '' # empty with comment\n---\n" > "$bad_skill/SKILL.md"
    expect_validate_fail "empty quoted description with comment"
    printf -- '---\nname: bad-skill\ndescription: # placeholder\n---\n' > "$bad_skill/SKILL.md"
    expect_validate_fail "comment-only description"
    printf -- '---\nname: bad-skill\ndescription: [unclosed\n---\n' > "$bad_skill/SKILL.md"
    expect_validate_fail "unclosed flow sequence"
    printf -- '---\nname: bad-skill\ndescription: valid\nmetadata: [one,,two]\n---\n' > "$bad_skill/SKILL.md"
    expect_validate_fail "empty item in flow sequence"
    printf -- '---\nname: bad-skill\ndescription: valid\nmetadata:\n  a: [unclosed\n---\n' > "$bad_skill/SKILL.md"
    expect_validate_fail "malformed nested metadata"
    printf -- '---\nname: bad-skill\ndescription: valid\nmetadata: {a: 1: 2}\n---\n' > "$bad_skill/SKILL.md"
    expect_validate_fail "unquoted colon in flow mapping value"
    printf -- '---\nname: bad-skill\ndescription: [first, second]\n---\n' > "$bad_skill/SKILL.md"
    expect_validate_fail "non-string flow sequence description"
    printf -- '---\nname: bad-skill\ndescription:\n  - first\n  - second\n---\n' > "$bad_skill/SKILL.md"
    expect_validate_fail "non-string block sequence description"
    printf -- '---\nname: bad-skill\ndescription: "text\\q"\n---\n' > "$bad_skill/SKILL.md"
    expect_validate_fail "invalid backslash escape"
    printf -- '---\nname: bad-skill\ndescription: "text"#comment\n---\n' > "$bad_skill/SKILL.md"
    expect_validate_fail "double-quoted comment without space"
    printf -- "---\nname: bad-skill\ndescription: 'text'#comment\n---\n" > "$bad_skill/SKILL.md"
    expect_validate_fail "single-quoted comment without space"
    printf -- '---\nname: bad-skill\ndescription: valid\ndefaults: &defaults {owner: example}\nmetadata:\n  <<: *defaults\n  owner: first\n  owner: second\n---\n' > "$bad_skill/SKILL.md"
    expect_validate_fail "duplicate explicit key alongside merge key"
    printf -- '---\nname: bad-skill\ndescription: valid\ndefaults: &defaults {owner: a, owner: b}\nmetadata:\n  <<: *defaults\n---\n' > "$bad_skill/SKILL.md"
    expect_validate_fail "duplicate key inside merged anchor target"
    printf -- '---\nname: bad-skill\ndescription: valid\nk1: &k foo\n*k: 1\nfoo: 2\n---\n' > "$bad_skill/SKILL.md"
    expect_validate_fail "duplicate key via YAML alias"

    # Valid external YAML frontmatter constructs must pass across PyYAML, Ruby Psych (-E -S), and fallback (reporting partial:)
    expect_validate_pass() {
      "$py_bin" "$GARAGE_PY" validate-skill "$bad_skill" >/dev/null
      "$py_bin" -E -S "$GARAGE_PY" validate-skill "$bad_skill" >/dev/null
      local fb_out
      fb_out="$(PATH="/nonexistent" "$py_abs" -E -S "$GARAGE_PY" validate-skill "$bad_skill" 2>/dev/null)"
      echo "$fb_out" | grep -q "^partial:"
    }
    printf -- '---\nname: bad-skill # trailing comment\ndescription: valid plain value # inline comment\n---\n' > "$bad_skill/SKILL.md"
    expect_validate_pass
    printf -- '---\nname: bad-skill\ndescription: "ok \\"quoted\\" \\u0041" # spaced comment\n---\n' > "$bad_skill/SKILL.md"
    expect_validate_pass
    printf -- '---\nname: bad-skill\ndescription: "[first, second]"\nmetadata: {owner: example}\n---\n' > "$bad_skill/SKILL.md"
    expect_validate_pass
    printf -- '---\nname: bad-skill\ndescription: valid\nmetadata: {"owner":"example"}\n---\n' > "$bad_skill/SKILL.md"
    expect_validate_pass
    printf -- '---\nname: bad-skill\ndescription: valid\nmetadata: [owner: example]\n---\n' > "$bad_skill/SKILL.md"
    expect_validate_pass
    printf -- '---\n"name": bad-skill\ndescription:\n  text on next line\n---\n' > "$bad_skill/SKILL.md"
    expect_validate_pass
    printf -- '---\nname: bad-skill\ndescription: "line one\n  line two"\n---\n' > "$bad_skill/SKILL.md"
    expect_validate_pass
    printf -- '---\nname: bad-skill\ndescription: |\n  # Inputs\n---\n' > "$bad_skill/SKILL.md"
    expect_validate_pass
    printf -- '---\nname: bad-skill\ndescription: Use when inspecting\n  project logs\n---\n' > "$bad_skill/SKILL.md"
    expect_validate_pass
    printf -- '---\ndescription: |\n  line one\n  ---\n  line two\nname: bad-skill\n---\n' > "$bad_skill/SKILL.md"
    expect_validate_pass
    printf -- '---\nname: bad-skill\ndescription: &d Shared text\nother: *d\n---\n' > "$bad_skill/SKILL.md"
    expect_validate_pass
    printf -- '---\nname: bad-skill\ndescription: valid\ndefaults: &defaults {owner: example}\nmetadata:\n  <<: *defaults\n---\n' > "$bad_skill/SKILL.md"
    expect_validate_pass
    printf -- '---\nname: bad-skill\ndescription: valid\ndefaults: &defaults {owner: example}\nmetadata:\n  <<: *defaults\n  owner: override\n---\n' > "$bad_skill/SKILL.md"
    expect_validate_pass

    printf -- '---\nname: bad-skill\ndescription: "line separator\xe2\x80\xa8inside"\n---\n' > "$bad_skill/SKILL.md"
    expect_validate_pass

    # A ruby that cannot run (a version-manager shim) must not make valid frontmatter fail
    mkdir -p "$tmp_dir/shim"
    printf '#!/bin/sh\necho "No version is set for command ruby" >&2\nexit 126\n' > "$tmp_dir/shim/ruby"
    chmod +x "$tmp_dir/shim/ruby"
    PATH="$tmp_dir/shim" "$py_abs" -E -S "$GARAGE_PY" validate-skill "$bad_skill" 2>/dev/null | grep -q "^partial:"
    # A trailing newline in the name, and a file that is not UTF-8
    printf -- '---\nname: "bad-skill\\n"\ndescription: ok\n---\n' > "$bad_skill/SKILL.md"
    if "$py_bin" "$GARAGE_PY" validate-skill "$bad_skill" --expect-name $'bad-skill\n' >/dev/null 2>&1; then
      echo "Expected validate-skill to reject a name ending in a newline" >&2
      exit 1
    fi
    printf -- '---\nname: bad-skill\ndescription: caf\xe9\n---\n' > "$bad_skill/SKILL.md"
    local utf8_out
    utf8_out="$("$py_bin" "$GARAGE_PY" validate-skill "$bad_skill" 2>&1 || true)"
    echo "$utf8_out" | grep -q "not valid UTF-8"
    check_yaml_parsers "$py_bin"

    mkdir -p "$fake_garage/skills/alpha/agents"
    echo "interface: {}" > "$fake_garage/skills/alpha/agents/openai.yaml"
    "$py_bin" "$GARAGE_PY" sidecars alpha --for claude | grep -q "agents/openai.yaml.*kept"
    "$py_bin" "$GARAGE_PY" sidecars alpha --for codex | grep -q "agents/openai.yaml.*kept"
    # Deleting Codex symlinks on disk (without unwire) must stop blocking cleanup
    rm "$fake_home/.agents/skills/alpha" "$fake_project/.agents/skills/alpha"
    "$py_bin" "$GARAGE_PY" sidecars alpha --for claude | grep -q "agents/openai.yaml.*removable"
    # A relative Codex symlink resolving to the parked skill must still keep Codex sidecars
    ln -s "../../../garage/skills/alpha" "$fake_home/.agents/skills/alpha"
    "$py_bin" "$GARAGE_PY" sidecars alpha --for claude | grep -q "agents/openai.yaml.*kept"
    rm "$fake_home/.agents/skills/alpha"
    "$py_bin" "$GARAGE_PY" unwire alpha --all >/dev/null
    # Planned Antigravity project wire shares .agents/skills with Codex and must keep agents/openai.yaml
    "$py_bin" "$GARAGE_PY" sidecars alpha --for antigravity | grep -q "agents/openai.yaml.*removable"
    "$py_bin" "$GARAGE_PY" sidecars alpha --for antigravity --scope project | grep -q "agents/openai.yaml.*kept"
    # Claude-only wire inside an ancestor path containing .agents/skills must NOT count as Codex
    local nested_proj="$tmp_dir/nested/.agents/skills/proj"
    mkdir -p "$nested_proj"
    "$py_bin" "$GARAGE_PY" wire alpha --scope project --harness claude --project "$nested_proj" >/dev/null
    "$py_bin" "$GARAGE_PY" sidecars alpha --for claude | grep -q "agents/openai.yaml.*removable"
    "$py_bin" "$GARAGE_PY" unwire alpha --all >/dev/null
    "$py_bin" "$GARAGE_PY" sidecars alpha --for claude | grep -q "agents/openai.yaml.*removable"
    "$py_bin" "$GARAGE_PY" sidecars alpha --for portable | grep -q "agents/openai.yaml.*kept"

    local base_alpha="$tmp_dir/base-alpha"
    cp -R "$fake_garage/skills/alpha" "$base_alpha"
    # Removing a known sidecar and renaming frontmatter name: keep state tracked
    rm -rf "$fake_garage/skills/alpha/agents"
    sed 's/^name: alpha$/name: alpha-renamed/' "$fake_garage/skills/alpha/SKILL.md" > "$tmp_dir/renamed.md"
    mv "$tmp_dir/renamed.md" "$fake_garage/skills/alpha/SKILL.md"
    # Bare parked name must not be shadowed by a matching folder in cwd
    mkdir -p "$fake_project/alpha"
    echo "unrelated project file" > "$fake_project/alpha/README.md"
    [ "$(cd "$fake_project" && "$py_bin" "$GARAGE_PY" skill-state alpha "$base_alpha")" = "tracked" ]
    rm -rf "$fake_project/alpha"
    # Key starting with name: (e.g. name:variant) must NOT be ignored by skill-state
    printf -- '---\nname: alpha\nname:variant: old\ndescription: "a"\n---\n' > "$base_alpha/SKILL.md"
    printf -- '---\nname: alpha-renamed\nname:variant: new\ndescription: "a"\n---\n' > "$fake_garage/skills/alpha/SKILL.md"
    [ "$("$py_bin" "$GARAGE_PY" skill-state alpha "$base_alpha")" = "forked" ]
    # Indented --- inside a block scalar must NOT end frontmatter before name:
    printf -- '---\ndescription: |\n  keep\n  ---\nname: alpha\n---\n' > "$base_alpha/SKILL.md"
    printf -- '---\ndescription: |\n  keep\n  ---\nname: alpha-renamed\n---\n' > "$fake_garage/skills/alpha/SKILL.md"
    [ "$("$py_bin" "$GARAGE_PY" skill-state alpha "$base_alpha")" = "tracked" ]
    # Frontmatter metadata line exceeding 65536 bytes must preserve name: normalization
    "$py_bin" -c '
import pathlib, sys
long_val = "x" * 70000
pathlib.Path(sys.argv[1]).write_text(f"---\nname: alpha\nlong: {long_val}\n---\nbody\n", encoding="utf-8")
pathlib.Path(sys.argv[2]).write_text(f"---\nname: alpha-renamed\nlong: {long_val}\n---\nbody\n", encoding="utf-8")
' "$base_alpha/SKILL.md" "$fake_garage/skills/alpha/SKILL.md"
    [ "$("$py_bin" "$GARAGE_PY" skill-state alpha "$base_alpha")" = "tracked" ]
    "$py_bin" -c '
import pathlib, sys
long_val = "x" * 70000
pathlib.Path(sys.argv[1]).write_text(f"---\nname: alpha-renamed\nlong: {long_val}y\n---\nbody\n", encoding="utf-8")
' "$fake_garage/skills/alpha/SKILL.md"
    [ "$("$py_bin" "$GARAGE_PY" skill-state alpha "$base_alpha")" = "forked" ]
    # Unreadable directory inside skill tree must fail skill-state rather than silently report tracked
    mkdir -p "$fake_garage/skills/alpha/locked"
    echo "secret" > "$fake_garage/skills/alpha/locked/file.md"
    chmod 000 "$fake_garage/skills/alpha/locked"
    if ! ls "$fake_garage/skills/alpha/locked" >/dev/null 2>&1; then
      if "$py_bin" "$GARAGE_PY" skill-state alpha "$base_alpha" >/dev/null 2>&1; then
        chmod 755 "$fake_garage/skills/alpha/locked"
        echo "Expected skill-state to fail on unreadable directory" >&2
        exit 1
      fi
    fi
    chmod 755 "$fake_garage/skills/alpha/locked"
    rm -rf "$fake_garage/skills/alpha/locked"
    # Restore standard alpha SKILL.md for remaining checks
    cat > "$base_alpha/SKILL.md" <<'EOF'
---
name: alpha
description: "Alpha test skill."
---

Run `python3 scripts/audit.py` or `{baseDir}/../../scripts/helper.sh`.
Also call `/beta` when needed.
local tweak
EOF
    cp "$base_alpha/SKILL.md" "$fake_garage/skills/alpha/SKILL.md"
    # Directory symlinks, dangling symlinks, and /dev/zero symlinks are compared by target without following
    ln -s "$tmp_dir" "$fake_garage/skills/alpha/dir-link"
    [ "$("$py_bin" "$GARAGE_PY" skill-state alpha "$base_alpha")" = "forked" ]
    ln -s "$fake_project" "$base_alpha/dir-link"
    [ "$("$py_bin" "$GARAGE_PY" skill-state alpha "$base_alpha")" = "forked" ]
    ln -sfn "$tmp_dir" "$base_alpha/dir-link"
    ln -s "/nonexistent/dangling" "$fake_garage/skills/alpha/dangling-link"
    ln -s "/nonexistent/dangling" "$base_alpha/dangling-link"
    ln -s "/dev/zero" "$fake_garage/skills/alpha/zero-link"
    ln -s "/dev/zero" "$base_alpha/zero-link"
    [ "$("$py_bin" "$GARAGE_PY" skill-state alpha "$base_alpha")" = "tracked" ]
    rm "$fake_garage/skills/alpha/dir-link" "$fake_garage/skills/alpha/dangling-link" "$fake_garage/skills/alpha/zero-link"
    rm "$base_alpha/dir-link" "$base_alpha/dangling-link" "$base_alpha/zero-link"
    # Extra empty directory in skill-state (both normal and --raw) must report forked
    mkdir -p "$fake_garage/skills/alpha/empty-extra"
    [ "$("$py_bin" "$GARAGE_PY" skill-state alpha "$base_alpha")" = "forked" ]
    [ "$("$py_bin" "$GARAGE_PY" skill-state --raw "$fake_garage/skills/alpha" "$base_alpha")" = "forked" ]
    rmdir "$fake_garage/skills/alpha/empty-extra"
    # Editing instructions flips state to forked
    echo "instruction edit" >> "$fake_garage/skills/alpha/SKILL.md"
    [ "$("$py_bin" "$GARAGE_PY" skill-state alpha "$base_alpha")" = "forked" ]
    # Restore alpha SKILL.md name for rebadge test and re-wire
    cp "$base_alpha/SKILL.md" "$fake_garage/skills/alpha/SKILL.md"
    "$py_bin" "$GARAGE_PY" wire alpha --scope user --harness all >/dev/null
    "$py_bin" "$GARAGE_PY" wire alpha --scope project --harness all --project "$fake_project" --exclude >/dev/null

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
    if grep -q "alpha-two" "$fake_project/.git/info/exclude"; then
      echo "Expected alpha-two to be removed from .git/info/exclude" >&2
      exit 1
    fi
    "$py_bin" "$GARAGE_PY" provenance-delete alpha-two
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
  mkdir -p "$OC_TMP/home" "$OC_TMP/config" "$OC_TMP/data" "$OC_TMP/cache" "$OC_TMP/state"
  OC_PORT="$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1]); s.close()')"
  cat > "$OC_TMP/opencode.json" <<EOF
{
  "\$schema": "https://opencode.ai/config.json",
  "plugins": ["$ROOT"]
}
EOF
  HOME="$OC_TMP/home" XDG_CONFIG_HOME="$OC_TMP/config" XDG_DATA_HOME="$OC_TMP/data" \
    XDG_CACHE_HOME="$OC_TMP/cache" XDG_STATE_HOME="$OC_TMP/state" \
    OPENCODE_SERVER_PASSWORD=validate-test OPENCODE_CONFIG="$OC_TMP/opencode.json" \
    opencode serve --port "$OC_PORT" >"$OC_TMP/server.log" 2>&1 &
  OC_PID=$!
  cleanup_oc() {
    kill "$OC_PID" 2>/dev/null || true
    wait "$OC_PID" 2>/dev/null || true
    rm -rf "$OC_TMP"
  }
  trap cleanup_oc EXIT
  for _ in $(seq 1 25); do
    if curl -sf -u opencode:validate-test "http://127.0.0.1:$OC_PORT/api/plugin" 2>/dev/null | grep -q '"id":"garage"'; then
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
