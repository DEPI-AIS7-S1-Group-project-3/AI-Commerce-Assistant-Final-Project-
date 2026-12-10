#!/usr/bin/env sh
# Rebuild and restart the production stack, then wait until the API is healthy.
# Run it on the server from the project folder, after `git pull`. deploy.yml runs it on each
# deploy; you can also run it by hand.
set -eu

cd "$(dirname "$0")/.."

compose="docker compose -f docker-compose.yml -f docker-compose.prod.yml"

$compose up -d --build --remove-orphans

# The app applies migrations when it starts, so give it time.
tries=0
until curl -fsS http://127.0.0.1:8000/health >/dev/null 2>&1; do
	tries=$((tries + 1))
	if [ "$tries" -ge 30 ]; then
		echo "The API did not become healthy within 60 s. Last app logs:" >&2
		$compose logs --tail 50 app >&2
		exit 1
	fi
	sleep 2
done
echo "API healthy."

# Old images from earlier builds fill the disk over time.
docker image prune -f >/dev/null
