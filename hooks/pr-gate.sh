#!/bin/sh
input=$(cat)
output=$(printf '%s' "$input" | python3 -W ignore "$(dirname "$0")/pr_gate.py" 2>&1) && {
  printf '%s' "$output"
  exit 0
}
why=$(printf '%s' "$output" | tail -n 1 | tr -d '"\\' | tr -s '[:cntrl:]' ' ')
if printf '%s' "$input" | grep -Eq '"hook_event_name" *: *"PreToolUse"' &&
  printf '%s' "$input" | grep -Eq 'gh ([^"]* )?(pr (create|new|ready)|stack submit)|/pulls|"tool_name" *: *"mcp__'; then
  echo "The PR gate crashed, so this pull request is blocked: ${why:-no output}. Tell the user; do not look for another way to open it." >&2
  exit 2
fi
printf '{"systemMessage":"The PR gate crashed and checked nothing: %s"}' "${why:-no output}"
