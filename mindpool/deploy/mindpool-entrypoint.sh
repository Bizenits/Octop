#!/bin/sh
# Put the bundled Mindpool theme into the data folder, then start Octop as usual.
set -e
home="${OCTOP_HOME:-${HOME:-/data}/.octop}"
mkdir -p "$home/themes"
rm -rf "$home/themes/mindpool-workbench"
cp -R /opt/mindpool/theme "$home/themes/mindpool-workbench"
exec docker-entrypoint.sh "$@"
