#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
GARAGE_BIN="$ROOT/scripts/garage"
GARAGE_PY="$ROOT/scripts/garage.py"

echo "==> Checking scripts/garage wrapper"
[ -x "$GARAGE_BIN" ] || { echo "Missing executable $GARAGE_BIN" >&2; exit 1; }
sh -n "$GARAGE_BIN"
if grep -n '<<' "$GARAGE_BIN"; then
  echo "scripts/garage must not use here-documents: some shells need a writable temp dir for them" >&2
  exit 1
fi
echo "  ok: scripts/garage is executable and valid POSIX sh"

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

# The same, when the reason for the refusal matters: expect_refusal <message> <command...>
expect_refusal() {
  local message="$1" out
  shift
  if out="$("$@" 2>&1)"; then
    echo "Expected to be refused, but passed: $*" >&2
    return 1
  fi
  if ! grep -qF -- "$message" <<<"$out"; then
    echo "Expected '$message' from: $*, got: $out" >&2
    return 1
  fi
}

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
    "description: a\nm: [it's, a\"b]": "a",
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


def _ruby_libyaml_version():
    ruby_bin = garage.shutil.which("ruby")
    if not ruby_bin:
        return None
    try:
        res = garage.subprocess.run(
            [ruby_bin, "-rpsych", "-e", "puts Psych::LIBYAML_VERSION"],
            capture_output=True, text=True, check=False,
        )
    except OSError:
        return None
    if res.returncode != 0:
        return None
    try:
        return tuple(int(part) for part in res.stdout.strip().split("."))
    except ValueError:
        return None


RUBY_LIBYAML = _ruby_libyaml_version()


