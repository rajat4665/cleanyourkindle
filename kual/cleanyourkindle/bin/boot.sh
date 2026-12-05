#!/bin/sh
# Run once per boot by /etc/upstart/cleanyourkindle-boot.conf: open KOReader.
# Off unless /mnt/us/cleanyourkindle/boot-koreader exists (bootctl.sh / KOReader menu set it).
D=${CKY_DIR:-/mnt/us/cleanyourkindle}
KO=${CKY_KOREADER:-/mnt/us/koreader/koreader.sh}
[ -f "$D/boot-koreader" ] || exit 0
[ -f "$KO" ] || exit 0
# Once per boot only (the upstart trigger and a first-time emergency.sh can both call this).
mkdir "${CKY_LOCK:-/tmp/cyk-boot.lock}" 2>/dev/null || exit 0
# Crash guard: KOReader closed within 20 s on 3 boots in a row -> switch autostart off.
n=$(cat "$D/boot-fails" 2>/dev/null)
case "$n" in ''|*[!0-9]*) n=0 ;; esac
if [ "$n" -ge 3 ]; then
  rm -f "$D/boot-koreader"
  echo 0 > "$D/boot-fails"
  exit 0
fi
# Let the home screen finish starting, as home_wait.conf does.
lipc-wait-event -s 90 com.lab126.appmgrd appStarted >/dev/null 2>&1
echo $((n + 1)) > "$D/boot-fails"
start=$(date +%s)
/bin/sh "$KO" --kual
if [ $(( $(date +%s) - start )) -ge 20 ]; then echo 0 > "$D/boot-fails"; fi
exit 0
