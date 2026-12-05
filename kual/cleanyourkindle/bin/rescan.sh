#!/bin/sh
# Ask the stock library to index files copied over Wi-Fi.
lipc-set-prop com.lab126.scanner doFullScan 1 2>/dev/null
eips 2 30 "Library rescan started        "
