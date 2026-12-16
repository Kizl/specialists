#!/bin/sh
# ./install.sh            links every rule here into twocents's user rules, so they apply to each repo you connect
# ./install.sh --agents   removes those links, because the agents cover the same principles
# Both print how to turn on agents. Safe to run again. Neither touches a rule file that isn't a link to this folder.
set -e
here=$(cd "$(dirname "$0")" && pwd)
home="${TWOCENTS_HOME:-$HOME/.twocents}"
dest="$home/rules"
case "$1" in "" | --agents) ;; *) echo "usage: $0 [--agents]" >&2; exit 2 ;; esac
mkdir -p "$dest"
status=0
for f in "$here"/rules/*.md; do
  to="$dest/$(basename "$f")"
  if [ "$1" = --agents ]; then
    if [ "$(readlink "$to")" = "$f" ]; then rm "$to"; echo "removed $to"; fi
    continue
  fi
  if [ -e "$to" ] && [ ! -L "$to" ]; then
    echo "skipped $to: a different file is already there" >&2
    status=1
    continue
  fi
  ln -sfn "$f" "$to"
  echo "linked $to"
done

echo
echo "Agents are off until you add them to $home/config.json. prior-art and structure see your prompts. The others see edits, and logic-io and unknown-errors also see what the coding agent shares (its plans) and why it declined their advice."
[ "$1" = --agents ] || echo "The last three replace the rules: run $0 --agents before you add them."
cat <<END

  {"advisors": {
    "prior-art":         {"command": "python3", "args": ["$here/agents/prior-art/prior_art.py"], "share": ["prompt", "context"]},
    "structure":         {"command": "python3", "args": ["$here/agents/structure/structure.py"], "share": ["prompt"]},
    "logic-io":          {"command": "python3", "args": ["$here/agents/review/review.py", "logic-io"], "share": ["context"]},
    "module-boundaries": {"command": "python3", "args": ["$here/agents/review/review.py", "module-boundaries"]},
    "unknown-errors":    {"command": "python3", "args": ["$here/agents/review/review.py", "unknown-errors"], "share": ["context"]}
  }}
END
exit $status
