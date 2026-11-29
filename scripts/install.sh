#!/bin/sh
# Install the `flib` command for your user, with exactly the dependency
# versions in uv.lock (the same ones CI tested and audited), every file checked
# against its sha256 in the lock, and flib built with the hashed build backend of
# build-constraints.txt.
#
#   ./scripts/install.sh                install or update (asks about the MCP server)
#   ./scripts/install.sh --with-mcp     also install the MCP server for Claude (`flib mcp`)
#   ./scripts/install.sh --without-mcp  leave it out
#
# The MCP server is optional: its SDK adds packages flib needs for nothing else.
# Without a flag, an update keeps it if it is installed; otherwise you are asked,
# and the answer is no when nobody is there to answer (stdin is not a terminal).
#
# A plain `uv tool install .` would resolve the newest versions instead,
# skipping the lockfile and the 7-day quarantine (see SECURITY.md); and
# `uv tool install` checks no hashes, even given hashed requirements. So the tool
# environment gets flib alone, and the locked dependencies go in with
# `uv pip install --require-hashes`. Update by running this again, not with
# `uv tool upgrade` (it would reinstall flib without its dependencies).
set -eu
cd "$(dirname "$0")/.."
command -v uv >/dev/null 2>&1 || { echo "uv is required: brew install uv" >&2; exit 1; }

with_mcp=""
for arg in "$@"; do
  case "$arg" in
    --with-mcp) with_mcp=yes ;;
    --without-mcp) with_mcp=no ;;
    -h|--help) sed -n '2,20p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "unknown option: $arg (see --help)" >&2; exit 1 ;;
  esac
done

locked=$(mktemp)
drop=$(mktemp)
wheels=$(mktemp -d)
check=$(mktemp -d)
trap 'rm -rf "$locked" "$drop" "$wheels" "$check"' EXIT
build_constraints=build-constraints.txt
export_locked() {
  uv export --frozen --no-dev --no-emit-project --quiet "$@" -o "$locked"
}
# Packages that would be installed on this Mac (Windows-only ones never are).
count_packages() {
  grep -E '^[a-z0-9]' "$locked" | grep -cv "sys_platform == 'win32'" || true
}

if [ -z "$with_mcp" ]; then
  tool_python="$(uv tool dir)/file-librarian/bin/python"
  if [ -x "$tool_python" ] && "$tool_python" -c "import mcp" >/dev/null 2>&1; then
    with_mcp=yes  # already installed: an update never drops it silently
  elif [ -t 0 ]; then
    export_locked
    base=$(count_packages)
    export_locked --extra mcp
    extra=$(( $(count_packages) - base ))
    printf "Enable the MCP server for Claude (adds %s packages)? [y/N] " "$extra"
    read -r answer || answer=""
    case "$answer" in
      [yY]|[yY][eE][sS]) with_mcp=yes ;;
      *) with_mcp=no ;;
    esac
  else
    with_mcp=no
  fi
fi

if [ "$with_mcp" = yes ]; then
  export_locked --extra mcp
  extras="[mcp]"
else
  export_locked
  extras=""
fi
# 1. The dependencies, exactly as locked, every file checked against its hash
#    (and PyYAML's sdist, where it has no wheel, built with the hashed tools of
#    build-constraints.txt), into a throwaway environment first: anything that
#    does not match stops here, before the installed flib is touched.
uv venv --quiet "$check/env"
uv pip install --quiet --python "$check/env/bin/python" --require-hashes \
  --requirements "$locked" --build-constraints "$build_constraints" --require-build-hashes
# 2. flib's wheel, built with the hashed build backend.
uv build --quiet --wheel --out-dir "$wheels" \
  --build-constraints "$build_constraints" --require-build-hashes
# 3. The tool environment with flib alone: each locked dependency is overridden
#    by a marker that never matches, so nothing is resolved or downloaded here.
grep -E '^[a-z0-9]' "$locked" | sed -e 's/[=; ].*//' -e "s/\$/ ; sys_platform == 'never'/" > "$drop"
uv tool install --reinstall --no-index --find-links "$wheels" --overrides "$drop" \
  "file-librarian$extras"
# 4. The same dependencies into it, checked against the same hashes again.
tool_python="$(uv tool dir)/file-librarian/bin/python"
uv pip install --quiet --python "$tool_python" --require-hashes --requirements "$locked" \
  --build-constraints "$build_constraints" --require-build-hashes
uv pip check --quiet --python "$tool_python"

# Reinstalling recreates flib's environment, including its dedicated
# interpreter: re-install an existing daily run or watch mode so it keeps working.
flib_bin="$(uv tool dir --bin)/flib"
agents="$HOME/Library/LaunchAgents/io.github.luizpereiradev.file-librarian"
# The menu bar item lives in that environment too: `schedule --refresh` rebuilds and
# restarts it as well, and `menu --refresh` does it alone.
if [ -f "$agents.plist" ] || [ -f "$agents.watch.plist" ]; then
  "$flib_bin" schedule --refresh
elif [ -f "$agents.menu.plist" ]; then
  "$flib_bin" menu --refresh
fi
bin_dir="$(uv tool dir --bin)"
echo
echo "Installed: $bin_dir/flib"
if [ "$with_mcp" = yes ]; then
  echo "MCP server included: see https://luizpereiradev.github.io/file-librarian/mcp/"
fi
if [ ! -f "$agents.menu.plist" ]; then
  echo "To see what needs you in the menu bar: flib menu"
fi
# The last lines are what to do now; nothing here edits a shell profile.
case ":$PATH:" in
  *":$bin_dir:"*) ;;
  *)
    echo
    echo "flib is not on your PATH yet. To add $bin_dir to it, run once:"
    echo "  uv tool update-shell"
    echo "which adds that folder to your shell's startup file; then open a new terminal."
    echo "Until then, run flib by its full path: $bin_dir/flib"
    ;;
esac
echo
echo "Next: flib init, then flib simulate (shows what it would do, without moving anything)."
