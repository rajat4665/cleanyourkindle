#!/bin/sh
# block: a folder named update.bin.tmp.partial stops OTA downloads.
B=/mnt/us/update.bin.tmp.partial
case "$1" in
  block) rm -f /mnt/us/update.bin; mkdir -p "$B"; eips 2 30 "Amazon updates blocked        " ;;
  allow) rm -rf "$B"; eips 2 30 "Amazon updates allowed (may remove jailbreak)" ;;
esac
