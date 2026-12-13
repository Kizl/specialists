#!/bin/sh
# Links every rule here into skill-issue's user rules, so they apply to each repo you connect.
# Prints how to turn on the agents. Safe to run again. It won't replace a rule file that isn't a link.
set -e
here=$(cd "$(dirname "$0")" && pwd)
dest="${SKILL_ISSUE_HOME:-$HOME/.skill-issue}/rules"
mkdir -p "$dest"
status=0
for f in "$here"/rules/*.md; do
  to="$dest/$(basename "$f")"
  if [ -e "$to" ] && [ ! -L "$to" ]; then
    echo "skipped $to: a different file is already there" >&2
    status=1
    continue
  fi
  ln -sfn "$f" "$to"
  echo "linked $to"
done
cat <<END

Agents see your prompts, so they are off until you add them to ${SKILL_ISSUE_HOME:-~/.skill-issue}/config.json:

  {"advisors": {"prior-art": {"command": "python3", "args": ["$here/agents/prior-art/prior_art.py"], "share": ["prompt", "context"]}}}
END
exit $status
