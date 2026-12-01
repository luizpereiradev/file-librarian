#!/bin/sh
# Builds the launcher prototypes in a throwaway folder and prints what each shows
# (ADR 0006). Touches nothing outside that folder: no LaunchAgent, no privacy
# setting, no signature on anything but the files built here. Needs the Command
# Line Tools and a uv-managed CPython 3.15 (`uv python install 3.15`).
#
#   ./measure.sh                    with the default compiler
#   CC="cc -isysroot <sdk>" ./measure.sh   when the default toolchain cannot link
#   KEEP=<new folder> ./measure.sh  build there and keep it (for ADR 0006's
#                                   manual checks); otherwise a temporary
#                                   folder, deleted on exit
set -u
here="$(cd "$(dirname "$0")" && pwd)"
CC="${CC:-cc}"
if [ -n "${KEEP:-}" ]; then
  [ ! -e "$KEEP" ] || { echo "$KEEP exists: name a new folder" >&2; exit 1; }
  mkdir -p "$KEEP" && work="$(cd "$KEEP" && pwd)" || exit 1
else
  work="$(mktemp -d)"
  trap 'rm -rf "$work"' EXIT
fi
cd "$work"

python="$(uv python find --managed-python 3.15)" || { echo "no uv-managed CPython 3.15" >&2; exit 1; }
home="$(dirname "$(dirname "$python")")"
version="$(basename "$home")"

echo "## 1. Responsibility: exec versus spawn"
for f in who disclaim; do $CC -O2 -o "$f" "$here/$f.c" || exit 1; done
$CC -O2 -DEXEC -o execstub "$here/stubs.c" || exit 1
$CC -O2 -o spawnstub "$here/stubs.c" || exit 1
echo "-- who, from this shell"; ./who
echo "-- who, as its own responsible process (as launchd starts an agent)"; ./disclaim ./who
echo "-- exec stub -> who"; ./disclaim ./execstub ./who
echo "-- spawn stub -> who"; ./disclaim ./spawnstub ./who

echo
echo "## 2. A launcher that embeds Python ($version)"
ls "$home/include/python3.15/Python.h" "$home/lib/libpython3.15.dylib"
uv venv --quiet --offline --python "$python" env
site=env/lib/python3.15/site-packages
mkdir -p "$site/file_librarian"
: > "$site/file_librarian/__init__.py"
cat > "$site/file_librarian/__main__.py" <<'EOF'
import sys
print("stand-in for flib: argv", sys.argv[1:], "isolated", sys.flags.isolated,
      "own environment", sys.prefix.endswith("/env"))
EOF
start=$(date +%s)
$CC -O2 -I"$home/include/python3.15" -o env/bin/flib-launcher "$here/launcher.c" \
  -L"$home/lib" -lpython3.15 || exit 1
echo "built in $(( $(date +%s) - start )) s, $(wc -c < env/bin/flib-launcher) bytes"
otool -L env/bin/flib-launcher | tail -n +2
$CC -dynamiclib -o inject.dylib "$here/inject.c" || exit 1
launch() { env/bin/flib-launcher "$@"; echo "   exit $?"; }
echo "-- allowed words";                 launch run --trigger schedule
echo "-- -c is refused";                 launch -c 'print(1)'
echo "-- another subcommand is refused"; launch mcp
echo "-- PYTHON* variables are ignored"
PYTHONPATH=/nonexistent PYTHONINSPECT=1 launch run --trigger watch </dev/null
echo "-- linker-signed: DYLD_INSERT_LIBRARIES"
DYLD_INSERT_LIBRARIES="$work/inject.dylib" launch run --trigger schedule
echo "-- ad hoc with an identifier: designated requirement"
codesign --force --sign - --identifier io.example.launcher env/bin/flib-launcher 2>/dev/null
codesign -d -r- env/bin/flib-launcher 2>&1 | tail -1
echo "-- ad hoc, hardened runtime (library validation on)"
codesign --force --sign - --identifier io.example.launcher -o runtime env/bin/flib-launcher 2>/dev/null
launch run --trigger schedule 2>&1 | grep -E "Team IDs|exit|stand-in" | sed 's/.*(code signature/   (code signature/'
echo "-- ad hoc, hardened runtime, disable-library-validation"
cat > ent.plist <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict><key>com.apple.security.cs.disable-library-validation</key><true/></dict></plist>
EOF
codesign --force --sign - --identifier io.example.launcher -o runtime --entitlements ent.plist \
  env/bin/flib-launcher 2>/dev/null
launch run --trigger schedule
echo "-- same, with DYLD_INSERT_LIBRARIES"
DYLD_INSERT_LIBRARIES="$work/inject.dylib" launch run --trigger schedule
echo "-- an identifier-only designated requirement on an ad hoc signature"
cp env/bin/flib-launcher dr-test
codesign --force --sign - --identifier io.example.launcher \
  -r='designated => identifier "io.example.launcher"' dr-test 2>/dev/null
codesign -d -r- dr-test 2>&1 | tail -1

echo
echo "## 3. What the launcher still runs"
echo 'import sys; print("a planted .pth ran in", sys.executable.rsplit("/", 1)[-1])' > "$site/zz.pth"
echo "-- a .pth file in site-packages"; launch run --trigger schedule
rm "$site/zz.pth"
cp "$site/file_librarian/__main__.py" main.py.orig
echo 'print("an edited flib module ran")' >> "$site/file_librarian/__main__.py"
echo "-- flib's own module, edited"; launch run --trigger schedule
mv main.py.orig "$site/file_librarian/__main__.py"
rm -f dr-test
[ -z "${KEEP:-}" ] || echo "kept in $work (env/bin/flib-launcher is signed with the hardened runtime)"