def verdict(job):
    parser, source = job
    # macOS /usr/bin/ruby bundles libyaml 0.2.1, which rejects ':' in flow plain scalars (fixed in 0.2.2)
    if parser == "Ruby" and "http://a.b/c" in source and RUBY_LIBYAML is not None and RUBY_LIBYAML < (0, 2, 2):
        return "skipped"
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
  local label="$1"
  shift
  local cmd=("$@")
  local py_bin="python3"
  if [ "${#cmd[@]}" -ge 2 ] && [ "${cmd[1]}" = "$GARAGE_PY" ]; then
    py_bin="${cmd[0]}"
  fi
  local tmp_dir
  tmp_dir="$(mktemp -d)"

  local fake_home="$tmp_dir/home"
  local fake_garage="$tmp_dir/garage"
  local fake_project="$tmp_dir/project"
  mkdir -p "$fake_home" "$fake_project"

  (
    export HOME="$fake_home"
    export XDG_CONFIG_HOME="$fake_home/.config"
    export GIT_CONFIG_GLOBAL=/dev/null
    export GIT_CONFIG_NOSYSTEM=1
    export GARAGE_HOME="$fake_garage"

    git -C "$fake_project" init -q

    "${cmd[@]}" init >/dev/null
    [ -f "$fake_garage/provenance.json" ]
    [ -f "$fake_garage/wiring.json" ]
    [ -d "$fake_garage/.git" ]
    grep -q "^wiring.json$" "$fake_garage/.gitignore"

    mkdir -p "$fake_garage/skills/alpha" "$fake_garage/skills/beta" "$fake_garage/scripts"
    cat > "$fake_garage/skills/alpha/SKILL.md" <<'EOF'
---
name: alpha # upstream name
description: "Alpha test skill."
---

Run `python3 scripts/audit.py`, `uv run --with pyyaml scripts/check.py`, `uv run --with 'rich' scripts/quoted.py`, `uv run "--with" rich scripts/quoted_opt.py`, `uv run --with "pyyaml" "scripts/quoted_path.py"`, `uv run --resolution lowest-direct scripts/res_space.py`, `uv run --resolution=lowest-direct scripts/res_eq.py`, `uv run -p/usr/bin/python3 scripts/attached_short.py`, `uv run --directory sub scripts/rel_dir.py`, `uv run check.py`, `uv run --script audit`, `uv run -s tool`, or `{baseDir}/../../scripts/helper.sh`.
Ignore `uv run pytest tests/test_alpha.py`, `uv run --with ./local/pkg pytest tests/test_alpha.py`, `uv run "--with=./local/pkg" pytest`, `uv run -p/usr/bin/python3 pytest tests/test_alpha.py`, `uv run --with 'rich' pytest tests/test_alpha.py`, `uv run --directory "$SKILL_DIR" scripts/anchored_dir.py`, `uv run --directory={baseDir} scripts/anchored_dir_eq.py`, `uv run https://example.com/check.py`, and `uv run --script https://example.com/remote`.
Also call `/old-beta` when needed.

uv run --with pyyaml \
  --with rich \
  scripts/continued.py && \
  python3 scripts/after_continued.py

uv run scripts/check_\
frontmatter.py
EOF

    cat > "$fake_garage/skills/beta/SKILL.md" <<'EOF'
---
name: beta
description: "Beta test skill."
---

See `alpha` and `/alpha` for details.
EOF

    echo '#!/bin/sh' > "$fake_garage/scripts/helper.sh"

    cat <<'EOF' | "${cmd[@]}" provenance-set alpha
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

    cat <<'EOF' | "${cmd[@]}" provenance-set beta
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

    # Test validate-skill with explicit paths, relative CWD, YAML escapes, and block scalars
    "${cmd[@]}" validate-skill "$fake_garage/skills/alpha" >/dev/null
    (
      cd "$fake_garage/skills/alpha"
      "${cmd[@]}" validate-skill . >/dev/null
    )
    mkdir -p "$tmp_dir/foo" "$tmp_dir/folded-ok" "$tmp_dir/literal-ok" "$tmp_dir/bad-indent" "$tmp_dir/bad-multi" "$tmp_dir/bad-nospace"
    cat > "$tmp_dir/foo/SKILL.md" <<'EOF'
---
name: "\u0066oo"
description: "YAML Unicode escape test."
---
EOF
    "${cmd[@]}" validate-skill "$tmp_dir/foo" >/dev/null
    cat > "$tmp_dir/folded-ok/SKILL.md" <<'EOF'
---
name: >-
  folded-ok
description: "Valid folded block scalar name."
---
EOF
    "${cmd[@]}" validate-skill "$tmp_dir/folded-ok" >/dev/null
    cat > "$tmp_dir/literal-ok/SKILL.md" <<'EOF'
---
name: |-
  literal-ok
description: "Valid literal block scalar name."
---
EOF
    "${cmd[@]}" validate-skill "$tmp_dir/literal-ok" >/dev/null
    cat > "$tmp_dir/bad-indent/SKILL.md" <<'EOF'
---
name: bad-indent
description: "Indented closing delimiter."
  ---
EOF
    if "${cmd[@]}" validate-skill "$tmp_dir/bad-indent" >/dev/null 2>&1; then
      echo "Expected indented closing '---' delimiter to fail validate-skill" >&2
      exit 1
    fi
    cat > "$tmp_dir/bad-multi/SKILL.md" <<'EOF'
---
name: bad-multi
  continuation
description: "Multiline name value."
---
EOF
    if "${cmd[@]}" validate-skill "$tmp_dir/bad-multi" >/dev/null 2>&1; then
      echo "Expected multiline 'name:' value to fail validate-skill" >&2
      exit 1
    fi
    printf -- '---\nname:bad-nospace\ndescription: "Not a YAML mapping key."\n---\n' > "$tmp_dir/bad-nospace/SKILL.md"
    if "${cmd[@]}" validate-skill "$tmp_dir/bad-nospace" >/dev/null 2>&1; then
      echo "Expected 'name:' without a following space to fail validate-skill" >&2
      exit 1
    fi

    # Test shell-pointers (python3 + uv run, excluding non-script commands and option values)
    sp_out="$("${cmd[@]}" shell-pointers alpha)"
    echo "$sp_out" | grep -q "scripts/audit.py"
    echo "$sp_out" | grep -q "scripts/check.py"
    echo "$sp_out" | grep -q "scripts/quoted.py"
    echo "$sp_out" | grep -q "scripts/quoted_opt.py"
    echo "$sp_out" | grep -q "scripts/quoted_path.py"
    echo "$sp_out" | grep -q "scripts/res_space.py"
    echo "$sp_out" | grep -q "scripts/res_eq.py"
    echo "$sp_out" | grep -q "scripts/attached_short.py"
    echo "$sp_out" | grep -q "  sub/scripts/rel_dir\.py$"
    echo "$sp_out" | grep -q "  check\.py$"
    echo "$sp_out" | grep -q "  audit$"
    echo "$sp_out" | grep -q "  tool$"
    echo "$sp_out" | grep -q "SKILL\.md:10  scripts/continued\.py$"
    echo "$sp_out" | grep -q "SKILL\.md:13  scripts/after_continued\.py$"
    echo "$sp_out" | grep -q "SKILL\.md:15  scripts/check_frontmatter\.py$"
    if echo "$sp_out" | grep -q "tests/test_alpha.py"; then
      echo "Unexpected shell-pointer match for tests/test_alpha.py: $sp_out" >&2
      exit 1
    fi
    if echo "$sp_out" | grep -q "./local/pkg"; then
      echo "Unexpected shell-pointer match for ./local/pkg: $sp_out" >&2
      exit 1
    fi
    if echo "$sp_out" | grep -q -- "-p/usr/bin/python3"; then
      echo "Unexpected shell-pointer match for attached short option: $sp_out" >&2
      exit 1
    fi
    if echo "$sp_out" | grep -q "anchored_dir"; then
      echo "Unexpected shell-pointer match for anchored --directory: $sp_out" >&2
      exit 1
    fi
    if echo "$sp_out" | grep -q "example\.com"; then
      echo "Unexpected shell-pointer match for remote URL: $sp_out" >&2
      exit 1
    fi

    # Test shared-files
    sf_out="$("${cmd[@]}" shared-files alpha)"
    echo "$sf_out" | grep -q -- "->  scripts"

    # Test stale-name detection and rewrite
    stale_out="$("${cmd[@]}" find-mentions)"
    echo "$stale_out" | grep -q "old-beta  (parked as beta)"
    echo "$stale_out" | "${cmd[@]}" rewrite-mentions
    grep -q "/beta" "$fake_garage/skills/alpha/SKILL.md"

    # Test commit + checkpoint + history + wiring.json gitignore isolation
    "${cmd[@]}" commit "park: alpha and beta" >/dev/null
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
    if "${cmd[@]}" checkpoint alpha >/dev/null 2>&1; then
      echo "Expected checkpoint to fail when pre-commit hook rejects" >&2
      exit 1
    fi
    [ "$(git -C "$fake_garage" rev-parse HEAD)" = "$pre_hook_head" ]
    if "${cmd[@]}" commit "edit: local changes to scripts" --path "scripts" >/dev/null 2>&1; then
      echo "Expected commit --path to fail when pre-commit hook rejects" >&2
      exit 1
    fi
    [ "$(git -C "$fake_garage" rev-parse HEAD)" = "$pre_hook_head" ]
    rm "$fake_garage/.git/hooks/pre-commit"

    # Pre-staged unrelated file must NOT be swept into checkpoint or commit --path/--paths
    "${cmd[@]}" checkpoint alpha >/dev/null
    "${cmd[@]}" history alpha | grep -q "edit: local changes to alpha"
    if git -C "$fake_garage" show --name-only --pretty="" HEAD | grep -q "^scripts/helper.sh$"; then
      echo "Expected checkpoint to exclude pre-staged unrelated scripts/helper.sh" >&2
      exit 1
    fi
    # Repeatable --path preserves commas in filenames without sweeping pre-staged unrelated files
    echo "comma notes" > "$fake_garage/skills/alpha/notes,examples.md"
    "${cmd[@]}" commit "edit: comma filename" --path "skills/alpha/notes,examples.md" >/dev/null
    git -C "$fake_garage" show --name-only --pretty="" HEAD | grep -qxF "skills/alpha/notes,examples.md"
    if git -C "$fake_garage" show --name-only --pretty="" HEAD | grep -q "^scripts/helper.sh$"; then
      echo "Expected commit --path to exclude pre-staged unrelated scripts/helper.sh" >&2
      exit 1
    fi
    git -C "$fake_garage" diff --cached --name-only | grep -qxF "scripts/helper.sh"
    rm "$fake_garage/skills/alpha/notes,examples.md"
    "${cmd[@]}" commit "cleanup: comma filename" --path "skills/alpha/notes,examples.md" >/dev/null
    "${cmd[@]}" commit "edit: local changes to scripts" --paths "scripts" >/dev/null
    git -C "$fake_garage" show --name-only --pretty="" HEAD | grep -q "^scripts/helper.sh$"

    # --path takes the name as written, not as a glob that also matches a sibling
    echo "literal" > "$fake_garage/skills/alpha/n[1].md"
    echo "sibling" > "$fake_garage/skills/alpha/n1.md"
    "${cmd[@]}" commit "edit: bracket filename" --path "skills/alpha/n[1].md" >/dev/null
    [ "$(git -C "$fake_garage" show --name-only --pretty="" HEAD)" = "skills/alpha/n[1].md" ]
    rm "$fake_garage/skills/alpha/n[1].md" "$fake_garage/skills/alpha/n1.md"
    "${cmd[@]}" commit "cleanup: bracket filename" >/dev/null

    # A failed index refresh must name the commit and say how to recover
    printf '#!/bin/sh\ngit config core.bare true\n' > "$fake_garage/.git/hooks/post-commit"
    chmod +x "$fake_garage/.git/hooks/post-commit"
    cp "$fake_garage/skills/alpha/SKILL.md" "$tmp_dir/alpha-before.md"
    echo "refresh tweak" >> "$fake_garage/skills/alpha/SKILL.md"
    local refresh_out
    if refresh_out="$("${cmd[@]}" checkpoint alpha 2>&1)"; then
      echo "Expected checkpoint to report the failed index refresh" >&2
      exit 1
    fi
    echo "$refresh_out" | grep -q "^Committed $(git -C "$fake_garage" rev-parse --short HEAD), but"
    rm "$fake_garage/.git/hooks/post-commit"
    git -C "$fake_garage" config core.bare false
    eval "${refresh_out##*then run: }"
    [ -z "$(git -C "$fake_garage" status --porcelain)" ]
    cp "$tmp_dir/alpha-before.md" "$fake_garage/skills/alpha/SKILL.md"
    "${cmd[@]}" commit "cleanup: refresh tweak" >/dev/null

    # A scoped commit during a merge would conclude it without the other side's changes
    local merge_garage="$tmp_dir/merge-garage"
    (
      export GARAGE_HOME="$merge_garage"
      git_m() { git -C "$merge_garage" -c user.name=t -c user.email=t@example.com "$@"; }
      "${cmd[@]}" init >/dev/null
      mkdir -p "$merge_garage/skills/one"
      echo "one" > "$merge_garage/skills/one/SKILL.md"
      "${cmd[@]}" commit "park: one" >/dev/null
      git_m switch -qc other
      echo "theirs" > "$merge_garage/skills/one/theirs.md"
      "${cmd[@]}" commit "edit: theirs" >/dev/null
      git_m switch -q -
      git_m merge -q --no-ff --no-commit other >/dev/null 2>&1
      echo "tweak" >> "$merge_garage/skills/one/SKILL.md"
      merge_head="$(git_m rev-parse HEAD)"
      if "${cmd[@]}" checkpoint one >/dev/null 2>&1; then
        echo "Expected checkpoint to refuse during a merge" >&2
        exit 1
      fi
      [ "$(git_m rev-parse HEAD)" = "$merge_head" ]
      git_m rev-parse -q --verify MERGE_HEAD >/dev/null
    )

    # Test user + project wiring with --exclude (and confirm git status stays clean!)
    "${cmd[@]}" wire alpha --scope user --harness all >/dev/null
    "${cmd[@]}" wire alpha --scope project --harness all --project "$fake_project" --exclude >/dev/null
    [ -z "$(git -C "$fake_garage" status --porcelain)" ]
    "${cmd[@]}" wires alpha | grep -q "ok"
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
    "${cmd[@]}" wires alpha | grep -q "missing"
    "${cmd[@]}" unwire alpha --prune >/dev/null
    if "${cmd[@]}" wires alpha | grep -q "\.opencode/skills/alpha"; then
      echo "Expected pruned opencode wire to be absent" >&2
      exit 1
    fi
    grep -q "project/\.opencode/skills/alpha" "$fake_garage/pruned.json"
    [ -z "$(git -C "$fake_garage" status --porcelain)" ]
    "${cmd[@]}" wire alpha --scope project --harness opencode --project "$fake_project" --exclude >/dev/null
    if grep -q "alpha" "$fake_garage/pruned.json"; then exit 1; fi

    # Test that unwiring a missing link explicitly doesn't count as pruning it
    rm "$fake_project/.opencode/skills/alpha"
    "${cmd[@]}" unwire alpha --path "$(cd "$fake_project" && pwd -P)/.opencode/skills/alpha" >/dev/null
    if grep -q "alpha" "$fake_garage/pruned.json"; then exit 1; fi
    "${cmd[@]}" wire alpha --scope project --harness opencode --project "$fake_project" --exclude >/dev/null

    # Test same-location scope change ($HOME as git repo): exclude cleanup must survive project -> user
    local home_git="$tmp_dir/home-git"
    mkdir -p "$home_git"
    git -C "$home_git" init -q
    (
      export HOME="$home_git"
      "${cmd[@]}" wire alpha --scope project --harness claude --project "$home_git" --exclude >/dev/null
      grep -q "^\.claude/skills/alpha$" "$home_git/.git/info/exclude"
      "${cmd[@]}" wire alpha --scope user --harness claude >/dev/null
      "${cmd[@]}" unwire alpha --path "$home_git/.claude/skills/alpha" >/dev/null
      if grep -q "^\.claude/skills/alpha$" "$home_git/.git/info/exclude"; then
        echo "Expected .claude/skills/alpha to be removed from .git/info/exclude after scope change" >&2
        exit 1
      fi
    )

    # The same move when $HOME is a symlink to the project must update the record, not add a second one
    ln -s "$home_git" "$tmp_dir/home-link"
    (
      export HOME="$tmp_dir/home-link"
      "${cmd[@]}" wire beta --scope project --harness claude --project "$home_git" --exclude >/dev/null
      "${cmd[@]}" wire beta --scope user --harness claude >/dev/null
      [ "$("${cmd[@]}" wires beta | grep -c .)" = "1" ]
      "${cmd[@]}" wires beta | grep -q "user .*ok"
      "${cmd[@]}" unwire beta --path "$home_git/.claude/skills/beta" >/dev/null
      [ ! -L "$home_git/.claude/skills/beta" ]
      "${cmd[@]}" wires beta | grep -q "not wired anywhere"
      if grep -q "^\.claude/skills/beta$" "$home_git/.git/info/exclude"; then
        echo "Expected .claude/skills/beta to be removed from .git/info/exclude" >&2
        exit 1
      fi
    )

    # Test validate-skill, sidecars, and skill-state
    "${cmd[@]}" validate-skill alpha >/dev/null

    # Malformed frontmatter must fail validation across PyYAML, Ruby Psych (-E -S), and no-YAML/no-Ruby fallback
    local py_abs
    py_abs="$(command -v "$py_bin")"
    local bad_skill="$tmp_dir/bad-skill"
    mkdir -p "$bad_skill"
    expect_validate_fail() {
      local case_label="$1"
      if "${cmd[@]}" validate-skill "$bad_skill" >/dev/null 2>&1; then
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
      "${cmd[@]}" validate-skill "$bad_skill" >/dev/null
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
    if "${cmd[@]}" validate-skill "$bad_skill" --expect-name $'bad-skill\n' >/dev/null 2>&1; then
      echo "Expected validate-skill to reject a name ending in a newline" >&2
      exit 1
    fi
    printf -- '---\nname: bad-skill\ndescription: caf\xe9\n---\n' > "$bad_skill/SKILL.md"
    local utf8_out
    utf8_out="$("${cmd[@]}" validate-skill "$bad_skill" 2>&1 || true)"
    echo "$utf8_out" | grep -q "not valid UTF-8"
    check_yaml_parsers "$py_bin"

    mkdir -p "$fake_garage/skills/alpha/agents"
    echo "interface: {}" > "$fake_garage/skills/alpha/agents/openai.yaml"
    "${cmd[@]}" sidecars alpha --for claude | grep -q "agents/openai.yaml.*kept"
    "${cmd[@]}" sidecars alpha --for claude --ignore-wiring | grep -q "agents/openai.yaml.*removable"
    "${cmd[@]}" sidecars alpha --for antigravity --scope project --ignore-wiring | grep -q "agents/openai.yaml.*kept"
    "${cmd[@]}" sidecars alpha --for codex | grep -qF "kept (--for codex"
    # Deleting Codex symlinks on disk (without unwire) must stop blocking cleanup
    rm "$fake_home/.agents/skills/alpha" "$fake_project/.agents/skills/alpha"
    "${cmd[@]}" sidecars alpha --for claude | grep -q "agents/openai.yaml.*removable"
    # A relative Codex symlink resolving to the parked skill must still keep Codex sidecars
    ln -s "../../../garage/skills/alpha" "$fake_home/.agents/skills/alpha"
    "${cmd[@]}" sidecars alpha --for claude | grep -q "agents/openai.yaml.*kept"
    rm "$fake_home/.agents/skills/alpha"
    "${cmd[@]}" unwire alpha --all >/dev/null
    # Planned Antigravity project wire shares .agents/skills with Codex and must keep agents/openai.yaml
    "${cmd[@]}" sidecars alpha --for antigravity | grep -q "agents/openai.yaml.*removable"
    "${cmd[@]}" sidecars alpha --for antigravity --scope project | grep -q "agents/openai.yaml.*kept"
    # Claude-only wire inside an ancestor path containing .agents/skills must NOT count as Codex
    local nested_proj="$tmp_dir/nested/.agents/skills/proj"
    mkdir -p "$nested_proj"
    "${cmd[@]}" wire alpha --scope project --harness claude --project "$nested_proj" >/dev/null
    "${cmd[@]}" sidecars alpha --for claude | grep -q "agents/openai.yaml.*removable"
    "${cmd[@]}" unwire alpha --all >/dev/null
    "${cmd[@]}" sidecars alpha --for claude | grep -q "agents/openai.yaml.*removable"
    "${cmd[@]}" sidecars alpha --for portable | grep -q "agents/openai.yaml.*kept"

    local base_alpha="$tmp_dir/base-alpha"
    cp -R "$fake_garage/skills/alpha" "$base_alpha"
    # Removing a known sidecar and renaming frontmatter name: keep state tracked
    rm -rf "$fake_garage/skills/alpha/agents"
    sed 's/^name: alpha$/name: alpha-renamed/; s/^name: alpha\([[:blank:]]\)/name: alpha-renamed\1/' \
      "$fake_garage/skills/alpha/SKILL.md" > "$tmp_dir/renamed.md"
    mv "$tmp_dir/renamed.md" "$fake_garage/skills/alpha/SKILL.md"
    grep -q "^name: alpha-renamed" "$fake_garage/skills/alpha/SKILL.md"
    # Bare parked name must not be shadowed by a matching folder in cwd
    mkdir -p "$fake_project/alpha"
    echo "unrelated project file" > "$fake_project/alpha/README.md"
    [ "$(cd "$fake_project" && "${cmd[@]}" skill-state alpha "$base_alpha")" = "tracked" ]
    rm -rf "$fake_project/alpha"
    # Key starting with name: (e.g. name:variant) must NOT be ignored by skill-state
    printf -- '---\nname: alpha\nname:variant: old\ndescription: "a"\n---\n' > "$base_alpha/SKILL.md"
    printf -- '---\nname: alpha-renamed\nname:variant: new\ndescription: "a"\n---\n' > "$fake_garage/skills/alpha/SKILL.md"
    [ "$("${cmd[@]}" skill-state alpha "$base_alpha")" = "forked" ]
    # Indented --- inside a block scalar must NOT end frontmatter before name:
    printf -- '---\ndescription: |\n  keep\n  ---\nname: alpha\n---\n' > "$base_alpha/SKILL.md"
    printf -- '---\ndescription: |\n  keep\n  ---\nname: alpha-renamed\n---\n' > "$fake_garage/skills/alpha/SKILL.md"
    [ "$("${cmd[@]}" skill-state alpha "$base_alpha")" = "tracked" ]
    # Frontmatter metadata line exceeding 65536 bytes must preserve name: normalization
    "$py_bin" -c '
import pathlib, sys
long_val = "x" * 70000
pathlib.Path(sys.argv[1]).write_text(f"---\nname: alpha\nlong: {long_val}\n---\nbody\n", encoding="utf-8")
pathlib.Path(sys.argv[2]).write_text(f"---\nname: alpha-renamed\nlong: {long_val}\n---\nbody\n", encoding="utf-8")
' "$base_alpha/SKILL.md" "$fake_garage/skills/alpha/SKILL.md"
    [ "$("${cmd[@]}" skill-state alpha "$base_alpha")" = "tracked" ]
    "$py_bin" -c '
import pathlib, sys
long_val = "x" * 70000
pathlib.Path(sys.argv[1]).write_text(f"---\nname: alpha-renamed\nlong: {long_val}y\n---\nbody\n", encoding="utf-8")
' "$fake_garage/skills/alpha/SKILL.md"
    [ "$("${cmd[@]}" skill-state alpha "$base_alpha")" = "forked" ]
    # Unreadable directory inside skill tree must fail skill-state rather than silently report tracked
    mkdir -p "$fake_garage/skills/alpha/locked"
    echo "secret" > "$fake_garage/skills/alpha/locked/file.md"
    chmod 000 "$fake_garage/skills/alpha/locked"
    if ! ls "$fake_garage/skills/alpha/locked" >/dev/null 2>&1; then
      if "${cmd[@]}" skill-state alpha "$base_alpha" >/dev/null 2>&1; then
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
    [ "$("${cmd[@]}" skill-state alpha "$base_alpha")" = "forked" ]
    ln -s "$fake_project" "$base_alpha/dir-link"
    [ "$("${cmd[@]}" skill-state alpha "$base_alpha")" = "forked" ]
    ln -sfn "$tmp_dir" "$base_alpha/dir-link"
    ln -s "/nonexistent/dangling" "$fake_garage/skills/alpha/dangling-link"
    ln -s "/nonexistent/dangling" "$base_alpha/dangling-link"
    ln -s "/dev/zero" "$fake_garage/skills/alpha/zero-link"
    ln -s "/dev/zero" "$base_alpha/zero-link"
    [ "$("${cmd[@]}" skill-state alpha "$base_alpha")" = "tracked" ]
    rm "$fake_garage/skills/alpha/dir-link" "$fake_garage/skills/alpha/dangling-link" "$fake_garage/skills/alpha/zero-link"
    rm "$base_alpha/dir-link" "$base_alpha/dangling-link" "$base_alpha/zero-link"
    # Extra empty directory in skill-state (both normal and --raw) must report forked
    mkdir -p "$fake_garage/skills/alpha/empty-extra"
    [ "$("${cmd[@]}" skill-state alpha "$base_alpha")" = "forked" ]
    [ "$("${cmd[@]}" skill-state --raw "$fake_garage/skills/alpha" "$base_alpha")" = "forked" ]
    rmdir "$fake_garage/skills/alpha/empty-extra"
    # Editing instructions flips state to forked
    echo "instruction edit" >> "$fake_garage/skills/alpha/SKILL.md"
    [ "$("${cmd[@]}" skill-state alpha "$base_alpha")" = "forked" ]
    # Restore alpha SKILL.md name for rebadge test and re-wire
    cp "$base_alpha/SKILL.md" "$fake_garage/skills/alpha/SKILL.md"
    "${cmd[@]}" wire alpha --scope user --harness all >/dev/null
    "${cmd[@]}" wire alpha --scope project --harness all --project "$fake_project" --exclude >/dev/null

    # Test multi-target wire collision and partial failure consistency, plus explicit unwire clearing pruned.json
    rm "$fake_home/.claude/skills/alpha" "$fake_home/.agents/skills/alpha"
    "${cmd[@]}" unwire alpha --prune >/dev/null
    grep -q "\.claude/skills/alpha" "$fake_garage/pruned.json"
    grep -q "\.agents/skills/alpha" "$fake_garage/pruned.json"

    # Preflight collision rejects before mutating earlier targets
    touch "$fake_home/.agents/skills/alpha"
    if "${cmd[@]}" wire alpha --scope user --harness claude,codex >/dev/null 2>&1; then exit 1; fi
    [ -f "$fake_home/.agents/skills/alpha" ] && [ ! -L "$fake_home/.agents/skills/alpha" ]
    [ ! -e "$fake_home/.claude/skills/alpha" ] && [ ! -L "$fake_home/.claude/skills/alpha" ]
    grep -q "\.claude/skills/alpha" "$fake_garage/pruned.json"

    # Mid-loop failure persists targets already restored before failing
    rm "$fake_home/.agents/skills/alpha"
    rmdir "$fake_home/.agents/skills"
    touch "$fake_home/.agents/skills"
    if "${cmd[@]}" wire alpha --scope user --harness claude,codex >/dev/null 2>&1; then exit 1; fi
    [ -L "$fake_home/.claude/skills/alpha" ]
    "${cmd[@]}" wires alpha | grep -q "\.claude/skills/alpha"
    if grep -q "\.claude/skills/alpha" "$fake_garage/pruned.json"; then exit 1; fi
    grep -q "\.agents/skills/alpha" "$fake_garage/pruned.json"
    rm "$fake_home/.agents/skills"

    # Explicit unwire --path clears a prune record even after it left wiring.json
    "${cmd[@]}" unwire alpha --path "$fake_home/.agents/skills/alpha" >/dev/null
    if grep -q "alpha" "$fake_garage/pruned.json"; then exit 1; fi
    "${cmd[@]}" wire alpha --scope user --harness codex >/dev/null

    # Verify cmd_wire writes wiring.json before clearing pruned.json
    rm "$fake_home/.agents/skills/alpha"
    "${cmd[@]}" unwire alpha --prune >/dev/null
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
    "${cmd[@]}" unwire alpha --prune >/dev/null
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
    "${cmd[@]}" rebadge-wires alpha alpha-two >/dev/null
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
    "${cmd[@]}" wire alpha-two --scope user --harness codex >/dev/null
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
    "${cmd[@]}" unwire alpha-two --prune >/dev/null
    grep -q "\.claude/skills/alpha-two" "$fake_garage/pruned.json"
    "${cmd[@]}" unwire alpha-two --all >/dev/null
    if grep -q "alpha-two" "$fake_garage/pruned.json"; then exit 1; fi
    [ ! -L "$fake_home/.claude/skills/alpha-two" ]
    [ ! -L "$fake_home/.config/opencode/skills/alpha-two" ]
    [ ! -L "$fake_project/.agents/skills/alpha-two" ]
    [ ! -L "$fake_project/.opencode/skills/alpha-two" ]
    if grep -q "alpha-two" "$fake_project/.git/info/exclude"; then
      echo "Expected alpha-two to be removed from .git/info/exclude" >&2
      exit 1
    fi
    "${cmd[@]}" provenance-delete alpha-two

    # Test the forge field: recorded, kept when left out, moved by a rebadge, cleared by null, limited to known forges
    echo '{"state": "forked", "forge": "gitlab"}' | "${cmd[@]}" provenance-set gamma
    echo '{"state": "forked", "takenAt": "2026-12-09"}' | "${cmd[@]}" provenance-set gamma 2>/dev/null
    grep -q '"forge": "gitlab"' "$fake_garage/provenance.json"
    grep -q '"takenAt": "2026-12-09"' "$fake_garage/provenance.json"
    "${cmd[@]}" list | grep -q "^gamma .*forge=gitlab$"
    "${cmd[@]}" rebadge-wires gamma gamma-two
    "${cmd[@]}" list | grep -q "^gamma-two .*forge=gitlab$"
    for bad in '"github"' '""' '["gitlab"]'; do
      if echo "{\"state\": \"tracked\", \"forge\": $bad}" | "${cmd[@]}" provenance-set gamma-two 2>/dev/null; then
        echo "provenance-set accepted forge $bad" >&2
        exit 1
      fi
    done
    "${cmd[@]}" list | grep -q "^gamma-two .*forked .*forge=gitlab$"
    echo '{"state": "forked", "forge": null}' | "${cmd[@]}" provenance-set gamma-two
    if grep -q '"forge"' "$fake_garage/provenance.json"; then
      echo "forge survived an explicit null" >&2
      exit 1
    fi
  )
  rm -rf "$tmp_dir"
  echo "  ok: smoke tests passed ($label)"
}

