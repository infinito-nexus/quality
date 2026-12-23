#!/usr/bin/env bash
# "reason": why the tool may not run
name=${1}
reason="$name reads the working tree"
echo '{"decision": "block", "reason": "commit reads the working tree"}'
printf '{"decision": "%s"}\n' "$name"
jq -n --arg reason "stage $name first" '{decision: "block", reason: $reason}'
echo "{\"systemMessage\": \"$reason\"}"
cat <<END
{
  "decision": "block",
  "stopReason": "stage the file first"
}
END
