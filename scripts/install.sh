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
env_dir=""
previous=""
copying=""
have_lock=""
lock=""
have_takeover=""
takeover=""
cleanup() {
  status=$?
  trap '' INT TERM HUP  # a second Ctrl-C must not stop the restore halfway
  set +e  # put things back as far as possible, whatever fails here
  if [ -n "$previous" ]; then
    # Steps 3-4 did not finish: put the flib that was installed back, whole.
    rm -rf "$env_dir"
    if mv "$previous" "$env_dir"; then
      bin_link="$(uv tool dir --bin)/flib"
      [ -e "$bin_link" ] || ln -sf "$env_dir/bin/flib" "$bin_link" 2>/dev/null || true
      echo "Nothing changed: the flib that was installed is back." >&2
    fi
    echo "The install did not finish: run ./scripts/install.sh again." >&2
  elif [ -n "$env_dir" ] && [ "$status" -ne 0 ]; then
    echo "The install did not finish: run ./scripts/install.sh again." >&2
  fi
  [ -z "$copying" ] || rm -rf "$copying"
  rm -rf "$locked" "$drop" "$wheels" "$check"
  [ -z "$have_lock" ] || rm -rf "$lock"
  [ -z "$have_takeover" ] || rmdir "$takeover" 2>/dev/null
  exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT TERM HUP
# One run at a time: a second one (another terminal) would take the first one's
# backup for a leftover. The lock is a folder (mkdir is atomic) holding the pid,
# written to a temporary name first, so a pid file is always whole.
tools_dir="$(uv tool dir)"
mkdir -p "$tools_dir" 2>/dev/null || true
if [ ! -d "$tools_dir" ] || [ ! -w "$tools_dir" ]; then
  echo "Cannot write to uv's tool folder, $tools_dir: check its owner and permissions." >&2
  exit 1
fi
lock="$tools_dir/file-librarian.install-lock"
takeover="$lock.takeover"
take_lock() {
  mkdir "$lock" 2>/dev/null || return 1
  have_lock=yes
  echo "$$" > "$lock/pid.new" && mv "$lock/pid.new" "$lock/pid"
}
# Whether the lock is a dead run's: its pid is not running, or it has no pid at all
# and is more than a minute old (a run killed between mkdir and writing its pid).
lock_is_stale() {
  holder=$(cat "$lock/pid" 2>/dev/null || true)
  case "$holder" in
    ''|*[!0-9]*) holder="" ;;
  esac
  if [ -n "$holder" ]; then
    ! kill -0 "$holder" 2>/dev/null
  else
    [ -n "$(find "$lock" -maxdepth 0 -mmin +1 2>/dev/null)" ]
  fi
}
if ! take_lock; then
  if [ ! -d "$lock" ]; then
    echo "Could not create $lock: check that $tools_dir can be written." >&2
    exit 1
  fi
  if ! lock_is_stale; then
    echo "Another ./scripts/install.sh is running${holder:+ (process $holder)}: let it finish." >&2
    echo "If none is, remove $lock and run this again." >&2
    exit 1
  fi
  # Left by a run that was killed: take it over, one run at a time (two runs that
  # both found it stale must not both remove it and go on).
  if ! mkdir "$takeover" 2>/dev/null; then
    echo "Another ./scripts/install.sh is taking over a stale lock: let it finish." >&2
    echo "If none is running, remove $takeover and run this again." >&2
    exit 1
  fi
  have_takeover=yes
  if lock_is_stale; then
    rm -rf "$lock"
  fi
  if ! take_lock; then
    rmdir "$takeover" 2>/dev/null
    echo "Another ./scripts/install.sh has just started: let it finish." >&2
    exit 1
  fi
  rmdir "$takeover" 2>/dev/null
  have_takeover=""
fi
# Written last into a finished environment: one without it is half-made.
complete_marker=".flib-install-complete"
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
# Steps 3 and 4 replace the tool environment: keep the current one aside (an APFS
# clone, instant, or a copy) to put it back if they do not finish.
env_dir="$tools_dir/file-librarian"
# What an earlier run of this script left when it was killed: an unfinished copy
# goes; a kept environment goes back if the installed one is gone or half-made (no
# marker: killed during steps 3-4), else it goes. One whose run is still alive (a
# run of a version of this script without the lock) is left alone.
for stale in "$env_dir".copying-* "$env_dir".previous-*; do
  [ -d "$stale" ] || continue
  owner="${stale##*-}"
  case "$owner" in
    ''|*[!0-9]*) ;;
    *) if [ "$owner" != "$$" ] && kill -0 "$owner" 2>/dev/null; then continue; fi ;;
  esac
  case "$stale" in
    *.previous-*)
      if [ ! -e "$env_dir/$complete_marker" ]; then
        rm -rf "$env_dir"
        mv "$stale" "$env_dir"
        continue
      fi ;;
  esac
  rm -rf "$stale"
done
if [ -d "$env_dir" ]; then
  # Copied under a temporary name; only a whole copy becomes the one put back.
  copying="$env_dir.copying-$$"
  if ! cp -cpR "$env_dir" "$copying" 2>/dev/null; then
    rm -rf "$copying"  # a failed clone may leave a folder the next copy would nest into
    if ! cp -pR "$env_dir" "$copying"; then
      rm -rf "$copying"
      copying=""
      echo "Could not keep a copy of the installed flib (is the disk full?): nothing changed." >&2
      exit 1
    fi
  fi
  mv "$copying" "$env_dir.previous-$$"
  copying=""
  previous="$env_dir.previous-$$"
fi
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
: > "$env_dir/$complete_marker"
[ -z "$previous" ] || rm -rf "$previous"
previous=""
env_dir=""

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