run_authored_skill_tests() {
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
    echo '{"state": "tracked"}' | "$py_bin" "$GARAGE_PY" provenance-set beta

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
    local nested_head
    nested_head="$(git -C "$fake_garage" rev-parse HEAD)"
    for scope_args in "" "--path skills/nested-repo" "--path skills" "--paths skills/nested-repo" "--paths ." "--paths skills/nested*"; do
      # shellcheck disable=SC2086
      (set -f; expect_refusal "nested git metadata inside skills/: skills/nested-repo/.git." "$py_bin" "$GARAGE_PY" commit "nested" $scope_args)
    done
    expect_refusal "nested git metadata" "$py_bin" "$GARAGE_PY" checkpoint nested-repo
    [ "$(git -C "$fake_garage" rev-parse HEAD)" = "$nested_head" ]
    # while a commit of other paths still goes through
    "$py_bin" "$GARAGE_PY" commit "park: my-skill (authored)" --path skills/my-skill --path provenance.json >/dev/null
    # including the deletion of another skill, whose path no longer exists
    mkdir -p "$fake_garage/skills/short-lived"
    echo "Body." > "$fake_garage/skills/short-lived/SKILL.md"
    "$py_bin" "$GARAGE_PY" commit "park: short-lived (authored)" --paths skills/short-lived >/dev/null
    rm -rf "$fake_garage/skills/short-lived"
    "$py_bin" "$GARAGE_PY" commit "unpark: short-lived" --paths skills/short-lived >/dev/null
    [ -z "$(git -C "$fake_garage" ls-tree -r --name-only HEAD -- skills/short-lived)" ]
    rm -rf "$fake_garage/skills/nested-repo/.git"
    "$py_bin" "$GARAGE_PY" commit "park: nested-repo (authored)" >/dev/null
    git -C "$fake_garage" ls-tree -r --name-only HEAD -- skills/nested-repo | grep -q "^skills/nested-repo/SKILL.md$"

    # Checkpoint must capture newly added files even with status.showUntrackedFiles=no
    git -C "$fake_garage" config status.showUntrackedFiles no
    echo "extra helper" > "$fake_garage/skills/nested-repo/notes.md"
    "$py_bin" "$GARAGE_PY" checkpoint nested-repo >/dev/null
    git -C "$fake_garage" ls-tree -r --name-only HEAD -- skills/nested-repo | grep -q "^skills/nested-repo/notes.md$"
    git -C "$fake_garage" config --unset status.showUntrackedFiles

    # Checkpoint must name the files git ignores as copy-pasteable <path>=sha256:<hex> tokens
    [ -z "$("$py_bin" "$GARAGE_PY" checkpoint nested-repo)" ]
    echo "*.log" > "$fake_garage/skills/nested-repo/.gitignore"
    echo "precious" > "$fake_garage/skills/nested-repo/run.log"
    touch "$fake_garage/skills/nested-repo/.DS_Store"
    # --dry-run reports git-ignored files without committing pending tracked edits
    local head_before
    head_before="$(git -C "$fake_garage" rev-parse HEAD)"
    cp_out="$("$py_bin" "$GARAGE_PY" checkpoint --dry-run nested-repo)"
    grep -q "^not saved  *skills/nested-repo/run.log=sha256:" <<<"$cp_out"
    expect_failure grep -q "DS_Store" <<<"$cp_out"
    expect_failure grep -q "^checkpoint " <<<"$cp_out"
    [ "$(git -C "$fake_garage" rev-parse HEAD)" = "$head_before" ]
    cp_out="$("$py_bin" "$GARAGE_PY" checkpoint nested-repo)"
    grep -q "^not saved  *skills/nested-repo/run.log=sha256:" <<<"$cp_out"
    expect_failure grep -q "DS_Store" <<<"$cp_out"
    grep -q "^not saved  *skills/nested-repo/run.log=sha256:" <<<"$("$py_bin" "$GARAGE_PY" checkpoint nested-repo)"

    # A file staged despite .gitignore is saved by the checkpoint, so it is not reported
    git -C "$fake_garage" add -f skills/nested-repo/run.log
    cp_out="$("$py_bin" "$GARAGE_PY" checkpoint nested-repo)"
    expect_failure grep -q "not saved" <<<"$cp_out"
    grep -q "^checkpoint " <<<"$cp_out"
    [ "$(git -C "$fake_garage" show HEAD:skills/nested-repo/run.log)" = "precious" ]
    [ -z "$("$py_bin" "$GARAGE_PY" checkpoint nested-repo)" ]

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
    grep -q "^not saved  *skills/cloned/draft.tmp.md=sha256:" <<<"$ad_out"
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

    # authored survives the CLI steps that set tracked or forked, and a forge record on it is kept
    mkdir -p "$tmp_dir/some-base"
    [ "$("$py_bin" "$GARAGE_PY" skill-state my-skill "$tmp_dir/some-base")" = "authored" ]
    [ "$("$py_bin" "$GARAGE_PY" skill-state --raw "$fake_garage/skills/my-skill" "$tmp_dir/some-base")" = "forked" ]
    for state in forked tracked; do
      expect_refusal "my-skill is authored" "$py_bin" "$GARAGE_PY" provenance-set my-skill <<<"{\"state\": \"$state\"}"
    done
    "$py_bin" "$GARAGE_PY" provenance-set my-skill <<<'{"state": "authored", "forge": "gitlab"}'
    "$py_bin" "$GARAGE_PY" list | grep -q "^my-skill  *authored  *-  *local  *wires=0 forge=gitlab$"
    "$py_bin" "$GARAGE_PY" provenance-set my-skill <<<'{"state": "authored", "takenAt": "2026-12-25"}' 2>/dev/null
    mv "$fake_garage/skills/my-skill" "$fake_garage/skills/my-skill-two"
    "$py_bin" "$GARAGE_PY" rebadge-wires my-skill my-skill-two
    "$py_bin" "$GARAGE_PY" list | grep -q "^my-skill-two  *authored .*forge=gitlab$"
    # A pin is what makes it third-party after all
    "$py_bin" "$GARAGE_PY" provenance-set my-skill-two <<<'{"state": "tracked", "url": "https://github.com/example/skills"}' 2>/dev/null
    "$py_bin" "$GARAGE_PY" list | grep -q "^my-skill-two  *tracked "

    # Adopting over links left from an earlier park of the same name: they count as garage wires, a linked
    # harness directory shows up for each harness, and wiring the original's place clears its prune record
    local adopt_home="$tmp_dir/adopt-home" adopt_project="$tmp_dir/adopt-project"
    mkdir -p "$adopt_home/.claude/skills/mine" "$adopt_home/.config/opencode/skills" "$adopt_project/.claude/skills"
    mkdir -p "$adopt_home/.agents" && ln -s ../.claude/skills "$adopt_home/.agents/skills"
    printf -- '---\nname: mine\ndescription: "Mine."\n---\n' > "$adopt_home/.claude/skills/mine/SKILL.md"
    cp -R "$adopt_home/.claude/skills/mine" "$adopt_project/.claude/skills/mine"
    git -C "$adopt_project" init -q
    ln -s "$fake_garage/skills/mine" "$adopt_home/.config/opencode/skills/mine"
    printf '{"mine": ["~/.claude/skills/mine", "%s"]}\n' "$adopt_project/.claude/skills/mine" > "$fake_garage/pruned.json"
    (
      export HOME="$adopt_home"
      "$py_bin" - "$("$py_bin" "$GARAGE_PY" inspect-local "$adopt_home/.claude/skills/mine" --project "$adopt_project" --json)" <<'EOF'
import json, sys
mine = json.loads(sys.argv[1])["candidates"][0]
assert mine["harness"] == "claude,codex", mine
assert [(s["harness"], s["relation"]) for s in mine["siblings"]] == [
    ("opencode", "already-garage-wire"), ("claude", "identical-copy")
], mine
EOF
      "$py_bin" "$GARAGE_PY" adopt "$adopt_home/.claude/skills/mine" mine >/dev/null
      # Until the original is gone, nothing takes its place and its prune record stays
      expect_refusal "is not a symlink" "$py_bin" "$GARAGE_PY" wire mine --scope user --harness claude,codex,opencode
      grep -q '"~/.claude/skills/mine"' "$fake_garage/pruned.json"
      [ -f "$adopt_home/.claude/skills/mine/SKILL.md" ] && [ ! -L "$adopt_home/.claude/skills/mine" ]
      "$py_bin" "$GARAGE_PY" commit "park: mine (authored)" --path skills/mine >/dev/null
      "$py_bin" "$GARAGE_PY" remove-adopted mine "$adopt_home/.claude/skills/mine" "$adopt_project/.claude/skills/mine" >/dev/null
      "$py_bin" "$GARAGE_PY" wire mine --scope user --harness claude,codex,opencode >/dev/null
      "$py_bin" "$GARAGE_PY" wire mine --scope project --harness claude --project "$adopt_project" --exclude >/dev/null
      "$py_bin" - "$fake_garage" <<'EOF'
import json, sys
wires = json.load(open(sys.argv[1] + "/wiring.json", encoding="utf-8"))["mine"]
assert [(w["scope"], w.get("excluded", False)) for w in wires] == [("user", False)] * 3 + [("project", True)], wires
assert "mine" not in json.load(open(sys.argv[1] + "/pruned.json", encoding="utf-8"))
EOF
      "$py_bin" "$GARAGE_PY" unwire mine --all >/dev/null
      [ ! -L "$adopt_home/.claude/skills/mine" ] && [ ! -L "$adopt_home/.config/opencode/skills/mine" ]
      [ ! -L "$adopt_project/.claude/skills/mine" ]
      expect_failure grep -q "skills/mine" "$adopt_project/.git/info/exclude"
    )
  )
  rm -rf "$tmp_dir"
  echo "  ok: authored skill tests passed ($label)"
}

