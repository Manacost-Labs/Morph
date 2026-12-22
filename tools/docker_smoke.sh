#!/usr/bin/env bash
# Builds the image and walks through the whole life of a container: answer, queue, learn, restart, stop.
set -euo pipefail
cd "$(dirname "$0")/.."
export MORPH_PORT="${MORPH_PORT:-18090}"
compose() { docker compose -p morph-smoke "$@"; }
finish() { status=$?; [ $status = 0 ] || compose logs --tail 50; compose down -v -t 5 >/dev/null 2>&1; exit $status; }
trap finish EXIT

KNOWN='AAECAea5AwSongbDgweD2gfziQgN4fgF0J4G3v8G/oMHqocHtpcHzpsHm7AHlb8Ht+EH1+kHvoEI+4kIAAA='
STRANGE='AAECAf0GAA/Htged8gbOoQSzlgTnmwe8mgfQmweRsQfuBpvyBsnHAu/BB/GsB/eBB/WwBwA='  # random cards nobody plays: stays unfamiliar
ask() { curl -fsS -G "http://127.0.0.1:$MORPH_PORT/detect" --data-urlencode "code=$1"; }
wait_for() {  # retry a check for 15 seconds: the service notices new knowledge within 5
  for _ in $(seq 15); do if ask "$STRANGE" | grep -q "$1"; then return; fi; sleep 1; done
  echo "never answered: $1"; ask "$STRANGE"; return 1
}
step() { echo "== $*"; }

compose up -d --build --wait
step "answers"
ask "$KNOWN" | grep -q "Void C'Thun DH"
step "runs without root"
[ "$(compose exec -T morph id -u)" = 10001 ]
step "puts an unfamiliar deck in the queue"
ask "$STRANGE" | grep -q '"needs_review": true'
compose exec -T morph grep -qF "$STRANGE" /state/queue.jsonl
step "commands work inside the container"
compose exec -T morph python -m archetype_engine check
compose exec -T morph python -m archetype_engine discover /state/queue.jsonl
step "learns without a restart"
compose exec -T morph sh -c 'cat > /state/proposals.json' <<JSON
[{"class": "WARLOCK", "format": "standard", "decks": ["$STRANGE"], "suggested_ru": "Проверка Чернокнижник",
  "rules": [{"cards": ["Circadiamancer", "Evasive Wyrm", "Mad Bomber"]}]}]
JSON
compose exec -T morph python -m archetype_engine accept 1 --name "Smoke Warlock"
wait_for '"archetype": "Smoke Warlock"'
step "remembers after the container is recreated"
compose up -d --force-recreate --wait
wait_for '"archetype": "Smoke Warlock"'
step "stops cleanly"
compose stop -t 8
[ "$(docker inspect -f '{{.State.ExitCode}}' "$(compose ps -aq morph)")" = 0 ]
echo "all good"
