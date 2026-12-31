#!/usr/bin/env bash
# Run ON the VM from /opt/taskflow:  ./deploy/deploy.sh v2.0   (that release)
#                                    ./deploy/deploy.sh        (the newest main)
# Gets that version, rebuilds containers (migrations run as the API starts) and waits until the API
# reports healthy. Uses HTTPS when deploy/certs holds a certificate and key.
# An older release only starts on a database it knows: docs/DEPLOY_NUTANIX.md, "Update and roll back".
set -euo pipefail

# A function, called on the last line, so bash has read all of it before git replaces this file.
deploy() {
  local tag="${1:-}" compose port health_url
  cd "$(dirname "$0")/.."

  [ -f .env ] || { echo "Missing .env: copy .env.example to .env and set real values."; exit 1; }

  if [ -n "$tag" ]; then
    echo "==> Getting ${tag}"
    git fetch --tags
    git rev-parse --quiet --verify "refs/tags/$tag^{commit}" >/dev/null ||
      { echo "No release is tagged '${tag}'. There are:"; git tag; exit 1; }
    git checkout --quiet "refs/tags/$tag"
  else
    echo "==> Getting the newest main"
    git checkout --quiet main
    git pull --ff-only
  fi

  compose=(docker compose -f docker-compose.yml)
  if [ -f deploy/certs/taskflow.crt ] && [ -f deploy/certs/taskflow.key ]; then
    compose+=(-f docker-compose.https.yml)
    health_url="https://localhost/api/health"
  else
    port=$(grep -E '^HTTP_PORT=' .env | cut -d= -f2 || true)
    health_url="http://localhost:${port:-80}/api/health"
  fi

  echo "==> Building and starting containers"
  # fails by itself if the API never gets healthy: the others wait for it
  "${compose[@]}" up -d --build ||
    { echo "!! The containers didn't start. Recent logs:"; "${compose[@]}" logs --tail=50; exit 1; }

  echo "==> Waiting for ${health_url}"
  for _ in $(seq 1 30); do
    if curl -fsSk "${health_url}" | grep -q '"status":"ok"'; then
      echo "==> Healthy: $(git describe --tags --always)"
      docker image prune -f >/dev/null
      exit 0
    fi
    sleep 2
  done

  echo "!! Health check failed. Recent logs:"
  "${compose[@]}" logs --tail=50
  exit 1
}

deploy "$@"
