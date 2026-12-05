#!/bin/sh
# CleanYourKindle one-time setup. `ckindle` copies this to /mnt/us/emergency.sh; at the next boot
# the jailbreak's bridge job (kmc.conf / bridge.conf) runs it as root. It switches on "open
# KOReader when the Kindle starts", then deletes itself: while an emergency.sh exists the hotfix
# skips its own boot-time upkeep, so it must not stay.
D=/mnt/us/cleanyourkindle
mkdir -p "$D"
{
  echo "$(date) emergency.sh: start (as $(id -u 2>/dev/null || whoami), from ${CKY_VIA:-boot or library})"
  ls -la /etc/upstart/kmc.conf /var/local/kmc/version 2>&1
  /bin/sh /mnt/us/extensions/cleanyourkindle/bin/bootctl.sh on
  echo "$(date) emergency.sh: bootctl on -> $?"
  ls -la /etc/upstart/cleanyourkindle-boot.conf 2>&1
  grep -i -E "bridge|kmc|JB_SH" /var/log/messages 2>/dev/null | tail -15
} >> "$D/setup.log" 2>&1
rm -f /mnt/us/emergency.sh /mnt/us/documents/CleanYourKindle*.run_emergency
# This boot already passed the trigger's start event, so open KOReader now (boot.sh waits for the
# home screen and holds a lock, so it never runs twice).
if [ -f "$D/boot-koreader" ] && [ -f /mnt/us/extensions/cleanyourkindle/bin/boot.sh ]; then
  cp /mnt/us/extensions/cleanyourkindle/bin/boot.sh /tmp/cyk-boot.sh
  if command -v setsid >/dev/null 2>&1; then
    setsid /bin/sh /tmp/cyk-boot.sh </dev/null >/dev/null 2>&1 &
  else
    /bin/sh /tmp/cyk-boot.sh </dev/null >/dev/null 2>&1 &
  fi
fi
exit 0