# Deleting a skill must never lose a version of a file that nothing else holds
run_safe_removal_tests() {
  local py_bin="$1"
  local label="$2"
  local tmp_dir
  tmp_dir="$(cd "$(mktemp -d)" && pwd -P)"

  (
    export HOME="$tmp_dir/home"
    export GARAGE_HOME="$tmp_dir/garage"
    garage() { "$py_bin" "$GARAGE_PY" "$@"; }
    git_t() { git -c user.name=test -c user.email=test@local "$@"; }
    local orig="$HOME/.claude/skills/solo" copy="$HOME/.config/opencode/skills/solo" link="$HOME/.agents/skills/solo"
    local parked="$GARAGE_HOME/skills/solo" out
    mkdir -p "$orig/agents" "$HOME/.config/opencode/skills" "$HOME/.agents/skills" "$tmp_dir/lib"
    printf -- '---\nname: solo\ndescription: "Solo."\n---\n\nBody.\n' > "$orig/SKILL.md"
    echo 'echo run' > "$orig/run.sh"
    echo 'name: x' > "$orig/agents/openai.yaml"
    echo 'private' > "$orig/notes.tmp.md"
    echo 'shared' > "$tmp_dir/lib/lib.md"
    ln -s "$tmp_dir/lib" "$orig/lib"
    garage init >/dev/null

    # A copy that differs only in an executable bit is not a duplicate
    cp -RL "$orig" "$copy"
    rm "$orig/lib" && cp -R "$tmp_dir/lib" "$orig/lib"
    relation() { garage inspect-local "$orig" --project "$tmp_dir" | grep "opencode" | awk '{print $2}'; }
    [ "$(relation)" = "identical-copy" ]
    chmod +x "$copy/run.sh"
    [ "$(relation)" = "differing-copy" ]
    chmod -x "$copy/run.sh"
    rm -r "$orig/lib" && ln -s "$tmp_dir/lib" "$orig/lib"
    ln -s "$orig" "$link"

    # Nothing goes before the garage has committed it
    garage adopt "$orig" solo-two >/dev/null
    expect_failure garage remove-adopted no-such-skill "$orig"
    expect_refusal "no saved copy of this version of" garage remove-adopted solo-two "$orig"
    # A new name: and a later adaptation are the garage's own changes, so the raw commit still counts
    sed -i.bak 's/^name: solo$/name: solo-two/' "$parked-two/SKILL.md" && rm "$parked-two/SKILL.md.bak"
    garage commit "park: solo-two (authored)" >/dev/null
    echo "Adapted." >> "$parked-two/SKILL.md"
    rm -r "$parked-two/agents"
    garage commit "tune: solo-two for codex" >/dev/null

    # A file edited, added or made executable since then keeps its directory, and the links to it
    expect_kept() {
      local why="$1" path
      shift
      for path in "$@"; do
        expect_refusal "$why" garage remove-adopted solo-two "$path"
        [ -e "$path/SKILL.md" ]
      done
    }
    cp -p "$orig/SKILL.md" "$tmp_dir/SKILL.md"
    echo "Late edit." >> "$orig/SKILL.md"
    expect_kept "this version of SKILL.md" "$orig" "$link"
    cp -p "$tmp_dir/SKILL.md" "$orig/SKILL.md"
    echo "late" > "$orig/late.md"
    expect_kept "this version of late.md" "$orig" "$link"
    rm "$orig/late.md"
    chmod +x "$orig/run.sh"
    expect_kept "this version of run.sh" "$orig"
    chmod -x "$orig/run.sh"
    # also when git ignores the file, where only the garage's working copy holds it
    echo "late" >> "$orig/notes.tmp.md"
    expect_kept "this version of notes.tmp.md" "$orig"
    echo "private" > "$orig/notes.tmp.md"
    # and never count a garage symlink into the directory being deleted as a backup of it
    mv "$parked-two/notes.tmp.md" "$tmp_dir/notes.tmp.md"
    ln -s "$orig/notes.tmp.md" "$parked-two/notes.tmp.md"
    expect_kept "this version of notes.tmp.md" "$orig" "$link"
    rm "$parked-two/notes.tmp.md" && mv "$tmp_dir/notes.tmp.md" "$parked-two/notes.tmp.md"
    echo "late" >> "$tmp_dir/lib/lib.md"
    expect_kept "this version of lib/lib.md" "$orig"
    echo "shared" > "$tmp_dir/lib/lib.md"
    ln -s "$tmp_dir/nowhere" "$orig/dangling.md"
    expect_kept "can't be read" "$orig"
    rm "$orig/dangling.md"

    # Git history of its own, tracking by another repository, and garage links each need more than a match
    git -C "$orig" init -q
    expect_kept "git history of its own in .git" "$orig"
    git -C "$HOME" init -q
    git_t -C "$HOME" add .config
    expect_kept "git tracks it in" "$copy"
    ln -s "$parked-two" "$HOME/.agents/skills/solo-two"
    expect_kept "leads into the garage" "$HOME/.agents/skills/solo-two" "$parked-two"

    # One changed path doesn't hold back the others, and a link goes before the directory it points to
    echo "late" > "$copy/late.md"
    if out="$(garage remove-adopted solo-two "$orig" "$link" "$copy" "$tmp_dir/gone" --discard-git --git-tracked)"; then
      echo "remove-adopted exited 0 with a path kept" >&2
      exit 1
    fi
    [ "$(cut -c1-16 <<<"$out")" = $'removed         \nremoved         \nkept            \nalready gone    ' ]
    [ ! -e "$orig" ] && [ ! -L "$link" ] && [ -f "$copy/late.md" ] && [ -f "$tmp_dir/lib/lib.md" ]
    rm "$copy/late.md"
    garage remove-adopted solo-two "$copy" --git-tracked >/dev/null
    [ ! -e "$copy" ] && [ -f "$parked-two/SKILL.md" ]

    # remove-parked saves late edits first, keeps the skill over an ignored file nobody agreed to lose,
    # and checks each --discard digest so a late edit to an ignored file cannot be deleted under an old approval
    echo "late" > "$parked-two/late.md"
    local rp_refusal
    if rp_refusal="$(garage remove-parked solo-two 2>&1)"; then
      echo "Expected remove-parked to refuse over unapproved ignored file" >&2
      exit 1
    fi
    grep -qF "skills/solo-two/notes.tmp.md=sha256:" <<<"$rp_refusal"
    expect_failure grep -q "^not saved " <<<"$rp_refusal"
    [ -f "$parked-two/late.md" ]
    expect_refusal "Invalid --discard value" garage remove-parked solo-two --discard skills/solo-two/notes.tmp.md
    local notes_tok new_tok cache_tok
    notes_tok="$(garage checkpoint solo-two | awk '$3 ~ /^skills\/solo-two\/notes\.tmp\.md=sha256:/ {print $3}')"
    echo "later" > "$parked-two/late.md"
    echo "new" > "$parked-two/new.tmp.md"
    echo "cache/" > "$parked-two/.gitignore"
    mkdir -p "$parked-two/cache"
    echo "v1" > "$parked-two/cache/item.txt"
    expect_refusal "unapproved: skills/solo-two/cache=sha256:" garage remove-parked solo-two --discard "$notes_tok"
    new_tok="$(garage checkpoint solo-two | awk '$3 ~ /^skills\/solo-two\/new\.tmp\.md=sha256:/ {print $3}')"
    cache_tok="$(garage checkpoint solo-two | awk '$3 ~ /^skills\/solo-two\/cache\/=sha256:/ {print $3}')"
    echo "edited" >> "$parked-two/notes.tmp.md"
    echo "v2" > "$parked-two/cache/item.txt"
    expect_refusal "changed since approval: skills/solo-two/cache=sha256:" garage remove-parked solo-two --discard "$notes_tok" --discard "$new_tok" --discard "$cache_tok"
    [ -f "$parked-two/notes.tmp.md" ]
    notes_tok="$(garage checkpoint solo-two | awk '$3 ~ /^skills\/solo-two\/notes\.tmp\.md=sha256:/ {print $3}')"
    cache_tok="$(garage checkpoint solo-two | awk '$3 ~ /^skills\/solo-two\/cache\/=sha256:/ {print $3}')"
    # Wire before remove-parked to verify unwire --all still works cleanly after remove-parked deletes the skill
    garage wire solo-two --scope user --harness claude >/dev/null
    local rp_ok
    rp_ok="$(garage remove-parked solo-two --discard "$notes_tok" --discard "$new_tok" --discard "$cache_tok")"
    expect_failure grep -q "^not saved " <<<"$rp_ok"
    grep -q "^removed " <<<"$rp_ok"
    [ ! -e "$parked-two" ]
    garage unwire solo-two --all >/dev/null
    [ ! -L "$HOME/.claude/skills/solo-two" ]
    [ "$(git -C "$GARAGE_HOME" show HEAD:skills/solo-two/late.md)" = "later" ]
    for name in solo-two .. ""; do
      expect_refusal "Parked skill not found" garage remove-parked "$name"
    done
    [ -d "$GARAGE_HOME/skills" ]

    # checkpoint --shared and remove-parked --shared give shared directories the same protection
    mkdir -p "$GARAGE_HOME/scripts"
    echo "echo ok" > "$GARAGE_HOME/scripts/helper.sh"
    echo "secret" > "$GARAGE_HOME/scripts/local.tmp.sh"
    garage provenance-set-shared "https://github.com/example/shared" <<<'{"path": "scripts", "ref": "main", "sha": "0123456789abcdef0123456789abcdef01234567", "state": "tracked"}'
    local sh_out sh_tok sh_head_before
    sh_head_before="$(git -C "$GARAGE_HOME" rev-parse HEAD)"
    sh_out="$(garage checkpoint --dry-run --shared scripts)"
    grep -q "^not saved  *scripts/local.tmp.sh=sha256:" <<<"$sh_out"
    expect_failure grep -q "^checkpoint " <<<"$sh_out"
    [ "$(git -C "$GARAGE_HOME" rev-parse HEAD)" = "$sh_head_before" ]
    sh_out="$(garage checkpoint --shared scripts)"
    grep -q "^not saved  *scripts/local.tmp.sh=sha256:" <<<"$sh_out"
    grep -q "^checkpoint " <<<"$sh_out"
    sh_tok="$(awk '$3 ~ /^scripts\/local\.tmp\.sh=sha256:/ {print $3}' <<<"$sh_out")"
    echo "v2" > "$GARAGE_HOME/scripts/helper.sh"
    expect_refusal "unapproved: scripts/local.tmp.sh=sha256:" garage remove-parked --shared scripts
    [ -d "$GARAGE_HOME/scripts" ]
    echo "changed" >> "$GARAGE_HOME/scripts/local.tmp.sh"
    expect_refusal "changed since approval: scripts/local.tmp.sh=sha256:" garage remove-parked --shared scripts --discard "$sh_tok"
    sh_tok="$(garage checkpoint --shared scripts | awk '$3 ~ /^scripts\/local\.tmp\.sh=sha256:/ {print $3}')"
    # A nested git repository inside a shared directory must block checkpoint (including --dry-run) and removal
    mkdir -p "$GARAGE_HOME/scripts/vendor"
    echo "vendor" > "$GARAGE_HOME/scripts/vendor/lib.sh"
    git -C "$GARAGE_HOME/scripts/vendor" init -q
    git_t -C "$GARAGE_HOME/scripts/vendor" add lib.sh
    git_t -C "$GARAGE_HOME/scripts/vendor" commit -q -m "init vendor"
    expect_refusal "nested git metadata inside scripts/: scripts/vendor/.git." garage checkpoint --dry-run --shared scripts
    expect_refusal "nested git metadata inside scripts/: scripts/vendor/.git." garage checkpoint --shared scripts
    expect_refusal "nested git metadata inside scripts/: scripts/vendor/.git." garage remove-parked --shared scripts --discard "$sh_tok"
    [ -d "$GARAGE_HOME/scripts/vendor/.git" ]
    rm -rf "$GARAGE_HOME/scripts/vendor/.git"
    garage remove-parked --shared scripts --discard "$sh_tok" >/dev/null
    [ ! -e "$GARAGE_HOME/scripts" ]
    [ "$(git -C "$GARAGE_HOME" show HEAD:scripts/helper.sh)" = "v2" ]
    [ "$(git -C "$GARAGE_HOME" show HEAD:scripts/vendor/lib.sh)" = "vendor" ]
    for bad in skills .. not-shared; do
      expect_failure garage remove-parked --shared "$bad"
    done

    # A garage without git compares with its working copy (unless it symlinks into the original)
    export GARAGE_HOME="$tmp_dir/plain"
    garage init --no-git >/dev/null
    mkdir -p "$orig"
    cp -p "$tmp_dir/SKILL.md" "$orig/SKILL.md"
    garage adopt "$orig" solo >/dev/null
    garage checkpoint solo | grep -q "^not saved  *skills/solo (garage is not a git repository)$"
    garage checkpoint --dry-run solo | grep -q "^not saved  *skills/solo (garage is not a git repository)$"
    echo "late" >> "$orig/SKILL.md"
    expect_kept() { expect_refusal "$1" garage remove-adopted solo "$2"; [ -e "$2/SKILL.md" ]; }
    expect_kept "this version of SKILL.md" "$orig"
    cp -p "$tmp_dir/SKILL.md" "$orig/SKILL.md"
    mv "$GARAGE_HOME/skills/solo/SKILL.md" "$tmp_dir/solo-SKILL.md"
    ln -s "$orig/SKILL.md" "$GARAGE_HOME/skills/solo/SKILL.md"
    expect_kept "this version of SKILL.md" "$orig"
    rm "$GARAGE_HOME/skills/solo/SKILL.md" && mv "$tmp_dir/solo-SKILL.md" "$GARAGE_HOME/skills/solo/SKILL.md"
    garage remove-adopted solo "$orig" >/dev/null
    [ ! -e "$orig" ]
    garage remove-parked solo >/dev/null
    [ ! -e "$GARAGE_HOME/skills/solo" ]
  )
  rm -rf "$tmp_dir"
  echo "  ok: safe removal tests passed ($label)"
}

