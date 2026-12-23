#!/bin/sh
data="$0.stub"
log=$(cat "$data/log")
echo "osv-scanner $*" >> "$log"
for last; do :; done
tar -tf "$last" >> "$log" 2>/dev/null
cat "$(cat "$data/report")"
exit 1
