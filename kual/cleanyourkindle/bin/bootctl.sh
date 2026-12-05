#!/bin/sh
# Open KOReader when the Kindle starts: on | off | remove | status. Runs as root (KUAL / KOReader).
# "on" installs a small trigger in /etc/upstart once; "off" only removes a flag file.
CONF=/etc/upstart/cleanyourkindle-boot.conf
SRC=/mnt/us/extensions/cleanyourkindle/upstart/cleanyourkindle-boot.conf
D=/mnt/us/cleanyourkindle
say() { echo "$1"; eips 2 30 "$1                    " >/dev/null 2>&1; }
case "$1" in
  on)
    [ -f "$SRC" ] || { say "Missing $SRC: run ckindle install-extras"; exit 1; }
    if [ ! -f "$CONF" ] || ! cmp -s "$SRC" "$CONF"; then
      mntroot rw >/dev/null 2>&1
      cp "$SRC" "$CONF"
      ok=$?
      sync
      mntroot ro >/dev/null 2>&1
      [ "$ok" -eq 0 ] || { say "Could not install the start-up trigger"; exit 1; }
    fi
    mkdir -p "$D"
    echo 0 > "$D/boot-fails"
    touch "$D/boot-koreader"
    say "KOReader will open when the Kindle starts" ;;
  off)
    rm -f "$D/boot-koreader"
    say "Kindle will start on the Amazon home screen" ;;
  remove)
    rm -f "$D/boot-koreader"
    if [ -f "$CONF" ]; then
      mntroot rw >/dev/null 2>&1; rm -f "$CONF"; sync; mntroot ro >/dev/null 2>&1
    fi
    say "Start-up trigger removed" ;;
  status)
    if [ -f "$D/boot-koreader" ] && [ -f "$CONF" ]; then echo on; else echo off; fi ;;
  *) echo "usage: $0 on|off|remove|status"; exit 2 ;;
esac
