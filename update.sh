#!/bin/bash
# Get the newest version (or the given commit), restart, and go back by itself when the site does not answer.
set -euo pipefail
cd /srv/coravela/app
git() { sudo -u coravela git "$@"; }
before=$(git rev-parse HEAD)

use() {
  git checkout -q --detach "$1"
  sudo -u coravela env HOME=/srv/coravela /srv/coravela/.local/bin/uv pip install -q --python .venv/bin/python -r requirements.txt
  systemctl restart coravela
  for _ in $(seq 30); do
    sleep 2
    curl -fs -o /dev/null http://127.0.0.1:8790/login && return 0
  done
  return 1
}

main() {
  git fetch -q origin
  want=${1:-origin/main}
  if use "$want"; then
    echo "running $(git log -1 --format='%h %s')"
  else
    echo "the site did not answer: going back to $before" >&2
    use "$before"
    exit 1
  fi
}

main "$@"; exit      # read whole before it runs: the update replaces this file
