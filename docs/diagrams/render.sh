#!/bin/sh
# Renders each diagram of this folder (every .html) to a PNG, light and dark, at twice its size.
# Needs Google Chrome; CHROME names another binary.
#   sh docs/diagrams/render.sh            every diagram
#   sh docs/diagrams/render.sh overview   one
set -e
cd "$(dirname "$0")"
CHROME="${CHROME:-/Applications/Google Chrome.app/Contents/MacOS/Google Chrome}"
chrome() { "$CHROME" --headless=new --disable-gpu --hide-scrollbars "$@" 2>/dev/null; }
names="$*"
[ -n "$names" ] || names=$(ls *.html | sed 's/\.html$//')
for name in $names; do
  # The page writes its own height on <html>; the width is fixed, 1400 CSS pixels.
  height=$(chrome --window-size=1400,400 --virtual-time-budget=2000 --dump-dom "file://$PWD/$name.html" |
    sed -n 's/.*data-height="\([0-9]*\)".*/\1/p' | head -1)
  for theme in light dark; do
    out="$name.png"
    query=""
    if [ "$theme" = dark ]; then out="$name-dark.png"; query="?dark"; fi
    chrome --force-device-scale-factor=2 --window-size="1400,$height" \
      --screenshot="$PWD/$out" "file://$PWD/$name.html$query" >/dev/null
    echo "$out ($height)"
  done
done
