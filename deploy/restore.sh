#!/usr/bin/env bash
# Replace the database and the uploaded files with a backup.
#   deploy/restore.sh 20261224-030000
set -euo pipefail
cd "$(dirname "$0")/.."
stamp=${1:?Give the date and time in the file names, such as 20261224-030000}
database="backups/database-$stamp.sql.gz" uploads="backups/uploads-$stamp.tar.gz"
gzip -t "$database" "$uploads"

docker compose up -d --wait db
docker compose stop backend
gunzip -c "$database" | docker compose exec -T db psql -q -U openanalyst -v ON_ERROR_STOP=1 --single-transaction openanalyst > /dev/null
gunzip -c "$uploads" | docker compose run --rm -T --no-deps backend sh -c 'rm -rf /data/uploads/* && tar -C /data -xf -'
docker compose up -d --wait backend
echo "Restored $stamp"
