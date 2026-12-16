#!/bin/sh
# Renders each diagram of this folder to a PNG, light and dark, at twice its size.
# Needs Google Chrome; CHROME names another binary.
#   sh docs/diagrams/render.sh
set -e
cd "$(dirname "$0")"
CHROME="${CHROME:-/Applications/Google Chrome.app/Contents/MacOS/Google Chrome}"
# name:height, in CSS pixels (the width is the page's own, 1400).
for spec in overview:648 agents:566; do
  name="${spec%%:*}"
  height="${spec##*:}"
  for theme in light dark; do
    out="$name.png"
    query=""
    if [ "$theme" = dark ]; then out="$name-dark.png"; query="?dark"; fi
    "$CHROME" --headless=new --disable-gpu --hide-scrollbars \
      --force-device-scale-factor=2 --window-size="1400,$height" \
      --screenshot="$PWD/$out" "file://$PWD/$name.html$query" >/dev/null 2>&1
    echo "$out"
  done
done
