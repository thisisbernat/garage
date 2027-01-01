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

run_smoke_tests() {
  local label="$1"
  shift
  local cmd=("$@")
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

    # Test check-frontmatter (absolute, relative, inline comment, and quoted '#')
    "${cmd[@]}" check-frontmatter "$fake_garage/skills/alpha" >/dev/null
    "${cmd[@]}" check-frontmatter "$fake_garage/skills/alpha/SKILL.md" >/dev/null
    (
      cd "$fake_garage/skills/alpha"
      "${cmd[@]}" check-frontmatter . >/dev/null
      "${cmd[@]}" check-frontmatter SKILL.md >/dev/null
    )
    mkdir -p "$tmp_dir/quoted-hash#1" "$tmp_dir/foo"
    cat > "$tmp_dir/quoted-hash#1/SKILL.md" <<'EOF'
---
name: "quoted-hash#1" # inline comment
description: "Quoted hash test."
---
EOF
    "${cmd[@]}" check-frontmatter "$tmp_dir/quoted-hash#1" >/dev/null
    cat > "$tmp_dir/foo/SKILL.md" <<'EOF'
---
name: "\u0066oo"
description: "YAML Unicode escape test."
---
EOF
    "${cmd[@]}" check-frontmatter "$tmp_dir/foo" >/dev/null
    mkdir -p "$tmp_dir/bad-indent" "$tmp_dir/bad-dup" "$tmp_dir/bad-multi"
    cat > "$tmp_dir/bad-indent/SKILL.md" <<'EOF'
---
name: bad-indent
description: "Indented closing delimiter."
  ---
EOF
    if "${cmd[@]}" check-frontmatter "$tmp_dir/bad-indent" >/dev/null 2>&1; then
      echo "Expected indented closing '---' delimiter to fail check-frontmatter" >&2
      exit 1
    fi
    cat > "$tmp_dir/bad-dup/SKILL.md" <<'EOF'
---
name: bad-dup
name: other
description: "Duplicate name field."
---
EOF
    if "${cmd[@]}" check-frontmatter "$tmp_dir/bad-dup" >/dev/null 2>&1; then
      echo "Expected duplicate 'name:' field to fail check-frontmatter" >&2
      exit 1
    fi
    cat > "$tmp_dir/bad-multi/SKILL.md" <<'EOF'
---
name: bad-multi
  continuation
description: "Multiline name value."
---
EOF
    if "${cmd[@]}" check-frontmatter "$tmp_dir/bad-multi" >/dev/null 2>&1; then
      echo "Expected multiline 'name:' value to fail check-frontmatter" >&2
      exit 1
    fi
    mkdir -p "$tmp_dir/bad-nospace"
    printf -- '---\nname:bad-nospace\ndescription: "Not a YAML mapping key."\n---\n' > "$tmp_dir/bad-nospace/SKILL.md"
    if "${cmd[@]}" check-frontmatter "$tmp_dir/bad-nospace" >/dev/null 2>&1; then
      echo "Expected 'name:' without a following space to fail check-frontmatter" >&2
      exit 1
    fi
    mkdir -p "$tmp_dir/folded-ok" "$tmp_dir/literal-ok" "$tmp_dir/folded-mismatch" "$tmp_dir/folded-clip"
    cat > "$tmp_dir/folded-ok/SKILL.md" <<'EOF'
---
name: >-
  folded-ok
description: "Valid folded block scalar name."
---
EOF
    "${cmd[@]}" check-frontmatter "$tmp_dir/folded-ok" >/dev/null
    cat > "$tmp_dir/literal-ok/SKILL.md" <<'EOF'
---
name: |-
  literal-ok
description: "Valid literal block scalar name."
---
EOF
    "${cmd[@]}" check-frontmatter "$tmp_dir/literal-ok" >/dev/null
    cat > "$tmp_dir/folded-mismatch/SKILL.md" <<'EOF'
---
name: >-
  folded-mismatch
  extra
description: "Folded block scalar name that evaluates to two words."
---
EOF
    if "${cmd[@]}" check-frontmatter "$tmp_dir/folded-mismatch" >/dev/null 2>&1; then
      echo "Expected folded 'name:' evaluating to 'folded-mismatch extra' to fail check-frontmatter" >&2
      exit 1
    fi
    cat > "$tmp_dir/folded-clip/SKILL.md" <<'EOF'
---
name: >
  folded-clip
description: "Clipped block scalar name retains a trailing newline."
---
EOF
    if "${cmd[@]}" check-frontmatter "$tmp_dir/folded-clip" >/dev/null 2>&1; then
      echo "Expected clipped '>' 'name:' (with trailing newline) to fail check-frontmatter" >&2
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
    echo "local tweak" >> "$fake_garage/skills/alpha/SKILL.md"
    "${cmd[@]}" checkpoint alpha >/dev/null
    "${cmd[@]}" history alpha | grep -q "edit: local changes to alpha"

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
      echo "Expected .opencode/skills/alpha wire to be pruned" >&2
      exit 1
    fi
    "${cmd[@]}" wire alpha --scope project --harness opencode --project "$fake_project" --exclude >/dev/null

    # Test rebadge-wires
    mv "$fake_garage/skills/alpha" "$fake_garage/skills/alpha-two"
    "${cmd[@]}" rebadge-wires alpha alpha-two >/dev/null
    [ ! -L "$fake_home/.claude/skills/alpha" ]
    [ -L "$fake_home/.claude/skills/alpha-two" ]
    [ -L "$fake_home/.config/opencode/skills/alpha-two" ]
    [ -L "$fake_project/.agents/skills/alpha-two" ]
    [ -L "$fake_project/.opencode/skills/alpha-two" ]
    grep -q "^\.agents/skills/alpha-two$" "$fake_project/.git/info/exclude"
    grep -q "^\.opencode/skills/alpha-two$" "$fake_project/.git/info/exclude"

    # Test unwire + provenance-delete
    "${cmd[@]}" unwire alpha-two --all >/dev/null
    [ ! -L "$fake_home/.claude/skills/alpha-two" ]
    [ ! -L "$fake_home/.config/opencode/skills/alpha-two" ]
    [ ! -L "$fake_project/.agents/skills/alpha-two" ]
    [ ! -L "$fake_project/.opencode/skills/alpha-two" ]
    if grep -q "alpha-two" "$fake_project/.git/info/exclude"; then
      echo "Expected alpha-two entries to be removed from .git/info/exclude" >&2
      exit 1
    fi
    "${cmd[@]}" provenance-delete alpha-two
  )
  rm -rf "$tmp_dir"
  echo "  ok: smoke tests passed ($label)"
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
    if ! setting_out="$(cd "$ROOT/skills" && env "$setting" "$GARAGE_BIN" check-frontmatter tune-it 2>&1)" ||
      [ "$setting_out" != "ok: tune-it/SKILL.md (name: tune-it)" ]; then
      echo "scripts/garage is affected by $setting: $setting_out" >&2
      exit 1
    fi
  done
  echo "  ok: scripts/garage via uv ignores the caller's project-level UV_* settings"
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
for tool in sh dirname readlink uname cat git mktemp mkdir grep rm mv; do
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
rm -rf "$CLT_TMP"
echo "  ok: scripts/garage restricts uv discovery when macOS CLT is absent and preserves it when CLT exists"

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
if [ -x /usr/bin/python3 ] && [ "$(command -v python3)" != "/usr/bin/python3" ]; then
  run_smoke_tests "direct $(/usr/bin/python3 --version)" /usr/bin/python3 "$GARAGE_PY"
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
        ('uv run --directory "$SKILL_DIR" python scripts/a.py', []),
        ("uv run --with rich[all] scripts/a.py", ["scripts/a.py"]),
        ("uv run --with=mcp[cli] scripts/a.py", ["scripts/a.py"]),
        ("uv run --tls-ca-store system scripts/a.py", ["scripts/a.py"]),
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
  echo "==> Checking that opencode/index.mjs and check-frontmatter read the same frontmatter"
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

