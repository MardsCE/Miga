#!/usr/bin/env bash
# What a release brings, in dist/: packaging/pack.sh [ADDRESS where it will be downloaded from]
set -euo pipefail
cd "$(dirname "$0")/.."
version=$(uv version --short)
from=${1:-https://github.com/MardsCE/miga/releases/download/v$version}
rm -rf dist; uv build --quiet --wheel --out-dir dist
rm -f dist/.gitignore
wheel=miga-$version-py3-none-any.whl
{
  echo "# miga $version"
  uv export --quiet --locked --no-dev --extra searxng --no-emit-project --no-header --no-annotate --format requirements-txt
  echo "miga @ $from/$wheel --hash=sha256:$(sha256sum "dist/$wheel" | cut -d' ' -f1)"
} > dist/requirements.txt
cp compose.yml packaging/install.sh packaging/install.ps1 dist/
ls -l dist
