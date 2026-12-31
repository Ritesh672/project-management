#!/usr/bin/env bash
# Nightly backup: the database, then the uploaded files. Install with:  crontab -e  ->  0 2 * * * /opt/taskflow/deploy/backup.sh
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p backups
set -a; . ./.env; set +a
docker compose exec -T db pg_dump -U "${POSTGRES_USER:-taskflow}" "${POSTGRES_DB:-taskflow}" \
  | gzip > "backups/taskflow-$(date +%F).sql.gz"

# The files come second, so one added meanwhile is only spare; one deleted meanwhile may be missing
# here, and its row then answers 404. tar exits 1 when a file goes while it reads: that is fine, and
# is judged inside the container, so a stopped API still fails the backup.
archive="backups/taskflow-uploads-$(date +%F).tar.gz"
docker compose exec -T api sh -c 'tar -C /app -czf - uploads; [ $? -le 1 ]' > "$archive.part"
mv "$archive.part" "$archive"

# keep 14 days
find backups \( -name 'taskflow-*.sql.gz' -o -name 'taskflow-uploads-*.tar.gz*' \) -mtime +14 -delete
