#!/bin/sh
# Builds a self-contained copy of Homebrew's python@3.x twice, in a throwaway
# folder, and prints what each shows (ADR 0007): once from the installed kegs,
# once from the bottles in Homebrew's download cache after checking each one's
# sha256 against Homebrew's cached formula data. Only reads Homebrew's prefix
# and cache (its Python runs with -I -B: no bytecode written into the keg);
# writes and signs only inside the throwaway folder; no LaunchAgent, no privacy
# setting, no network.
#
#   ./measure.sh                         python@3.15 under /opt/homebrew
#   FORMULA=python@3.14 ./measure.sh     another Python
#   PREFIX=/usr/local ./measure.sh       another prefix
#   KEEP=<new folder> ./measure.sh       build there and keep it
set -u
here="$(cd "$(dirname "$0")" && pwd)"
PREFIX="${PREFIX:-/opt/homebrew}"
FORMULA="${FORMULA:-python@3.15}"
CACHE="${CACHE:-$HOME/Library/Caches/Homebrew}"
minor="${FORMULA#python@}"
python="$PREFIX/opt/$FORMULA/bin/python$minor"
framework="$PREFIX/opt/$FORMULA/Frameworks/Python.framework/Versions/$minor"
if [ -n "${KEEP:-}" ]; then
  [ ! -e "$KEEP" ] || { echo "$KEEP exists: name a new folder" >&2; exit 1; }
  mkdir -p "$KEEP" && work="$(cd "$KEEP" && pwd)" || exit 1
else
  work="$(mktemp -d)"
  trap 'rm -rf "$work"' EXIT
fi
work="$(cd "$work" && pwd -P)"  # the real path, as dyld prints it

checks() {  # checks DEST: what the copy's interpreter loads and reads
  interp="$1/env/bin/flib-python"
  echo "-- imports, prefixes"
  "$interp" -I -c 'import sys, ssl, sqlite3, ctypes, hashlib, lzma, zlib, decimal, compression.zstd
print("prefix", sys.prefix); print("base_prefix", sys.base_prefix)
print(ssl.OPENSSL_VERSION, "| sqlite", sqlite3.sqlite_version)
ssl.create_default_context(); print("TLS context: ok")'
  echo "-- sysconfig paths"
  "$interp" -I -c 'import sysconfig; [print(k, v) for k, v in sysconfig.get_paths().items()]'
  echo "-- certificates"
  "$interp" -I -c 'import ssl; p = ssl.get_default_verify_paths(); print(p.cafile); print(p.capath)'
  echo "-- libraries loaded outside the copy and macOS (must be none)"
  DYLD_PRINT_LIBRARIES=1 "$interp" -I -c 'import ssl, sqlite3, ctypes, hashlib, lzma, decimal, compression.zstd; ssl.create_default_context()' 2>&1 \
    | grep '^dyld.*> /' | grep -v -e "> $1/" -e '> /usr/lib/' -e '> /System/' || echo "   none"
  echo "-- modules imported from the prefix (must be none)"
  "$interp" -I -v -c 'import ssl, sqlite3, json, decimal, email, http.client' 2>&1 | grep -e "$PREFIX" || echo "   none"
  echo "-- ctypes' name lookup (the copied dyld.py is Homebrew's: it searches the prefix first)"
  "$interp" -I -c 'import ctypes.macholib.dyld as d, ctypes.util as u
print("fallback folders:", d.DEFAULT_LIBRARY_FALLBACK[:2], d.DEFAULT_FRAMEWORK_FALLBACK[:1])
print("find_library(\"c\"):", u.find_library("c"))'
  echo "-- OpenSSL reads the copy's configuration: a provider that does not exist must fail"
  cp "$1/etc/openssl.cnf" "$1/etc/openssl.cnf.keep"
  printf 'openssl_conf = s\n[s]\nproviders = p\n[p]\nx = q\n[q]\nmodule = %s/none.dylib\nactivate = 1\n' "$1" > "$1/etc/openssl.cnf"
  "$interp" -I -c 'import ssl; ssl.create_default_context()' 2>&1 | tail -1
  mv "$1/etc/openssl.cnf.keep" "$1/etc/openssl.cnf"
  echo "-- signature"
  codesign -dv "$interp" 2>&1 | grep -e Identifier -e Signature= -e flags
}

echo "## 1. From the installed kegs ($framework)"
"$python" -I -B "$here/copy.py" "$framework" "$work/from-kegs" --prefix "$PREFIX" \
  | sed "s|$work|WORK|g" | tee "$work/kegs.txt" || exit 1
# The formulae the copy took libraries from, plus the Python and the certificates.
formulae="$FORMULA ca-certificates $(sed -n "s|.* from $PREFIX/Cellar/\([^/]*\)/.*|\1|p" "$work/kegs.txt" \
  | sort -u | tr '\n' ' ')"

echo
echo "## 2. From the cached bottles, each checked against Homebrew's formula data"
api="$CACHE/api/internal"
payload="$(ls "$api"/packages.*.jws.json 2>/dev/null | head -1)"
[ -n "$payload" ] || { echo "no formula data in $api" >&2; exit 1; }
mkdir "$work/bottles"
for f in $formulae; do
  want="$("$python" -I -B -c 'import json, sys
d = json.loads(json.load(open(sys.argv[1]))["payload"])["formulae"][sys.argv[2]]
print(d["bottle_checksum"])' "$payload" "$f")"
  found=""
  for t in "$CACHE"/downloads/*--"$f"--*.bottle*.tar.gz; do
    [ -f "$t" ] || continue
    [ "$(shasum -a 256 "$t" | cut -d' ' -f1)" = "$want" ] && found="$t" && break
  done
  if [ -z "$found" ]; then
    echo "  $f: no cached bottle with sha256 $want"; exit 1
  fi
  echo "  $f: $(basename "$found" | sed 's/^[0-9a-f]*--//')  sha256 matches"
  tar -xzf "$found" -C "$work/bottles" || exit 1
done
bottle_framework="$(ls -d "$work/bottles/$FORMULA"/*/Frameworks/Python.framework/Versions/"$minor")"
"$python" -I -B "$here/copy.py" "$bottle_framework" "$work/from-bottles" --prefix "$PREFIX" --bottles "$work/bottles" \
  | sed "s|$work|WORK|g" || exit 1

echo
echo "## 3. The installed keg against its bottle, then the two copies (before either runs)"
bottle_keg="$(dirname "$(dirname "$(dirname "$(dirname "$bottle_framework")")")")"
"$python" -I -B "$here/compare.py" "$bottle_keg" "$PREFIX/Cellar/$FORMULA/$(basename "$bottle_keg")"
echo "--"
"$python" -I -B "$here/compare.py" "$work/from-bottles" "$work/from-kegs" | sed "s|$work|WORK|g"
du -sh "$work/from-kegs" | sed "s|$work|WORK|"

echo
echo "## 4. Checks, copy from the kegs"
checks "$work/from-kegs" | sed "s|$work|WORK|g"
echo
echo "## 5. Checks, copy from the bottles"
checks "$work/from-bottles" | sed "s|$work|WORK|g"
