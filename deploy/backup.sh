#!/usr/bin/env bash
# Nightly Postgres backup. Install with:  crontab -e  ->  0 2 * * * /opt/taskflow/deploy/backup.sh
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p backups
set -a; . ./.env; set +a
docker compose exec -T db pg_dump -U "${POSTGRES_USER:-taskflow}" "${POSTGRES_DB:-taskflow}" \
  | gzip > "backups/taskflow-$(date +%F).sql.gz"
# keep 14 days
find backups -name 'taskflow-*.sql.gz' -mtime +14 -delete
