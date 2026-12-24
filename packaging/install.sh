#!/bin/sh
# Installs Miga on Linux, macOS or WSL, or updates it:
#
#   curl -fsSL https://github.com/MardsCE/miga/releases/latest/download/install.sh | sh
#   curl -fsSL https://github.com/MardsCE/miga/releases/latest/download/install.sh | sh -s claude hermes      # and connects those agents (or: all)
#
# Everything goes into ~/.miga (or the folder in MIGA_HOME), with a Python of its own. It needs no administrator, compiles nothing, and
# touches neither the PATH nor the Python of the system. To delete it all: ~/.miga/bin/miga uninstall
set -eu
UV=0.12.5

fail() { echo "✗ $*" >&2; exit 1; }
fetch() { curl -fsSL --retry 3 --connect-timeout 20 "$1" -o "$2" || fail "could not download $1"; }

# In a function, so that a download cut halfway does nothing.
main() {
  release=${MIGA_RELEASE:-https://github.com/MardsCE/miga/releases/latest/download}
  MIGA_HOME=${MIGA_HOME:-$HOME/.miga}; export MIGA_HOME
  command -v curl >/dev/null || fail "cannot find the command curl"
  [ "$(id -u)" != 0 ] || [ -n "${MIGA_AS_ROOT:-}" ] || fail "do not run this as root: Miga reads pages that nobody has vetted. If there is no other user, set MIGA_AS_ROOT=1"
  mkdir -p "$MIGA_HOME"; chmod 700 "$MIGA_HOME"
  tmp=$(mktemp -d "$MIGA_HOME/tmp.XXXXXX")
  new=
  trap 'rm -rf "$tmp" ${new:+"$new"}' EXIT
  trap 'exit 1' HUP INT TERM

  echo "Downloading Miga..."
  fetch "$release/requirements.txt" "$tmp/requirements.txt"
  version=$(sed -n '1s/^# miga //p' "$tmp/requirements.txt")
  [ -n "$version" ] || fail "$release/requirements.txt is not what was expected"
  # uv installs Python and the packages, and is deleted at the end.
  fetch "https://astral.sh/uv/$UV/install.sh" "$tmp/uv.sh"
  UV_UNMANAGED_INSTALL="$tmp/uv" sh "$tmp/uv.sh" >"$tmp/log" 2>&1 || { cat "$tmp/log" >&2; fail "could not get uv"; }
  new=$MIGA_HOME/app/$version-$(date +%s)
  # Nothing from this computer's own settings of uv or Python.
  env -u VIRTUAL_ENV -u PYTHONPATH -u PYTHONHOME UV_NO_CONFIG=1 UV_CACHE_DIR="$tmp/cache" UV_PYTHON_INSTALL_DIR="$MIGA_HOME/python" UV_PYTHON_BIN_DIR="$tmp/bin" \
    sh -c '"$1" venv --quiet --managed-python --python 3.14 "$2" &&
           "$1" pip install --quiet --python "$2" --require-hashes --only-binary :all: -r "$3"' \
    sh "$tmp/uv/uv" "$new" "$tmp/requirements.txt" || fail "could not install the packages"
  rm -rf "$tmp"

  env -u PYTHONPATH -u PYTHONHOME "$new/bin/python" -I -m miga setup || fail "Miga could not start. What was there before is still there"
  new=      # from here on it is the one in use
  [ $# = 0 ] || "$MIGA_HOME/bin/miga" connect "$@"
}
main "$@"