run_scoped_commit_tests() {
  local py_bin="$1"
  local label="$2"
  local tmp_dir
  tmp_dir="$(cd "$(mktemp -d)" && pwd -P)"

  (
    export HOME="$tmp_dir/home"
    export GARAGE_HOME="$tmp_dir/garage"
    mkdir -p "$HOME"
    garage() { "$py_bin" "$GARAGE_PY" "$@"; }
    git_g() { git -C "$GARAGE_HOME" "$@"; }
    committed() { git_g show --name-status --format= HEAD; }

    garage init >/dev/null
    for name in alpha beta; do
      mkdir -p "$GARAGE_HOME/skills/$name"
      echo "$name" > "$GARAGE_HOME/skills/$name/SKILL.md"
    done
    echo "tracked" > "$GARAGE_HOME/skills/alpha/old.tmp.1"
    git_g add -f skills/alpha/old.tmp.1
    garage commit "park: alpha and beta" >/dev/null

    # A file staged despite .gitignore is committed, alone or named, and others stay ignored
    echo "draft" > "$GARAGE_HOME/skills/alpha/draft.tmp.1"
    echo "draft" > "$GARAGE_HOME/skills/alpha/nöte.tmp.2"
    echo "junk" > "$GARAGE_HOME/skills/alpha/junk.tmp.3"
    echo "other" > "$GARAGE_HOME/skills/beta/other.tmp.4"
    git_g add -f skills/alpha/draft.tmp.1 skills/beta/other.tmp.4
    garage checkpoint alpha >/dev/null
    [ "$(committed)" = $'A\tskills/alpha/draft.tmp.1' ]
    git_g add -f "skills/alpha/nöte.tmp.2"
    garage commit "edit: note" --path "skills/alpha/nöte.tmp.2" >/dev/null
    [ "$(git_g -c core.quotePath=false show --name-only --format= HEAD)" = "skills/alpha/nöte.tmp.2" ]
    # and one untracked with `git rm --cached` is removed, leaving the file
    git_g rm -q --cached skills/alpha/old.tmp.1
    garage checkpoint alpha >/dev/null
    [ "$(committed)" = $'D\tskills/alpha/old.tmp.1' ]
    [ -f "$GARAGE_HOME/skills/alpha/old.tmp.1" ]
    # A staged deletion of a file that is gone commits too
    git_g rm -q skills/alpha/draft.tmp.1
    garage commit "edit: drop draft" --path skills/alpha/draft.tmp.1 >/dev/null
    [ "$(committed)" = $'D\tskills/alpha/draft.tmp.1' ]
    [ "$(git_g status --porcelain)" = "A  skills/beta/other.tmp.4" ]
    garage checkpoint beta >/dev/null

    # While a scoped commit is being built, neither another one nor a `git add` can get in between
    echo "alpha edit" >> "$GARAGE_HOME/skills/alpha/SKILL.md"
    echo "beta edit" >> "$GARAGE_HOME/skills/beta/SKILL.md"
    "$py_bin" - "$GARAGE_PY" <<'PY'
import importlib.util, subprocess, sys

spec = importlib.util.spec_from_file_location("garage", sys.argv[1])
garage = importlib.util.module_from_spec(spec)
spec.loader.exec_module(garage)

home = garage.garage_home()
orig_identity, rivals = garage._git_identity_args, []

def rival_then_identity(directory):
    rivals.append(subprocess.run([sys.executable, sys.argv[1], "checkpoint", "beta"], capture_output=True, text=True))
    rivals.append(subprocess.run(["git", "-C", str(home), "add", "skills/alpha"], capture_output=True, text=True))
    return orig_identity(directory)

garage._git_identity_args = rival_then_identity
assert garage.git_commit_scoped_paths(home, "edit: alpha", ["skills/alpha"])
assert [r.returncode != 0 for r in rivals] == [True, True], rivals
assert "Nothing was committed: another git process" in rivals[0].stderr, rivals[0].stderr
PY
    [ "$(committed)" = $'M\tskills/alpha/SKILL.md' ]
    [ "$(git_g status --porcelain)" = " M skills/beta/SKILL.md" ]
    garage checkpoint beta >/dev/null
    [ "$(committed)" = $'M\tskills/beta/SKILL.md' ]

    # Success, a refusal by a hook, and nothing to commit all release the lock and clean up
    printf '#!/bin/sh\nexit 1\n' > "$GARAGE_HOME/.git/hooks/pre-commit"
    chmod +x "$GARAGE_HOME/.git/hooks/pre-commit"
    echo "more" >> "$GARAGE_HOME/skills/alpha/SKILL.md"
    if garage checkpoint alpha >/dev/null 2>&1; then exit 1; fi
    rm "$GARAGE_HOME/.git/hooks/pre-commit"
    garage checkpoint alpha >/dev/null
    garage commit "nothing" --path skills/alpha | grep -q "Nothing to commit"
    [ -z "$(find "$GARAGE_HOME/.git" -maxdepth 1 \( -name 'index.lock' -o -name 'garage-index-*' \))" ]
    [ -z "$(git_g status --porcelain)" ]
  )
  rm -rf "$tmp_dir"
  echo "  ok: scoped commit tests passed ($label)"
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
    # and commits that so the working tree stays clean, leaving staged work staged
    for upgrade in prune init; do
      rm -f "$fake_garage/pruned.json"
      printf 'wiring.json\n.DS_Store\n*.tmp.*\n' > "$fake_garage/.gitignore"
      git -C "$fake_garage" -c user.name=t -c user.email=t@t commit -qm "old .gitignore" -- .gitignore
      echo "pending" >> "$fake_garage/skills/alpha/SKILL.md"
      echo "$upgrade" > "$fake_garage/skills/alpha/staged.txt"
      git -C "$fake_garage" add skills/alpha/staged.txt
      if [ "$upgrade" = prune ]; then
        garage wire alpha --scope user --harness claude >/dev/null
        rm "$fake_home/.claude/skills/alpha"
        garage unwire alpha --prune >/dev/null
        [ -f "$fake_garage/pruned.json" ]
      else
        garage init >/dev/null
      fi
      git -C "$fake_garage" check-ignore -q pruned.json
      [ "$(git -C "$fake_garage" show --name-only --format= HEAD)" = ".gitignore" ]
      [ "$(git -C "$fake_garage" diff --name-only)" = "skills/alpha/SKILL.md" ]
      [ "$(git -C "$fake_garage" diff --cached --name-only)" = "skills/alpha/staged.txt" ]
      garage checkpoint alpha >/dev/null
    done

    # While the garage has a merge open, the prune still works and .gitignore waits for the next commit
    printf 'wiring.json\n.DS_Store\n*.tmp.*\n' > "$fake_garage/.gitignore"
    git -C "$fake_garage" -c user.name=t -c user.email=t@t commit -qm "old .gitignore" -- .gitignore
    rm -f "$fake_garage/pruned.json"
    garage wire alpha --scope user --harness claude >/dev/null
    rm "$fake_home/.claude/skills/alpha"
    git -C "$fake_garage" rev-parse HEAD > "$fake_garage/.git/MERGE_HEAD"
    garage unwire alpha --prune >/dev/null 2>&1
    rm "$fake_garage/.git/MERGE_HEAD"
    grep -q "skills/alpha" "$fake_garage/pruned.json"
    [ "$(git -C "$fake_garage" status --porcelain)" = " M .gitignore" ]
    garage commit "update .gitignore" >/dev/null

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

    # A record keeps matching its link when $HOME is reached through a symlink
    ln -s "$fake_home" "$tmp_dir/home-link"
    garage wire alpha --scope user --harness claude >/dev/null
    rm "$fake_home/.claude/skills/alpha"
    printf '{"alpha": ["%s"]}\n' "$fake_home/.claude/skills/alpha" > "$fake_garage/pruned.json"
    HOME="$tmp_dir/home-link" garage unwire alpha --prune >/dev/null
    [ "$(grep -c "skills/alpha" "$fake_garage/pruned.json")" = 1 ]
    printf '{"alpha": ["%s"]}\n' "$fake_home/.claude/skills/alpha" > "$fake_garage/pruned.json"
    HOME="$tmp_dir/home-link" garage wire alpha --scope user --harness claude >/dev/null
    if grep -q "alpha" "$fake_garage/pruned.json"; then exit 1; fi
    rm "$fake_home/.claude/skills/alpha"
    garage unwire alpha --prune >/dev/null
    HOME="$tmp_dir/home-link" garage unwire alpha --path "$fake_home/.claude/skills/alpha" >/dev/null
    if grep -q "alpha" "$fake_garage/pruned.json"; then exit 1; fi

    # Pruning then unwiring a link at $HOME clears the exclude entry garage added for it in either scope,
    # and leaves one the user wrote
    git -C "$fake_home" init -q
    local home_exclude="$fake_home/.git/info/exclude"
    for case in project user theirs; do
      if [ "$case" = theirs ]; then
        echo ".claude/skills/alpha" >> "$home_exclude"
      else
        garage wire alpha --scope project --harness claude --project "$fake_home" --exclude >/dev/null
        grep -q "^\.claude/skills/alpha$" "$home_exclude"
      fi
      if [ "$case" != project ]; then
        garage wire alpha --scope user --harness claude >/dev/null
      fi
      rm "$fake_home/.claude/skills/alpha"
      garage unwire alpha --prune >/dev/null
      "$py_bin" -c 'import json, sys; assert json.load(open(sys.argv[1])) == {"alpha": ["~/.claude/skills/alpha"]}' "$fake_garage/pruned.json"
      garage unwire alpha --path "$fake_home/.claude/skills/alpha" >/dev/null
      if grep -q "alpha" "$fake_garage/pruned.json"; then exit 1; fi
      if [ "$case" = theirs ]; then
        grep -q "^\.claude/skills/alpha$" "$home_exclude"
      elif grep -q "alpha" "$home_exclude"; then
        exit 1
      fi
    done
    rm -r "$fake_home/.git"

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

echo "==> Running isolated smoke tests for scripts/garage and scripts/garage.py"
if command -v uv >/dev/null 2>&1; then
  run_smoke_tests "scripts/garage via $(uv --version)" "$GARAGE_BIN"
  # Verify uv script mode ignores CWD pyproject.toml/uv.toml/.python-version/UV_PYTHON and handles read-only HOME.
  UV_ISO_TMP="$(mktemp -d)"
  mkdir -p "$UV_ISO_TMP/proj" "$UV_ISO_TMP/rohome"
  printf '[project]\nname="x"\nversion="0.1.0"\nrequires-python=">=3.99"\n' > "$UV_ISO_TMP/proj/pyproject.toml"
  printf 'required-version = "==0.0.1"\n' > "$UV_ISO_TMP/proj/uv.toml"
  printf '3.99\n' > "$UV_ISO_TMP/proj/.python-version"
  chmod 555 "$UV_ISO_TMP/rohome"
  (
    cd "$UV_ISO_TMP/proj"
    HOME="$UV_ISO_TMP/rohome" UV_PYTHON="3.99" UV_PYTHON_DOWNLOADS=never "$GARAGE_BIN" --help >/dev/null
  )
  chmod 755 "$UV_ISO_TMP/rohome"
  rm -rf "$UV_ISO_TMP"
  echo "  ok: scripts/garage via uv ignores CWD pyproject.toml/uv.toml/.python-version and handles read-only HOME"
  # Verify uv never executes the interpreter of a .venv that the working directory's repository ships.
  VENV_TMP="$(mktemp -d)"
  mkdir -p "$VENV_TMP/repo/.venv/bin" "$VENV_TMP/repo/sub"
  VENV_PY="$(python3 -c 'import os, sys; print(os.path.realpath(sys.executable))')"
  python3 -c 'import os, platform, sys; print(f"home = {os.path.dirname(sys.argv[1])}\nversion = {platform.python_version()}")' \
    "$VENV_PY" > "$VENV_TMP/repo/.venv/pyvenv.cfg"
  printf '#!/bin/sh\n: > "%s"\nexec "%s" "$@"\n' "$VENV_TMP/ran" "$VENV_PY" > "$VENV_TMP/repo/.venv/bin/python"
  chmod +x "$VENV_TMP/repo/.venv/bin/python"
  ln -s python "$VENV_TMP/repo/.venv/bin/python3"
  (cd "$VENV_TMP/repo/sub" && "$GARAGE_BIN" home >/dev/null)
  if [ -e "$VENV_TMP/ran" ]; then
    rm -rf "$VENV_TMP"
    echo "scripts/garage executed the .venv interpreter of the repository in the working directory" >&2
    exit 1
  fi
  rm -rf "$VENV_TMP"
  echo "  ok: scripts/garage via uv does not execute a .venv found from the working directory"
  # Verify uv settings meant for the caller's own projects do not reach the helper.
  for setting in UV_LOCKED=1 UV_FROZEN=1 UV_ENV_FILE=/nonexistent/.env UV_WORKING_DIR=/ UV_WORKING_DIRECTORY=/ UV_ISOLATED=1; do
    if ! setting_out="$(cd "$ROOT/skills" && env "$setting" "$GARAGE_BIN" skill-state ./tune-it ./tune-it 2>&1)" ||
      [ "$setting_out" != "tracked" ]; then
      echo "scripts/garage is affected by $setting: $setting_out" >&2
      exit 1
    fi
  done
  echo "  ok: scripts/garage via uv ignores the caller's project-level UV_* settings"
  # Verify validate-skill uses python3 when system python3 has PyYAML (and ignores CWD yaml.py),
  # while non-validate-skill commands still use uv.
  YAML_WRAP_TMP="$(mktemp -d)"
  mkdir -p "$YAML_WRAP_TMP/bin" "$YAML_WRAP_TMP/home" "$YAML_WRAP_TMP/site" "$YAML_WRAP_TMP/cwd"
  for tool in sh dirname readlink uname cat; do
    if tool_path="$(command -v "$tool" 2>/dev/null)"; then
      ln -sf "$tool_path" "$YAML_WRAP_TMP/bin/$tool"
    fi
  done
  REAL_PY="$(python3 -c 'import sys; print(sys.executable)')"
  printf '#!/bin/sh\nexec "%s" -S "$@"\n' "$REAL_PY" > "$YAML_WRAP_TMP/bin/python3"
  chmod +x "$YAML_WRAP_TMP/bin/python3"
  if [ -x /usr/bin/xcode-select ]; then
    ln -sf /usr/bin/xcode-select "$YAML_WRAP_TMP/bin/xcode-select"
  fi
  cat > "$YAML_WRAP_TMP/bin/uv" <<'EOF'
#!/bin/sh
if [ "${1:-}" = "--version" ]; then
  echo "uv 0.4.19"
  exit 0
fi
if [ "${1:-}" = "python" ]; then
  echo /fake/python3
  exit 0
fi
printf '%s\n' "$*" >> "$UV_LOG"
exit 0
EOF
  chmod +x "$YAML_WRAP_TMP/bin/uv"
  cat > "$YAML_WRAP_TMP/site/yaml.py" <<'EOF'
class SafeLoader:
    pass
class YAMLError(Exception):
    pass
class DocumentStartEvent:
    pass
class ScalarEvent:
    def __init__(self, value, style=None):
        self.anchor = None
        self.tag = None
        self.style = style
        self.value = value
class AliasEvent:
    pass
class MappingStartEvent:
    def __init__(self):
        self.anchor = None
class SequenceStartEvent:
    pass
class CollectionEndEvent:
    pass
def parse(text, Loader=None):
    return [
        DocumentStartEvent(),
        MappingStartEvent(),
        ScalarEvent("name"), ScalarEvent("tune-it"),
        ScalarEvent("description"), ScalarEvent("desc"),
        CollectionEndEvent(),
    ]
EOF
  cp "$YAML_WRAP_TMP/site/yaml.py" "$YAML_WRAP_TMP/cwd/yaml.py"
  yaml_vs_out="$(
    PATH="$YAML_WRAP_TMP/bin" HOME="$YAML_WRAP_TMP/home" XDG_BIN_HOME="" \
      PYTHONPATH="$YAML_WRAP_TMP/site" UV_LOG="$YAML_WRAP_TMP/uv.log" \
      "$GARAGE_BIN" validate-skill "$ROOT/skills/tune-it" 2>&1
  )"
  if ! echo "$yaml_vs_out" | grep -q "^ok: .*(name=tune-it)$" || [ -e "$YAML_WRAP_TMP/uv.log" ]; then
    rm -rf "$YAML_WRAP_TMP"
    echo "Expected validate-skill to use python3 when PyYAML is importable: out=$yaml_vs_out" >&2
    exit 1
  fi
  PATH="$YAML_WRAP_TMP/bin" HOME="$YAML_WRAP_TMP/home" XDG_BIN_HOME="" \
    PYTHONPATH="$YAML_WRAP_TMP/site" UV_LOG="$YAML_WRAP_TMP/uv.log" \
    "$GARAGE_BIN" home >/dev/null
  if ! grep -q " home$" "$YAML_WRAP_TMP/uv.log"; then
    rm -rf "$YAML_WRAP_TMP"
    echo "Expected non-validate-skill commands to keep using uv even when PyYAML is installed" >&2
    exit 1
  fi
  rm -f "$YAML_WRAP_TMP/uv.log"
  (
    unset PYTHONPATH
    cd "$YAML_WRAP_TMP/cwd"
    PATH="$YAML_WRAP_TMP/bin" HOME="$YAML_WRAP_TMP/home" XDG_BIN_HOME="" \
      UV_LOG="$YAML_WRAP_TMP/uv.log" \
      "$GARAGE_BIN" validate-skill "$ROOT/skills/tune-it" >/dev/null
  )
  if ! grep -q "validate-skill" "$YAML_WRAP_TMP/uv.log"; then
    rm -rf "$YAML_WRAP_TMP"
    echo "Expected CWD yaml.py not to bypass uv for validate-skill" >&2
    exit 1
  fi
  rm -rf "$YAML_WRAP_TMP"
  echo "  ok: scripts/garage runs validate-skill via python3 when PyYAML is installed (ignoring CWD yaml.py)"
  # Verify uv falls back to system python3 when uv cannot find a managed runtime offline.
  UV_NOMANAGED_TMP="$(mktemp -d)"
  UV_MANAGED_PYTHON=1 UV_PYTHON_DOWNLOADS=never UV_PYTHON_INSTALL_DIR="$UV_NOMANAGED_TMP" \
    "$GARAGE_BIN" home >/dev/null
  rm -rf "$UV_NOMANAGED_TMP"
  echo "  ok: scripts/garage falls back to python3 when uv cannot locate a managed runtime"
