#!/usr/bin/env bash
# Run ON the VM from /opt/taskflow:  ./deploy/deploy.sh
# Pulls the latest code, rebuilds containers (migrations run as the API starts) and waits until
# the API reports healthy. Uses HTTPS when deploy/certs holds a certificate and key.
set -euo pipefail

cd "$(dirname "$0")/.."

[ -f .env ] || { echo "Missing .env: copy .env.example to .env and set real values."; exit 1; }

compose=(docker compose -f docker-compose.yml)
if [ -f deploy/certs/taskflow.crt ] && [ -f deploy/certs/taskflow.key ]; then
  compose+=(-f docker-compose.https.yml)
  health_url="https://localhost/api/health"
else
  port=$(grep -E '^HTTP_PORT=' .env | cut -d= -f2 || true)
  health_url="http://localhost:${port:-80}/api/health"
fi

echo "==> Pulling latest code"
git pull --ff-only

echo "==> Building and starting containers"
"${compose[@]}" up -d --build

echo "==> Waiting for ${health_url}"
for _ in $(seq 1 30); do
  if curl -fsSk "${health_url}" | grep -q '"status":"ok"'; then
    echo "==> Healthy"
    docker image prune -f >/dev/null
    exit 0
  fi
  sleep 2
done

echo "!! Health check failed. Recent logs:"
"${compose[@]}" logs --tail=50
exit 1
