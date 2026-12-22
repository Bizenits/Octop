#!/usr/bin/env bash
# Build the Mindpool task-workbench theme and package it as a ZIP that the
# Octop Themes page can upload. Run from anywhere: bash mindpool/theme/scripts/build.sh
set -euo pipefail

THEME_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
REPO_DIR="$(cd "$THEME_DIR/../.." && pwd)"
DASHBOARD_DIR="$REPO_DIR/dashboard"
OUT_ROOT="$THEME_DIR/build/mindpool-workbench"

if [ ! -d "$DASHBOARD_DIR/node_modules" ]; then
  echo "==> Installing dashboard dependencies (npm ci)"
  (cd "$DASHBOARD_DIR" && npm ci --no-audit --no-fund)
fi

# The theme reuses the dashboard's packages.
ln -sfn ../../dashboard/node_modules "$THEME_DIR/node_modules"

cd "$THEME_DIR"
NODE_BIN="$THEME_DIR/node_modules/.bin"

if [ "${SKIP_TESTS:-0}" != "1" ]; then
  echo "==> Type check"
  "$NODE_BIN/tsc" -p tsconfig.json --noEmit
  echo "==> Unit tests"
  "$NODE_BIN/vitest" run --config vitest.config.ts
fi

echo "==> Build"
"$NODE_BIN/vite" build --config vite.config.ts --mode production

echo "==> Brand"
python3 "$REPO_DIR/mindpool/brand/apply.py" "$OUT_ROOT/dist"

cp theme.json preview.svg "$OUT_ROOT/"

echo "==> Package"
rm -f "$THEME_DIR/build/mindpool-workbench.zip"
(cd "$OUT_ROOT" && zip -qr "$THEME_DIR/build/mindpool-workbench.zip" theme.json preview.svg dist)

echo
echo "Theme folder: $OUT_ROOT"
echo "Theme ZIP:    $THEME_DIR/build/mindpool-workbench.zip"