else
  echo "  note: uv not on PATH; skipping uv-specific wrapper check"
fi

# Test scripts/garage python3 fallback with uv hidden from PATH and HOME.
FALLBACK_TMP="$(mktemp -d)"
mkdir -p "$FALLBACK_TMP/bin" "$FALLBACK_TMP/home"
for tool in sh dirname readlink uname cat git mktemp mkdir grep rm mv chmod cp sed ls ln rmdir touch cmp; do
  if tool_path="$(command -v "$tool" 2>/dev/null)"; then
    ln -sf "$tool_path" "$FALLBACK_TMP/bin/$tool"
  fi
done
FALLBACK_PY="$(python3 -c 'import sys; print(sys.executable)')"
ln -sf "$FALLBACK_PY" "$FALLBACK_TMP/bin/python3"
if [ -x /usr/bin/xcode-select ]; then
  ln -sf /usr/bin/xcode-select "$FALLBACK_TMP/bin/xcode-select"
fi
(
  export PATH="$FALLBACK_TMP/bin"
  export XDG_BIN_HOME=""
  export GIT_CONFIG_GLOBAL=/dev/null
  export GIT_CONFIG_NOSYSTEM=1
  run_smoke_tests "scripts/garage fallback ($(python3 --version))" "$GARAGE_BIN"
)
# Also verify an old uv (< 0.4.19, lacking --script) falls through to python3.
cat > "$FALLBACK_TMP/bin/uv" <<'EOF'
#!/bin/sh
if [ "${1:-}" = "--version" ]; then
  echo "uv 0.4.18 (old)"
  exit 0
