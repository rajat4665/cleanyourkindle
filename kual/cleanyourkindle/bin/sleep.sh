#!/bin/sh
# Pick KOReader's sleep screen: "slides" (next slide each sleep), "wallpapers" (random
# anime/manga image) or "dashboard".
# The KOReader patch applies it the next time KOReader starts.
MODE="$1"
D=/mnt/us/cleanyourkindle
mkdir -p "$D"
if [ "$MODE" = wallpapers ] && [ -z "$(ls "$D/wallpapers" 2>/dev/null)" ]; then
  eips 2 30 "No wallpapers yet: run 'ckindle wallpapers' on your computer"; exit 0
fi
if [ "$MODE" = slides ] && [ -z "$(ls "$D/slides" 2>/dev/null)" ]; then
  eips 2 30 "No slides yet: run 'ckindle slides' on your computer"; exit 0
fi
echo "$MODE" > "$D/sleep"
eips 2 30 "Sleep screen: $MODE (applies when KOReader next starts)"
