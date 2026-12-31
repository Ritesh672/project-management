#!/usr/bin/env bash
# Nightly backup: the database, then the uploaded files. Install with:  crontab -e  ->  0 2 * * * /opt/taskflow/deploy/backup.sh
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p backups
day=$(date +%F)

# Each backup gets its name only once it is whole, so a failed run never replaces a good one. The
# database's names come from its own container: .env isn't shell code, so it is never loaded here.
dump="backups/taskflow-$day.sql.gz"
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"' | gzip > "$dump.part"
mv "$dump.part" "$dump"

# The files come second, so one added meanwhile is only spare; one deleted meanwhile may be missing
# here, and its row then answers 404. tar exits 1 when a file goes while it reads: that is fine, and
# is judged inside the container, so a stopped API still fails the backup.
archive="backups/taskflow-uploads-$day.tar.gz"
docker compose exec -T api sh -c 'tar -C /app -czf - uploads; [ $? -le 1 ]' > "$archive.part"
mv "$archive.part" "$archive"

# keep 14 days, and whatever is in a subfolder
find backups -maxdepth 1 \( -name 'taskflow-*.sql.gz*' -o -name 'taskflow-uploads-*.tar.gz*' \) -mtime +14 -delete