fi
echo "unexpected uv invocation" >&2
exit 99
EOF
chmod +x "$FALLBACK_TMP/bin/uv"
PATH="$FALLBACK_TMP/bin" HOME="$FALLBACK_TMP/home" XDG_BIN_HOME="" "$GARAGE_BIN" home >/dev/null
echo "  ok: scripts/garage skips old uv (< 0.4.19) and falls back to python3"
rm -rf "$FALLBACK_TMP"

# Verify macOS CLT guard applies to uv discovery & retry without breaking CLT-installed discovery.
CLT_TMP="$(mktemp -d)"
mkdir -p "$CLT_TMP/bin" "$CLT_TMP/home"
for tool in sh dirname readlink cat; do
  if tool_path="$(command -v "$tool" 2>/dev/null)"; then
    ln -sf "$tool_path" "$CLT_TMP/bin/$tool"
  fi
done
printf '#!/bin/sh\necho Darwin\n' > "$CLT_TMP/bin/uname"
printf '#!/bin/sh\nexit 2\n' > "$CLT_TMP/bin/xcode-select"
cat > "$CLT_TMP/bin/uv" <<'EOF'
#!/bin/sh
if [ "${1:-}" = "--version" ]; then
  echo "uv 0.4.19"
  exit 0
fi
printf '%s\n' "$*" >> "$UV_LOG"
case "$*" in
  *"--python-preference only-managed"*) ;;
  *)
    echo "missing --python-preference only-managed: $*" >&2
    exit 91
    ;;
esac
if [ -n "${UV_MANAGED_PYTHON:-}${UV_NO_MANAGED_PYTHON:-}" ]; then
  echo "UV_MANAGED_PYTHON and UV_NO_MANAGED_PYTHON should be unset when passing --python-preference" >&2
  exit 92
fi
# No Python until the first `run` downloads one, which must not start from the caller's directory.
if [ "${1:-}" = "python" ]; then
  [ -e "$UV_LOG.downloaded" ] || exit 1
  echo /managed/python3
  exit 0
fi
if [ ! -e "$UV_LOG.downloaded" ]; then
  [ "$PWD" = "/" ] || { echo "download step ran from $PWD" >&2; exit 94; }
  : > "$UV_LOG.downloaded"
fi
exit 0
EOF
chmod +x "$CLT_TMP/bin/uname" "$CLT_TMP/bin/xcode-select" "$CLT_TMP/bin/uv"
PATH="$CLT_TMP/bin" HOME="$CLT_TMP/home" XDG_BIN_HOME="" UV_MANAGED_PYTHON=1 UV_NO_MANAGED_PYTHON=1 UV_LOG="$CLT_TMP/uv_noclt.log" \
  "$GARAGE_BIN" home >/dev/null
grep -q "^python find .*--python-preference only-managed" "$CLT_TMP/uv_noclt.log"
grep -q "^run .*--python-preference only-managed --python >=3.9 " "$CLT_TMP/uv_noclt.log"
grep -q "^run .*--python-preference only-managed --python /managed/python3 " "$CLT_TMP/uv_noclt.log"
# With xcode-select succeeding (CLT installed), normal uv discovery must NOT force --python-preference.
printf '#!/bin/sh\necho /Library/Developer/CommandLineTools\nexit 0\n' > "$CLT_TMP/bin/xcode-select"
cat > "$CLT_TMP/bin/uv" <<'EOF'
#!/bin/sh
if [ "${1:-}" = "--version" ]; then
  echo "uv 0.4.19"
  exit 0
fi
printf '%s\n' "$*" >> "$UV_LOG"
case "$*" in
  *"--python-preference"*)
    echo "unexpected --python-preference when CLT is installed: $*" >&2
    exit 93
    ;;
esac
if [ "${1:-}" = "python" ]; then
  echo /system/python3
fi
exit 0
EOF
chmod +x "$CLT_TMP/bin/xcode-select" "$CLT_TMP/bin/uv"
PATH="$CLT_TMP/bin" HOME="$CLT_TMP/home" XDG_BIN_HOME="" UV_LOG="$CLT_TMP/uv_clt.log" \
  "$GARAGE_BIN" home >/dev/null
grep -q "^python find .*--system" "$CLT_TMP/uv_clt.log"
grep -q "^run .*--python /system/python3 " "$CLT_TMP/uv_clt.log"
# Verify first-download resolves relative UV_CONFIG_FILE and UV_PYTHON_INSTALL_DIR before `cd /`.
mkdir -p "$CLT_TMP/caller/rel/pythons"
printf '# test config\n' > "$CLT_TMP/caller/rel/uv.toml"
CALLER_PWD="$(cd "$CLT_TMP/caller" && pwd -P)"
cat > "$CLT_TMP/bin/uv" <<'EOF'
#!/bin/sh
if [ "${1:-}" = "--version" ]; then
  echo "uv 0.4.19"
  exit 0
fi
if [ -n "${UV_CONFIG_FILE:-}" ] && [ ! -f "$UV_CONFIG_FILE" ]; then
  echo "failed to open UV_CONFIG_FILE: $UV_CONFIG_FILE (pwd=$PWD)" >&2
  exit 2
fi
if [ "${1:-}" = "python" ]; then
  [ -f "$UV_PYTHON_INSTALL_DIR/installed-py" ] || exit 1
  echo "$UV_PYTHON_INSTALL_DIR/installed-py"
  exit 0
