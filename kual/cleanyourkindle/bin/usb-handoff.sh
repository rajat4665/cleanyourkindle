#!/bin/sh
# KOReader > "Share with computer": hand the Kindle's storage to the computer, then bring
# KOReader back when the cable is unplugged. KOReader copies this to /tmp and starts it detached,
# because /mnt/us (where this file lives) is unmounted while the computer has the drive.
MNT=${CKY_MNT:-/mnt/us}
KO=${CKY_KOREADER:-/mnt/us/koreader/koreader.sh}
POLL=${CKY_POLL:-2}               # seconds between checks
KO_TRIES=${CKY_KO_TRIES:-30}       # x POLL: wait for KOReader to close (60 s)
TAKE_TRIES=${CKY_TAKE_TRIES:-90}   # x POLL: wait for the computer to take the drive (3 min)
MOUNTS=${CKY_MOUNTS:-/proc/mounts}
mounted() { grep -q " $MNT " "$MOUNTS" 2>/dev/null; }
# 1. Wait for KOReader to close.
i=0
# ps | grep on purpose: the Kindle's busybox build may not include pgrep.
# shellcheck disable=SC2009
while ps 2>/dev/null | grep -q "[r]eader.lua" && [ "$i" -lt "$KO_TRIES" ]; do sleep "$POLL"; i=$((i + 1)); done
# 2. Wait for the computer to take the drive (replugging the cable is fine).
i=0
while mounted && [ "$i" -lt "$TAKE_TRIES" ]; do sleep "$POLL"; i=$((i + 1)); done
# 3. If it did, wait for it to come back after eject/unplug.
while ! mounted; do sleep "$POLL"; done
sleep "${CKY_SETTLE:-5}"   # let the Kindle UI settle before KOReader takes over
[ -f "$KO" ] && exec /bin/sh "$KO" --kual
