#!/usr/bin/env bash
# Cron, every 5 minutes: whatever is new in main goes live. The server fetches it by itself, so there is no key to it
# outside and no GitHub runner here: this repo is public, and a stranger's pull request must not run on our machine.
#
#   deploy.sh          deploy main if this revision has not been tried yet
#   deploy.sh --force  deploy main anyway (after a failure, or after a change in .env)
set -euo pipefail

APP=/root/apps/transponster
TRIED=.deploy-tried   # the last revision we tried; a broken one is not retried every 5 minutes

log() { echo "[$(date -u +%FT%TZ)] $*"; }
setting() { sed -n "s/^$1=//p" .env | head -1 | tr -d "\"'"; }

healthy() {
  local address
  address=$(setting BIND_ADDR)
  for _ in {1..15}; do
    sleep 3
    curl -fs -o /dev/null -m 5 "http://${address:-127.0.0.1}:3000/" && return 0
  done
  return 1
}

tell_slack() {
  local channel
  channel=$(setting SLACK_STARTUP_CHANNEL)
  [[ -n $channel ]] || return 0
  printf 'Authorization: Bearer %s' "$(setting SLACK_BOT_TOKEN)" |
    curl -sS -o /dev/null -m 15 -H @- --data-urlencode "channel=$channel" --data-urlencode "text=$1" \
      https://slack.com/api/chat.postMessage || log "Slack did not take the message"
}

# In a function, because `git reset` rewrites this very file while bash is reading it.
main() {
  cd "$APP"
  exec 9>/run/lock/transponster-deploy.lock
  flock -n 9 || exit 0

  git fetch -q origin main
  local new old
  new=$(git rev-parse origin/main)
  old=$(git rev-parse HEAD)
  if [[ ${1:-} != --force && $new == "$(cat "$TRIED" 2>/dev/null)" ]]; then exit 0; fi
  echo "$new" > "$TRIED"

  log "deploying ${new:0:7}, was ${old:0:7}"
  if docker image inspect transponster-bot:latest >/dev/null 2>&1; then
    docker tag transponster-bot:latest transponster-bot:previous
  fi
  git reset -q --hard "$new"
  if GIT_SHA=$new docker compose up -d --build --quiet-pull && healthy; then
    install -m 644 deploy/cron /etc/cron.d/transponster
    log "deployed ${new:0:7}"
    exit 0
  fi

  log "FAILED ${new:0:7}, going back to ${old:0:7}"
  docker compose logs --tail=80 transponster || true
  git reset -q --hard "$old"
  docker tag transponster-bot:previous transponster-bot:latest
  GIT_SHA=$old docker compose up -d --no-build
  tell_slack ":warning: Нова версія ${new:0:7} не запустилась, працює попередня ${old:0:7}. Лог на сервері: /var/log/transponster-deploy.log"
  exit 1
}

main "$@"