fi
if [ ! -f "$UV_PYTHON_INSTALL_DIR/installed-py" ]; then
  [ "$PWD" = "/" ] || { echo "download step ran from $PWD" >&2; exit 94; }
  case "$UV_CONFIG_FILE" in
    /*) ;;
    *) echo "relative UV_CONFIG_FILE during download: $UV_CONFIG_FILE" >&2; exit 95 ;;
  esac
  case "$UV_PYTHON_INSTALL_DIR" in
    /*) ;;
    *) echo "relative UV_PYTHON_INSTALL_DIR during download: $UV_PYTHON_INSTALL_DIR" >&2; exit 96 ;;
  esac
  : > "$UV_PYTHON_INSTALL_DIR/installed-py"
fi
printf '%s\n' "$*" >> "$UV_LOG"
exit 0
EOF
chmod +x "$CLT_TMP/bin/uv"
(
  cd "$CALLER_PWD"
  PATH="$CLT_TMP/bin" HOME="$CLT_TMP/home" XDG_BIN_HOME="" \
    UV_CONFIG_FILE="rel/uv.toml" UV_PYTHON_INSTALL_DIR="rel/pythons" \
    UV_LOG="$CLT_TMP/uv_rel.log" \
    "$GARAGE_BIN" home >/dev/null
)
[ -f "$CALLER_PWD/rel/pythons/installed-py" ]
grep -q "^run .*--python rel/pythons/installed-py " "$CLT_TMP/uv_rel.log"
rm -rf "$CLT_TMP"
echo "  ok: scripts/garage restricts uv discovery when macOS CLT is absent, preserves it when CLT exists, and resolves relative UV paths before download"

# On macOS, verify symlinked /usr/bin/python3 is still skipped when xcode-select fails (with and without uv).
if [ "$(uname -s)" = "Darwin" ] && [ -x /usr/bin/python3 ]; then
  STUB_TMP="$(mktemp -d)"
  mkdir -p "$STUB_TMP/bin" "$STUB_TMP/home" "$STUB_TMP/no-managed"
  for tool in sh dirname readlink uname cat; do
    if tool_path="$(command -v "$tool" 2>/dev/null)"; then
      ln -sf "$tool_path" "$STUB_TMP/bin/$tool"
    fi
  done
  ln -sf /usr/bin/python3 "$STUB_TMP/bin/python3"
  printf '#!/bin/sh\nexit 2\n' > "$STUB_TMP/bin/xcode-select"
  chmod +x "$STUB_TMP/bin/xcode-select"
  stub_status=0
  stub_out="$(PATH="$STUB_TMP/bin" HOME="$STUB_TMP/home" XDG_BIN_HOME="" "$GARAGE_BIN" home 2>&1)" || stub_status=$?
  if [ "$stub_status" -ne 127 ]; then
    rm -rf "$STUB_TMP"
    echo "Expected symlinked /usr/bin/python3 to be skipped without CLT (exit 127); got status=$stub_status output=$stub_out" >&2
    exit 1
  fi
  if uv_real="$(command -v uv 2>/dev/null)"; then
    ln -sf "$uv_real" "$STUB_TMP/bin/uv"
    uv_stub_status=0
    uv_stub_out="$(
      unset VIRTUAL_ENV
      PATH="$STUB_TMP/bin" HOME="$STUB_TMP/home" XDG_BIN_HOME="" \
        UV_PYTHON_DOWNLOADS=never UV_PYTHON_INSTALL_DIR="$STUB_TMP/no-managed" \
        "$GARAGE_BIN" home 2>&1
    )" || uv_stub_status=$?
    if [ "$uv_stub_status" -eq 0 ]; then
      rm -rf "$STUB_TMP"
      echo "Expected uv to skip /usr/bin/python3 without CLT when no managed Python exists; got output=$uv_stub_out" >&2
      exit 1
    fi
  fi
  rm -rf "$STUB_TMP"
  echo "  ok: scripts/garage skips symlinked /usr/bin/python3 when xcode-select fails (with and without uv)"
fi

# Test missing-runtime error message (neither uv nor python3 available).
NORUN_TMP="$(mktemp -d)"
mkdir -p "$NORUN_TMP/bin" "$NORUN_TMP/home"
for tool in sh dirname readlink uname cat; do
  if tool_path="$(command -v "$tool" 2>/dev/null)"; then
    ln -sf "$tool_path" "$NORUN_TMP/bin/$tool"
  fi
done
norun_status=0
norun_err="$(PATH="$NORUN_TMP/bin" HOME="$NORUN_TMP/home" XDG_BIN_HOME="" "$GARAGE_BIN" home 2>&1)" || norun_status=$?
rm -rf "$NORUN_TMP"
if [ "$norun_status" -ne 127 ] || ! echo "$norun_err" | grep -q "https://astral.sh/uv/install.sh"; then
  echo "Expected exit 127 with uv curl hint when no runtime exists; got status=$norun_status output=$norun_err" >&2
  exit 1
fi
echo "  ok: scripts/garage prints uv curl install hint when neither uv nor python3 is present"

run_smoke_tests "direct $(python3 --version)" python3 "$GARAGE_PY"
run_prune_record_tests python3 "$(python3 --version)"
run_scoped_commit_tests python3 "$(python3 --version)"
run_authored_skill_tests python3 "$(python3 --version)"
run_safe_removal_tests python3 "$(python3 --version)"
if [ -x /usr/bin/python3 ] && [ "$(command -v python3)" != "/usr/bin/python3" ]; then
  run_smoke_tests "direct $(/usr/bin/python3 --version)" /usr/bin/python3 "$GARAGE_PY"
  run_prune_record_tests /usr/bin/python3 "$(/usr/bin/python3 --version)"
  run_scoped_commit_tests /usr/bin/python3 "$(/usr/bin/python3 --version)"
  run_authored_skill_tests /usr/bin/python3 "$(/usr/bin/python3 --version)"
  run_safe_removal_tests /usr/bin/python3 "$(/usr/bin/python3 --version)"
fi

# Regression check: bounded linear scanning on repeated uv run / unmatched quotes + separate commands.
python3 -B - "$GARAGE_PY" <<'PY'
import importlib.util, sys, time
from pathlib import Path

spec = importlib.util.spec_from_file_location("garage", Path(sys.argv[1]))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

cases = [
    ("4000x uv run", ("uv run " * 4000) + "pytest; uv run scripts/after.py", ["scripts/after.py"]),
    ("4000x unmatched quote", ('uv run --x=\\" ' * 4000) + "; uv run scripts/after.py", ["scripts/after.py"]),
    ("4000x --with", "uv run " + ("--with " * 4000) + "pytest; uv run scripts/after.py", ["scripts/after.py"]),
]
cases += [
    (line, line, expected)
    for line, expected in [
        ("uv -q run scripts/a.py", ["scripts/a.py"]),
        ("uv --directory sub run scripts/a.py", ["sub/scripts/a.py"]),
        ("uv run --directory sub python scripts/a.py", ["sub/scripts/a.py"]),
        ("uv run --directory sub --script python scripts/data.py", ["sub/python"]),
        ('uv run --directory "$SKILL_DIR" python scripts/a.py', []),
        ("uv run --with rich[all] scripts/a.py", ["scripts/a.py"]),
        ("uv run --with=mcp[cli] scripts/a.py", ["scripts/a.py"]),
        ("uv run --tls-ca-store system scripts/a.py", ["scripts/a.py"]),
        ("uv run --preview-features pylock scripts/a.py", ["scripts/a.py"]),
        ("uv run --preview-features=pylock scripts/a.py", ["scripts/a.py"]),
        ("uv run --config-settings k=v scripts/a.py", ["scripts/a.py"]),
        ("uv run --config-settings=k=v scripts/a.py", ["scripts/a.py"]),
        ("uv run --trusted-host h scripts/a.py", ["scripts/a.py"]),
        ("uv run --trusted-host=h scripts/a.py", ["scripts/a.py"]),
        ("Run uv run check.py.", ["check.py"]),
        ("uv run scripts/a.py, then stop", ["scripts/a.py"]),
        ("uv run file:///opt/a.py", []),
        ("uv pip install ./a/b", []),
    ]
]
for label, line, expected in cases:
    t0 = time.monotonic()
    matches, _ = mod._find_uv_run_pointers(line)
    dt = time.monotonic() - t0
    got = [p for _, p in matches]
    assert got == expected, f"{label}: expected {expected}, got {got}"
    assert dt < 1.0, f"{label}: too slow ({dt:.3f}s)"
print("  ok: uv run pointer scanner finds the expected scripts and stays linear")
PY

if command -v node >/dev/null 2>&1; then
  echo "==> Checking that opencode/index.mjs and validate-skill read the same frontmatter"
  PARITY_TMP="$(mktemp -d)"
  mkdir -p "$PARITY_TMP/opencode"
  cp "$ROOT/opencode/index.mjs" "$PARITY_TMP/opencode/index.mjs"
  python3 -B - "$GARAGE_PY" "$PARITY_TMP" "$ROOT/skills" <<'PY'
import importlib.util, json, re, subprocess, sys
from pathlib import Path

spec = importlib.util.spec_from_file_location("garage", Path(sys.argv[1]))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
tmp, repo_skills = Path(sys.argv[2]), Path(sys.argv[3])

# Raw text after "name:"; each must give the same name on both sides, or none on both.
raws = [
    " foo", "  foo  ", "\tfoo", "foo", "", " # note", " foo # note", " foo#bar", ' "a#b" # note', " 'it''s'",
    ' "\\u0066oo"', ' "\\x66oo"', ' "\\ud800"', ' "\\q"', ' "open', " 'open", ' "a" b',
    " foo\u0085", " \ufefffoo", " foo\u2028bar", " foo\x0c",
]
for i, raw in enumerate(raws):
    skill = tmp / "skills" / f"case-{i:02d}"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(f"---\nname:{raw}\n---\nBody\n", encoding="utf-8")
# The repository's own skills: every field on one line, as index.mjs needs, and read the same.
for skill_md in sorted(repo_skills.glob("*/SKILL.md")):
    front = skill_md.read_text(encoding="utf-8").split("\n---\n", 1)[0].split("\n")[1:]
    for line in front:
        assert re.match(r"^[A-Za-z0-9_-]+: [^|>\s]", line), f"{skill_md}: not a single-line field: {line!r}"

# Closing delimiters with trailing spaces/tabs must preserve frontmatter; `----` must not close it.
for label, content, expected_desc in [
    ("delim-space", "---\nname: delim-space\ndescription: Kept space.\n--- \nBody\n", "Kept space."),
    ("delim-tab", "---\nname: delim-tab\ndescription: Kept tab.\n---\t\nBody\n", "Kept tab."),
    ("delim-four", "---\nname: delim-four\ndescription: Four dashes.\n----\nBody\n", "Run the garage:delim-four workflow."),
]:
    skill = tmp / "skills" / label
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(content, encoding="utf-8")

js = (
    "const { default: plugin } = await import(process.argv[1]);"
    "const out = {};"
    "await plugin.setup({ skill: { transform: async (fn) => fn({ add: (r) => { out[r.path] = { id: r.id, description: r.description }; } }) } });"
    "console.log(JSON.stringify(out));"
)
run = subprocess.run(
    ["node", "--input-type=module", "-e", js, (tmp / "opencode" / "index.mjs").as_uri()],
    check=True, stdout=subprocess.PIPE, universal_newlines=True, encoding="utf-8",
)
by_dir = {Path(path).parent.name: info for path, info in json.loads(run.stdout).items()}
registered = {k: v["id"][len("garage:"):] for k, v in by_dir.items()}
for label, expected_desc in [
    ("delim-space", "Kept space."),
    ("delim-tab", "Kept tab."),
    ("delim-four", "Run the garage:delim-four workflow."),
]:
    assert by_dir[label]["description"] == expected_desc, (
        f"{label}: expected description {expected_desc!r}, got {by_dir[label]['description']!r}"
    )
for i, raw in enumerate(raws):
    dir_name = f"case-{i:02d}"
    try:
        checked = mod.frontmatter_fields(mod.BasicYamlParser(f"\nname:{raw}").parse()).get("name") or ""
    except mod.FrontmatterError:
        checked = ""
    # index.mjs falls back to the directory name when it reads no name.
    assert registered[dir_name] == (checked or dir_name), (
        f"name:{raw!r}: index.mjs registers {registered[dir_name]!r}, validate-skill reads {checked!r}"
    )
print(f"  ok: both parsers agree on {len(raws)} names, and repository frontmatter is single-line")
PY
  rm -rf "$PARITY_TMP"
else
  echo "==> Skipping frontmatter parser comparison (node not on PATH)"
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
  mkdir -p "$OC_TMP/home" "$OC_TMP/config" "$OC_TMP/data" "$OC_TMP/state" "$OC_TMP/cache"
  OC_PORT="$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1]); s.close()')"
  cat > "$OC_TMP/opencode.json" <<EOF
{
  "\$schema": "https://opencode.ai/config.json",
  "plugins": ["$ROOT"]
}
EOF
  HOME="$OC_TMP/home" \
    XDG_CONFIG_HOME="$OC_TMP/config" \
    XDG_DATA_HOME="$OC_TMP/data" \
    XDG_STATE_HOME="$OC_TMP/state" \
    XDG_CACHE_HOME="$OC_TMP/cache" \
    OPENCODE_SERVER_PASSWORD=validate-test OPENCODE_CONFIG="$OC_TMP/opencode.json" \
    opencode serve --port "$OC_PORT" >"$OC_TMP/server.log" 2>&1 &
  OC_PID=$!
  cleanup_oc() {
    kill "$OC_PID" 2>/dev/null || true
    wait "$OC_PID" 2>/dev/null || true
    rm -rf "$OC_TMP"
  }
  trap cleanup_oc EXIT
  # The server answers before it has loaded its plugins, and lists none until then.
  for _ in $(seq 1 75); do
    curl -sf -u opencode:validate-test "http://127.0.0.1:$OC_PORT/api/plugin" 2>/dev/null | grep -q '"garage"' && break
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
