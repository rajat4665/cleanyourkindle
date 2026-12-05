#!/bin/sh
# Draw /mnt/us/cleanyourkindle/dashboard.png full-screen with a flashing refresh.
IMG=/mnt/us/cleanyourkindle/dashboard.png
if [ ! -f "$IMG" ]; then
  eips 2 30 "No dashboard yet: run 'ckindle dashboard' on your computer"; exit 0
fi
sleep 1  # let KUAL close first, or the Kindle UI repaints over us
for FB in /mnt/us/koreader/fbink /mnt/us/libkh/bin/fbink /usr/bin/fbink; do
  if [ -x "$FB" ]; then "$FB" -q -c -f -g file="$IMG"; exit 0; fi
done
eips -c; eips -f -g "$IMG"