js = (
    "const { default: plugin } = await import(process.argv[1]);"
    "const out = {};"
    "await plugin.setup({ skill: { transform: async (fn) => fn({ add: (r) => { out[r.path] = r.id; } }) } });"
    "console.log(JSON.stringify(out));"
)
run = subprocess.run(
    ["node", "--input-type=module", "-e", js, (tmp / "opencode" / "index.mjs").as_uri()],
    check=True, stdout=subprocess.PIPE, universal_newlines=True, encoding="utf-8",
)
registered = {Path(path).parent.name: name[len("garage:"):] for path, name in json.loads(run.stdout).items()}
for i, raw in enumerate(raws):
    dir_name = f"case-{i:02d}"
    checked = mod._parse_yaml_scalar(raw) if raw[:1] in ("", " ", "\t") else ""
    # index.mjs falls back to the directory name when it reads no name.
    assert registered[dir_name] == (checked or dir_name), (
        f"name:{raw!r}: index.mjs registers {registered[dir_name]!r}, check-frontmatter reads {checked!r}"
    )
print(f"  ok: both parsers agree on {len(raws)} names, and repository frontmatter is single-line")
PY
  rm -rf "$PARITY_TMP"
else
  echo "==> Skipping frontmatter parser comparison (node not on PATH)"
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
